"""AC-073。只读旧版会话与合成判定，独立备份后校验并迁入新工程。"""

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
from upgrade_flow import (
    FLOW,
    PERSONAL,
    inspect_flow,
    inventory,
    migrate_flow,
    verify_flow,
)
from vibe_engineering.workspace import portable_state
from vibe_engineering.workspace.portable import Invalid
from vibe_engineering.workspace.project import (
    Checkpoint,
    MissingCheckpoint,
    ProjectStore,
)
from vibe_engineering.workspace.project_files import (
    entry,
    transaction,
)
from vibe_engineering.workspace.project_state import decode

type Data = dict[str, Any]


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
    with transaction(root / PERSONAL) as db:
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


def _verify(project: ProjectStore, prior: tuple[Checkpoint, bytes] | None) -> None:
    if prior:
        point, body = prior
        require(
            project.read() == project.read(point.revision) == (point.revision, body)
        )
        report = project.recovery()
        require(not report["damaged"] and report["checkpoints"] == [point.summary()])
    else:
        require(project.read() == (0, None))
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
        for target in (backup, workspace):
            _new(target)
            require(
                not any(os.path.lexists(parent / FLOW) for parent in target.parents),
                "禁止写入旧工程目录。",
            )
        result["step"] = "source"
        with _staging(backup.parent, ".personal-backup-") as temp:
            copy = temp / "legacy"
            copy.mkdir(mode=0o700)
            original = inventory(source, copy)
            result.update(source_sha256=original.digest, files=len(original.files))
            result["step"] = "inspect"
            prior = _inspect(copy) if PERSONAL in original.files else None
            if prior:
                result.update(revision=prior[0].revision, before_sha256=prior[0].sha256)
            flow = None
            if FLOW in original.files:
                result["step"] = "inspect-flow"
                flow = inspect_flow(copy, original.files)
                result.update(flow_before_sha256=sha256(flow.body).hexdigest())
            result["step"] = "backup"
            require(
                inventory(source) == original
                and inventory(copy).files == original.files
            )
            _publish(copy, backup)
        copied = inventory(backup)
        require(copied.files == original.files)
        if prior:
            require(_inspect(backup) == prior)
        if flow:
            require(inspect_flow(backup, copied.files) == flow)
        result.update(backup_verified=True, backup_sha256=copied.digest)
        result["step"] = "migrate"
        with _staging(workspace.parent, ".personal-upgrade-") as temp:
            stage = ProjectStore(temp / "project")
            stage._initialize(prior)
            with stage._open(write=True) as project:
                result["project_id"] = project.project_id
            if flow:
                result["step"] = "migrate-flow"
                migrate_flow(stage, backup, flow, original.digest)
            result["step"] = "verify"
            _verify(stage, prior)
            if flow:
                result["flow"] = verify_flow(stage, flow, original.digest)
            result["step"] = "publish"
            require(inventory(source) == original and inventory(backup) == copied)
            _publish(stage.root, workspace)
        result["step"] = "reopen"
        final = ProjectStore(workspace)
        _verify(final, prior)
        if flow:
            require(verify_flow(final, flow, original.digest) == result["flow"])
        if prior:
            result["after_sha256"] = sha256(
                final.read(prior[0].revision)[1] or b""
            ).hexdigest()
        result.update(ok=True, step="complete", target_format="1.0")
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
        "--source",
        type=Path,
        help="旧版 personal.sqlite3、flow.sqlite3 及对应 evidence 的工程目录",
    )
    parser.add_argument("--backup", type=Path, help="独立原库与证据备份的新目录")
    parser.add_argument("--workspace", type=Path, required=True, help="目标工程目录")
    parser.add_argument(
        "--inspect", action="store_true", help="只读核验目标工程的迁入判定与场文件"
    )
    args = parser.parse_args()
    if args.inspect:
        if args.source or args.backup:
            parser.error("--inspect 只需要 --workspace")
        try:
            folder = _local(args.workspace)
            require(entry(folder, directory=True))
            store = ProjectStore(folder)
            database = store.files.database
            # --inspect 不触发 SQLite 回滚日志恢复，由正常工程入口处理。
            require(entry(store.files.data, directory=True))
            require(
                not any(
                    entry(database.with_name(database.name + suffix))
                    for suffix in ("-journal", "-wal", "-shm")
                )
            )
            result = {
                "ok": True,
                "step": "complete",
                "flow": verify_flow(store),
            }
        except (ValueError, OSError, sqlite3.Error, TypeError, RecursionError):
            result = {
                "ok": False,
                "step": "inspect-flow",
                "error": "迁入的历史记录或证据未通过校验。",
            }
    else:
        if not args.source or not args.backup:
            parser.error("迁移需要 --source 和 --backup")
        result = upgrade(args.source, args.backup, args.workspace)
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result["ok"] else 2


if __name__ == "__main__":
    sys.exit(main())
