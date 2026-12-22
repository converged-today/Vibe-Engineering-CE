"""AC-073。只读旧版单库工程，独立备份后将同一保存点登记到新工程。"""

import argparse
import json
import os
import sqlite3
import sys
from hashlib import sha256
from pathlib import Path
from typing import Any

if __name__ == "__main__":
    scripts = Path(__file__).resolve().parent
    sys.path[:0] = [str(scripts.parent / "backend"), str(scripts)]

from device_restore_paths import _local, _new, _publish, _staging
from device_restore_state import _references, require
from vibe_engineering.workspace import portable_state
from vibe_engineering.workspace.portable import Invalid
from vibe_engineering.workspace.project import (
    Checkpoint,
    MissingCheckpoint,
    ProjectStore,
)
from vibe_engineering.workspace.project_files import (
    entry,
    sync_directory,
    transaction,
    write_file,
)
from vibe_engineering.workspace.project_state import decode

type Data = dict[str, Any]
_DB = "personal.sqlite3"


def _source(root: Path) -> tuple[bytes, int]:
    require(
        entry(root, directory=True) and {p.name for p in root.iterdir()} == {_DB},
        "仅支持已关闭的旧版单库工程，请核对目录和数据库日志。",
    )
    path = root / _DB
    info = entry(path)
    # 原会话上限 1 MiB。仅处理小型离线单库，拒绝大型或稀疏的异常数据库。
    require(info and 0 < info.st_size <= 16 * 1024**2, "单库备份须在 16 MiB 以内。")
    assert info is not None
    with path.open("rb") as f:
        data = f.read(info.st_size + 1)
    require(
        len(data) == info.st_size
        and data[:16] == b"SQLite format 3\0"
        and data[18:20] == b"\x01\x01",
        "源库不可读或仍为 WAL 格式。",
    )
    return data, info.st_mtime_ns


def _validate_system(system: Data) -> None:
    nodes = system["nodes"]
    keys = {node["id"] for node in nodes}
    require(keys and len(keys) == len(nodes))
    for node in nodes:
        for field in ("parent", "input", "counterpart", "forAnalysis"):
            if node.get(field):
                require(node[field] in keys and node[field] != node["id"])
    for edge in system.get("edges", []):
        require(edge["a"] in keys and edge["b"] in keys)
    for run in system.get("runs", []):
        if "node" in run:
            require(run["node"] in keys)
    for snapshot in system.get("snaps", []):
        _validate_system(snapshot["data"])
    # 只在验证副本中忽略空会话字段，绝不改写迁入的原始字节。
    for name, empty in (
        ("jobs", []),
        ("messages", []),
        ("convos", []),
        ("chatDraft", ""),
        ("memory", ""),
    ):
        if system.get(name) == empty:
            del system[name]
    for doc in system.get("lib", {}).get("docs", {}).values():
        require(
            doc.get("kind") not in ("attachment", "external"), "旧版附件没有随包原件。"
        )


def _inspect(root: Path) -> tuple[Checkpoint, bytes]:
    with transaction(root / _DB) as db:
        require(
            db.execute("PRAGMA integrity_check").fetchall() == [("ok",)]
            and not db.execute("PRAGMA foreign_key_check").fetchone(),
            "旧库完整性检查失败。",
        )
        require(
            db.execute("PRAGMA user_version").fetchone() == (0,)
            and db.execute("PRAGMA application_id").fetchone() == (0,)
            and db.execute("SELECT type,name FROM sqlite_schema").fetchall()
            == [("table", "session")]
            and [
                (row[1], row[2], row[5], row[6])
                for row in db.execute("PRAGMA table_xinfo(session)")
            ]
            == [
                ("id", "INTEGER", 1, 0),
                ("revision", "INTEGER", 0, 0),
                ("body", "BLOB", 0, 0),
                ("digest", "BLOB", 0, 0),
            ]
            and db.execute("SELECT id FROM session LIMIT 2").fetchall() == [(1,)],
            "不是已支持的旧版 session 表，禁止写入。",
        )
    prior = ProjectStore(root)._legacy()
    if prior is None:
        raise Invalid("未找到旧会话。")
    state = decode(prior[1])
    if not isinstance(state, dict):
        raise Invalid("旧会话结构无效。")
    for system in state["states"].values():
        _validate_system(system)
    blobs: set[str] = set()
    portable_state._walk(state, blobs)
    require(
        not blobs and not list(_references(state)),
        "存在未随库保存的文件或浏览器私有索引。",
    )
    return prior


