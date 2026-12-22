"""力学模块的独立冻结库。共用派发器，仅从已核对参数重建输入。"""

import json
import logging
import os
import re
import subprocess
from contextlib import AbstractContextManager, ExitStack
from functools import cached_property
from hashlib import sha256
from importlib import import_module
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import RLock
from typing import Annotated, Literal, Protocol, cast
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field

from . import job_log, job_stop, jobs, mesh_archive, model_run, r05, step_mesh
from .archive_files import read as _read
from .job_summary import JobStatus, JobSummary
from .model_extraction import (
    Extraction,
    ExtractionId,
    MeshExtractRequest,
    PendingExtraction,
    TicketChanged,
    check_history,
)
from .model_input import MAX_INPUT, Deck, InvalidModel
from .scheduler import LocalScheduler
from .step_mesh import MeshSummary
from .step_source import MAX_STEP
from .step_topology import MAX_TOPOLOGY

type Kind = Literal[
    "assembly",
    "friction",
    "spatial",
    "multifriction",
    "joint",
    "gap",
    "clamp",
    "statics",
]
type Digest = Annotated[str, Field(pattern="^[a-f0-9]{64}$")]

_NAMES: dict[Kind, str] = {
    "assembly": "装配",
    "friction": "摩擦",
    "spatial": "空间接触",
    "multifriction": "多体摩擦",
    "joint": "连接器",
    "gap": "间隙接触",
    "clamp": "螺栓预紧",
    "statics": "静力",
}
KINDS = tuple(_NAMES)
VALIDATABLE: tuple[Kind, ...] = (
    "spatial",
    "multifriction",
    "joint",
    "gap",
    "clamp",
    "statics",
)
_MODEL_PATTERN = "^(" + "|".join(KINDS) + ")-[a-f0-9]{64}$"
_MODEL_LIMIT = 1024**2
_RECORD_LIMIT = 2 * _MODEL_LIMIT
_DECK_LIMIT = 8 * 1024**2

_write = mesh_archive.write
_receipt = mesh_archive.receipt

_lock = RLock()
_active: set[Path] = set()


class Conflict(ValueError):
    """票据、冻结版本或回读摘要不一致。"""


class _Adapter(Protocol):
    Conditions: type[BaseModel]
    Candidate: type[BaseModel]
    Frozen: type[BaseModel]
    Results: type[BaseModel]
    OUTPUTS: dict[str, int]

    def detect(
        self, summary: MeshSummary, mesh: bytes, topology: bytes
    ) -> BaseModel: ...
    def validate_settings(
        self, mesh_id: str, mesh: bytes, topology: bytes, settings: BaseModel
    ) -> None: ...
    def build(
        self, summary: MeshSummary, mesh: bytes, topology: bytes, settings: BaseModel
    ) -> tuple[BaseModel, Deck]: ...
    def extract(self, run: Path, model: BaseModel, deck: Deck) -> BaseModel: ...


class _Statics(_Adapter, Protocol):
    FieldData: type[BaseModel]

    def read_field(self, run: Path, model: BaseModel, deck: Deck) -> BaseModel: ...


class _Precision(_Adapter, Protocol):
    def precision(
        self, run: Path, model: BaseModel, deck: Deck
    ) -> dict[str, object]: ...


def _adapter(kind: Kind) -> _Adapter:
    # 固定模块表，文件路径和模块名均不能由请求指定。
    if kind not in KINDS:
        raise ValueError("未知求解类型。")
    return cast(_Adapter, import_module("." + kind, __package__))


def _job_id(kind: Kind, request_id: str) -> str:
    return "job-" + sha256(f"{kind}:{request_id}".encode()).hexdigest()[:32]


def _strict_json(data: object) -> str:
    # 比较时忽略对象键顺序，避免 Python 将布尔值与 0、1 等同。
    return json.dumps(data, sort_keys=True, allow_nan=False)


