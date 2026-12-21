"""AC-016 / VER-05 持久化边界模拟。仅建立临时工程，不接受已有工程路径。

在 CE 根目录运行 python -B -X utf8 scripts/power_loss.py --output power-loss.json。
省略 --output 时写标准输出。任一场景不符合预期时返回非零退出码。
"""

import argparse
import json
import os
import platform
import shutil
import sqlite3
from collections.abc import Callable
from contextlib import closing
from datetime import UTC, datetime
from functools import partial
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any, NamedTuple
from unittest.mock import patch

from vibe_engineering.workspace import (
    project,
    project_events,
    project_files,
    project_objects,
    project_state,
)
from vibe_engineering.workspace.project import (
    Conflict,
    MissingCheckpoint,
    ProjectStore,
    _Project,
)
from vibe_engineering.workspace.project_files import ProjectFiles, transaction

type Record = dict[str, Any]


class Case(NamedTuple):
    stage: str
    fault: str
    revision: int
    staged: int = 0
    unreferenced: int = 0
    damaged: tuple[int, ...] = ()


CASES = (
    Case("write", "before_fsync_lost", 1),
    Case("write", "before_fsync_torn", 1, staged=1),
    Case("write", "staging_directory_lost", 1),
    Case("publish", "object_lost", 1),
    Case("publish", "bucket_lost", 1),
    Case("publish", "orphan", 1, unreferenced=1),
    Case("publish", "orphan_corrupt", 1, unreferenced=1),
    Case("register", "before_commit", 1, unreferenced=1),
    Case("register", "dirty_pages", 1, unreferenced=1),
    Case("register", "commit_without_receipt", 2),
    Case("wal", "intact", 3),
    Case("wal", "torn_transaction", 2, unreferenced=1),
    Case("wal", "last_byte_lost", 2, unreferenced=1),
    Case("wal", "last_byte_corrupt", 2, unreferenced=1),
    Case("damage", "head_lost", 2, damaged=(2,)),
    Case("damage", "head_corrupt", 2, damaged=(2,)),
    Case("damage", "bucket_lost", 2, damaged=(2,)),
    Case("damage", "objects_directory_lost", 2, damaged=(2, 1)),
    Case("damage", "request_index_stale", 2, damaged=(2,)),
    Case("damage", "database_header_corrupt", 2),
    Case("damage", "data_directory_lost", 2),
)


def _state(value: int) -> bytes:
    # 跨越多个 64 KiB 写入块，使用工作台同一份编码器。
    node = {"id": "block", "value": value, "draft": "x" * 140000}
    return project_state.encode_state(
        {
            "catalog": [["p", "合成工程"]],
            "systems": [["s", "p", "合成系统", "S", "model"]],
            "index": "s",
            "states": {"s": {"nodes": [node]}},
        }
    )


def _hash(body: bytes) -> str:
    return sha256(body).hexdigest()


def _expect(actual: object, expected: object) -> None:
    if actual != expected:
        raise AssertionError(f"实测 {str(actual)[:300]}，预期 {str(expected)[:300]}")


def _refused(action: Callable[[], object], *errors: type[Exception]) -> str:
    try:
        action()
    except errors as exc:
        return f"{type(exc).__name__} {exc}".strip()
    raise AssertionError("操作意外成功")


def _save(store: ProjectStore, revision: int, *, value: int | None = None) -> int:
    value = value or revision
    result = store.save(revision - 1, _state(value), f"save-{value}")
    _expect(result, revision)
    return result


def _flip_tail(body: bytes) -> bytes:
    return body[:-1] + bytes([body[-1] ^ 1])


class _Cut(Exception):
    """捕获边界后停止本次调用。SQLite 未提交现场须先取副本再退出。"""


