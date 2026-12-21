"""AC-043。提取尝试只引用同一次求解，失败号也是一次重试的幂等键。"""

from typing import TYPE_CHECKING, Annotated, Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field

from . import jobs

if TYPE_CHECKING:
    from .model_jobs import ModelTicket

type ExtractionId = Annotated[str, Field(pattern=r"^extract-[a-f0-9]{32}$")]
type Digest = Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]


class Extraction(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", frozen=True)

    extraction_id: ExtractionId
    previous_extraction_id: ExtractionId | None
    started_at: str
    finished_at: str
    status: Literal["incomplete", "completed"]
    message: str


class ExtractRequest(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", frozen=True)

    ticket_id: str = Field(pattern=r"^ticket-[a-f0-9]{32}$")
    request_id: str = Field(pattern=r"^\w[\w.:-]{0,127}$")
    model_id: str = Field(pattern=r"^model-[a-f0-9]{32}$")
    run_id: str = Field(pattern=r"^run-[a-f0-9]{32}$")
    input_sha256: Digest
    normalized_sha256: Digest
    extraction_id: ExtractionId

    def is_replay(self, ticket: "ModelTicket") -> bool:
        for field in type(self).model_fields:
            if field != "extraction_id" and getattr(ticket, field) != getattr(
                self, field
            ):
                raise ValueError("票据、请求、模型、运行或冻结输入不匹配。")
        if any(
            item.previous_extraction_id == self.extraction_id
            for item in ticket.extractions
        ):
            return True
        if ticket.extraction_id != self.extraction_id or not ticket.can_reextract:
            raise ValueError("该提取号已失效或原始证据不可用，请重新核对作业。")
        return False


def record(ticket: "ModelTicket", started: str) -> None:
    attempt = Extraction(
        extraction_id="extract-" + uuid4().hex,
        previous_extraction_id=ticket.extraction_id,
        started_at=started,
        finished_at=jobs._now(),
        status="completed" if ticket.status == "completed" else "incomplete",
        message=ticket.message,
    )
    ticket.extraction_id = attempt.extraction_id
    ticket.extractions = [*ticket.extractions, attempt]


def check_history(ticket: "ModelTicket") -> None:
    previous = None
    ids: set[str] = set()
    for attempt in ticket.extractions:
        if (
            attempt.previous_extraction_id != previous
            or attempt.extraction_id in ids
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
    ):
        raise OSError("当前提取状态与记录不一致")
