"""本机自带模型。独立冻结库与证据目录，和 R05 共用工作区调度器。"""

import logging
import os
import sqlite3
import subprocess
from collections.abc import Iterator
from contextlib import AbstractContextManager, ExitStack, closing, contextmanager
from hashlib import sha256
from pathlib import Path
from threading import RLock
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field

from . import job_log, job_stop, jobs, model_paths, r05
from .job_summary import JobStatus, ModelJobSummary
from .model_extraction import (
    Extraction,
    ExtractionId,
    ExtractRequest,
    PendingExtraction,
    TicketChanged,
    check_history,
    record,
    retry,
)
from .model_frd import StressPeak
from .model_input import MAX_INPUT, Analysis, Deck, parse_model
from .model_run import ExtractionError, extract, output_digests, solve
from .model_scope import Scope, check_available
from .scheduler import LocalScheduler

__all__ = ["ExtractRequest", "FrozenModel", "ModelQueue", "ModelTicket"]

_lock = RLock()
_active: set[Path] = set()


class FrozenModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)

    model_id: str = Field(pattern=r"^model-[0-9a-f]{32}$")
    name: str
    input_sha256: str
    normalized_sha256: str
    nodes: int
    elements: int
    element_types: list[str]
    analysis: Analysis
    modes: int
    constrained_dofs: int

    @classmethod
    def describe(
        cls, model_id: str, name: str, source: bytes, deck: Deck
    ) -> "FrozenModel":
        return cls(
            model_id=model_id,
            name=name,
            input_sha256=sha256(source).hexdigest(),
            normalized_sha256=sha256(deck.normalized).hexdigest(),
            nodes=len(deck.points),
            elements=len(deck.cells),
            element_types=sorted({kind for kind, _ in deck.cells}),
            analysis=deck.analysis,
            modes=deck.modes,
            constrained_dofs=len(deck.fixed),
        )


class ModelTicket(FrozenModel, job_stop.ForceFields):
    report_plan_sha256: model_paths.Digest | None = None
    report_targets: list[model_paths.Target] = Field(default_factory=list)
    canceled_targets: list[model_paths.Target] = Field(default_factory=list)
    job_id: str = Field(pattern=r"^job-[0-9a-f]{32}$")
    ticket_id: str
    request_id: str
    previous_job_id: str | None
    solver_sha256: str
    status: JobStatus = "queued"
    message: str = "模型已冻结，等待本机求解。"
    submitted_at: str = Field(default_factory=jobs._now)
    started_at: str | None = None
    finished_at: str | None = None
    run_id: str | None = None
    pid: int | None = None
    exit_code: int | None = None
    stop_requested_at: str | None = Field(default=None, exclude_if=lambda v: v is None)
    can_read_live_log: bool = Field(default=False, exclude_if=lambda v: not v)
    can_stop: bool = Field(default=False, exclude_if=lambda v: not v)
    frequencies_hz: list[float] = Field(default_factory=list)
    max_displacement: float | None = None
    reaction_force: list[float] = Field(default_factory=list)
    stress: StressPeak | None = Field(default=None, exclude_if=lambda v: v is None)
    outputs_sha256: dict[str, str] = Field(default_factory=dict)
    log_sha256: str | None = Field(
        default=None, pattern=r"^[a-f0-9]{64}$", exclude_if=lambda v: v is None
    )
    extraction_id: ExtractionId | None = None
    can_reextract: bool = False
    extractions: list[Extraction] = Field(default_factory=list)
    pending_extraction: PendingExtraction | None = Field(
        default=None, exclude_if=lambda v: v is None
    )

    def identity(self) -> bytes:
        return self.model_dump_json(
            include={
                "model_id",
                "job_id",
                "request_id",
                "ticket_id",
                "run_id",
                "pid",
                "started_at",
                "solver_sha256",
                "input_sha256",
                "normalized_sha256",
            }
        ).encode()