def _interrupt(store: ProjectStore, case: Case, log: Record) -> ProjectStore:
    files = store.files
    target = files.location(_hash(_state(2)))
    staged = files.staging / f"session-{_hash(_state(2))}.part"
    replica = ProjectStore(store.root.with_name("r"))
    baseline = files.database.read_bytes()
    publish, register = ProjectFiles.publish, _Project.register

    def before_sync(fd: int) -> None:
        log["flushed_bytes"] = os.fstat(fd).st_size
        _expect(staged.read_bytes(), _state(2))
        raise _Cut

    def after_publish(original: ProjectFiles, body: bytes) -> str:
        log["published"] = publish(original, body)
        _expect(target.read_bytes(), _state(2))
        raise _Cut

    def before_commit(tx: _Project, *args: Any) -> None:
        if case.fault == "dirty_pages":
            tx.db.execute("PRAGMA cache_size=1")
            tx.db.execute("PRAGMA cache_spill=1")
        register(tx, *args)
        _expect(tx.db.in_transaction, True)
        _expect(tx.db.execute("SELECT revision FROM project").fetchone(), (2,))
        log["in_transaction_revision"] = 2
        log["synchronous"] = tx.db.execute("PRAGMA synchronous").fetchone()[0]
        _expect(log["synchronous"] >= 2, True)
        # 仅有此写入者，现场冻结在 register 返回与 SQLite 提交之间。
        shutil.copytree(store.root, replica.root)
        raise _Cut

    if case.stage == "write":
        with patch.object(os, "fsync", before_sync):
            _refused(lambda: _save(store, 2), _Cut)
        if case.fault == "before_fsync_torn":
            staged.write_bytes(staged.read_bytes()[:65536])
        else:
            staged.unlink()
            if case.fault == "staging_directory_lost":
                files.staging.rmdir()
        log["surviving_bytes"] = staged.stat().st_size if staged.exists() else 0
        log["staging_exists"] = files.staging.exists()
    elif case.stage == "publish":
        with patch.object(ProjectFiles, "publish", after_publish):
            _refused(lambda: _save(store, 2), _Cut)
        if case.fault in {"object_lost", "bucket_lost"}:
            target.unlink()
            if case.fault == "bucket_lost":
                target.parent.rmdir()
        if case.fault == "orphan_corrupt":
            target.write_bytes(_flip_tail(target.read_bytes()))
        log["bucket_exists"] = target.parent.exists()
        log["surviving_sha256"] = (
            _hash(target.read_bytes()) if target.exists() else None
        )
    elif case.fault == "commit_without_receipt":
        _save(store, 2)
        log["committed_revision"] = 2
    else:
        with patch.object(_Project, "register", before_commit):
            _refused(lambda: _save(store, 2), _Cut)
        db = replica.files.database
        log["journal_bytes"] = db.with_name("project.sqlite-journal").stat().st_size
        log["database_changed"] = db.read_bytes() != baseline
        _expect(log["database_changed"], case.fault == "dirty_pages")
        _expect(log["journal_bytes"] > 0, True)
        return replica
    return store