def _verify(project: ProjectStore, prior: tuple[Checkpoint, bytes]) -> None:
    point, body = prior
    require(project.read() == project.read(point.revision) == (point.revision, body))
    report = project.recovery()
    require(not report["damaged"] and report["checkpoints"] == [point.summary()])
    with transaction(project.files.database) as db:
        require(
            db.execute("PRAGMA integrity_check").fetchall() == [("ok",)]
            and not db.execute("PRAGMA foreign_key_check").fetchone()
        )


def upgrade(source: Path, backup: Path, workspace: Path) -> Data:
    result: Data = {"ok": False, "step": "paths", "backup_verified": False}
    try:
        source, backup, workspace = map(_local, (source, backup, workspace))
        require(backup != workspace, "备份和目标必须使用不同的新目录。")
        _new(backup)
        _new(workspace)
        result["step"] = "source"
        raw, stamp = _source(source)
        result["source_sha256"] = sha256(raw).hexdigest()
        # 不使用 SQLite 打开源文件，避免创建共享内存、日志或触发恢复写回。
        with _staging(backup.parent, ".personal-backup-") as temp:
            copy = temp / "legacy"
            copy.mkdir()
            require(write_file(copy / _DB, raw) == result["source_sha256"])
            os.utime(copy / _DB, ns=(stamp, stamp))
            sync_directory(copy)
            result["step"] = "inspect"
            prior = _inspect(copy)
            point, _ = prior
            result.update(revision=point.revision, before_sha256=point.sha256)
            result["step"] = "backup"
            require(_source(source) == (raw, stamp) and _source(copy)[0] == raw)
            _publish(copy, backup)
        require(_inspect(backup) == prior and _source(backup)[0] == raw)
        result.update(
            backup_verified=True,
            backup_sha256=sha256((backup / _DB).read_bytes()).hexdigest(),
        )
        result["step"] = "migrate"
        with _staging(workspace.parent, ".personal-upgrade-") as temp:
            stage = ProjectStore(temp / "project")
            stage._initialize(prior)
            with stage._open(write=True) as project:
                result["project_id"] = project.project_id
            result["step"] = "verify"
            _verify(stage, prior)
            result["step"] = "publish"
            require(_source(source) == (raw, stamp) and _source(backup)[0] == raw)
            _publish(stage.root, workspace)
        result["step"] = "reopen"
        final = ProjectStore(workspace)
        _verify(final, prior)
        result.update(
            ok=True,
            step="complete",
            target_format="1.0",
            after_sha256=sha256(final.read(point.revision)[1] or b"").hexdigest(),
        )
    except Invalid as exc:
        result["error"] = str(exc)
    except (
        OSError,
        sqlite3.Error,
        ValueError,
        TypeError,
        KeyError,
        IndexError,
        AttributeError,
        MissingCheckpoint,
        RecursionError,
        OverflowError,
    ):
        result["error"] = "工程升级未通过，请按步骤核对原件、摘要和存储。"
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument(
        "--source", type=Path, required=True, help="只含 personal.sqlite3 的旧工程目录"
    )
    parser.add_argument(
        "--backup", type=Path, required=True, help="独立原库备份的新目录"
    )
    parser.add_argument(
        "--workspace", type=Path, required=True, help="迁移后工程的新目录"
    )
    args = parser.parse_args()
    result = upgrade(args.source, args.backup, args.workspace)
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result["ok"] else 2


if __name__ == "__main__":
    sys.exit(main())