def _load(row: sqlite3.Row) -> ModelTicket:
    raw = row["record"]
    if not isinstance(raw, bytes) or sha256(raw).digest() != row["checksum"]:
        raise OSError("票据摘要不一致")
    try:
        ticket = ModelTicket.model_validate_json(raw)
    except ValueError as exc:
        raise OSError("票据无法读取") from exc
    if (
        ticket.job_id != row["job_id"]
        or ticket.request_id != row["request_id"]
        or ticket.model_id != row["model_id"]
        or ticket.solver_sha256 != r05.SOLVER_SHA256
    ):
        raise OSError("票据身份不一致")
    check_history(ticket)
    return ticket


def _frozen(db: sqlite3.Connection, model_id: str) -> tuple[FrozenModel, bytes, bytes]:
    row = db.execute("SELECT * FROM models WHERE model_id=?", (model_id,)).fetchone()
    if not row:
        raise LookupError
    try:
        raw, source, normalized = row["record"], row["source"], row["normalized"]
        model = FrozenModel.model_validate_json(raw)
        if (
            model_id != model.model_id
            or sha256(raw).digest() != row["checksum"]
            or sha256(source).hexdigest() != model.input_sha256
            or sha256(normalized).hexdigest() != model.normalized_sha256
        ):
            raise ValueError
    except (ValueError, TypeError) as exc:
        raise OSError("冻结输入校验失败") from exc
    return model, source, normalized


