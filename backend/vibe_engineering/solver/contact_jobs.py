"""独立的接触冻结库与票据，复用工作区调度器和受限 CCX 进程。"""

import logging
import os
import re
import subprocess
from contextlib import AbstractContextManager, ExitStack
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import RLock
from uuid import uuid4

from pydantic import Field

from . import job_log, job_stop, jobs, mesh_archive, model_run, r05
from .archive_files import read as _read
from .contact import Conditions, Frozen, build
from .contact_geometry import Stack, inspect, read_stack
from .contact_results import OUTPUTS, Results, extract
from .job_summary import JobStatus, JobSummary
from .model_extraction import (
    Extraction,
    ExtractionId,
    MeshExtractRequest,
    PendingExtraction,
    TicketChanged,
    check_history,
)
from .model_input import MAX_INPUT, Deck
from .scheduler import LocalScheduler
from .step_mesh import mesh_root
from .step_topology import MAX_TOPOLOGY

_write = mesh_archive.write
_receipt = mesh_archive.receipt

_lock = RLock()
_active: set[Path] = set()
_RUN_INPUT_MIB = 4
_RECORD_LIMIT = 256 * 1024


class Conflict(ValueError):
    """可向调用方说明的票据或输入冲突。"""


class Ticket(Frozen, job_stop.ForceFields):
    job_id: str = Field(pattern="^job-[a-f0-9]{32}$")
    ticket_id: str = Field(pattern="^ticket-[a-f0-9]{32}$")
    request_id: str
    previous_job_id: str | None
    solver_sha256: str = r05.SOLVER_SHA256
    submitted_at: str = Field(default_factory=jobs._now)
    started_at: str | None = None
    finished_at: str | None = None
    run_id: str | None = None
    pid: int | None = None
    exit_code: int | None = None
    stop_requested_at: str | None = Field(default=None, exclude_if=lambda v: v is None)
    can_read_live_log: bool = Field(default=False, exclude_if=lambda v: not v)
    can_stop: bool = Field(default=False, exclude_if=lambda v: not v)
    status: JobStatus = "queued"
    message: str = "已冻结，等待本机求解。"
    outputs_sha256: dict[str, str] = Field(default_factory=dict)
    reaction_z_n: float | None = None
    balance_error: float | None = None
    max_displacement_mm: float | None = None
    contact_force_n: float | None = None
    shear_force_n: float | None = None
    contact_area_mm2: float | None = None
    max_overclosure_mm: float | None = None
    contact_points: int | None = None
    iterations: int | None = None

    extraction_id: ExtractionId | None = None
    can_reextract: bool = False
    extractions: list[Extraction] = Field(default_factory=list)
    pending_extraction: PendingExtraction | None = Field(
        default=None, exclude_if=lambda v: v is None
    )

    def identity(self) -> bytes:
        return self.model_dump_json(
            include={
                "job_id",
                "ticket_id",
                "request_id",
                "run_id",
                "pid",
                "started_at",
                "solver_sha256",
                "model_id",
                "input_sha256",
            }
        ).encode()


def _job_id(request_id: str) -> str:
    # 请求号只用于寻址，不进入路径。实际派发另有随机票据与运行号。
    return "job-" + sha256(request_id.encode()).hexdigest()[:32]


def _record(ticket: Ticket) -> bytes:
    raw = ticket.model_dump_json().encode()
    if len(raw) + 32 > _RECORD_LIMIT:
        raise ValueError("接触票据超出记录上限。")
    return sha256(raw).digest() + raw


def _exists(folder: Path) -> bool:
    return (
        folder in _active
        or os.path.lexists(folder)
        or os.path.lexists(_receipt(folder))
    )


def _load_record(path: Path, job_id: str) -> Ticket:
    record = _read(path, _RECORD_LIMIT)
    if sha256(record[32:]).digest() != record[:32]:
        raise ValueError
    ticket = Ticket.model_validate_json(record[32:])
    check_history(ticket)
    if (
        job_id != ticket.job_id
        or ticket.job_id != _job_id(ticket.request_id)
        or ticket.solver_sha256 != r05.SOLVER_SHA256
    ):
        raise ValueError
    return ticket


def _ticket(folder: Path) -> Ticket:
    # 独立保存的原始排队回执占用请求号。整个作业目录丢失也不能重派。
    try:
        receipt = _load_record(_receipt(folder), folder.name)
        if receipt.status != "queued" or receipt.run_id is not None:
            raise ValueError
    except (ValueError, OSError) as exc:
        raise Conflict("原始请求回执损坏或缺失，禁止重复派发。") from exc
    try:
        r05.check_path(folder, directory=True)
        ticket = _load_record(folder / "ticket.bin", folder.name)
        fields = set(Frozen.model_fields) | {
            "ticket_id",
            "request_id",
            "previous_job_id",
            "submitted_at",
        }
        if ticket.model_dump(include=fields) != receipt.model_dump(include=fields):
            raise ValueError
    except (ValueError, OSError):
        receipt.status = "unknown"
        receipt.message = "原作业目录或票据丢失或损坏，已保留请求，未重复派发。"
        return receipt
    if ticket.status in ("queued", "running") and folder not in _active:
        ticket.status = "unknown"
        ticket.message = "原执行状态待核实，未重复派发。"
    return ticket


