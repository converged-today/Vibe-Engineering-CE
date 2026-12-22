"""AC-037、039、041、043。一个批次一笔登记，只有创建票据的事务能派发。"""

import json
import sqlite3
from hashlib import sha256
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from . import model_jobs as jobs
from .job_summary import ModelJobSummary
from .jobs import _key, _now
from .model_paths import Digest

type Data = dict[str, Any]
type Key = Annotated[str, Field(min_length=1, max_length=256)]
type BatchId = Annotated[
    str,
    Field(
        pattern=r"^[a-f0-9]{8}-[a-f0-9]{4}-4[a-f0-9]{3}-[89ab][a-f0-9]{3}-[a-f0-9]{12}$"
    ),
]


class Record(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", frozen=True)


class Target(Record):
    analysis_id: Key
    case_id: Key


class Selection(Record):
    batch_id: BatchId
    system_id: Key
    targets: list[Target] = Field(min_length=1, max_length=8)
    retry_of: BatchId | None = None

    @model_validator(mode="after")
    def unique(self) -> "Selection":
        if len(set(self.targets)) != len(self.targets):
            raise ValueError("不能重复选择同一工况。")
        if self.retry_of and (len(self.targets) != 1 or self.retry_of == self.batch_id):
            raise ValueError("一次只重试一条失败路径。")
        return self


class Preview(Selection):
    revision: int = Field(gt=0)


class Confirm(Preview):
    plan_sha256: Digest
    confirmed: bool


class History(Record):
    system_id: Key


class Read(History):
    batch_id: BatchId


class Withdraw(Read):
    revision: int = Field(gt=0)
    plan_sha256: Digest
    ticket_ids: list[Key] = Field(min_length=1, max_length=8)
    confirmed: bool


class Scope(Record):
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


class Member(Record):
    scope: Scope
    name: str
    request_id: str
    mesh_key: Digest
    settings_sha256: Digest
    model: jobs.FrozenModel


class Plan(Selection):
    project_id: str
    catalog: str
    members: list[Member]
    solver_sha256: Digest

    @property
    def digest(self) -> str:
        return sha256(self.model_dump_json().encode()).hexdigest()


class Identity(Record):
    job_id: str
    ticket_id: str


class Manifest(Record):
    plan: Plan
    identities: list[Identity]
    revision: int
    submitted_at: str


def registered(db: sqlite3.Connection, batch_id: str) -> Manifest | None:
    if not db.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='model_batches'"
    ).fetchone():
        return None
    row = db.execute(
        "SELECT * FROM model_batches WHERE batch_id=?", (batch_id,)
    ).fetchone()
    if row is None:
        return None
    try:
        raw = row["body"]
        record = Manifest.model_validate_json(raw)
        plan = record.plan
        if (
            sha256(raw).digest() != row["digest"]
            or batch_id != plan.batch_id
            or plan.project_id != row["project_id"]
            or plan.system_id != row["system_id"]
            or len(plan.members) != len(plan.targets)
            or len(plan.members) != len(record.identities)
        ):
            raise OSError("批次身份不符。")
        return record
    except (ValidationError, TypeError) as e:
        raise OSError("批次登记损坏。") from e


def tickets(
    queue: jobs.ModelQueue, db: sqlite3.Connection, record: Manifest
) -> list[jobs.ModelTicket]:
    result = []
    for item, identity in zip(record.plan.members, record.identities, strict=True):
        row = db.execute(
            "SELECT * FROM tickets WHERE job_id=?", (identity.job_id,)
        ).fetchone()
        if not row:
            raise OSError("缺少批次的原始票据。")
        job = queue._current(row)
        if (
            job.ticket_id != identity.ticket_id
            or job.request_id != item.request_id
            or item.scope.request(record.plan.batch_id) != item.request_id
            or job.solver_sha256 != record.plan.solver_sha256
            or any(getattr(job, k) != v for k, v in item.model.model_dump().items())
        ):
            raise OSError("票据不属于本次批次。")
        result.append(job)
    return result


def describe(queue: jobs.ModelQueue, db: sqlite3.Connection, record: Manifest) -> Data:
    return {
        **record.plan.model_dump(),
        "revision": record.revision,
        "submitted_at": record.submitted_at,
        "plan_sha256": record.plan.digest,
        "jobs": [
            ModelJobSummary.model_validate(t).model_dump()
            for t in tickets(queue, db, record)
        ],
    }


def _matching(
    queue: jobs.ModelQueue, db: sqlite3.Connection, member: Member
) -> list[jobs.ModelTicket]:
    result = []
    for row in db.execute(
        "SELECT * FROM tickets WHERE request_id LIKE 'inp.%' ORDER BY rowid DESC"
    ):
        parts = row["request_id"].split(".")
        if (
            len(parts) == 3
            and parts[0] == "inp"
            # 同一原件重新冻结会生成新的库编号，仍按工况、设计与两个输入摘要去重。
            and member.scope.model_copy(update={"model_id": row["model_id"]}).request(
                parts[1]
            )
            == row["request_id"]
        ):
            result.append(queue._current(row))
    return result