class ModelQueue:
    scheduler: LocalScheduler | None = None

    def __init__(
        self, workspace: Path, solver: Path, *, scheduler: LocalScheduler | None = None
    ):
        self.stops = job_stop.Controller()
        self.scheduler = scheduler
        self.root = workspace.resolve() / "model-jobs"
        self.solver = solver.absolute()

    @contextmanager
    def _db(
        self, *, create: bool = False, write: bool = False
    ) -> Iterator[sqlite3.Connection]:
        if create:
            self.root.mkdir(parents=True, exist_ok=True)
        r05.check_path(self.root, directory=True)
        path = self.root / "models.sqlite3"
        for suffix in ("", "-journal", "-wal", "-shm"):
            try:
                r05.check_path(path.with_name(path.name + suffix))
            except FileNotFoundError:
                if not suffix and (not create or any(self.root.glob("job-*"))):
                    raise OSError("冻结库缺失") from None
        with closing(sqlite3.connect(path)) as db, db:
            db.row_factory = sqlite3.Row
            db.execute("BEGIN IMMEDIATE" if write or create else "BEGIN")
            if create:
                db.execute(
                    "CREATE TABLE IF NOT EXISTS models (model_id TEXT PRIMARY KEY,"
                    "record BLOB NOT NULL, checksum BLOB NOT NULL,"
                    "source BLOB NOT NULL, normalized BLOB NOT NULL)"
                )
                db.execute(
                    "CREATE TABLE IF NOT EXISTS tickets (job_id TEXT PRIMARY KEY,"
                    "request_id TEXT UNIQUE NOT NULL, model_id TEXT NOT NULL,"
                    "record BLOB NOT NULL, checksum BLOB NOT NULL)"
                )
            yield db

    def freeze(self, name: str, content: str) -> FrozenModel:
        return self.freeze_for_review(name, content)[0]

    def freeze_for_review(
        self, name: str, content: str
    ) -> tuple[FrozenModel, tuple[str, ...]]:
        """仅预检回执增加未指派材料提示，保持已冻结格式和票据身份。"""
        deck = parse_model(content)
        source = content.encode("utf-8")
        model = FrozenModel.describe("model-" + uuid4().hex, name, source, deck)
        raw = model.model_dump_json().encode()
        with _lock, self._db(create=True) as db:
            db.execute(
                "INSERT INTO models VALUES (?,?,?,?,?)",
                (model.model_id, raw, sha256(raw).digest(), source, deck.normalized),
            )
            return _frozen(db, model.model_id)[0], deck.ignored_materials

    def _folder(self, ticket: ModelTicket) -> Path:
        path = self.root / ticket.job_id
        if (
            os.name == "nt"
            and path.drive.endswith(":")
            and not r05._fits_ccx(path / "run")
        ):
            return Path("\\\\?\\" + str(path))
        return path

    def _current(self, row: sqlite3.Row) -> ModelTicket:
        ticket = _load(row)
        if (
            ticket.status in ("queued", "running")
            and self.root / ticket.job_id not in _active
        ):
            ticket.status = "unknown"
            ticket.message = "原运行身份待核实，未重复派发。"
        return ticket

    def _run_files(
        self, ticket: ModelTicket, *, verify_stress: bool = False
    ) -> dict[str, str]:
        folder = self._folder(ticket)
        run = folder / "run"
        # 旧成功票据可能没有起止时间，仍须逐字节核对当时的 started.json。
        legacy = ticket.status == "completed" and not ticket.extractions
        for path in (self.root, folder, run):
            r05.check_path(path, directory=True)
        if (
            not ticket.pid
            or ticket.pid <= 0
            or not ticket.run_id
            or (not legacy and not ticket.started_at)
            or ticket.exit_code != 0
            or r05.digest(folder / "source.inp") != ticket.input_sha256
            or r05.digest(run / "mod.inp") != ticket.normalized_sha256
            or r05.digest(run / "started.json") != sha256(ticket.identity()).hexdigest()
        ):
            raise ValueError("原始运行身份或输入不一致。")
        if verify_stress and ticket.stress is not None:
            # 详情回看从源 INP 还原编号，按同一份 FRD 核对数值、定位和摘要。
            # 此处不写提取记录，列表摘要仍只读票据。
            deck, _ = self._verified_inputs(ticket)
            result = extract(folder, deck)
            if (
                result.stress != ticket.stress
                or result.displacement != ticket.max_displacement
                or result.reaction != ticket.reaction_force
            ):
                raise ValueError("静力结果与原始场不一致。")
            return result.digests
        return output_digests(folder)

    def _checked(self, ticket: ModelTicket) -> ModelTicket:
        if (
            ticket.status == "completed"
            or ticket.can_reextract
            or ticket.pending_extraction
        ):
            try:
                if ticket.extractions and not ticket.finished_at:
                    raise ValueError
                if self._run_files(ticket, verify_stress=True) != ticket.outputs_sha256:
                    raise ValueError
                if (
                    ticket.can_reextract
                    or ticket.pending_extraction
                    or ticket.report_plan_sha256
                ):
                    self._verified_inputs(ticket)
                if ticket.status == "completed" and (
                    len(ticket.frequencies_hz) != ticket.modes
                    or (ticket.max_displacement is not None)
                    != (ticket.analysis == "static")
                ):
                    raise ValueError
            except (OSError, ValueError, ArithmeticError, LookupError):
                ticket.status = "incomplete"
                ticket.can_reextract = False
                ticket.pending_extraction = None
                ticket.message = "本次运行身份、输入或原始输出校验失败。"
        if ticket.status != "completed":
            ticket.frequencies_hz = []
            ticket.max_displacement = None
            ticket.reaction_force = []
            ticket.stress = None
        return ticket

    def _records(
        self, job_id: str | None, *, details: bool = False
    ) -> list[ModelTicket]:
        with _lock:
            if not self.root.exists():
                return []
            with self._db() as db:
                if job_id is None:
                    rows = db.execute("SELECT * FROM tickets ORDER BY rowid DESC")
                else:
                    rows = db.execute("SELECT * FROM tickets WHERE job_id=?", (job_id,))
                tickets = [self._current(row) for row in rows]
                if details:
                    # 票据和报告项使用同一个只读快照。列表轮询仍只查票据。
                    for ticket in tickets:
                        if ticket.report_plan_sha256:
                            ticket.canceled_targets = model_paths.canceled(db, ticket)
        return tickets

    def archived_log(self, job_id: str) -> job_log.Archive:
        records = self._records(job_id=job_id)
        if not records:
            raise LookupError
        ticket = records[0]
        folder = self._folder(ticket)
        return job_log.archive(
            folder,
            ticket,
            frozen=folder / "source.inp",
            normalized=ticket.normalized_sha256,
            diagnostic=ticket.log_sha256,
        )

    def summaries(self) -> list[ModelJobSummary]:
        return [ModelJobSummary.model_validate(t) for t in self._records(None)]

    def cancel(self, job_id: str, request: jobs.CancelRequest) -> ModelTicket:
        folder = self.root / job_id
        with _lock:
            records = self._records(job_id)
            if records and records[0].report_plan_sha256:
                raise jobs.CancelConflict("该作业有独立报告项，请逐项确认撤销。")
            ticket = jobs._cancel(
                self.scheduler,
                _active,
                folder,
                records,
                request,
                lambda old, new: self._save(new, old.model_dump_json().encode()),
            )
        return self._checked(ticket)

    def plan_report(
        self, model_id: str, data: model_paths.PlanRequest
    ) -> model_paths.Plan:
        if not self.root.exists():
            raise LookupError
        with _lock, self._db() as db:
            return model_paths.plan(_frozen(db, model_id)[0], data)

    def cancel_target(self, job_id: str, data: model_paths.CancelTarget) -> ModelTicket:
        if not self.root.exists():
            raise LookupError
        with _lock:
            with self._db(write=True) as db:
                row = db.execute(
                    "SELECT * FROM tickets WHERE job_id=?", (job_id,)
                ).fetchone()
                if not row:
                    raise LookupError
                ticket = self._current(row)
                last = model_paths.detach(db, ticket, data)
            if last:
                # 最后一个目标由原队列核对领取状态。整单撤销就是末项撤销的持久化凭据。
                ticket = jobs._cancel(
                    self.scheduler,
                    _active,
                    self.root / job_id,
                    [ticket],
                    data,
                    lambda old, new: self._save(new, old.model_dump_json().encode()),
                )
        return self.with_targets(self._checked(ticket))

    def with_targets(self, ticket: ModelTicket) -> ModelTicket:
        if not ticket.report_plan_sha256:
            return ticket
        with _lock, self._db() as db:
            return ticket.model_copy(
                update={"canceled_targets": model_paths.canceled(db, ticket)}
            )

    def read(self, job_id: str | None = None) -> list[ModelTicket]:
        return [self._checked(t) for t in self._records(job_id, details=True)]

    def _insert(
        self,
        db: sqlite3.Connection,
        model_id: str,
        request_id: str,
        approved: model_paths.Plan | None = None,
    ) -> ModelTicket:
        model, _, _ = _frozen(db, model_id)
        if sum(p.parent == self.root for p in _active) >= 8:
            raise ValueError("模型队列已满，请稍后重试。")
        try:
            r05.check_solver(self.solver)
        except (OSError, ValueError) as exc:
            raise ValueError("请核对本机 CalculiX 2.24 程序及摘要。") from exc
        row = db.execute(
            "SELECT * FROM tickets WHERE model_id=? ORDER BY rowid DESC LIMIT 1",
            (model_id,),
        ).fetchone()
        ticket = ModelTicket(
            **model.model_dump(),
            report_plan_sha256=approved.plan_sha256 if approved else None,
            report_targets=approved.targets if approved else [],
            job_id="job-" + uuid4().hex,
            ticket_id="ticket-" + uuid4().hex,
            request_id=request_id,
            previous_job_id=_load(row).job_id if row else None,
            solver_sha256=r05.SOLVER_SHA256,
        )
        if approved:
            model_paths.register(db, ticket, approved)
        self._folder(ticket).mkdir()
        raw = ticket.model_dump_json().encode()
        db.execute(
            "INSERT INTO tickets VALUES (?,?,?,?,?)",
            (ticket.job_id, request_id, model_id, raw, sha256(raw).digest()),
        )
        return ticket

    def submit(
        self,
        model_id: str,
        request_id: str,
        *,
        report: model_paths.Submission | None = None,
        admission: AbstractContextManager[Scope | None] | None = None,
    ) -> ModelTicket:
        with _lock, ExitStack() as guard:
            if not self.root.exists():
                raise LookupError
            with self._db(write=True) as db:
                approved = None
                if report is not None:
                    approved = model_paths.plan(_frozen(db, model_id)[0], report)
                    if (
                        report.request_id != request_id
                        or report.plan_sha256 != approved.plan_sha256
                    ):
                        raise ValueError("提交与预览不一致，请重新核对报告计划。")
                row = db.execute(
                    "SELECT * FROM tickets WHERE request_id=?", (request_id,)
                ).fetchone()
                if row is None and admission is not None:
                    scope = guard.enter_context(admission)
                    if scope is not None:
                        model, _, _ = _frozen(db, model_id)
                        if any(
                            getattr(scope, k) != getattr(model, k)
                            for k in (
                                "model_id",
                                "analysis",
                                "input_sha256",
                                "normalized_sha256",
                            )
                        ):
                            raise ValueError("确认范围与冻结输入不符。")
                        check_available(self, db, scope)
                ticket = (
                    self._current(row)
                    if row
                    else self._insert(db, model_id, request_id, approved)
                )
                if ticket.model_id != model_id:
                    raise ValueError("该请求号已用于其他模型，请核对原票据。")
                if ticket.report_plan_sha256 != (
                    approved.plan_sha256 if approved else None
                ):
                    raise ValueError("该请求号已用于其他计划，请核对原票据。")
            # 先提交数据库，只有插入者能投递。重开只查原票据。
            if not row:
                self.schedule_registered(ticket)
                return ticket
        return self.with_targets(self._checked(ticket))

    def schedule_registered(self, ticket: ModelTicket) -> None:
        """仅供持有队列锁、已提交新票据的事务调用。"""
        jobs._schedule(
            self.scheduler,
            _active,
            _lock,
            self.root / ticket.job_id,
            self._execute,
            ticket.model_copy(),
            # 原始 INP 上限和 model_run.extract 的 DAT、FRD、日志上限。
            input_mib=MAX_INPUT // 1024**2,
            outputs_mib=8 + 32 + 4,
        )

    def _save(self, ticket: ModelTicket, previous: bytes) -> bytes:
        raw = ticket.model_dump_json().encode()
        with _lock, self._db(write=True) as db:
            result = db.execute(
                "UPDATE tickets SET record=?,checksum=? WHERE job_id=? AND model_id=? "
                "AND request_id=? AND record=? AND checksum=?",
                (
                    raw,
                    sha256(raw).digest(),
                    ticket.job_id,
                    ticket.model_id,
                    ticket.request_id,
                    previous,
                    sha256(previous).digest(),
                ),
            )
            if result.rowcount != 1:
                raise TicketChanged("原票据缺失或已变更")
        return raw

    def _verified_inputs(self, ticket: ModelTicket) -> tuple[Deck, bytes]:
        with _lock, self._db() as db:
            model, source, normalized = _frozen(db, ticket.model_id)
        # 冻结库即便被改写也不会直接作为 ccx 指令。用白名单重新生成并比对。
        deck = parse_model(source.decode("utf-8"))
        if (
            deck.normalized != normalized
            or FrozenModel.describe(model.model_id, model.name, source, deck) != model
            or ticket.model_dump(include=set(FrozenModel.model_fields))
            != model.model_dump()
        ):
            raise ValueError
        return deck, source

    def _prepare(self, ticket: ModelTicket) -> Deck:
        deck, source = self._verified_inputs(ticket)
        folder = self._folder(ticket)
        r05.check_path(folder, directory=True)
        with (folder / "source.inp").open("xb") as stream:
            stream.write(source)
        if r05.digest(folder / "source.inp") != ticket.input_sha256:
            raise ValueError
        return deck

    def _extract(self, ticket: ModelTicket, deck: Deck) -> None:
        started = jobs._now()
        ticket.status = "incomplete"
        ticket.can_reextract = False
        try:
            result = extract(self._folder(ticket), deck)
        except (OSError, ValueError, ArithmeticError, LookupError, RuntimeError) as exc:
            ticket.message = (
                str(exc)
                if isinstance(exc, ExtractionError)
                else "原始结果读取或解析失败。"
            )
            ticket.can_reextract = True
        else:
            if (
                result.digests != ticket.outputs_sha256
                or len(result.frequencies) != ticket.modes
                or (result.displacement is not None) != (ticket.analysis == "static")
                or (result.stress is not None) != (deck.stress_labels is not None)
            ):
                ticket.message = "提取结果与原始文件或冻结工况不一致。"
            else:
                ticket.frequencies_hz = result.frequencies
                ticket.max_displacement = result.displacement
                ticket.reaction_force = result.reaction
                ticket.stress = result.stress
                ticket.status = "completed"
                ticket.message = result.message
        # 解析期间可能发生文件替换。不得用新摘要更新已固定的原始证据。
        try:
            self._verified_inputs(ticket)
            if self._run_files(ticket) != ticket.outputs_sha256:
                raise ValueError
        except (OSError, ValueError, ArithmeticError, LookupError):
            ticket.status = "incomplete"
            ticket.can_reextract = False
            ticket.message = "提取期间运行身份、冻结输入或原始产物发生变化。"
        if ticket.status != "completed":
            ticket.frequencies_hz = []
            ticket.max_displacement = None
            ticket.reaction_force = []
            ticket.stress = None
        record(ticket, started)

    def reextract(self, job_id: str, request: ExtractRequest) -> ModelTicket:
        def load() -> tuple[ModelTicket, bytes]:
            if not self.root.exists():
                raise LookupError
            with _lock, self._db() as db:
                row = db.execute(
                    "SELECT * FROM tickets WHERE job_id=?", (job_id,)
                ).fetchone()
                if not row:
                    raise LookupError
                return _load(row), row["record"]

        def prepare(ticket: ModelTicket) -> Deck:
            deck, _ = self._verified_inputs(ticket)
            if self._run_files(ticket) != ticket.outputs_sha256:
                raise ValueError
            return deck

        return retry(
            request,
            root=self.root,
            load=load,
            prepare=prepare,
            save=self._save,
            extract=self._extract,
            checked=self._checked,
        )

    def _execute(self, ticket: ModelTicket) -> None:
        folder = self._folder(ticket)
        previous = ticket.model_dump_json().encode()

        def persist() -> None:
            nonlocal previous
            previous = self._save(ticket, previous)

        def started(pid: int) -> None:
            ticket.pid = pid
            ticket.started_at = jobs._now()
            ticket.run_id = "run-" + uuid4().hex
            ticket.status = "running"
            ticket.message = "CalculiX 正在求解自带模型。"
            with (folder / "run" / "started.json").open("xb") as stream:
                stream.write(ticket.identity())
            persist()

        control = job_stop.ManagedStart(
            self.stops, ticket, folder, folder / "source.inp", started, persist
        )
        try:
            ticket.message = "正在核对冻结模型与求解程序。"
            persist()
            try:
                deck = self._prepare(ticket)
                ticket.exit_code = solve(self.solver, folder, deck, control)
                if control.was_stopped(ticket.exit_code):
                    ticket.status = "canceled"
                    ticket.message = "已确认本次求解进程停止，未采信结果。"
                elif ticket.exit_code:
                    ticket.status = "failed"
                    ticket.message = (
                        f"CalculiX 退出码 {ticket.exit_code}，请检查模型与本次日志。"
                    )
                else:
                    outputs = self._run_files(ticket)
                    if not control.accepts_log(outputs["ccx.log"]):
                        raise ValueError("日志与受管进程的原始输出不符。")
                    ticket.outputs_sha256 = outputs
                    ticket.message = "原始输出摘要已固定，正在提取。"
                    persist()
                    self._extract(ticket, deck)
            except subprocess.TimeoutExpired:
                ticket.status = "failed"
                ticket.message = "超过单次求解时限，已终止本次求解。"
            except r05.RunPathTooLong:
                ticket.status = "failed"
                ticket.message = "未启动，CalculiX 工作目录过长，请缩短工作区路径。"
            except (OSError, ValueError, ArithmeticError, LookupError):
                if ticket.exit_code == 0:
                    ticket.status = "incomplete"
                    ticket.message = (
                        "求解已退出，输入、日志或所需结果未通过完整性检查。"
                    )
                    ticket.can_reextract = False
                    record(ticket, jobs._now())
                elif ticket.run_id:
                    ticket.status = "unknown"
                    ticket.message = "已启动，执行状态待核实。"
                else:
                    ticket.status = "failed"
                    ticket.message = "未启动，请核对模型、工作目录及求解程序。"
            ticket.finished_at = jobs._now()
            diagnostic = job_log.capture(folder, ticket, deck=False)
            if diagnostic and control.accepts_log(diagnostic):
                ticket.log_sha256 = diagnostic
            self._save(ticket, previous)
        except (OSError, sqlite3.Error):
            logging.getLogger(__name__).error(
                "无法登记模型作业 %s，执行状态待核实。", ticket.job_id
            )
        finally:
            with _lock:
                _active.discard(self.root / ticket.job_id)
