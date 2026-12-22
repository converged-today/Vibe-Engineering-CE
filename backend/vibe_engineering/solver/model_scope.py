"""外部网格单项与批次使用同一工况身份，在票据写事务内核对活动作业。"""

import json
import sqlite3
from hashlib import sha256
from typing import TYPE_CHECKING, Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

from .model_paths import Digest

if TYPE_CHECKING:
    from . import model_jobs as jobs

type Key = Annotated[str, Field(min_length=1, max_length=256)]


class Scope(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", frozen=True)

    # 顺序与 external-analysis.js 的 requestId 固定协议一致。
    project_id: Key
    system_id: Key
    object_id: Key
    analysis_id: Key
    case_id: Key
    revision: Key
    snapshot_id: str
    analysis: Literal["static", "frequency"]
    source_sha256: Digest
    unit: Literal["mm", "cm", "m"]
    model_id: str = Field(pattern=r"^model-[0-9a-f]{32}$")
    input_sha256: Digest
    normalized_sha256: Digest

    def request(self, nonce: str) -> str:
        raw = json.dumps(
            [nonce, self.model_dump()], ensure_ascii=False, separators=(",", ":")
        )
        return "inp." + nonce + "." + sha256(raw.encode()).hexdigest()


def matching(
    queue: "jobs.ModelQueue", db: sqlite3.Connection, scope: Scope
) -> list["jobs.ModelTicket"]:
    result = []
    for row in db.execute(
        "SELECT * FROM tickets WHERE request_id LIKE 'inp.%' ORDER BY rowid DESC"
    ):
        parts = row["request_id"].split(".")
        if (
            len(parts) == 3
            and parts[0] == "inp"
            # 同一原件重新冻结会生成新的库编号，仍按工况、设计与两个输入摘要去重。
            and scope.model_copy(update={"model_id": row["model_id"]}).request(parts[1])
            == row["request_id"]
        ):
            result.append(queue._current(row))
    return result


def check_available(
    queue: "jobs.ModelQueue", db: sqlite3.Connection, scope: Scope
) -> None:
    for job in matching(queue, db, scope):
        if job.status in ("queued", "running", "unknown"):
            raise ValueError("冻结模型有活动或待核实作业，请先检查原票据。")
