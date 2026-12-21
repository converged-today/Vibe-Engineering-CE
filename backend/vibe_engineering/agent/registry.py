"""第 07 章。静态插件快照与项目启用绑定。此目录由本机服务指定，独立于工程。"""

import json
import re
import sqlite3
from collections.abc import Iterator
from contextlib import closing, contextmanager
from hashlib import sha256
from pathlib import Path
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from .plugin_sources import (
    MAX_FILE,
    MAX_FILES,
    MAX_TOTAL,
    Files,
    check,
    safe_name,
    snapshot,
)
from .process import decode

type Data = dict[str, Any]
type _Key = Annotated[str, Field(pattern=r"^[A-Za-z][A-Za-z0-9_.:-]{0,95}$")]
type _Title = Annotated[str, Field(min_length=1, max_length=128)]
_HASH = re.compile("[a-f0-9]{64}")
_MAX_PACKAGES = 64


class _Strict(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")


class _Port(_Strict):
    name: _Key
    type: _Key
    required: bool = False
    unit: _Title = "1"


class _Tool(_Strict):
    name: _Key
    unit: _Title


class _Manifest(_Strict):
    schema_version: int = Field(alias="schema", ge=1, le=1)
    id: str = Field(pattern=r"^[a-z][a-z0-9_.-]{0,95}$")
    version: str = Field(
        pattern=r"^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)(-[a-zA-Z0-9.-]+)?$",
        max_length=64,
    )
    kind: Literal["engineering", "mcp", "skill", "cli"]
    capabilities: list[_Key] = Field(min_length=1, max_length=64)
    inputs: list[_Port] = Field(max_length=64)
    outputs: list[_Port] = Field(max_length=64)
    permissions: list[_Key] = Field(max_length=64)
    network: bool
    name: _Title = "Plugin"
    description: str = Field(default="", max_length=1024)
    entry: str = ""
    timeout_ms: int = Field(default=10000, ge=1, le=60000)
    tools: list[_Tool] = Field(default_factory=list, max_length=64)


def _manifest(files: Files) -> Data:
    raw = files.get("manifest.json", b"")
    if not 0 < len(raw) <= 65536:
        raise ValueError("请在插件根目录提供 64 KiB 以内的 manifest.json。")
    try:
        data = decode(raw.decode("utf-8"))
        manifest = _Manifest.model_validate(data)
    except (ValueError, RecursionError) as exc:
        raise ValueError("插件清单、版本、权限或能力字段无效。") from exc
    for names in (
        manifest.capabilities,
        manifest.permissions,
        [p.name for p in manifest.inputs],
        [p.name for p in manifest.outputs],
        [t.name for t in manifest.tools],
    ):
        if len(set(names)) != len(names):
            raise ValueError("插件清单含重复声明。")
    if "entry" in data and safe_name(manifest.entry) not in files:
        raise ValueError("插件入口文件缺失。")
    if manifest.kind == "skill" and manifest.entry != "SKILL.md":
        raise ValueError("Skill 须声明 SKILL.md 文档入口。")
    return data


def _describe(origin: Data, files: Files) -> Data:
    manifest = _manifest(files)
    entries = [
        {"name": name, "size": len(raw), "sha256": sha256(raw).hexdigest()}
        for name, raw in sorted(files.items())
    ]
    descriptor = {"source": origin, "files": entries}
    digest = sha256(
        json.dumps(
            descriptor, ensure_ascii=False, sort_keys=True, separators=(",", ":")
        ).encode()
    ).hexdigest()
    return {
        **descriptor,
        "id": manifest["id"],
        "manifest": manifest,
        "digest": digest,
        "enabled": False,
    }


def _scope(scope: str) -> str:
    if not isinstance(scope, str) or not _HASH.fullmatch(scope):
        raise ValueError("工程作用域无效。")
    return scope


class PluginRegistry:
    def __init__(self, root: Path):
        self.root = root
        self.path = root / "registry.sqlite3"
        self.root.mkdir(parents=True, exist_ok=True, mode=0o700)
        with self._db(write=True) as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS packages(
                    digest TEXT PRIMARY KEY,id TEXT NOT NULL,source TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS files(
                    digest TEXT REFERENCES packages(digest) ON DELETE CASCADE,
                    name TEXT, data BLOB NOT NULL, PRIMARY KEY(digest,name));
                CREATE TABLE IF NOT EXISTS enabled(
                    scope TEXT, id TEXT,digest TEXT REFERENCES packages(digest),
                    PRIMARY KEY(scope,id));
            """)

    @contextmanager
    def _db(self, *, write: bool = False) -> Iterator[sqlite3.Connection]:
        try:
            check(self.root, directory=True)
            for ext in ("", "-journal", "-wal", "-shm"):
                path = self.root / (self.path.name + ext)
                try:
                    check(path)
                except FileNotFoundError:
                    pass
            with closing(sqlite3.connect(self.path)) as db, db:
                db.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, 2 * MAX_FILE)
                db.execute("PRAGMA foreign_keys=ON")
                db.execute("PRAGMA trusted_schema=OFF")
                if not write:
                    db.execute("PRAGMA query_only=ON")
                db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
                yield db
        except (sqlite3.Error, OSError) as exc:
            raise ValueError("无法核验本机插件库。") from exc

    @staticmethod
    def _get(db: sqlite3.Connection, id: str, digest: str) -> tuple[Data, Files]:
        row = db.execute(
            "SELECT source FROM packages WHERE id=? AND digest=?", (id, digest)
        ).fetchone()
        if row is None:
            raise ValueError("未安装指定版本的插件。")
        files: Files = {}
        budget = MAX_TOTAL
        for name, data in db.execute(
            "SELECT name,data FROM files WHERE digest=?", (digest,)
        ):
            if (
                not isinstance(data, bytes)
                or len(data) > min(MAX_FILE, budget)
                or len(files) >= MAX_FILES
            ):
                raise ValueError("插件快照超出限制或内容损坏。")
            files[safe_name(name)] = data
            budget -= len(data)
        try:
            info = _describe(decode(row[0]), files)
        except (ValueError, TypeError, RecursionError) as exc:
            raise ValueError("插件快照损坏，请重新核对原件。") from exc
        if info["id"] != id or info["digest"] != digest:
            raise ValueError("插件快照与安装摘要不一致。")
        return info, files

    def preview(self, source: Data) -> Data:
        candidate = _describe(*snapshot(self.root, source))
        with self._db() as db:
            row = db.execute(
                "SELECT digest FROM packages WHERE id=? ORDER BY rowid DESC LIMIT 1",
                (candidate["id"],),
            ).fetchone()
            previous = self._get(db, candidate["id"], row[0])[0] if row else {}
        old = previous.get("manifest", {})
        new = candidate["manifest"]
        before = {f["name"]: f["sha256"] for f in previous.get("files", [])}
        after = {f["name"]: f["sha256"] for f in candidate["files"]}
        return {
            **candidate,
            "previous_digest": previous.get("digest"),
            "previous_version": old.get("version"),
            "previous_source": previous.get("source"),
            "changed_files": sorted(
                k for k in before.keys() | after.keys() if before.get(k) != after.get(k)
            ),
            "added_permissions": sorted(
                set(new["permissions"]) - set(old.get("permissions", []))
            ),
            "removed_permissions": sorted(
                set(old.get("permissions", [])) - set(new["permissions"])
            ),
            "network_changed": new["network"] != old.get("network", False),
        }

    def install(self, source: Data, digest: str) -> Data:
        origin, files = snapshot(self.root, source)
        info = _describe(origin, files)
        if info["digest"] != digest:
            raise ValueError("插件已变化，请重新预览来源、摘要和权限。")
        with self._db(write=True) as db:
            if db.execute(
                "SELECT 1 FROM packages WHERE digest=?", (digest,)
            ).fetchone():
                return self._get(db, info["id"], digest)[0]
            if (
                db.execute("SELECT count(*) FROM packages").fetchone()[0]
                >= _MAX_PACKAGES
            ):
                raise ValueError("本机安装记录已满，请卸载不用的版本。")
            db.execute(
                "INSERT INTO packages VALUES(?,?,?)",
                (digest, info["id"], json.dumps(origin)),
            )
            db.executemany(
                "INSERT INTO files VALUES(?,?,?)",
                [(digest, name, data) for name, data in files.items()],
            )
        return info

    def list(self, scope: str) -> list[Data]:
        with self._db() as db:
            rows = db.execute(
                """SELECT p.id,p.digest,e.digest=p.digest
                FROM packages p LEFT JOIN enabled e ON p.id=e.id AND e.scope=?
                ORDER BY p.rowid DESC""",
                (_scope(scope),),
            )
            return [
                self._get(db, id, digest)[0] | {"enabled": bool(active)}
                for id, digest, active in rows
            ]

    def enable(self, scope: str, id: str, digest: str) -> Data:
        with self._db(write=True) as db:
            info, _ = self._get(db, id, digest)
            db.execute(
                "INSERT OR REPLACE INTO enabled VALUES(?,?,?)",
                (_scope(scope), id, digest),
            )
            return info | {"enabled": True}

    def disable(self, scope: str, id: str) -> Data:
        with self._db(write=True) as db:
            row = db.execute(
                "SELECT digest FROM enabled WHERE scope=? AND id=?", (_scope(scope), id)
            ).fetchone()
            if not row:
                raise ValueError("该工程尚未启用插件。")
            db.execute("DELETE FROM enabled WHERE scope=? AND id=?", (scope, id))
            return {"id": id, "digest": row[0], "enabled": False}

    def uninstall(self, id: str, digest: str) -> Data:
        with self._db(write=True) as db:
            if db.execute("SELECT 1 FROM enabled WHERE digest=?", (digest,)).fetchone():
                raise ValueError("仍有工程启用此版本，请先停用。")
            if not db.execute(
                "DELETE FROM packages WHERE id=? AND digest=?", (id, digest)
            ).rowcount:
                raise ValueError("未安装指定版本的插件。")
            return {"id": id, "digest": digest, "uninstalled": True}

    def require(self, scope: str, id: str, digest: str) -> Data:
        with self._db() as db:
            if not db.execute(
                "SELECT 1 FROM enabled WHERE scope=? AND id=? AND digest=?",
                (_scope(scope), id, digest),
            ).fetchone():
                raise ValueError("当前工程未启用此插件或版本已变更。")
            info, _ = self._get(db, id, digest)
            result: Data = info["manifest"]
            return result

    def read_file(self, id: str, digest: str, name: str) -> bytes:
        with self._db() as db:
            _, files = self._get(db, id, digest)
            if safe_name(name) not in files:
                raise ValueError("插件文件不存在。")
            return files[name]
