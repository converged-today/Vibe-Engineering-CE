"""本机自带模型。独立冻结库与证据目录，和 R05 共用唯一派发线程。"""

import logging
import os
import sqlite3
import subprocess
from collections.abc import Iterator
from contextlib import closing, contextmanager
from hashlib import sha256
from pathlib import Path
from threading import Lock
from typing import Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field

from . import jobs, r05
from .model_input import Analysis, Deck, parse_model
from .model_run import extract, solve

_lock = Lock()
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


class ModelTicket(FrozenModel):
    job_id: str = Field(pattern=r"^job-[0-9a-f]{32}$")
    ticket_id: str
    request_id: str
    previous_job_id: str | None
    solver_sha256: str
    status: Literal[
        "queued", "running", "completed", "failed", "incomplete", "unknown"
    ] = "queued"
    message: str = "模型已冻结，等待本机求解。"
    submitted_at: str = Field(default_factory=jobs._now)
    started_at: str | None = None
    finished_at: str | None = None
    run_id: str | None = None
    pid: int | None = None
    exit_code: int | None = None
    frequencies_hz: list[float] = Field(default_factory=list)
    max_displacement: float | None = None
    reaction_force: list[float] = Field(default_factory=list)
    outputs_sha256: dict[str, str] = Field(default_factory=dict)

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
    def __init__(self, workspace: Path, solver: Path):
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
            and self._folder(ticket) not in _active
        ):
            ticket.status = "unknown"
            ticket.message = "原运行身份待核实，未重复派发。"
        return ticket

    def _checked(self, ticket: ModelTicket) -> ModelTicket:
        if ticket.status == "completed":
            folder = self._folder(ticket)
            run = folder / "run"
            try:
                for path in (self.root, folder, run):
                    r05.check_path(path, directory=True)
                if (
                    not ticket.pid
                    or not ticket.run_id
                    or ticket.exit_code != 0
                    or len(ticket.frequencies_hz) != ticket.modes
                    or (ticket.max_displacement is not None)
                    != (ticket.analysis == "static")
                    or r05.digest(folder / "source.inp") != ticket.input_sha256
                    or r05.digest(run / "mod.inp") != ticket.normalized_sha256
                    or r05.digest(run / "started.json")
                    != sha256(ticket.identity()).hexdigest()
                    or ticket.outputs_sha256
                    != {
                        name: r05.digest(run / name)
                        for name in ("mod.dat", "mod.frd", "ccx.log")
                    }
                ):
                    raise ValueError
            except (OSError, ValueError):
                ticket.status = "incomplete"
                ticket.message = "本次运行身份、输入或原始输出校验失败。"
        if ticket.status != "completed":
            ticket.frequencies_hz = []
            ticket.max_displacement = None
            ticket.reaction_force = []
        return ticket

    def read(self, job_id: str | None = None) -> list[ModelTicket]:
        with _lock:
            if not self.root.exists():
                return []
            with self._db() as db:
                if job_id is None:
                    rows = db.execute("SELECT * FROM tickets ORDER BY rowid DESC")
                else:
                    rows = db.execute("SELECT * FROM tickets WHERE job_id=?", (job_id,))
                tickets = [self._current(row) for row in rows]
        return [self._checked(t) for t in tickets]

    def _insert(
        self, db: sqlite3.Connection, model_id: str, request_id: str
    ) -> ModelTicket:
        model, _, _ = _frozen(db, model_id)
        if len(_active) >= 8:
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
            job_id="job-" + uuid4().hex,
            ticket_id="ticket-" + uuid4().hex,
            request_id=request_id,
            previous_job_id=_load(row).job_id if row else None,
            solver_sha256=r05.SOLVER_SHA256,
        )
        self._folder(ticket).mkdir()
        raw = ticket.model_dump_json().encode()
        db.execute(
            "INSERT INTO tickets VALUES (?,?,?,?,?)",
            (ticket.job_id, request_id, model_id, raw, sha256(raw).digest()),
        )
        return ticket

    def submit(self, model_id: str, request_id: str) -> ModelTicket:
        with _lock:
            if not self.root.exists():
                raise LookupError
            with self._db(write=True) as db:
                row = db.execute(
                    "SELECT * FROM tickets WHERE request_id=?", (request_id,)
                ).fetchone()
                ticket = (
                    self._current(row)
                    if row
                    else self._insert(db, model_id, request_id)
                )
                if ticket.model_id != model_id:
                    raise ValueError("该请求号已用于其他模型，请核对原票据。")
            # 先提交数据库，只有插入者能投递。重开只查原票据。
            if not row:
                folder = self._folder(ticket)
                _active.add(folder)
                try:
                    jobs._worker.submit(self._execute, ticket.model_copy())
                except RuntimeError as exc:
                    _active.discard(folder)
                    raise OSError("本机队列不可用") from exc
                return ticket
        return self._checked(ticket)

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
                raise OSError("原票据缺失或已变更")
        return raw

    def _prepare(self, ticket: ModelTicket) -> Deck:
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
        folder = self._folder(ticket)
        r05.check_path(folder, directory=True)
        with (folder / "source.inp").open("xb") as stream:
            stream.write(source)
        if r05.digest(folder / "source.inp") != ticket.input_sha256:
            raise ValueError
        return deck

    def _execute(self, ticket: ModelTicket) -> None:
        folder = self._folder(ticket)
        previous = ticket.model_dump_json().encode()

        def started(pid: int) -> None:
            nonlocal previous
            ticket.pid = pid
            ticket.started_at = jobs._now()
            ticket.run_id = "run-" + uuid4().hex
            ticket.status = "running"
            ticket.message = "CalculiX 正在求解自带模型。"
            with (folder / "run" / "started.json").open("xb") as stream:
                stream.write(ticket.identity())
            previous = self._save(ticket, previous)

        try:
            ticket.message = "正在核对冻结模型与求解程序。"
            previous = self._save(ticket, previous)
            try:
                deck = self._prepare(ticket)
                ticket.exit_code = solve(self.solver, folder, deck, started)
                if ticket.exit_code:
                    ticket.status = "failed"
                    ticket.message = (
                        f"CalculiX 退出码 {ticket.exit_code}，请检查模型与本次日志。"
                    )
                else:
                    result = extract(folder, deck)
                    ticket.outputs_sha256 = result.digests
                    ticket.frequencies_hz = result.frequencies
                    ticket.max_displacement = result.displacement
                    ticket.reaction_force = result.reaction
                    ticket.status = "completed"
                    ticket.message = result.message
                    self._checked(ticket)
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
                elif ticket.run_id:
                    ticket.status = "unknown"
                    ticket.message = "已启动，执行状态待核实。"
                else:
                    ticket.status = "failed"
                    ticket.message = "未启动，请核对模型、工作目录及求解程序。"
            ticket.finished_at = jobs._now()
            self._save(ticket, previous)
        except (OSError, sqlite3.Error):
            logging.getLogger(__name__).error(
                "无法登记模型作业 %s，执行状态待核实。", ticket.job_id
            )
        finally:
            with _lock:
                _active.discard(folder)
