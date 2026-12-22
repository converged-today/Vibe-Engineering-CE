"""AC-073。仅处理仓内 schema 1 FlowStore 与同一目录的合成运行证据。"""

import json
import os
import re
from contextlib import nullcontext
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from typing import Any

from device_restore_state import require
from vibe_engineering.evidence.store import (
    _Archive,
    _available,
    _FieldRef,
    _location,
    _read_manifest,
)
from vibe_engineering.workspace import legacy_flow
from vibe_engineering.workspace.legacy_flow import MAX_RECORD
from vibe_engineering.workspace.project import ProjectStore
from vibe_engineering.workspace.project_files import entry, sync_directory, transaction
from vibe_engineering.workspace.project_state import decode
from vibe_engineering.workspace.store import FlowStore

PERSONAL = "personal.sqlite3"
FLOW = "flow.sqlite3"
type Files = dict[str, tuple[int, str]]


@dataclass
class Inventory:
    files: Files
    modified: dict[str, int]

    @property
    def digest(self) -> str:
        if len(self.files) == 1:
            return next(iter(self.files.values()))[1]
        return sha256(json.dumps(self.files, sort_keys=True).encode()).hexdigest()


def _copy(path: Path, target: Path | None, limit: int) -> tuple[int, str]:
    """只校验或流式写入独占创建的临时文件，绝不打开原数据库连接。"""
    before = entry(path)
    if not before or not 0 < before.st_size <= limit:
        raise ValueError("文件大小超限或内容缺失")
    h = sha256()
    size = 0
    with path.open("rb") as src, target.open("xb") if target else nullcontext() as dst:
        while block := src.read(1024**2):
            if size == 0 and path.name in (FLOW, PERSONAL):
                require(
                    block[:16] == b"SQLite format 3\0" and block[18:20] == b"\1\1",
                    "旧库不可读或仍为 WAL 格式。",
                )
            size += len(block)
            require(size <= before.st_size)
            h.update(block)
            if dst:
                require(dst.write(block) == len(block))
        if dst:
            dst.flush()
            os.fsync(dst.fileno())
    after = entry(path)
    require(
        after is not None
        and os.path.samestat(before, after)
        and before.st_mtime_ns == after.st_mtime_ns
        and before.st_ctime_ns == after.st_ctime_ns
        and size == before.st_size == after.st_size
    )
    if target:
        os.utime(target, ns=(before.st_mtime_ns, before.st_mtime_ns))
    return size, h.hexdigest()


def inventory(root: Path, copy: Path | None = None) -> Inventory:
    require(entry(root, directory=True))
    names = {p.name for p in root.iterdir()}
    require(
        names == {PERSONAL} or FLOW in names and names <= {FLOW, PERSONAL, "evidence"},
        "仅接受已关闭的旧版工程，须核对数据库日志及额外文件。",
    )
    files: Files = {}
    stamps = {}
    remaining = 4 * 1024**3

    def add(path: Path, limit: int = MAX_RECORD) -> None:
        nonlocal remaining
        key = path.relative_to(root).as_posix()
        info = entry(path)
        if not info or len(files) >= 4096:
            raise ValueError
        stamps[key] = info.st_mtime_ns
        files[key] = _copy(path, copy / key if copy else None, min(limit, remaining))
        remaining -= files[key][0]

    for name in names & {FLOW, PERSONAL}:
        add(root / name)
    if "evidence" in names:
        evidence = root / "evidence"
        require(entry(evidence, directory=True))
        if copy:
            (copy / "evidence").mkdir()
        for folder in evidence.iterdir():
            require(
                re.fullmatch("[0-9a-f]{32}", folder.name)
                and entry(folder, directory=True)
            )
            if copy:
                (copy / "evidence" / folder.name).mkdir()
            add(folder / "manifest.json")
            add(folder / "manifest.sha256", 64)
            for path in folder.iterdir():
                if path.name in ("manifest.json", "manifest.sha256"):
                    continue
                require(re.fullmatch(r"mode-[1-9][0-9]{0,15}\.bin", path.name))
                add(path, 512 * 1024**2)
            if copy:
                sync_directory(copy / "evidence" / folder.name)
        if copy:
            sync_directory(copy / "evidence")
    if copy:
        sync_directory(copy)
    return Inventory(files, stamps)


