"""列表仅反映票据记录的执行状态。结果与原始输出须通过队列 read 复核。"""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

type JobStatus = Literal[
    "queued", "running", "completed", "failed", "incomplete", "unknown", "canceled"
]


class TicketSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True, frozen=True, strict=True)

    job_id: str
    ticket_id: str
    request_id: str
    input_sha256: str
    submitted_at: str
    run_id: str | None
    status: JobStatus
    stop_requested_at: str | None = Field(default=None, exclude_if=lambda v: v is None)


class ModelJobSummary(TicketSummary):
    report_plan_sha256: str | None = Field(default=None, exclude_if=lambda v: v is None)
    model_id: str
    name: str
    analysis: Literal["frequency", "static"]
    normalized_sha256: str


class JobSummary(TicketSummary):
    model_id: str
    mesh_id: str
    candidate_sha256: str