class Ticket(job_stop.ForceFields):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)
    version: Literal[1]
    kind: Kind
    job_id: str = Field(pattern="^job-[a-f0-9]{32}$")
    ticket_id: str = Field(pattern="^ticket-[a-f0-9]{32}$")
    request_id: str = Field(pattern=r"^\w[\w.:-]{0,127}$")
    previous_job_id: str | None
    model_id: str = Field(pattern=_MODEL_PATTERN)
    input_sha256: Digest
    candidate_sha256: Digest
    mesh_id: Digest
    solver_sha256: Digest = r05.SOLVER_SHA256
    model: dict[str, object]
    submitted_at: str = Field(default_factory=jobs._now)
    started_at: str | None = None
    finished_at: str | None = None
    run_id: str | None = Field(default=None, pattern="^run-[a-f0-9]{32}$")
    pid: int | None = Field(default=None, gt=0)
    exit_code: int | None = None
    stop_requested_at: str | None = Field(default=None, exclude_if=lambda v: v is None)
    can_read_live_log: bool = Field(default=False, exclude_if=lambda v: not v)
    can_stop: bool = Field(default=False, exclude_if=lambda v: not v)
    status: JobStatus = "queued"
    message: str = "已冻结，等待本机求解。"
    outputs_sha256: dict[str, Digest] = Field(default_factory=dict)
    results: dict[str, object] | None = None

    extraction_id: ExtractionId | None = None
    can_reextract: bool = False
    extractions: list[Extraction] = Field(default_factory=list)
    pending_extraction: PendingExtraction | None = Field(
        default=None, exclude_if=lambda v: v is None
    )

    def identity(self) -> bytes:
        return self.model_dump_json(
            include={
                "version",
                "kind",
                "job_id",
                "request_id",
                "ticket_id",
                "run_id",
                "pid",
                "started_at",
                "model_id",
                "solver_sha256",
                "input_sha256",
                "mesh_id",
                "candidate_sha256",
            }
        ).encode()

    def record(self) -> bytes:
        # 旧成功票据的 finished.sha256 绑定原 JSON。不得为它补写新字段。
        exclude = (
            None
            if self.extractions
            else {"extraction_id", "can_reextract", "extractions"}
        )
        raw = self.model_dump_json(exclude=exclude).encode()
        if len(raw) + 32 > _RECORD_LIMIT:
            raise ValueError("票据超出记录上限。")
        return sha256(raw).digest() + raw


def _exists(folder: Path) -> bool:
    return (
        folder in _active
        or os.path.lexists(folder)
        or os.path.lexists(_receipt(folder))
    )


def _advance(folder: Path, previous: bytes, ticket: Ticket) -> bytes:
    record = ticket.record()
    with _lock:
        r05.check_path(folder.parent, directory=True)
        r05.check_path(folder, directory=True)
        path = folder / "ticket.bin"
        if _read(path, _RECORD_LIMIT) != previous:
            raise TicketChanged("票据已更改。")
        if ticket.status == "completed":
            run = folder / "run"
            r05.check_path(run, directory=True)
            _write(run / "finished.sha256", record[:32])
        temp = folder / (uuid4().hex + ".tmp")
        _write(temp, record)
        temp.replace(path)
    return record


def _archive(
    folder: Path,
    source: Path,
    ticket: Ticket,
    outputs: dict[str, int],
    control: job_stop.ManagedStart,
) -> None:
    """只接收适配器声明的产物。CCX 工作目录独立于中文长路径归档。"""
    run = folder / "run"
    for path in (folder.parent, folder, run, source):
        r05.check_path(path, directory=True)
    deck = _read(source / "mod.inp", _DECK_LIMIT)
    if sha256(deck).hexdigest() != ticket.input_sha256:
        raise ValueError
    _write(run / "mod.inp", deck)
    for name, limit in outputs.items():
        path = source / name
        if os.path.lexists(path) and r05.check_path(path).st_size:
            data = _read(path, limit * 1024**2)
            digest = sha256(data).hexdigest()
            if name == "ccx.log" and not control.accepts_log(digest):
                continue
            _write(run / name, data)
            ticket.outputs_sha256[name] = digest


