"""独立算例实算归档。领取和重送由同一个 SQLite 事务串行化。"""

import re
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any, Literal
from uuid import uuid4

from .project_files import entry, publish_path, sync_directory, transaction
from .project_state import _canonical, decode

type Data = dict[str, Any]
OWNER = ("project_id", "system_id", "object_id", "analysis_id", "analysis", "case_id")
ACTIVE = ("queued", "running")


def owner(scope: Data) -> bytes:
    return _canonical([scope[k] for k in OWNER])


def _unpack(row: tuple[bytes, bytes] | None) -> Data:
    if not row:
        raise KeyError("记录不存在")
    raw, digest = row
    if sha256(raw).digest() != digest:
        raise OSError("算例记录摘要不符。")
    result = decode(raw)
    if not isinstance(result, dict) or _canonical(result) != raw:
        raise OSError("算例记录无效。")
    return result


def _init(root: Path) -> None:
    with TemporaryDirectory(dir=root.parent, prefix=".validation-") as scratch:
        folder = Path(scratch) / root.name
        folder.mkdir()
        with transaction(folder / "runs.sqlite", mode="rwc") as db:
            db.execute("CREATE TABLE frozen(id TEXT PRIMARY KEY, body BLOB, digest BLOB) STRICT")
            db.execute(
                "CREATE TABLE jobs(ticket TEXT PRIMARY KEY, request TEXT UNIQUE, "
                "run TEXT UNIQUE, owner BLOB, body BLOB, digest BLOB) STRICT"
            )
            db.execute("CREATE INDEX by_owner ON jobs(owner)")
        sync_directory(folder)
        try:
            publish_path(folder, root)
        except OSError:
            if not entry(root, directory=True):
                raise
        sync_directory(root.parent)


class RunStore:
    def __init__(self, workspace: Path):
        self.root = workspace.resolve() / "validation-runs"

    @contextmanager
    def open(self, *, write: bool = False) -> Iterator[sqlite3.Connection]:
        if not entry(self.root, directory=True):
            if not write:
                raise KeyError("尚无算例归档")
            _init(self.root)
        with transaction(self.root / "runs.sqlite", mode="rw" if write else "query") as db:
            db.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, 2 * 1024 * 1024)
            yield db

    def freeze(self, prepared: Data) -> Data:
        key = "freeze-" + uuid4().hex
        frozen = dict(prepared, freeze_id=key)
        raw = _canonical(frozen)
        with self.open(write=True) as db:
            db.execute("INSERT INTO frozen VALUES(?,?,?)", (key, raw, sha256(raw).digest()))
        return frozen

    def frozen(self, key: str) -> Data:
        with self.open() as db:
            result = _unpack(db.execute(
                "SELECT body,digest FROM frozen WHERE id=?", (key,)
            ).fetchone())
        if result["freeze_id"] != key:
            raise OSError("冻结身份不符。")
        return result

    @staticmethod
    def _jobs(
        db: sqlite3.Connection, where: str = "", args: tuple[object, ...] = ()
    ) -> Iterator[Data]:
        for ticket, request, run, who, raw, digest in db.execute(
            "SELECT ticket,request,run,owner,body,digest FROM jobs " + where, args
        ):
            job = _unpack((raw, digest))
            if (
                (ticket, request, run, who) != (
                    job["ticket_id"], job["request_id"], job["run_id"], owner(job["scope"])
                )
                or not re.fullmatch("ticket-[0-9a-f]{32}", ticket)
                or (run is not None and not re.fullmatch("run-[0-9a-f]{32}", run))
                or not re.fullmatch("job-[0-9a-f]{32}", job["job_id"])
            ):
                raise OSError("算例运行身份不符。")
            yield job

    def register(self, job: Data) -> tuple[Data, bool]:
        with self.open(write=True) as db:
            previous = next(self._jobs(db, "WHERE request=?", (job["request_id"],)), None)
            if previous:
                if any(previous[k] != job[k] for k in ("scope", "freeze_id", "input_sha256")):
                    raise ValueError("请求号已用于其他实算。")
                return previous, False
            who = owner(job["scope"])
            if any(j["status"] in ACTIVE and j["input_sha256"] == job["input_sha256"]
                   for j in self._jobs(db, "WHERE owner=?", (who,))):
                raise ValueError("相同工况和输入已有未结束作业，请先核对原票据。")
            raw = _canonical(job)
            db.execute(
                "INSERT INTO jobs VALUES(?,?,?,?,?,?)",
                (job["ticket_id"], job["request_id"], job["run_id"], who, raw, sha256(raw).digest()),
            )
            return job, True

    def update(self, job: Data, **changes: Any) -> Data:
        new = {**job, **changes}
        raw = _canonical(new)
        with self.open(write=True) as db:
            cursor = db.execute(
                "UPDATE jobs SET run=?,body=?,digest=? WHERE ticket=? AND digest=?",
                (new["run_id"], raw, sha256(raw).digest(), job["ticket_id"],
                 sha256(_canonical(job)).digest()),
            )
            if cursor.rowcount != 1:
                raise OSError("作业状态已变化。")
        return new

    def get(self, *, ticket: str | None = None, run: str | None = None) -> Data:
        with self.open() as db:
            job = next(self._jobs(db, "WHERE run=? OR ticket=?", (run, ticket)), None)
        if not job:
            raise KeyError("缺少算例运行")
        return job

    def history(self, scope: Data) -> list[Data]:
        if not entry(self.root, directory=True):
            return []
        with self.open() as db:
            return list(self._jobs(db, "WHERE owner=? ORDER BY rowid DESC LIMIT 100", (owner(scope),)))

    def thermal_sources(self, scope: Data) -> list[Data]:
        if not entry(self.root, directory=True):
            return []
        with self.open() as db:
            matches = []
            for job in self._jobs(db, "ORDER BY rowid DESC"):
                if compatible_source(job, scope):
                    matches.append(job)
                    if len(matches) == 100:
                        break
            return matches

    def startup_hold(self) -> Literal["unverified", "unreadable"] | None:
        try:
            if entry(self.root, directory=True):
                with self.open() as db:
                    if any(j["status"] in ACTIVE for j in self._jobs(db)):
                        return "unverified"
        except (OSError, sqlite3.Error, LookupError, ValueError, TypeError):
            return "unreadable"
        return None


def compatible_source(job: Data, scope: Data) -> bool:
    source = job["scope"]
    return (
        source["analysis"] == "steady_heat"
        and job["status"] == "completed"
        and job["passed"] is True
        and all(source[k] == scope[k] for k in (
            "project_id", "system_id", "object_id", "revision", "snapshot_id"
        ))
    )
