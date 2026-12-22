"""四类队列的只读登记。只投影票据摘要，结果和日志仍由原详情接口复核。"""

import re
import sqlite3
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass
from datetime import datetime
from functools import partial
from hashlib import sha256
from pathlib import Path
from typing import Any, Literal

from . import contact_jobs, jobs, mechanics_jobs, model_jobs
from .job_summary import JobSummary, ModelJobSummary, TicketSummary

type Ticket = (
    jobs.Ticket | model_jobs.ModelTicket | contact_jobs.Ticket | mechanics_jobs.Ticket
)
TERMINAL = {"completed", "failed", "incomplete", "canceled"}


def timestamp(value: str) -> datetime:
    stamp = datetime.fromisoformat(value)
    if not stamp.tzinfo:
        raise ValueError("票据缺少时区")
    return stamp


@dataclass(frozen=True)
class Registration:
    source: str
    ticket: dict[str, Any]
    event: dict[str, str] | None

    @classmethod
    def from_ticket(cls, source: str, record: Ticket) -> "Registration":
        fields: type[TicketSummary] = (
            TicketSummary
            if source == "r05"
            else ModelJobSummary
            if source == "inp"
            else JobSummary
        )
        summary = fields.model_validate(record)
        ticket = summary.model_dump()
        timestamp(summary.submitted_at)
        if (
            not re.fullmatch("job-[a-f0-9]{32}", summary.job_id)
            or not re.fullmatch("ticket-[a-f0-9]{32}", summary.ticket_id)
            or not re.fullmatch(r"\w[\w.:-]{0,127}", summary.request_id)
            or not re.fullmatch("[a-f0-9]{64}", summary.input_sha256)
            or (
                summary.run_id is not None
                and not re.fullmatch("run-[a-f0-9]{32}", summary.run_id)
            )
            or (summary.status == "completed" and not summary.run_id)
        ):
            raise ValueError("作业票据身份异常")
        if isinstance(summary, JobSummary) and (
            not re.fullmatch(source + "-[a-f0-9]{64}", summary.model_id)
            or not all(
                re.fullmatch("[a-f0-9]{64}", d)
                for d in (summary.mesh_id, summary.candidate_sha256)
            )
        ):
            raise ValueError("网格票据身份异常")
        if isinstance(summary, ModelJobSummary) and (
            not re.fullmatch("model-[a-f0-9]{32}", summary.model_id)
            or not re.fullmatch("[a-f0-9]{64}", summary.normalized_sha256)
        ):
            raise ValueError("模型票据身份异常")
        event = None
        # 历史票据可能没有结束时间。待核实不是执行终态，不用提交时间代填。
        if record.status in TERMINAL and record.finished_at:
            stamp = record.finished_at
            timestamp(stamp)
            key = "\0".join(
                (
                    source,
                    record.job_id,
                    record.ticket_id,
                    record.request_id,
                    record.input_sha256,
                    record.run_id or "",
                    record.status,
                    stamp,
                )
            )
            event = {
                "id": sha256(key.encode()).hexdigest(),
                "kind": "job." + record.status,
                "at": stamp,
            }
        return cls(source, ticket, event)


def registrations(
    workspace: Path, solver: Path, *, deck: Path | None, mesh: bool
) -> Callable[[], Iterator[Registration]]:
    # 复用与 summaries 相同的记录校验和活动任务判定，额外读取终态时间。
    readers: dict[str, Callable[[], Sequence[Ticket]]] = {}
    model = model_jobs.ModelQueue(workspace, solver)
    readers["inp"] = partial(model._records, None)
    if deck is not None:
        base = jobs.Queue(workspace, solver, deck)
        readers["r05"] = base._records
    if mesh:
        contact = contact_jobs.ContactQueue(workspace, solver)
        readers["contact"] = partial(contact._records, None)
        for kind in mechanics_jobs.KINDS:
            queue = mechanics_jobs.MechanicsQueue(workspace, solver, kind)
            readers[kind] = partial(queue._records, None)

    def read() -> Iterator[Registration]:
        ids: set[str] = set()
        for source, reader in readers.items():
            for ticket in reader():
                if ticket.job_id in ids or ticket.ticket_id in ids:
                    raise ValueError("作业或票据身份重复")
                ids.update((ticket.job_id, ticket.ticket_id))
                yield Registration.from_ticket(source, ticket)

    return read


type StartupHold = Literal["unverified", "unreadable"]


def startup_hold(
    workspace: Path, solver: Path, *, deck: Path | None, mesh: bool
) -> StartupHold | None:
    """新宿主没有旧进程的控制句柄。只核对登记，不恢复授权或投递旧队列。"""
    try:
        pending = False
        for item in registrations(workspace, solver, deck=deck, mesh=mesh)():
            if item.ticket["status"] not in TERMINAL:
                pending = True
        return "unverified" if pending else None
    except (ValueError, TypeError, LookupError, OSError, sqlite3.Error):
        return "unreadable"