@dataclass(frozen=True)
class Flow:
    body: bytes
    manifests: dict[str, str]
    assets: dict[str, str]


def inspect_flow(root: Path, files: Files) -> Flow:
    """只在独立备份中打开 SQLite。先核验全部历史引用，再逐项比对归档和场。"""
    with transaction(root / FLOW) as db:
        require(
            db.execute("PRAGMA integrity_check").fetchall() == [("ok",)]
            and not db.execute("PRAGMA foreign_key_check").fetchone()
            and db.execute("PRAGMA user_version").fetchone() == (0,)
            and db.execute("PRAGMA application_id").fetchone() == (0,)
            and db.execute("SELECT type,name FROM sqlite_schema").fetchall()
            == [("table", "project")]
            and [
                (r[1], r[2], r[5], r[6])
                for r in db.execute("PRAGMA table_xinfo(project)")
            ]
            == [("id", "INTEGER", 1, 0), ("body", "TEXT", 0, 0)]
            and db.execute("SELECT id, typeof(body) FROM project LIMIT 2").fetchall()
            == [(1, "text")],
            "旧版 FlowStore 表或版本不支持。",
        )
        body = db.execute("SELECT body FROM project").fetchone()[0].encode()
        raw = decode(body)
        require(
            isinstance(raw, dict)
            and type(raw.get("schema_version")) is int
            and raw["schema_version"] == 1
        )
        project = FlowStore._read(db)
    manifests = {}
    assets = {}
    seen: set[str] = set()
    for run in project.runs:
        folder = _location(root, run)
        if not entry(folder, directory=True):
            continue
        manifest = (folder / "manifest.json").relative_to(root).as_posix()
        require(manifest not in seen)
        archive = _read_manifest(folder, run)
        payload = decode((root / manifest).read_bytes())
        require(
            isinstance(payload, dict)
            and all(
                set(payload[key]) == {str(mode) for mode in getattr(archive, key)}
                for key in ("fields", "modes")
            )
        )
        manifests[run.run_id] = files[manifest][1]
        assets[manifest] = files[manifest][1]
        seen.update((manifest, manifest.removesuffix(".json") + ".sha256"))
        for mode, ref in archive.fields.items():
            field = (folder / f"mode-{mode}.bin").relative_to(root).as_posix()
            require(
                files.get(field) == (ref.size_bytes, ref.sha256),
                "旧版场文件缺失或摘要不符。",
            )
            seen.add(field)
            assets[field] = ref.sha256
    require(seen == files.keys() - {FLOW, PERSONAL}, "存在未登记的旧版运行或场文件。")
    return Flow(body, manifests, assets)


def migrate_flow(store: ProjectStore, backup: Path, flow: Flow, source: str) -> None:
    assets = legacy_flow.folder(store)
    assets.mkdir()
    copied = set()
    for key, digest in flow.assets.items():
        if digest not in copied:
            require(_copy(backup / key, assets / digest, 512 * 1024**2)[1] == digest)
            copied.add(digest)
    sync_directory(assets)
    legacy_flow.register(store, source, flow.body, flow.manifests)


def verify_flow(
    store: ProjectStore, flow: Flow | None = None, source: str | None = None
) -> dict[str, Any]:
    saved = legacy_flow.imported(store.root)
    if not saved:
        raise ValueError("缺少旧版判定记录。")
    if flow:
        require(
            saved.body == flow.body
            and saved.manifests == flow.manifests
            and saved.source_sha256 == source
        )
    fields = 0
    for run in saved.project.runs:
        payload = saved.manifest(run.run_id)
        if payload is None:
            continue
        archive = _Archive[_FieldRef].model_validate_json(payload, strict=True)
        require(archive.run == run)
        for mode, ref in archive.fields.items():
            require(_available(saved.asset(ref.sha256), mode, ref), "场文件缺失。")
            fields += 1
    return {
        "flow_revision": saved.project.revision,
        "flow_sha256": sha256(saved.body).hexdigest(),
        "runs": len(saved.project.runs),
        "archived": len(saved.manifests),
        "unattached": len(saved.project.runs) - len(saved.manifests),
        "fields": fields,
        "source_sha256": saved.source_sha256,
    }
