"""第 05 章 AC-039。一个冻结模型的报告项共享本次求解，绝不跨请求拼接。"""

import sqlite3
from hashlib import sha256
from typing import TYPE_CHECKING, Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from . import jobs, r05

if TYPE_CHECKING:
    from .model_jobs import FrozenModel, ModelTicket

type Target = Literal["displacement", "reaction", "frequencies"]
type Digest = Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]


class PlanRequest(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    input_sha256: Digest
    normalized_sha256: Digest
    targets: list[Target] = Field(min_length=1, max_length=2)

    @field_validator("targets")
    @classmethod
    def distinct(cls, targets: list[Target]) -> list[Target]:
        if len(set(targets)) != len(targets):
            raise ValueError("报告项不能重复。")
        return targets


class Plan(PlanRequest):
    model_id: str
    plan_sha256: Digest


class Submission(PlanRequest):
    request_id: str = Field(pattern=r"^\w[\w.:-]{0,127}$")
    plan_sha256: Digest


class CancelTarget(jobs.CancelRequest):
    model_id: str = Field(pattern=r"^model-[0-9a-f]{32}$")
    normalized_sha256: Digest
    plan_sha256: Digest
    target: Target
    remaining: list[Target] | None = None


def plan(model: "FrozenModel", data: PlanRequest) -> Plan:
    if (model.input_sha256, model.normalized_sha256) != (
        data.input_sha256,
        data.normalized_sha256,
    ):
        raise ValueError("报告输入和冻结模型不一致。")
    allowed = (
        {"displacement", "reaction"} if model.analysis == "static" else {"frequencies"}
    )
    if not allowed.issuperset(data.targets):
        raise ValueError("报告项与分析类型不符。")
    # 只将经验证的定长 ID、摘要和白名单目标纳入计划。请求号留给提交阶段。
    source = "|".join(
        (
            "inp-report-v1",
            model.model_id,
            model.analysis,
            model.input_sha256,
            model.normalized_sha256,
            r05.SOLVER_SHA256,
            *data.targets,
        )
    )
    return Plan(
        model_id=model.model_id,
        input_sha256=model.input_sha256,
        normalized_sha256=model.normalized_sha256,
        targets=data.targets,
        plan_sha256=sha256(source.encode()).hexdigest(),
    )


class _Consumers(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    job_id: str
    ticket_id: str
    request_id: str
    plan_sha256: Digest
    canceled: dict[Target, str] = Field(default_factory=dict)


def _write(db: sqlite3.Connection, state: _Consumers, *, new: bool) -> None:
    raw = state.model_dump_json().encode()
    params = raw, sha256(raw).digest(), state.job_id
    if new:
        db.execute(
            "CREATE TABLE IF NOT EXISTS report_consumers (record BLOB NOT NULL, "
            "checksum BLOB NOT NULL, job_id TEXT PRIMARY KEY)"
        )
        db.execute("INSERT INTO report_consumers VALUES (?,?,?)", params)
    else:
        changed = db.execute(
            "UPDATE report_consumers SET record=?,checksum=? WHERE job_id=?", params
        )
        if changed.rowcount != 1:
            raise OSError("找不到报告记录。")


def register(db: sqlite3.Connection, ticket: "ModelTicket", approved: Plan) -> None:
    _write(
        db,
        _Consumers(
            job_id=ticket.job_id,
            ticket_id=ticket.ticket_id,
            request_id=ticket.request_id,
            plan_sha256=approved.plan_sha256,
        ),
        new=True,
    )


def consumers(db: sqlite3.Connection, ticket: "ModelTicket") -> _Consumers:
    row = db.execute(
        "SELECT * FROM report_consumers WHERE job_id=?", (ticket.job_id,)
    ).fetchone()
    if (
        not row
        or not isinstance(row["record"], bytes)
        or sha256(row["record"]).digest() != row["checksum"]
    ):
        raise OSError("报告记录缺失或损坏。")
    try:
        state = _Consumers.model_validate_json(row["record"])
        expected = plan(
            ticket,
            PlanRequest(
                input_sha256=ticket.input_sha256,
                normalized_sha256=ticket.normalized_sha256,
                targets=ticket.report_targets,
            ),
        )
        if (
            state.job_id != ticket.job_id
            or state.ticket_id != ticket.ticket_id
            or state.request_id != ticket.request_id
            or state.plan_sha256 != ticket.report_plan_sha256
            or expected.plan_sha256 != state.plan_sha256
            or not set(state.canceled) < set(ticket.report_targets)
        ):
            raise ValueError
    except ValueError as exc:
        raise OSError("报告记录与原作业不一致。") from exc
    return state


def canceled(db: sqlite3.Connection, ticket: "ModelTicket") -> list[Target]:
    state = consumers(db, ticket)
    return (
        list(ticket.report_targets)
        if ticket.status == "canceled"
        else list(state.canceled)
    )


def detach(
    db: sqlite3.Connection, ticket: "ModelTicket", request: CancelTarget
) -> bool:
    """已持有队列锁与写事务。仅最后一项返回 True，由原队列撤销求解。"""
    if (
        request.ticket_id != ticket.ticket_id
        or request.request_id != ticket.request_id
        or request.input_sha256 != ticket.input_sha256
        or request.normalized_sha256 != ticket.normalized_sha256
        or request.model_id != ticket.model_id
        or request.plan_sha256 != ticket.report_plan_sha256
        or request.target not in ticket.report_targets
    ):
        raise ValueError("报告项与原票据不符。")
    state = consumers(db, ticket)
    if request.target in state.canceled or ticket.status == "canceled":
        return False
    remaining = [key for key in ticket.report_targets if key not in state.canceled]
    if ticket.status not in ("queued", "running") or (
        request.remaining is not None and request.remaining != remaining
    ):
        raise ValueError("作业或报告项已变化，请重新核对。")
    if len(remaining) == 1:
        return True
    # 独立记录下游撤销，保持求解票据原文不变，避免干扰调度领取和执行端条件写入。
    state.canceled[request.target] = jobs._now()
    _write(db, state, new=False)
    return False


class Item(BaseModel):
    target: Target
    status: Literal["waiting", "canceled", "missing", "ready"]
    value: float | list[float] | None = None


class Report(BaseModel):
    job_id: str
    ticket_id: str
    request_id: str
    model_id: str
    run_id: str | None
    extraction_id: str | None
    input_sha256: Digest
    normalized_sha256: Digest
    plan_sha256: Digest
    items: list[Item]


def report(ticket: "ModelTicket") -> Report:
    """调用者必须先用原票据 read 核验完整产物。没有读数时不查其他作业。"""
    if not ticket.report_plan_sha256:
        raise ValueError("该作业没有报告计划。")
    items = []
    for target in ticket.report_targets:
        item = Item(target=target, status="missing")
        if target in ticket.canceled_targets:
            item.status = "canceled"
        elif ticket.status in ("queued", "running"):
            item.status = "waiting"
        elif ticket.status == "completed" and ticket.run_id and ticket.extraction_id:
            if (
                target == "displacement"
                and ticket.max_displacement is not None
                and ticket.max_displacement >= 0
            ):
                item.value = ticket.max_displacement
            if target == "reaction" and len(ticket.reaction_force) == 3:
                item.value = ticket.reaction_force
            if (
                target == "frequencies"
                and len(ticket.frequencies_hz) == ticket.modes > 0
            ):
                item.value = ticket.frequencies_hz
            if item.value is not None:
                item.status = "ready"
        items.append(item)
    return Report(
        job_id=ticket.job_id,
        ticket_id=ticket.ticket_id,
        request_id=ticket.request_id,
        model_id=ticket.model_id,
        run_id=ticket.run_id,
        extraction_id=ticket.extraction_id,
        input_sha256=ticket.input_sha256,
        normalized_sha256=ticket.normalized_sha256,
        plan_sha256=ticket.report_plan_sha256,
        items=items,
    )