def validate(queue: jobs.ModelQueue, db: sqlite3.Connection, plan: Plan) -> None:
    if plan.retry_of:
        parent = registered(db, plan.retry_of)
        if (
            not parent
            or parent.plan.project_id != plan.project_id
            or parent.plan.system_id != plan.system_id
        ):
            raise ValueError("无法核对原批次。")
        prior = tickets(queue, db, parent)
        item = plan.members[0]
        old = next(
            (
                job
                for job, member in zip(prior, parent.plan.members, strict=True)
                if member.scope == item.scope
                and member.settings_sha256 == item.settings_sha256
            ),
            None,
        )
        if old is None or old.status != "failed":
            raise ValueError(
                "仅允许按相同冻结输入重试求解失败的路径，提取失败请单独重提取。"
            )
        latest = _matching(queue, db, item)
        if not latest or latest[0].job_id != old.job_id:
            raise ValueError("已有更新的运行，请核对最新票据。")
    for member in plan.members:
        model = member.model
        if jobs._frozen(db, model.model_id)[0] != model:
            raise ValueError("输入与本机冻结库不一致。")
        if db.execute(
            "SELECT 1 FROM tickets WHERE request_id=?", (member.request_id,)
        ).fetchone():
            raise ValueError("请求已存在，请回查原批次。")
        for job in _matching(queue, db, member):
            if job.status in ("queued", "running", "unknown"):
                raise ValueError("冻结模型有活动或待核实作业，请先检查原票据。")


def insert(
    queue: jobs.ModelQueue, db: sqlite3.Connection, plan: Plan, revision: int
) -> tuple[Data, list[jobs.ModelTicket]]:
    validate(queue, db, plan)
    if sum(path.parent == queue.root for path in jobs._active) + len(plan.members) > 8:
        raise ValueError("本机模型队列容量不足，请稍后重新确认整批。")
    rows = []
    try:
        for member in plan.members:
            rows.append(queue._insert(db, member.scope.model_id, member.request_id))
        record = Manifest(
            plan=plan,
            revision=revision,
            submitted_at=rows[0].submitted_at,
            identities=[Identity(job_id=t.job_id, ticket_id=t.ticket_id) for t in rows],
        )
        raw = record.model_dump_json().encode()
        db.execute(
            "CREATE TABLE IF NOT EXISTS model_batches (batch_id TEXT PRIMARY KEY,project_id TEXT NOT NULL,system_id TEXT NOT NULL,body BLOB NOT NULL,digest BLOB NOT NULL)"
        )
        db.execute(
            "INSERT INTO model_batches VALUES (?,?,?,?,?)",
            (plan.batch_id, plan.project_id, plan.system_id, raw, sha256(raw).digest()),
        )
        return {
            **plan.model_dump(),
            "revision": revision,
            "submitted_at": record.submitted_at,
            "plan_sha256": plan.digest,
            "jobs": [ModelJobSummary.model_validate(t).model_dump() for t in rows],
        }, rows
    except Exception:
        # 尚未提交或派发，仅回收自己刚建立、仍为空的作业目录。
        for job in rows:
            queue._folder(job).rmdir()
        raise


def withdraw(
    queue: jobs.ModelQueue, db: sqlite3.Connection, record: Manifest, command: Withdraw
) -> Data:
    if (
        not command.confirmed
        or command.plan_sha256 != record.plan.digest
        or queue.scheduler is None
    ):
        raise ValueError("请核对批次范围并确认撤销排队。")
    pending = [
        t for t in tickets(queue, db, record) if t.status == "queued" and not t.run_id
    ]
    keys = {_key(queue.root / t.job_id, t) for t in pending}
    if command.ticket_ids != [
        t.ticket_id for t in pending
    ] or not queue.scheduler.withdraw_batch(keys):
        raise ValueError("排队范围已变化，未撤销，请刷新后重新核对。")
    try:
        for t in pending:
            previous = t.model_dump_json().encode()
            t.status = "canceled"
            t.message = "批次已撤销排队，未启动求解。"
            t.finished_at = _now()
            raw = t.model_dump_json().encode()
            if (
                db.execute(
                    "UPDATE tickets SET record=?,checksum=? WHERE job_id=? AND record=? AND checksum=?",
                    (
                        raw,
                        sha256(raw).digest(),
                        t.job_id,
                        previous,
                        sha256(previous).digest(),
                    ),
                ).rowcount
                != 1
            ):
                raise OSError("撤销写回失败，请重新核对本机票据。")
        return describe(queue, db, record)
    finally:
        # 即使持久化失败也不能把已撤销的作业重新交给宿主，保留待核实状态。
        for t in pending:
            jobs._active.discard(queue.root / t.job_id)