def _wal(store: ProjectStore, case: Case, log: Record) -> ProjectStore:
    db = store.files.database
    wal = db.with_name("project.sqlite-wal")
    replica = ProjectStore(store.root.with_name("r"))
    # 保持一个读事务，使第二、第三次真实保存只进入 WAL。故障仅施加在脱机副本。
    with closing(sqlite3.connect(db)) as reader:
        _expect(reader.execute("PRAGMA journal_mode=WAL").fetchone(), ("wal",))
        _expect(reader.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone(), (0, 0, 0))
        reader.execute("BEGIN")
        _expect(reader.execute("SELECT revision FROM project").fetchone(), (1,))
        baseline = db.read_bytes()
        _save(store, 2)
        prefix = wal.read_bytes()
        _save(store, 3)
        full = wal.read_bytes()
        _expect(db.read_bytes(), baseline)
        _expect(full.startswith(prefix) and 0 < len(prefix) < len(full), True)
        shutil.copytree(
            store.root, replica.root, ignore=shutil.ignore_patterns("*-shm")
        )
    tail = replica.files.database.with_name(wal.name)
    _expect(tail.read_bytes(), full)
    if case.fault == "torn_transaction":
        tail.write_bytes(full[: (len(prefix) + len(full)) // 2])
    elif case.fault == "last_byte_lost":
        tail.write_bytes(full[:-1])
    elif case.fault == "last_byte_corrupt":
        tail.write_bytes(_flip_tail(full))
    image = tail.read_bytes()
    _expect(image.startswith(prefix), True)
    log.update(
        main_revision=1,
        revision_2_end=len(prefix),
        revision_3_end=len(full),
        surviving_bytes=len(image),
        original_sha256=_hash(full),
        surviving_sha256=_hash(image),
    )
    return replica


def _damage(store: ProjectStore, case: Case, log: Record) -> ProjectStore:
    db = store.files.database
    old = db.read_bytes()
    _save(store, 2)
    replica = ProjectStore(store.root.with_name("r"))
    shutil.copytree(store.root, replica.root)
    files = replica.files
    db = files.database
    target = files.location(_hash(_state(2)))
    log["committed_revision"] = 2
    if case.fault == "request_index_stale":
        # 仅让请求号唯一索引页停留在修订 1，主键行及对象均为修订 2。
        with transaction(db) as conn:
            size = conn.execute("PRAGMA page_size").fetchone()[0]
            page = conn.execute(
                "SELECT rootpage FROM sqlite_schema WHERE type='index' AND tbl_name='checkpoint'"
            ).fetchone()[0]
        start = (page - 1) * size
        data = bytearray(db.read_bytes())
        data[start : start + size] = old[start : start + size]
        db.write_bytes(data)
        log["reverted_index_page"] = page
    elif case.fault == "database_header_corrupt":
        db.write_bytes(b"!" + db.read_bytes()[1:])
    elif case.fault == "data_directory_lost":
        files.data.rename(replica.root.parent / "lost")
    elif case.fault == "objects_directory_lost":
        files.objects.parent.rename(files.data / "lost")
    elif case.fault == "head_corrupt":
        target.write_bytes(_flip_tail(target.read_bytes()))
        log["corrupt_sha256"] = _hash(target.read_bytes())
    else:
        target.unlink()
        if case.fault == "bucket_lost":
            target.parent.rmdir()
    return replica


def _inspect(
    store: ProjectStore,
    values: list[int],
    *,
    staged: int = 0,
    unreferenced: int = 0,
    damaged: tuple[int, ...] = (),
    bad_index: bool = False,
) -> Record:
    report: Record = store.recovery()
    head = len(values)
    _expect(report["revision"], head)
    _expect(report["damaged"], list(damaged))
    _expect(report["pending"], {"staged": staged, "unreferenced": unreferenced})
    good = [i for i in range(head, 0, -1) if i not in damaged]
    _expect([p["revision"] for p in report["checkpoints"]], good)
    if head not in damaged:
        _expect(store.read(), (head, _state(values[-1])))
    for point in report["checkpoints"]:
        i = point["revision"]
        expected = _state(values[i - 1])
        _expect(point["sha256"], _hash(expected))
        _expect(store.read(i), (i, expected))
    for i in damaged:
        _refused(partial(store.read, i), OSError)
    _refused(lambda: store.read(head + 1), MissingCheckpoint)
    with transaction(store.files.database) as db:
        integrity = [r[0] for r in db.execute("PRAGMA integrity_check")]
        _expect(integrity == ["ok"], not bad_index)
        rows = db.execute(
            "SELECT revision, request_id FROM checkpoint NOT INDEXED ORDER BY revision"
        ).fetchall()
        _expect(rows, [(i, f"save-{v}") for i, v in enumerate(values, 1)])
        report.update(
            journal_mode=db.execute("PRAGMA journal_mode").fetchone()[0],
            sqlite_integrity_check=integrity,
            registrations=rows,
        )
    return report


def _tree(root: Path) -> dict[str, str]:
    return {
        p.relative_to(root).as_posix(): _hash(p.read_bytes()) if p.is_file() else "dir"
        for p in root.rglob("*")
    }


def _blocked(store: ProjectStore, case: Case, result: Record) -> None:
    original = _tree(store.root)
    result["blocked"] = {
        "current": _refused(store.read, OSError, sqlite3.Error),
        "retry": _refused(lambda: _save(store, 2), OSError, sqlite3.Error),
        "next": _refused(lambda: _save(store, 3), OSError, sqlite3.Error),
        "reset": _refused(lambda: _save(store, 1), OSError, sqlite3.Error),
    }
    if not case.damaged:
        result["blocked"]["recovery"] = _refused(store.recovery, OSError, sqlite3.Error)
    else:
        result["reopened"] = _inspect(
            store,
            [1, 2],
            damaged=case.damaged,
            bad_index=case.fault == "request_index_stale",
        )
        if 1 not in case.damaged:
            # 从已核验旧保存点向另一个新工程写入，不能在坏工程上续写。
            copy = ProjectStore(store.root.with_name("c"))
            _, body = store.read(1)
            if body is None:
                raise AssertionError("旧保存点内容为空")
            _expect(copy.save(0, body, "save-1"), 1)
            _save(copy, 2, value=3)
            result["saved_copy"] = _inspect(ProjectStore(copy.root), [1, 3])
    _expect(_tree(store.root), original)
    result["source_unchanged"] = True


def _retry(store: ProjectStore, case: Case, result: Record) -> None:
    values = list(range(1, case.revision + 1))
    before = _inspect(store, values, staged=case.staged, unreferenced=case.unreferenced)
    result["reopened"] = before
    _expect(before["journal_mode"], "wal" if case.stage == "wal" else "delete")
    if case.fault == "staging_directory_lost":
        _expect(store.files.staging.exists(), False)
    revision = 3 if case.stage == "wal" else 2
    value = revision
    orphan = int(case.fault == "orphan_corrupt")
    if orphan:
        result["bad_object_refusal"] = _refused(lambda: _save(store, 2), OSError)
        _expect(store.read(), (1, _state(1)))
        value = 3  # 新编辑使用另一请求号，绝不覆盖残留坏文件。
    if case.fault == "orphan":
        with patch.object(project_files, "write_file", side_effect=AssertionError):
            _save(store, revision)
        result["reused_without_write"] = True

    result["receipts"] = [_save(store, revision, value=value) for _ in range(2)]
    result["mismatched_retry"] = _refused(
        lambda: store.save(revision - 1, _state(1), f"save-{value}"), Conflict
    )
    if revision > len(values):
        values.append(value)
    _save(store, revision + 1, value=value + 1)
    values.append(value + 1)
    final = _inspect(ProjectStore(store.root), values, unreferenced=orphan)
    _expect(final["checkpoints"][-case.revision :], before["checkpoints"])
    if orphan:
        path = store.files.location(_hash(_state(2)))
        _expect(_hash(path.read_bytes()), result["injection"]["surviving_sha256"])
    result["resaved"] = final


def run_case(case: Case) -> Record:
    result: Record = {"stage": case.stage, "fault": case.fault, "injection": {}}
    try:
        with TemporaryDirectory(prefix="pl-") as temp:
            store = ProjectStore(Path(temp) / "s")
            _save(store, 1)
            _expect(store.read(), (1, _state(1)))
            inject = {"wal": _wal, "damage": _damage}.get(case.stage, _interrupt)
            image = inject(store, case, result["injection"])
            verify = _blocked if case.stage == "damage" else _retry
            verify(ProjectStore(image.root), case, result)
    except (
        AssertionError,
        OSError,
        sqlite3.Error,
        ValueError,
        Conflict,
        MissingCheckpoint,
    ) as exc:
        result.update(passed=False, error=f"{type(exc).__name__} {exc}")
    else:
        result["passed"] = True
    return result


def run_suite() -> Record:
    sources = [
        Path(__file__),
        Path(project.__file__),
        Path(project_events.__file__),
        Path(project_objects.__file__),
        Path(project_files.__file__),
        Path(project_state.__file__),
        Path(__file__).resolve().parents[1] / "uv.lock",
    ]
    report: Record = {
        "acceptance": "AC-016",
        "reference": "personal-v1 8660ff18ce56a11f8e9ebd0d5feab4fa1e3a838f §08 VER-05 / §09 / §10 M1",
        "kind": "synthetic_persistence_simulation",
        "physical_power_loss_tested": False,
        "started_utc": datetime.now(UTC).isoformat(),
        "environment": {
            "os": platform.system(),
            "version": platform.version(),
            "python": platform.python_version(),
            "sqlite": sqlite3.sqlite_version,
        },
        "source_sha256": {p.name: _hash(p.read_bytes()) for p in sources},
        "inputs": {f"save-{i}": _hash(_state(i)) for i in range(1, 5)},
        "reproduce": "python -B -X utf8 scripts/power_loss.py --output power-loss.json",
        "notes": [
            "合成工作台状态。通过 ProjectStore、真实文件和 SQLite 保存、重开、重送与再保存。仅用独立临时目录。",
            "write 在 flush 后、fsync 前中止再模拟丢失。publish 在已发布、未登记时改变可见文件。register 在提交前复制静止现场或在提交后丢弃回执。",
            "Windows 同卷发布请求 MOVEFILE_WRITE_THROUGH。未验证设备是否遵守写屏障。回滚测试保留配套日志。若脏页已写齐而整个回滚日志另行丢失，仅凭主库无法确认提交边界。",
            "默认 DELETE 日志。仅 wal 组显式启用 WAL，在脱机副本保留修订 2 的完整前缀，省去可重建的 shm。人为损坏修订 3 后从修订 2 重送，不能据此证明介质保留已确认写入。",
            "orphan_corrupt 会拒绝复用或覆盖损坏的未登记对象。保留其待回收计数，使用新内容和新请求验证后续保存。",
            "damage 组单独模拟提交后介质损坏。通过表示拒绝读写坏版本且保护现场。saved_copy 仅在旧保存点可校验时写入独立新工程。请求号索引故障预期完整性检查报错。",
            "不涉及物理掉电、设备缓存、虚拟机、宿主机重启、作业派发或用户工程。临时副本随场景清理，摘要、登记及核验结果保留在此报告。",
        ],
    }
    cases = [run_case(case) for case in CASES]
    count = sum(c["passed"] for c in cases)
    stages = {}
    for stage in dict.fromkeys(case.stage for case in CASES):
        group = [c for c in cases if c["stage"] == stage]
        stages[stage] = {"total": len(group), "passed": sum(c["passed"] for c in group)}
    report.update(
        finished_utc=datetime.now(UTC).isoformat(),
        passed=count == len(cases),
        total=len(cases),
        passed_count=count,
        stages=stages,
        cases=cases,
    )
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, help="仅写入指定 JSON 报告")
    output = parser.parse_args().output
    if output and output.suffix.lower() != ".json":
        parser.error("报告扩展名须为 .json")
    report = run_suite()
    data = json.dumps(report, ensure_ascii=False, indent=2)
    if output:
        with TemporaryDirectory(dir=output.parent, prefix="pl-") as temp:
            pending = Path(temp) / "report.json"
            pending.write_text(data + "\n", encoding="utf-8")
            pending.replace(output)
        print(f"{report['passed_count']}/{report['total']}  {output}")
    else:
        print(data)
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
