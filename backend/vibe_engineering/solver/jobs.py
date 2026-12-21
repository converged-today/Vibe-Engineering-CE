"""R05 单工况的本机队列。每个工作区、每个请求最多派发一次。"""

import logging
import os
import sqlite3
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import AbstractContextManager, closing, contextmanager
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import RLock
from typing import Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field

from . import r05
from .job_summary import JobStatus, TicketSummary
from .scheduler import DispatchKey, LocalScheduler, Resources

_worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix="r05")
_dispatch = RLock()
_active: set[Path] = set()


class CancelRequest(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    ticket_id: str = Field(pattern=r"^ticket-[0-9a-f]{32}$")
    request_id: str = Field(pattern=r"^\w[\w.:-]{0,127}$")
    input_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")


class CancelConflict(ValueError):
    pass


def _key(folder: Path, ticket: BaseModel) -> DispatchKey:
    return (
        folder,
        TicketSummary.model_validate(ticket).ticket_id,
        sha256(ticket.model_dump_json().encode()).digest(),
    )


def _schedule[T: BaseModel](
    scheduler: LocalScheduler | None,
    active: set[Path],
    lock: AbstractContextManager[object],
    folder: Path,
    execute: Callable[[T], None],
    ticket: T,
    *,
    input_mib: int,
    outputs_mib: int,
    uses_temp: bool = False,
) -> None:
    """调用方已持有队列锁并登记回执。只有首次提交可以调用。"""

    def abandon() -> None:
        with lock:
            active.discard(folder)

    active.add(folder)
    try:
        if scheduler is None:
            _worker.submit(execute, ticket)
        else:
            # r05.solve 和 model_run.solve 将 OMP 和 OpenBLAS 线程数设为 1。
            # 内存 2048 MiB 是调度基准。文件回读上限仅用于估算，不能限制
            # 求解器实际占用。接触与力学在系统 TEMP 运行，归档时两份并存。
            copies = 2 if uses_temp else 1
            # 在输入与输出之外再留一倍给重建输入、日志与临时文件。
            reserve = 2 * copies * (input_mib + outputs_mib)
            disk_mib = max(64, 1 << (reserve - 1).bit_length())
            scheduler.submit(
                lambda: execute(ticket),
                abandon=abandon,
                key=_key(folder, ticket),
                resources=Resources(
                    cpu_threads=1,
                    memory_mib=2048,
                    disk_mib=disk_mib,
                    uses_temp=uses_temp,
                ),
            )
    except (RuntimeError, ValueError) as exc:
        active.discard(folder)
        raise OSError("本机队列不可用。") from exc


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _cancel[T: BaseModel](
    scheduler: LocalScheduler | None,
    active: set[Path],
    folder: Path,
    records: list[T],
    request: CancelRequest,
    persist: Callable[[T, T], object],
) -> T:
    """持有原队列锁完成查回和条件写入。撤销写入失败也不重新排队。"""
    if not records:
        raise LookupError
    ticket = records[0]
    summary = TicketSummary.model_validate(ticket)
    if (
        summary.job_id != folder.name
        or summary.ticket_id != request.ticket_id
        or summary.request_id != request.request_id
        or summary.input_sha256 != request.input_sha256
    ):
        raise CancelConflict("票据、请求号或输入摘要不匹配。")
    if summary.status == "canceled":
        return ticket
    if summary.status == "unknown" or scheduler is None:
        raise CancelConflict("作业状态待核实，无法撤销。")
    if summary.status == "running":
        raise CancelConflict("作业已领取，无法撤销。")
    if summary.status != "queued" or summary.run_id:
        raise CancelConflict("仅可撤销尚未领取的排队作业。")
    result = scheduler.withdraw(_key(folder, ticket))
    if result == "claimed":
        raise CancelConflict("作业已领取，无法撤销。")
    if result == "unknown":
        raise CancelConflict("作业状态待核实，无法撤销。")
    try:
        canceled = ticket.model_copy(
            update={
                "status": "canceled",
                "message": "已撤销排队，未启动求解。",
                "finished_at": _now(),
            }
        )
        persist(ticket, canceled)
        return canceled
    finally:
        active.discard(folder)


class Ticket(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)

    job_id: str = Field(pattern=r"^job-[0-9a-f]{32}$")
    ticket_id: str
    request_id: str
    previous_job_id: str | None
    input_sha256: str
    solver_sha256: str
    revision: Literal["R05"] = "R05"
    condition: Literal["eight"] = "eight"
    status: JobStatus = "queued"
    message: str = "R05 八孔输入已冻结，等待求解。"
    submitted_at: str = Field(default_factory=_now)
    started_at: str | None = None
    finished_at: str | None = None
    run_id: str | None = None
    pid: int | None = None
    exit_code: int | None = None
    frequencies_hz: list[float] = Field(default_factory=list)
    outputs_sha256: dict[str, str] = Field(default_factory=dict)

    def identity(self) -> bytes:
        # 本次实际启动的身份随原始产物保存。相同输入重算也不能互换整个目录。
        return self.model_dump_json(
            include={
                "job_id",
                "ticket_id",
                "request_id",
                "input_sha256",
                "solver_sha256",
                "started_at",
                "run_id",
                "pid",
            }
        ).encode()


class RequestReused(ValueError):
    pass


def _load(row: sqlite3.Row) -> Ticket:
    raw = row["record"]
    if not isinstance(raw, bytes) or sha256(raw).digest() != row["checksum"]:
        raise OSError("票据摘要不一致")
    try:
        ticket = Ticket.model_validate_json(raw)
    except ValueError as exc:
        raise OSError("票据无法读取") from exc
    if (
        ticket.job_id != row["job_id"]
        or ticket.request_id != row["request_id"]
        or ticket.input_sha256 not in r05.INPUTS
        or ticket.solver_sha256 != r05.SOLVER_SHA256
    ):
        raise OSError("票据身份不一致")
    return ticket


class Queue:
    scheduler: LocalScheduler | None = None

    def __init__(
        self,
        workspace: Path,
        solver: Path,
        deck: Path,
        *,
        scheduler: LocalScheduler | None = None,
    ) -> None:
        self.scheduler = scheduler
        self.root = workspace.resolve() / "jobs"
        self.solver = solver.absolute()
        self.deck = deck.absolute()
        self.snapshot = r05.digest(self.deck)

    def folder(self, ticket: Ticket) -> Path:
        path = self.root / ticket.job_id
        # 票据与证据仍在原位置读写。长目录下 Python 创建 run 或 started.json 也会越界。
        if (
            os.name == "nt"
            and path.drive.endswith(":")
            and not r05._fits_ccx(path / "run")
        ):
            return Path("\\\\?\\" + str(path))
        return path

    @contextmanager
    def _db(self, *, write: bool = False) -> Iterator[sqlite3.Connection]:
        if write:
            self.root.mkdir(parents=True, exist_ok=True)
        r05.check_path(self.root, directory=True)
        path = self.root / "tickets.sqlite3"
        for suffix in ("", "-journal", "-wal", "-shm"):
            try:
                r05.check_path(path.with_name(path.name + suffix))
            except FileNotFoundError:
                if not suffix and (not write or any(self.root.glob("job-*"))):
                    raise OSError("票据库缺失") from None
        with closing(sqlite3.connect(path)) as db, db:
            db.row_factory = sqlite3.Row
            db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            if write:
                db.execute(
                    "CREATE TABLE IF NOT EXISTS tickets ("
                    "job_id TEXT PRIMARY KEY, request_id TEXT UNIQUE NOT NULL,"
                    "record BLOB NOT NULL, checksum BLOB NOT NULL)"
                )
            yield db

    def _current(self, row: sqlite3.Row) -> Ticket:
        ticket = _load(row)
        # 只调整查询视图，不改写历史。没有本机派发凭据时也不盲目重启。
        if (
            ticket.status in {"running", "queued"}
            and self.root / ticket.job_id not in _active
        ):
            ticket.status = "unknown"
            ticket.message = "原执行状态待核实，未重复启动。"
        return ticket

    def _checked(self, ticket: Ticket) -> Ticket:
        if ticket.status == "completed":
            folder = self.folder(ticket)
            try:
                r05.verify(folder, ticket.input_sha256, ticket.outputs_sha256)
                marker = folder / "run" / "started.json"
                if (
                    not ticket.run_id
                    or not ticket.pid
                    or ticket.exit_code != 0
                    or len(ticket.frequencies_hz) != r05.MODES
                    or r05.digest(marker) != sha256(ticket.identity()).hexdigest()
                ):
                    raise ValueError
            except (OSError, ValueError):
                ticket.status = "incomplete"
                ticket.message = "运行身份、输入或原始输出校验失败，请核对该次运行。"
        if ticket.status != "completed":
            ticket.frequencies_hz = []
        return ticket

    def _records(
        self, *, job_id: str | None = None, request_id: str | None = None
    ) -> list[Ticket]:
        with _dispatch:
            try:
                r05.check_path(self.root, directory=True)
            except FileNotFoundError:
                return []
            if not (self.root / "tickets.sqlite3").exists() and not any(
                self.root.glob("job-*")
            ):
                return []
            with self._db() as db:
                if request_id is not None:
                    rows = db.execute(
                        "SELECT * FROM tickets WHERE request_id=?", (request_id,)
                    )
                elif job_id is not None:
                    rows = db.execute("SELECT * FROM tickets WHERE job_id=?", (job_id,))
                else:
                    rows = db.execute("SELECT * FROM tickets ORDER BY rowid DESC")
                tickets = [self._current(row) for row in rows]
        return tickets

    def summaries(self) -> list[TicketSummary]:
        return [TicketSummary.model_validate(ticket) for ticket in self._records()]

    def cancel(self, job_id: str, request: CancelRequest) -> Ticket:
        with _dispatch:
            ticket = _cancel(
                self.scheduler,
                _active,
                self.root / job_id,
                self._records(job_id=job_id),
                request,
                lambda old, new: self._save(new, old.model_dump_json().encode()),
            )
        return self._checked(ticket)

    def read(
        self, *, job_id: str | None = None, request_id: str | None = None
    ) -> list[Ticket]:
        records = self._records(job_id=job_id, request_id=request_id)
        return [self._checked(ticket) for ticket in records]

    def _replay(self, ticket: Ticket) -> Ticket:
        if ticket.input_sha256 != self.snapshot:
            raise RequestReused("该请求号已用于另一份输入，请核对原票据。")
        return ticket

    def _insert(self, db: sqlite3.Connection, request_id: str, frozen: Path) -> Ticket:
        row = db.execute("SELECT * FROM tickets ORDER BY rowid DESC LIMIT 1").fetchone()
        previous = _load(row) if row else None
        ticket = Ticket(
            job_id="job-" + uuid4().hex,
            ticket_id="ticket-" + uuid4().hex,
            request_id=request_id,
            previous_job_id=previous.job_id
            if previous and previous.input_sha256 == self.snapshot
            else None,
            input_sha256=self.snapshot,
            solver_sha256=r05.SOLVER_SHA256,
        )
        folder = self.folder(ticket)
        folder.mkdir()
        frozen.rename(folder / "R05.inp")
        raw = ticket.model_dump_json().encode()
        db.execute(
            "INSERT INTO tickets VALUES (?,?,?,?)",
            (ticket.job_id, request_id, raw, sha256(raw).digest()),
        )
        return ticket

    def submit(self, request_id: str) -> Ticket:
        existing = self.read(request_id=request_id)
        if existing:
            return self._replay(existing[0])
        data = r05.read_input(self.deck, self.snapshot)
        r05.check_solver(self.solver)
        # 先暂存字节，再在短事务中复查请求号并发布。只有插入者可以派发。
        self.root.mkdir(parents=True, exist_ok=True)
        r05.check_path(self.root, directory=True)
        with TemporaryDirectory(dir=self.root) as tmp:
            frozen = Path(tmp) / "R05.inp"
            frozen.write_bytes(data)
            if r05.digest(frozen) != self.snapshot:
                raise OSError("冻结输入回读不一致")
            with _dispatch:
                with self._db(write=True) as db:
                    old = db.execute(
                        "SELECT * FROM tickets WHERE request_id=?", (request_id,)
                    ).fetchone()
                    ticket = (
                        self._current(old)
                        if old
                        else self._insert(db, request_id, frozen)
                    )
                if old is None:
                    _schedule(
                        self.scheduler,
                        _active,
                        _dispatch,
                        self.root / ticket.job_id,
                        self._execute,
                        ticket.model_copy(),
                        # r05.read_input 和 r05._output 分别限制输入和每份结果。
                        input_mib=1,
                        outputs_mib=8 * len(r05.OUTPUTS),
                    )
                    return ticket
        return self._replay(self._checked(ticket))

    def _save(self, ticket: Ticket, previous: bytes) -> bytes:
        # 派发、启动、收尾分别核对上一份持久回执。写锁或回执丢失就停止推进。
        raw = ticket.model_dump_json().encode()
        # 与查询共用短锁，避免 Windows 正在删除 SQLite 日志时另一线程检查其属性。
        with _dispatch, self._db(write=True) as db:
            updated = db.execute(
                "UPDATE tickets SET record=?, checksum=? "
                "WHERE job_id=? AND request_id=? AND record=? AND checksum=?",
                (
                    raw,
                    sha256(raw).digest(),
                    ticket.job_id,
                    ticket.request_id,
                    previous,
                    sha256(previous).digest(),
                ),
            )
            if updated.rowcount != 1:
                raise OSError("原票据缺失或已变更")
        return raw

    def _execute(self, ticket: Ticket) -> None:
        folder = self.folder(ticket)
        previous = ticket.model_dump_json().encode()

        def started(pid: int) -> None:
            nonlocal previous
            ticket.pid = pid
            ticket.started_at = _now()
            ticket.run_id = "run-" + uuid4().hex
            ticket.status = "running"
            ticket.message = "CalculiX 正在求解 R05 八孔模态。"
            with (folder / "run" / "started.json").open("xb") as stream:
                stream.write(ticket.identity())
            previous = self._save(ticket, previous)

        try:
            ticket.message = "正在核对冻结输入和求解程序。"
            previous = self._save(ticket, previous)
            try:
                r05.check_path(self.root, directory=True)
                ticket.exit_code = r05.solve(
                    self.solver, folder, ticket.input_sha256, started
                )
                if ticket.exit_code != 0:
                    ticket.status = "failed"
                    ticket.message = (
                        f"CalculiX 退出码 {ticket.exit_code}，请查看本次日志。"
                    )
                else:
                    ticket.frequencies_hz, ticket.outputs_sha256 = r05.extract(
                        folder, ticket.input_sha256
                    )
                    ticket.status = "completed"
                    ticket.message = "六阶频率与振型已校验，未采信。"
                    self._checked(ticket)
            except r05.RunPathTooLong:
                ticket.status = "failed"
                ticket.message = (
                    "未启动，CalculiX 工作目录过长且无可用短路径，请缩短工作区路径。"
                )
            except (OSError, ValueError, OverflowError):
                if ticket.exit_code == 0:
                    ticket.status = "incomplete"
                    ticket.message = "求解已退出，输入、日志或六阶输出不完整。"
                elif ticket.run_id:
                    ticket.status = "unknown"
                    ticket.message = "已启动，无法核实执行结果。"
                else:
                    ticket.status = "failed"
                    ticket.message = "未启动，请核对求解程序、冻结输入和工作目录。"
            ticket.finished_at = _now()
            self._save(ticket, previous)
        except (OSError, sqlite3.Error):
            logging.getLogger(__name__).error(
                "无法登记作业 %s，执行状态待核实。", ticket.job_id
            )
        finally:
            with _dispatch:
                _active.discard(self.root / ticket.job_id)
