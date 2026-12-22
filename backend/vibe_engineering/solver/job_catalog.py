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
from .model_extraction import Extraction

type Ticket = (
    jobs.Ticket | model_jobs.ModelTicket | contact_jobs.Ticket | mechanics_jobs.Ticket
)
TERMINAL = {"completed", "failed", "incomplete", "canceled"}


def timestamp(value: str) -> datetime:
    stamp = datetime.fromisoformat(value)
    if not stamp.tzinfo:
        raise ValueError("票据缺少时区")
    return stamp


def _event(source: str, ticket: dict[str, Any], kind: str, at: str) -> dict[str, str]:
    # 与原终态事件共用同一编码。提交时尚无运行号，后续补写运行信息不改变提交事件。
    key = "\0".join(
        (
            source,
            ticket["job_id"],
            ticket["ticket_id"],
            ticket["request_id"],
            ticket["input_sha256"],
            "" if kind == "submitted" else ticket.get("run_id") or "",
            kind,
            at,
        )
    )
    return {"id": sha256(key.encode()).hexdigest(), "kind": "job." + kind, "at": at}


@dataclass(frozen=True)
class Registration:
    source: str
    ticket: dict[str, Any]
    event: dict[str, str] | None
    started_at: str | None = None
    finished_at: str | None = None
    extractions: tuple[Extraction, ...] = ()

    def timeline(self) -> list[dict[str, str]]:
        ticket = self.ticket
        run, status = ticket.get("run_id"), ticket["status"]
        stop = ticket.get("stop_requested_at")
        if (
            (not run and (stop or status in {"running", "completed", "incomplete"}))
            or (run and status == "queued")
            or (run and status == "canceled" and not stop)
        ):
            raise ValueError("作业阶段与运行证据不符")
        events = [_event(self.source, ticket, "submitted", ticket["submitted_at"])]
        if run:
            if self.started_at:
                events.append(_event(self.source, ticket, "started", self.started_at))
            if stop:
                events.append(_event(self.source, ticket, "stop_requested", stop))
        if self.event is not None:
            events.append(self.event.copy())
        return events

    def evidence(self) -> list[dict[str, str]]:
        """只读原执行与提取尝试。重读成功不改写求解结束时的首次提取结论。"""
        events = self.timeline()
        if not self.extractions:
            return events
        if not self.finished_at or not self.ticket.get("run_id") or not self.event:
            raise ValueError("提取记录缺少原运行或终态")
        events[-1] = _event(
            self.source, self.ticket, self.extractions[0].status, self.finished_at
        )
        before = timestamp(self.started_at or self.ticket["submitted_at"])
        for item in self.extractions:
            start, end = timestamp(item.started_at), timestamp(item.finished_at)
            if not before <= start <= end:
                raise ValueError("提取尝试时间顺序异常")
            before = end
            kind = "interrupted" if item.interrupted else item.status
            event_id = sha256(
                "\0".join(
                    (
                        self.ticket["ticket_id"],
                        item.extraction_id,
                        kind,
                        item.finished_at,
                    )
                ).encode()
            ).hexdigest()
            events.append(
                {
                    "id": event_id,
                    "kind": "result." + kind,
                    "at": item.finished_at,
                    "extraction_id": item.extraction_id,
                }
            )
        return events

    @classmethod
    def from_ticket(cls, source: str, record: Ticket) -> "Registration":
        # 四类票据在新建时都用当前时间作默认值。读库缺字段时这个默认值不是提交证据，
        # 也不能用于将旧作业关联到当前保存点。
        if "submitted_at" not in record.model_fields_set:
            raise ValueError("原票据缺少提交时间")
        fields: type[TicketSummary] = (
            TicketSummary
            if source == "r05"
            else ModelJobSummary
            if source == "inp"
            else JobSummary
        )
        summary = fields.model_validate(record)
        ticket = summary.model_dump()
        previous = timestamp(summary.submitted_at)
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
        # 旧票据可缺时间，原始精度和时区不改写；相同时刻按执行次序排列。
        for value in (record.started_at, summary.stop_requested_at, record.finished_at):
            if value is None:
                continue
            stamp = timestamp(value)
            if stamp < previous:
                raise ValueError("作业票据时间顺序异常")
            previous = stamp
        # unknown 的 finished_at 可能只是宿主写入异常的时间，不能推断进程已退出。
        started = record.started_at if summary.run_id else None
        finished = record.finished_at if summary.status in TERMINAL else None
        event = _event(source, ticket, summary.status, finished) if finished else None
        return cls(source, ticket, event, started, finished, tuple(record.extractions))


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