def _history(root: Path) -> list[Ticket]:
    folders = set(root.glob("job-*"))
    folders.update(root / ("job-" + p.stem[8:]) for p in root.glob("request-*.bin"))
    tickets = []
    for folder in folders:
        if not re.fullmatch("job-[a-f0-9]{32}", folder.name):
            continue
        try:
            tickets.append(_ticket(folder))
        except Conflict:
            logging.getLogger(__name__).error(
                "接触回执 %s 缺失或损坏，未加载。", folder.name
            )
    return tickets


def _advance(folder: Path, previous: bytes, ticket: Ticket) -> bytes:
    record = _record(ticket)
    with _lock:
        r05.check_path(folder.parent, directory=True)
        r05.check_path(folder, directory=True)
        path = folder / "ticket.bin"
        if (
            _read(path, _RECORD_LIMIT) != previous
            or _ticket(folder).ticket_id != ticket.ticket_id
        ):
            raise TicketChanged("票据已更改")
        temp = folder / (uuid4().hex + ".tmp")
        _write(temp, record)
        temp.replace(path)
    return record


def _archive(
    folder: Path, source: Path, ticket: Ticket, control: job_stop.ManagedStart
) -> None:
    """CCX 使用短的独立 TEMP。归档可以在含中文的长工作区路径中。"""
    run = folder / "run"
    for p in (folder.parent, folder, run, source):
        r05.check_path(p, directory=True)
    for name, limit in {"mod.inp": _RUN_INPUT_MIB, **OUTPUTS}.items():
        path = source / name
        if path.exists() and path.stat().st_size:
            data = _read(path, limit * 1024**2)
            digest = sha256(data).hexdigest()
            if name == "ccx.log" and not control.accepts_log(digest):
                continue
            _write(run / name, data)
            if name == "mod.inp":
                if digest != ticket.input_sha256:
                    raise ValueError
            else:
                ticket.outputs_sha256[name] = digest


