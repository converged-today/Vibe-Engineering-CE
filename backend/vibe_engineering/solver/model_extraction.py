"""AC-043。提取尝试只引用同一次求解，失败号也是一次重试的幂等键。"""

from collections.abc import Callable
from contextlib import nullcontext
from datetime import UTC, datetime
from pathlib import Path
from threading import RLock
from typing import Annotated, Literal, Protocol
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, field_validator

from . import extraction_lock
from .job_summary import JobStatus

# 只串行化用户发起的原件重读，期间不占用求解调度锁或数据库写事务。
_retry_lock = RLock()


type ExtractionId = Annotated[str, Field(pattern=r"^extract-[a-f0-9]{32}$")]
type Digest = Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]


class PendingExtraction(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", frozen=True)

    extraction_id: ExtractionId
    started_at: str


class Extraction(BaseModel):
    # 保持既有字段顺序。旧版力学票据的完成摘要绑定序列化后的原始字节。
    model_config = ConfigDict(strict=True, extra="forbid", frozen=True)

    extraction_id: ExtractionId
    previous_extraction_id: ExtractionId | None
    started_at: str
    finished_at: str
    status: Literal["incomplete", "completed"]
    message: str
    interrupted: Literal[True] | None = Field(
        default=None, exclude_if=lambda v: v is None
    )


class ExtractionState(Protocol):
    status: JobStatus
    message: str
    finished_at: str | None
    extraction_id: ExtractionId | None
    can_reextract: bool
    extractions: list[Extraction]
    pending_extraction: PendingExtraction | None


class DeckExtractRequest(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", frozen=True)

    ticket_id: str = Field(pattern=r"^ticket-[a-f0-9]{32}$")
    request_id: str = Field(pattern=r"^\w[\w.:-]{0,127}$")
    run_id: str = Field(pattern=r"^run-[a-f0-9]{32}$")
    input_sha256: Digest
    extraction_id: ExtractionId
    interrupted_extraction_id: ExtractionId | None = Field(
        default=None, exclude_if=lambda v: v is None
    )

    @field_validator("interrupted_extraction_id")
    @classmethod
    def explicit_id(cls, value: str | None) -> str:
        if value is None:
            raise ValueError("核实中断须指定领取号。")
        return value

    def is_replay(self, ticket: ExtractionState) -> bool:
        if hasattr(ticket, "model_id") != hasattr(self, "model_id"):
            raise ValueError("模型类型与提取请求不一致。")
        for field in type(self).model_fields:
            if field not in {"extraction_id", "interrupted_extraction_id"} and getattr(
                ticket, field, None
            ) != getattr(self, field):
                raise ValueError("票据、请求、模型、运行或冻结输入不匹配。")
        for item in ticket.extractions:
            if item.previous_extraction_id == self.extraction_id:
                if self.interrupted_extraction_id and (
                    not item.interrupted
                    or item.extraction_id != self.interrupted_extraction_id
                ):
                    raise ValueError("该次提取已有其他记录。")
                return True
        if self.interrupted_extraction_id:
            if (
                self.extraction_id != ticket.extraction_id
                or not ticket.pending_extraction
                or ticket.pending_extraction.extraction_id
                != self.interrupted_extraction_id
            ):
                raise ValueError("该次提取没有匹配的领取记录。")
            return False
        if ticket.extraction_id != self.extraction_id or not ticket.can_reextract:
            raise ValueError("该提取号已失效或原始证据不可用，请重新核对作业。")
        return False


class ExtractRequest(DeckExtractRequest):
    model_id: str = Field(pattern=r"^model-[a-f0-9]{32}$")
    normalized_sha256: Digest


class MeshExtractRequest(DeckExtractRequest):
    model_id: str = Field(pattern=r"^[a-z]+-[a-f0-9]{64}$")
    mesh_id: Digest
    candidate_sha256: Digest


class TicketChanged(OSError):
    """并发写入已改变原票据，必须回查同一次提取。"""


def record(ticket: ExtractionState, started: str, *, interrupted: bool = False) -> None:
    pending = ticket.pending_extraction
    attempt = Extraction(
        extraction_id=pending.extraction_id if pending else "extract-" + uuid4().hex,
        previous_extraction_id=ticket.extraction_id,
        started_at=pending.started_at if pending else started,
        finished_at=datetime.now(UTC).isoformat(),
        status="completed" if ticket.status == "completed" else "incomplete",
        message=ticket.message,
        interrupted=True if interrupted else None,
    )
    ticket.pending_extraction = None
    ticket.extraction_id = attempt.extraction_id
    ticket.extractions = [*ticket.extractions, attempt]


def check_history(ticket: ExtractionState) -> None:
    previous = None
    ids: set[str] = set()
    for attempt in ticket.extractions:
        if (
            attempt.previous_extraction_id != previous
            or attempt.extraction_id in ids
            or (
                attempt.interrupted and (not previous or attempt.status != "incomplete")
            )
            or (
                attempt.status == "completed"
                and attempt.extraction_id != ticket.extraction_id
            )
        ):
            raise OSError("提取尝试链不一致")
        ids.add(attempt.extraction_id)
        previous = attempt.extraction_id
    if (
        previous != ticket.extraction_id
        or (ticket.extractions and ticket.extractions[-1].status != ticket.status)
        or (ticket.can_reextract and (not previous or ticket.status != "incomplete"))
        or (
            ticket.pending_extraction
            and (
                not previous
                or ticket.pending_extraction.extraction_id in ids
                or ticket.status != "incomplete"
                or ticket.can_reextract
                or not ticket.pending_extraction.started_at
            )
        )
    ):
        raise OSError("当前提取状态与记录不一致")


def retry[T: ExtractionState, Source](
    request: DeckExtractRequest,
    *,
    root: Path,
    verify_claim: Callable[[bytes], None] | None = None,
    load: Callable[[], tuple[T, bytes]],
    prepare: Callable[[T], Source],
    save: Callable[[T, bytes], bytes],
    extract: Callable[[T, Source], None],
    checked: Callable[[T], T],
) -> T:
    """只领取一次失败号。领取后中断保留待核实状态，禁止自动重派。"""
    recovery = request.interrupted_extraction_id
    # 核实请求不能排在正在执行的读取器后面，必须当场检查它是否持锁。
    with nullcontext() if recovery else _retry_lock:
        ticket, original = load()
        replay = request.is_replay(ticket)
        try:
            if not ticket.finished_at:
                raise ValueError
            source = prepare(ticket)
        except (OSError, ValueError, ArithmeticError, LookupError) as exc:
            raise ValueError(
                "运行身份、冻结输入或原始产物不完整，拒绝重新提取。"
            ) from exc
        if replay:
            return checked(ticket)
        if recovery:
            with extraction_lock.hold(root, recovery, recover=True) as stream:
                digest = extraction_lock.verify(stream, original)
                if verify_claim:
                    verify_claim(digest)
                pending = ticket.pending_extraction
                assert pending is not None
                ticket.message = "已核实上次提取中断，原运行保留。重新提取需另行确认。"
                ticket.can_reextract = True
                record(ticket, pending.started_at, interrupted=True)
                save(ticket, original)
                return ticket
        pending = PendingExtraction(
            extraction_id="extract-" + uuid4().hex,
            started_at=datetime.now(UTC).isoformat(),
        )
        ticket.pending_extraction = pending
        ticket.can_reextract = False
        ticket.message = "已领取重新提取。若长时间未完成，可核实是否中断。"
        with extraction_lock.hold(root, pending.extraction_id, recover=False) as stream:
            try:
                claim = save(ticket, original)
            except TicketChanged:
                # 另一进程可能已经完成。只有确认消费了同一失败号才能返回它的回执。
                latest, _ = load()
                if request.is_replay(latest):
                    return checked(latest)
                raise
            extraction_lock.seal(stream, original, claim)
            extract(ticket, source)
            save(ticket, claim)
            return ticket