class MechanicsQueue:
    scheduler: LocalScheduler | None = None

    def __init__(
        self,
        workspace: Path,
        solver: Path,
        kind: Kind,
        *,
        scheduler: LocalScheduler | None = None,
    ):
        self.stops = job_stop.Controller()
        self.scheduler = scheduler
        self.kind = kind
        self.name = _NAMES[kind]
        self.meshes = step_mesh.mesh_root(workspace)
        self.root = self.meshes.parent / f"{kind}-jobs"
        self.solver = solver.absolute()

    @cached_property
    def adapter(self) -> _Adapter:
        try:
            return _adapter(self.kind)
        except ImportError as exc:
            raise Conflict(f"{self.name}适配器不可用，请检查本机安装。") from exc

    @cached_property
    def outputs(self) -> dict[str, int]:
        if not hasattr(self.adapter, "OUTPUTS") or not callable(
            getattr(self.adapter, "extract", None)
        ):
            raise Conflict(f"{self.name}结果读取器不可用，未派发求解。")
        outputs = self.adapter.OUTPUTS.copy()
        if not {"ccx.log", "mod.dat", "mod.frd"} <= outputs.keys() <= {
            "ccx.log",
            "mod.dat",
            "mod.frd",
            "mod.sta",
            "mod.cvg",
        } or any(type(limit) is not int or limit < 1 for limit in outputs.values()):
            raise Conflict("求解器输出清单无效。")
        return outputs

    def _solver(self) -> None:
        try:
            r05.check_solver(self.solver)
        except (OSError, ValueError) as exc:
            raise Conflict("请核对本机 CalculiX 2.24 程序与摘要。") from exc

    def _source(self, mesh_id: str) -> tuple[MeshSummary, bytes, bytes]:
        try:
            summary, mesh, topology = step_mesh._read_bundle(self.meshes, mesh_id)
        except step_mesh.DamagedMesh as exc:
            raise Conflict("原网格或拓扑损坏。") from exc
        if topology is None:
            raise InvalidModel("原网格缺少面拓扑，请重新划分。")
        if summary.gmsh_version != step_mesh.GMSH_VERSION:
            raise Conflict("原网格生成器版本不匹配。")
        return summary, mesh, topology

    def _detect(self, summary: MeshSummary, mesh: bytes, topology: bytes) -> BaseModel:
        candidate = self.adapter.detect(summary, mesh, topology)
        fields = candidate.model_dump()
        if (
            not isinstance(candidate, self.adapter.Candidate)
            or fields["mesh_id"] != summary.mesh_id
            or fields["mesh_sha256"] != summary.mesh_sha256
            or fields["topology_sha256"] != summary.topology_sha256
            or not re.fullmatch("[a-f0-9]{64}", fields["candidate_sha256"])
        ):
            raise Conflict("配对结果与网格版本不符。")
        return candidate

    def detect(self, mesh_id: str) -> BaseModel:
        return self._detect(*self._source(mesh_id))

    def _conditions(self, data: dict[str, object]) -> BaseModel:
        # 预检与派发时重新核对。全局确认不能替代逐对确认。
        pairs = data.get("pairs")
        if isinstance(pairs, list):
            for index, pair in enumerate(pairs, 1):
                if isinstance(pair, dict) and pair.get("confirmed") is not True:
                    raise InvalidModel(f"请复核并确认第 {index} 对主从面。")
        settings = self.adapter.Conditions.model_validate(data)
        params = settings.model_dump(mode="json")
        if data.get("confirmed") is not True or params["confirmed"] is not True:
            raise InvalidModel("请先复核并明确确认候选与工况。")
        return settings

    def _confirmed_candidate(
        self, summary: MeshSummary, mesh: bytes, topology: bytes, settings: BaseModel
    ) -> dict[str, object]:
        params = settings.model_dump(mode="json")
        candidate = self._detect(summary, mesh, topology).model_dump(mode="json")
        if (
            params["mesh_id"] != summary.mesh_id
            or params["candidate_sha256"] != candidate["candidate_sha256"]
        ):
            raise InvalidModel("候选已变更，请重新检测和确认。")
        return candidate

    def validate(self, data: dict[str, object]) -> dict[str, object]:
        """应用前只读核实。无冻结、无票据，也不向工作区写入确认状态。"""
        if self.kind not in VALIDATABLE:
            raise LookupError
        settings = self._conditions(data)
        params = settings.model_dump(mode="json")
        summary, mesh, topology = self._source(params["mesh_id"])
        self._confirmed_candidate(summary, mesh, topology, settings)
        if not callable(getattr(self.adapter, "validate_settings", None)):
            raise Conflict(f"{self.name}参数复核器不可用。")
        self.adapter.validate_settings(summary.mesh_id, mesh, topology, settings)
        if params != settings.model_dump(mode="json"):
            raise Conflict("复核过程更改了工况，未应用。")
        return params

    def _build(
        self, summary: MeshSummary, mesh: bytes, topology: bytes, settings: BaseModel
    ) -> tuple[BaseModel, Deck]:
        params = settings.model_dump(mode="json")
        candidate = self._confirmed_candidate(summary, mesh, topology, settings)
        model, deck = self.adapter.build(summary, mesh, topology, settings)
        data = model.model_dump(mode="json")
        if (
            not isinstance(model, self.adapter.Frozen)
            or not re.fullmatch(self.kind + "-[a-f0-9]{64}", data["model_id"])
            or any(data.get(k) != v for k, v in candidate.items())
            or data["settings"] != params
            or data["nodes"] != summary.nodes
            or data["elements"] != summary.elements
            or len(deck.points) != summary.nodes
            or len(deck.cells) != summary.elements
            or data["constrained_dofs"] != len(deck.fixed)
            or not 0 < len(deck.normalized) <= _DECK_LIMIT
            or sha256(deck.normalized).hexdigest() != data["input_sha256"]
        ):
            raise Conflict("适配器返回的冻结版本、网格或输入摘要不一致。")
        return model, deck

    def freeze(self, data: dict[str, object]) -> BaseModel:
        settings = self._conditions(data)
        mesh_id = settings.model_dump()["mesh_id"]
        summary, mesh, topology = self._source(mesh_id)
        model, deck = self._build(summary, mesh, topology, settings)
        frozen = model.model_dump_json().encode()
        if len(frozen) > _MODEL_LIMIT:
            raise InvalidModel("冻结记录过大，请减小参与范围或简化设置。")
        self._solver()
        model_id = model.model_dump()["model_id"]
        self.root.mkdir(parents=True, exist_ok=True)
        r05.check_path(self.root, directory=True)
        target = self.root / model_id
        if not os.path.lexists(target):
            r05.check_path(self.meshes, directory=True)
            r05.check_path(self.meshes / mesh_id, directory=True)
            step = _read(self.meshes / mesh_id / "input.step", MAX_STEP)
            if sha256(step).hexdigest() != summary.input_sha256:
                raise Conflict("STEP 在冻结过程中发生变更。")
            with TemporaryDirectory(dir=self.root) as temp:
                pending = Path(temp) / model_id
                pending.mkdir()
                raw = summary.model_dump_json().encode()
                for name, content in (
                    ("model.json", frozen),
                    ("summary.json", raw),
                    ("summary.sha256", sha256(raw).digest()),
                    ("input.step", step),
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
        if self.model(model_id) != model:
            raise Conflict("已有冻结记录与本次模型不一致。")
        return model

    def _snapshot(self, model_id: str) -> tuple[BaseModel, MeshSummary, bytes, bytes]:
        path = self.root / model_id
        r05.check_path(self.root, directory=True)
        r05.check_path(path, directory=True)
        original = _read(path / "model.json", _MODEL_LIMIT)
        model = self.adapter.Frozen.model_validate_json(original)
        data = model.model_dump()
        raw = _read(path / "summary.json", 4096)
        summary = MeshSummary.model_validate_json(raw)
        try:
            mesh_id = step_mesh._identity(
                summary.input_sha256,
                summary.requested_size_mm,
                summary.order,
                summary.fineness,
                strategy=summary.strategy,
            )
        except step_mesh.DamagedMesh as exc:
            raise ValueError from exc
        mesh = _read(path / "mesh.inp", MAX_INPUT)
        topology = _read(path / "topology.json", MAX_TOPOLOGY)
        if (
            data["model_id"] != model_id
            or model.model_dump_json().encode() != original
            or sha256(raw).digest() != _read(path / "summary.sha256", 32)
            or summary.gmsh_version != step_mesh.GMSH_VERSION
            or summary.mesh_id != data["mesh_id"]
            or summary.mesh_id != mesh_id
            or (
                summary.strategy in step_mesh.REFINED
                and (summary.solids != 2 or summary.element_type != "C3D4")
            )
            or summary.input_sha256
            != sha256(_read(path / "input.step", MAX_STEP)).hexdigest()
            or summary.mesh_sha256 != data["mesh_sha256"]
            or summary.mesh_sha256 != sha256(mesh).hexdigest()
            or summary.topology_sha256 != data["topology_sha256"]
            or summary.topology_sha256 != sha256(topology).hexdigest()
            or data["input_sha256"]
            != sha256(_read(path / "input.inp", _DECK_LIMIT)).hexdigest()
        ):
            raise ValueError
        return model, summary, mesh, topology

    def _rebuild(
        self, model: BaseModel, summary: MeshSummary, mesh: bytes, topology: bytes
    ) -> tuple[BaseModel, Deck]:
        settings = self._conditions(model.model_dump(mode="json")["settings"])
        rebuilt, deck = self._build(summary, mesh, topology, settings)
        if rebuilt != model:
            raise ValueError
        return rebuilt, deck

    def _frozen(self, model_id: str) -> tuple[BaseModel, Deck]:
        if not re.fullmatch(
            self.kind + "-[a-f0-9]{64}", model_id
        ) or not os.path.lexists(self.root / model_id):
            raise LookupError
        try:
            return self._rebuild(*self._snapshot(model_id))
        except (OSError, ValueError, LookupError, ArithmeticError) as exc:
            raise Conflict("冻结模型、输入、网格或拓扑校验失败。") from exc

    def model(self, model_id: str) -> BaseModel:
        return self._frozen(model_id)[0]

    def _load(self, path: Path, job_id: str) -> Ticket:
        data = _read(path, _RECORD_LIMIT)
        if sha256(data[32:]).digest() != data[:32]:
            raise ValueError
        ticket = Ticket.model_validate_json(data[32:])
        check_history(ticket)
        if (
            ticket.kind != self.kind
            or ticket.job_id != job_id
            or job_id != _job_id(self.kind, ticket.request_id)
            or not ticket.model_id.startswith(self.kind + "-")
            or ticket.solver_sha256 != r05.SOLVER_SHA256
            or any(
                getattr(ticket, k) != ticket.model.get(k)
                for k in ("model_id", "input_sha256", "candidate_sha256", "mesh_id")
            )
        ):
            raise ValueError
        return ticket

    def _ticket(self, folder: Path) -> Ticket:
        try:
            r05.check_path(self.root, directory=True)
            receipt = self._load(_receipt(folder), folder.name)
            if (
                receipt.status != "queued"
                or receipt.run_id
                or receipt.results is not None
            ):
                raise ValueError
        except (OSError, ValueError) as exc:
            raise Conflict("请求回执损坏或丢失，禁止重复派发。") from exc
        try:
            r05.check_path(folder, directory=True)
            ticket = self._load(folder / "ticket.bin", folder.name)
            if (
                ticket.ticket_id != receipt.ticket_id
                or ticket.model != receipt.model
                or ticket.request_id != receipt.request_id
                or ticket.previous_job_id != receipt.previous_job_id
                or ticket.submitted_at != receipt.submitted_at
            ):
                raise ValueError
        except (OSError, ValueError):
            receipt.status = "unknown"
            receipt.message = "原作业票据丢失或损坏，已保留请求，未重复派发。"
            return receipt
        if ticket.status in ("queued", "running") and folder not in _active:
            ticket.status = "unknown"
            ticket.message = "原执行状态待核实，未重复派发。"
        return ticket

    def _history(self) -> list[Ticket]:
        folders = set(self.root.glob("job-*"))
        folders.update(
            self.root / ("job-" + p.stem[8:]) for p in self.root.glob("request-*.bin")
        )
        tickets = []
        for folder in folders:
            if re.fullmatch("job-[a-f0-9]{32}", folder.name):
                try:
                    tickets.append(self._ticket(folder))
                except Conflict:
                    logging.getLogger(__name__).error(
                        "回执 %s 无法校验，未加载。", folder.name
                    )
        return sorted(tickets, key=lambda t: t.submitted_at, reverse=True)

    def _verify(self, ticket: Ticket) -> None:
        folder = self.root / ticket.job_id
        mesh_archive.verify_run(folder, ticket, self.outputs, _DECK_LIMIT)
        if self._snapshot(ticket.model_id)[0].model_dump(mode="json") != ticket.model:
            raise ValueError
        if ticket.status != "completed" and os.path.lexists(
            folder / "run" / "finished.sha256"
        ):
            raise ValueError("运行已有完成标记，请核对原票据。")

    def _checked(self, ticket: Ticket) -> Ticket:
        if (
            ticket.status == "completed"
            or ticket.can_reextract
            or ticket.pending_extraction
        ):
            folder = self.root / ticket.job_id
            try:
                self._verify(ticket)
                if not ticket.finished_at:
                    raise ValueError
                if ticket.status == "completed" and (
                    ticket.results is None
                    or (
                        self.kind == "statics"
                        and ticket.results.get("frd_sha256")
                        != ticket.outputs_sha256.get("mod.frd")
                    )
                    or _read(folder / "run" / "finished.sha256", 32)
                    != ticket.record()[:32]
                ):
                    raise ValueError
                mesh_archive.check_claim(folder, ticket)
            except (OSError, ValueError, LookupError):
                ticket.status = "incomplete"
                ticket.can_reextract = False
                ticket.pending_extraction = None
                ticket.message = "本次运行身份、冻结输入、结果或原始输出校验失败。"
        if ticket.status != "completed":
            ticket.results = None
        return ticket

    def _extract(self, ticket: Ticket, source: tuple[BaseModel, Deck]) -> None:
        def parse() -> None:
            result = self.adapter.extract(self.root / ticket.job_id / "run", *source)
            if not isinstance(result, self.adapter.Results):
                raise TypeError
            values = result.model_dump(mode="json")
            if self.kind == "statics" and values.get(
                "frd_sha256"
            ) != ticket.outputs_sha256.get("mod.frd"):
                raise ValueError
            ticket.results = values

        mesh_archive.extract_attempt(
            ticket,
            parse=parse,
            verify=lambda: self._verify(ticket),
            clear=lambda: setattr(ticket, "results", None),
            success=f"已核对{self.name}结果，未采信。",
            failure="本次输出、收敛或平衡核对未通过。",
        )

    def reextract(self, job_id: str, request: MeshExtractRequest) -> Ticket:
        def load() -> tuple[Ticket, bytes]:
            records = self._records(job_id)
            if not records:
                raise LookupError
            return records[0], records[0].record()

        def prepare(ticket: Ticket) -> tuple[BaseModel, Deck]:
            self._verify(ticket)
            return self._frozen(ticket.model_id)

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
            if job_id is None:
                tickets = self._history()
            elif re.fullmatch("job-[a-f0-9]{32}", job_id) and _exists(
                self.root / job_id
            ):
                tickets = [self._ticket(self.root / job_id)]
            else:
                return []
        return tickets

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
                lambda old, new: _advance(folder, old.record(), new),
            )
        return self._checked(ticket)

    def read(self, job_id: str | None = None) -> list[Ticket]:
        return [self._checked(ticket) for ticket in self._records(job_id)]

    def log(self, job_id: str) -> dict[str, str]:
        try:
            return self.archived_log(job_id).tail()
        except (ValueError, OSError) as exc:
            raise Conflict("运行身份或日志校验失败。") from exc

    def field(self, job_id: str) -> dict[str, object]:
        """仅从指定已完成静力作业的归档取场，不依赖当前网格或最新作业。"""
        if self.kind != "statics" or not re.fullmatch("job-[a-f0-9]{32}", job_id):
            raise LookupError
        tickets = self.read(job_id)
        if not tickets:
            raise LookupError
        ticket = tickets[0]
        if ticket.status != "completed" or not ticket.run_id or not ticket.results:
            raise Conflict("本次静力作业未完成或归档校验失败，无法读取结果场。")
        adapter = cast(_Statics, self.adapter)
        if not callable(getattr(adapter, "read_field", None)) or not hasattr(
            adapter, "FieldData"
        ):
            raise Conflict("静力结果场读取器不可用。")
        try:
            model, deck = self._frozen(ticket.model_id)
            if model.model_dump(mode="json") != ticket.model:
                raise ValueError
            run = self.root / ticket.job_id / "run"
            for path in (self.root, run.parent, run):
                r05.check_path(path, directory=True)
            r05.check_path(run / "mod.frd")
            result = adapter.read_field(run, model, deck)
            if not isinstance(result, adapter.FieldData):
                raise Conflict("结果场格式不匹配。")
            field = result.model_dump(mode="json")
            digest = ticket.outputs_sha256["mod.frd"]
            # 解析器对实际读取的同一份字节计算摘要。返回前再查验归档，防止并发变更。
            if (
                field["frd_sha256"] != digest
                or field["nodes"] != ticket.model["nodes"]
                or field["elements"] != ticket.model["elements"]
                or field.get("element_type") != ticket.model.get("element_type")
                or self.read(job_id) != [ticket]
            ):
                raise ValueError
        except (OSError, ValueError, LookupError, ArithmeticError) as exc:
            raise Conflict("本次静力场、冻结模型或运行归档校验失败。") from exc
        return {
            "job_id": ticket.job_id,
            "run_id": ticket.run_id,
            "model_id": ticket.model_id,
            "mesh_id": ticket.mesh_id,
            "input_sha256": ticket.input_sha256,
            "frd_sha256": digest,
            "field": field,
        }

    def _precision_archive(
        self, job_id: str
    ) -> tuple[Ticket, BaseModel, MeshSummary, bytes, bytes]:
        matches = self.read(job_id)
        if not matches:
            raise LookupError
        ticket = matches[0]
        if ticket.status != "completed" or not ticket.run_id or not ticket.results:
            raise Conflict("精度复核需指定已完成且归档完整的作业。")
        try:
            model, summary, mesh, topology = self._snapshot(ticket.model_id)
            if (
                model.model_dump(mode="json") != ticket.model
                or self._source(ticket.mesh_id) != (summary, mesh, topology)
                or summary.requested_size_mm not in (0.0, summary.size_mm)
                or summary.order not in (1, 2)
                or not 1 <= summary.fineness <= 10
                or summary.element_type != ("C3D4" if summary.order == 1 else "C3D10")
            ):
                raise ValueError
        except (OSError, ValueError, LookupError, ArithmeticError) as exc:
            raise Conflict("原始 STEP、网格、拓扑或冻结版本不一致。") from exc
        return ticket, model, summary, mesh, topology

    def precision(self, job_id: str) -> dict[str, object]:
        """只读指定作业，复算归档结果与原票据一致后才提取精度指标。"""
        if self.kind not in ("gap", "clamp") or not re.fullmatch(
            "job-[a-f0-9]{32}", job_id
        ):
            raise LookupError
        archive = self._precision_archive(job_id)
        ticket, frozen, summary, mesh, topology = archive
        if not 0 < summary.requested_size_mm <= 1e9:
            raise InvalidModel("精度复核仅支持手动设置尺寸的网格。")
        adapter = cast(_Precision, self.adapter)
        if not callable(getattr(adapter, "precision", None)):
            raise Conflict(f"{self.name}精度读取器不可用。")
        try:
            model, deck = self._rebuild(frozen, summary, mesh, topology)
            run = self.root / ticket.job_id / "run"
            for path in (self.root, run.parent, run):
                r05.check_path(path, directory=True)
            results = adapter.extract(run, model, deck)
            if (
                not isinstance(results, adapter.Results)
                or _strict_json(results.model_dump(mode="json"))
                != _strict_json(ticket.results)
                or self.read(job_id) != [ticket]
            ):
                raise ValueError
            report = adapter.precision(run, model, deck)
            if (
                not isinstance(report, dict)
                or not report
                or json.loads(_strict_json(report)) != report
                or self._precision_archive(job_id) != archive
            ):
                raise ValueError
        except (
            OSError,
            ValueError,
            TypeError,
            LookupError,
            ArithmeticError,
            RecursionError,
        ) as exc:
            raise Conflict("本次精度指标、原始输出或冻结记录校验失败。") from exc
        return {
            "job": ticket.model_dump(mode="json"),
            "precision": report,
            "source_sha256": summary.input_sha256,
            "mesh_size_mm": summary.requested_size_mm,
            "mesh_options": summary.model_dump(
                mode="json",
                include={
                    "order",
                    "fineness",
                    "element_type",
                    "strategy",
                    "source_unit",
                    "gmsh_version",
                },
            ),
        }

    def _replay(self, folder: Path, model_id: str, request_id: str) -> Ticket:
        ticket = self._ticket(folder)
        if ticket.model_id != model_id or ticket.request_id != request_id:
            raise Conflict("同一请求号已用于其他输入，请核对原票据。")
        return self._checked(ticket)

    def submit(
        self,
        model_id: str,
        request_id: str,
        *,
        admission: AbstractContextManager[None] | None = None,
    ) -> Ticket:
        folder = self.root / _job_id(self.kind, request_id)
        with _lock:
            if os.path.lexists(self.root):
                r05.check_path(self.root, directory=True)
                if _exists(folder):
                    return self._replay(folder, model_id, request_id)
        model, _ = self._frozen(model_id)
        data = model.model_dump(mode="json")
        # 结果读取器和输出清单缺失时禁止启动实际计算。
        outputs_mib = sum(self.outputs.values())
        self._solver()
        with _lock, ExitStack() as guard:
            r05.check_path(self.root, directory=True)
            if _exists(folder):
                return self._replay(folder, model_id, request_id)
            if admission is not None:
                guard.enter_context(admission)
            if sum(p.parent.parent == self.root.parent for p in _active) >= 8:
                raise Conflict("本机队列已满，请稍后重试。")
            previous = next(
                (t.job_id for t in self._history() if t.model_id == model_id), None
            )
            ticket = Ticket(
                version=1,
                kind=self.kind,
                job_id=folder.name,
                ticket_id="ticket-" + uuid4().hex,
                previous_job_id=previous,
                request_id=request_id,
                model_id=model_id,
                model=data,
                mesh_id=data["mesh_id"],
                input_sha256=data["input_sha256"],
                candidate_sha256=data["candidate_sha256"],
            )
            # 独占回执先占用请求号，崩溃或目录丢失时仅保留待核实记录。
            record = ticket.record()
            try:
                _write(_receipt(folder), record)
            except FileExistsError:
                return self._replay(folder, model_id, request_id)
            folder.mkdir()
            _write(folder / "ticket.bin", record)
            jobs._schedule(
                self.scheduler,
                _active,
                _lock,
                folder,
                self._execute,
                ticket.model_copy(deep=True),
                input_mib=_DECK_LIMIT // 1024**2,
                outputs_mib=outputs_mib,
                uses_temp=True,
            )
            return ticket

    def _execute(self, ticket: Ticket) -> None:
        folder = self.root / ticket.job_id
        run = folder / "run"
        previous = ticket.record()

        def persist() -> None:
            nonlocal previous
            previous = _advance(folder, previous, ticket)

        def started(pid: int) -> None:
            for path in (self.root, folder, run):
                r05.check_path(path, directory=True)
            ticket.pid = pid
            ticket.run_id = "run-" + uuid4().hex
            ticket.started_at = jobs._now()
            ticket.status = "running"
            ticket.message = f"CalculiX 正在求解{self.name}模型。"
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
                model, deck = self._frozen(ticket.model_id)
                self._solver()
                if (
                    model.model_dump(mode="json") != ticket.model
                    or self._ticket(folder) != ticket
                ):
                    raise ValueError
                ticket.message = "正在核对冻结输入与求解程序。"
                persist()
                run.mkdir()
                with TemporaryDirectory(
                    prefix="ve-mc-", dir=model_run.temporary_root()
                ) as temp:
                    try:
                        ticket.exit_code = model_run.solve(
                            self.solver, Path(temp), deck, control
                        )
                    finally:
                        if ticket.run_id:
                            _archive(
                                folder,
                                Path(temp) / "run",
                                ticket,
                                self.outputs,
                                control,
                            )
                if control.was_stopped(ticket.exit_code):
                    ticket.status = "canceled"
                    ticket.message = "已确认本次求解进程停止，未采信结果。"
                elif ticket.exit_code:
                    ticket.status = "failed"
                    ticket.message = (
                        f"CalculiX 退出码 {ticket.exit_code}，请检查求解日志。"
                    )
                else:
                    self._verify(ticket)
                    ticket.message = f"{self.name}原始输出摘要已固定，正在提取。"
                    persist()
                    self._extract(ticket, (model, deck))
            except subprocess.TimeoutExpired:
                ticket.status = "failed"
                ticket.message = "超出单次求解时限，已终止本次求解。"
            except (OSError, ValueError, ArithmeticError, LookupError):
                if ticket.exit_code == 0:
                    ticket.status = "incomplete"
                    ticket.message = "本次运行身份、冻结输入或归档输出不完整。"
                else:
                    ticket.status = "unknown" if ticket.run_id else "failed"
                    ticket.message = "请检查本次冻结输入、执行状态与本机环境。"
            ticket.finished_at = jobs._now()
            _advance(folder, previous, ticket)
        except (ValueError, OSError):
            logging.getLogger(__name__).error(
                "票据 %s 登记失败，需核实执行状态。", ticket.job_id
            )
        finally:
            with _lock:
                _active.discard(folder)