class ContactQueue:
    scheduler: LocalScheduler | None = None

    def __init__(
        self, workspace: Path, solver: Path, *, scheduler: LocalScheduler | None = None
    ):
        self.stops = job_stop.Controller()
        self.scheduler = scheduler
        self.meshes = mesh_root(workspace)
        self.root = self.meshes.parent / "contact-jobs"
        self.solver = solver.absolute()

    def _solver(self) -> None:
        try:
            r05.check_solver(self.solver)
        except (OSError, ValueError) as exc:
            raise Conflict("请核对本机 CalculiX 2.24 程序与摘要。") from exc

    def freeze(self, settings: Conditions) -> Frozen:
        stack, mesh, topology = read_stack(self.meshes, settings.mesh_id)
        model, deck = build(stack, settings)
        self._solver()
        self.root.mkdir(parents=True, exist_ok=True)
        r05.check_path(self.root, directory=True)
        target = self.root / model.model_id
        if os.path.lexists(target):
            return self.frozen(model.model_id)[0]
        with TemporaryDirectory(dir=self.root) as temp:
            pending = Path(temp) / model.model_id
            pending.mkdir()
            for name, content in (
                ("model.json", model.model_dump_json().encode()),
                ("mesh.inp", mesh),
                ("topology.json", topology),
                ("input.inp", deck.normalized),
            ):
                _write(pending / name, content)
            with _lock:
                if not os.path.lexists(target):
                    try:
                        pending.rename(target)
                    except FileExistsError:
                        pass
        return self.frozen(model.model_id)[0]

    def frozen(self, model_id: str) -> tuple[Frozen, Stack, Deck]:
        if not re.fullmatch("contact-[a-f0-9]{64}", model_id):
            raise LookupError
        path = self.root / model_id
        try:
            r05.check_path(self.root, directory=True)
            r05.check_path(path, directory=True)
        except FileNotFoundError as exc:
            raise LookupError from exc
        # 即使归档被替换，实际派发的也只能是由受限模型重新生成的卡片。
        try:
            model = Frozen.model_validate_json(_read(path / "model.json", 16384))
            params = Conditions.model_validate(
                model.model_dump(include=set(Conditions.model_fields))
            )
            stack = inspect(
                model.mesh_id,
                _read(path / "mesh.inp", MAX_INPUT),
                _read(path / "topology.json", MAX_TOPOLOGY),
            )
            rebuilt, deck = build(stack, params)
            if (
                model_id != model.model_id
                or model != rebuilt
                or r05.digest(path / "input.inp") != model.input_sha256
            ):
                raise ValueError
        except (ValueError, OSError) as exc:
            raise Conflict("冻结接触输入、网格或拓扑校验失败。") from exc
        return model, stack, deck

    def _verify(self, ticket: Ticket) -> None:
        mesh_archive.verify_run(
            self.root / ticket.job_id, ticket, OUTPUTS, _RUN_INPUT_MIB * 1024**2
        )
        snapshot = self.root / ticket.model_id
        r05.check_path(snapshot, directory=True)
        if (
            Frozen.model_validate_json(
                _read(snapshot / "model.json", 16384)
            ).model_dump()
            != ticket.model_dump(include=set(Frozen.model_fields))
            or r05.digest(snapshot / "mesh.inp") != ticket.mesh_sha256
            or r05.digest(snapshot / "topology.json") != ticket.topology_sha256
            or r05.digest(snapshot / "input.inp") != ticket.input_sha256
        ):
            raise ValueError

    @staticmethod
    def _clear(ticket: Ticket) -> None:
        for key in Results.model_fields:
            setattr(ticket, key, None)

    def _checked(self, ticket: Ticket) -> Ticket:
        if (
            ticket.status == "completed"
            or ticket.can_reextract
            or ticket.pending_extraction
        ):
            try:
                self._verify(ticket)
                if not ticket.finished_at or (
                    ticket.status == "completed"
                    and any(
                        getattr(ticket, key) is None for key in Results.model_fields
                    )
                ):
                    raise ValueError
                mesh_archive.check_claim(self.root / ticket.job_id, ticket)
            except (OSError, ValueError):
                ticket.status = "incomplete"
                ticket.can_reextract = False
                ticket.pending_extraction = None
                ticket.message = "本次运行身份、输入或原始输出校验失败。"
        if ticket.status != "completed":
            self._clear(ticket)
        return ticket

    def _extract(self, ticket: Ticket, source: tuple[Frozen, Stack, Deck]) -> None:
        def parse() -> None:
            result = extract(self.root / ticket.job_id / "run", *source)
            if not isinstance(result, Results):
                raise TypeError
            for key, value in result.model_dump().items():
                setattr(ticket, key, value)

        mesh_archive.extract_attempt(
            ticket,
            parse=parse,
            verify=lambda: self._verify(ticket),
            clear=lambda: self._clear(ticket),
            success="已核对接触传力、位移场与支承反力，未采信。",
            failure="接触输出、收敛、位移或反力平衡检查未通过。",
        )

    def reextract(self, job_id: str, request: MeshExtractRequest) -> Ticket:
        def load() -> tuple[Ticket, bytes]:
            records = self._records(job_id)
            if not records:
                raise LookupError
            return records[0], _record(records[0])

        def prepare(ticket: Ticket) -> tuple[Frozen, Stack, Deck]:
            self._verify(ticket)
            return self.frozen(ticket.model_id)

        return mesh_archive.retry_archive(
            request,
            folder=self.root / job_id,
            load=load,
            prepare=prepare,
            advance=_advance,
            extract=self._extract,
            checked=self._checked,
        )

    def _records(self, job_id: str | None) -> list[Ticket]:
        with _lock:
            if not os.path.lexists(self.root):
                return []
            r05.check_path(self.root, directory=True)
            if job_id is not None:
                if not re.fullmatch("job-[a-f0-9]{32}", job_id) or not _exists(
                    self.root / job_id
                ):
                    return []
                tickets = [_ticket(self.root / job_id)]
            else:
                tickets = _history(self.root)
        return sorted(tickets, key=lambda t: t.submitted_at, reverse=True)

    def archived_log(self, job_id: str) -> job_log.Archive:
        records = self._records(job_id=job_id)
        if not records:
            raise LookupError
        ticket = records[0]
        return job_log.archive(
            self.root / ticket.job_id,
            ticket,
            frozen=self.root / ticket.model_id / "input.inp",
        )

    def summaries(self) -> list[JobSummary]:
        return [JobSummary.model_validate(t) for t in self._records(None)]

    def cancel(self, job_id: str, request: jobs.CancelRequest) -> Ticket:
        folder = self.root / job_id
        with _lock:
            ticket = jobs._cancel(
                self.scheduler,
                _active,
                folder,
                self._records(job_id),
                request,
                lambda old, new: _advance(folder, _record(old), new),
            )
        return self._checked(ticket)

    def read(self, job_id: str | None = None) -> list[Ticket]:
        return [self._checked(t) for t in self._records(job_id)]

    def _replay(self, folder: Path, model_id: str, request_id: str) -> Ticket:
        ticket = _ticket(folder)
        if ticket.request_id != request_id or ticket.model_id != model_id:
            raise Conflict("请求号已用于其他接触输入，请核对原票据。")
        return self._checked(ticket)

    def submit(
        self,
        model_id: str,
        request_id: str,
        *,
        admission: AbstractContextManager[None] | None = None,
    ) -> Ticket:
        folder = self.root / _job_id(request_id)
        with _lock:
            if os.path.lexists(self.root):
                r05.check_path(self.root, directory=True)
                if _exists(folder):
                    return self._replay(folder, model_id, request_id)
        model, _, _ = self.frozen(model_id)
        self._solver()
        with _lock, ExitStack() as guard:
            r05.check_path(self.root, directory=True)
            if _exists(folder):
                return self._replay(folder, model_id, request_id)
            if admission is not None:
                guard.enter_context(admission)
            if sum(p.parent == self.root for p in _active) >= 8:
                raise Conflict("接触队列已满，请稍后重试。")
            prior = [t for t in _history(self.root) if t.model_id == model_id]
            ticket = Ticket(
                **model.model_dump(),
                job_id=folder.name,
                ticket_id="ticket-" + uuid4().hex,
                request_id=request_id,
                previous_job_id=max(prior, key=lambda t: t.submitted_at).job_id
                if prior
                else None,
            )
            # 同卷一次发布。仅成功发布者可以派发，重开不会领取旧请求。
            with TemporaryDirectory(dir=self.root) as temp:
                pending = Path(temp) / ticket.job_id
                pending.mkdir()
                _write(pending / "ticket.bin", _record(ticket))
                try:
                    pending.rename(folder)
                except FileExistsError:
                    return self._replay(folder, model_id, request_id)
            _write(_receipt(folder), _record(ticket))
            jobs._schedule(
                self.scheduler,
                _active,
                _lock,
                folder,
                self._execute,
                ticket.model_copy(deep=True),
                input_mib=_RUN_INPUT_MIB,
                outputs_mib=sum(OUTPUTS.values()),
                uses_temp=True,
            )
            return ticket

    def _execute(self, ticket: Ticket) -> None:
        folder = self.root / ticket.job_id
        run = folder / "run"
        previous = _record(ticket)

        def persist() -> None:
            nonlocal previous
            previous = _advance(folder, previous, ticket)

        def started(pid: int) -> None:
            ticket.pid = pid
            ticket.run_id = "run-" + uuid4().hex
            ticket.started_at = jobs._now()
            ticket.status = "running"
            ticket.message = "CalculiX 正在求解两体无摩擦接触。"
            _write(run / "started.json", ticket.identity())
            persist()

        control = job_stop.ManagedStart(
            self.stops,
            ticket,
            folder,
            self.root / ticket.model_id / "input.inp",
            started,
            persist,
        )
        try:
            try:
                model, stack, deck = self.frozen(ticket.model_id)
                if (
                    ticket.model_dump(include=set(Frozen.model_fields))
                    != model.model_dump()
                    or _ticket(folder) != ticket
                ):
                    raise ValueError
                ticket.message = "正在核对冻结接触输入与求解程序。"
                persist()
                run.mkdir()
                with TemporaryDirectory(
                    prefix="ve-cc-", dir=model_run.temporary_root()
                ) as temp:
                    try:
                        ticket.exit_code = model_run.solve(
                            self.solver, Path(temp), deck, control
                        )
                    finally:
                        if ticket.run_id:
                            _archive(folder, Path(temp) / "run", ticket, control)
                if control.was_stopped(ticket.exit_code):
                    ticket.status = "canceled"
                    ticket.message = "已确认本次求解进程停止，未采信结果。"
                elif ticket.exit_code:
                    ticket.status = "failed"
                    ticket.message = (
                        f"CalculiX 退出码 {ticket.exit_code}，请检查接触和日志。"
                    )
                else:
                    self._verify(ticket)
                    ticket.message = "接触作业原始输出摘要已固定，正在提取。"
                    persist()
                    self._extract(ticket, (model, stack, deck))
            except subprocess.TimeoutExpired:
                ticket.status = "failed"
                ticket.message = "超出单次求解时限，已终止本次求解。"
            except (OSError, ValueError, ArithmeticError, LookupError):
                if ticket.exit_code == 0:
                    ticket.status = "incomplete"
                    ticket.message = "接触运行身份、冻结输入或归档输出不完整。"
                    self._clear(ticket)
                else:
                    ticket.status = "unknown" if ticket.run_id else "failed"
                    ticket.message = "请检查本次冻结输入、执行状态与本机环境。"
            ticket.finished_at = jobs._now()
            _advance(folder, previous, ticket)
        except (ValueError, OSError):
            logging.getLogger(__name__).error(
                "接触票据 %s 登记失败，需复核执行状态。", ticket.job_id
            )
        finally:
            with _lock:
                _active.discard(folder)
