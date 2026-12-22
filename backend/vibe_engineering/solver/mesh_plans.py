"""STEP 准备依赖图。仅持久化网格任务和使用关系，不登记或重放求解授权。"""

import json
import sqlite3
from collections.abc import Iterator
from contextlib import closing, contextmanager
from hashlib import sha256
from pathlib import Path
from typing import Annotated, Any, Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, model_validator

from . import r05, step_mesh
from .jobs import _now
from .model_paths import Digest
from .scheduler import Resources

type Target = Literal["frequency", "static"]
type Key = Annotated[str, Field(min_length=1, max_length=256)]
type RequestId = Annotated[
    str,
    Field(
        pattern=r"^[a-f0-9]{8}-[a-f0-9]{4}-4[a-f0-9]{3}-[89ab][a-f0-9]{3}-[a-f0-9]{12}$"
    ),
]
type Data = dict[str, Any]

BUDGET = Resources(cpu_threads=1, memory_mib=2048, disk_mib=256, uses_temp=True)
ACTIVE = ("queued", "running")


def digest(value: object) -> str:
    return sha256(
        json.dumps(
            value, sort_keys=True, allow_nan=False, separators=(",", ":")
        ).encode()
    ).hexdigest()


class Record(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", allow_inf_nan=False)


class History(Record):
    system_id: Key
    node_id: Key


class Read(History):
    plan_id: RequestId


class Requirement(Record):
    target: Target
    size_mm: float = Field(ge=0, le=1e9)
    order: int = Field(ge=1, le=2)
    fineness: int = Field(ge=1, le=10)

    def identity(self, source: str) -> str:
        return step_mesh._identity(source, self.size_mm, self.order, self.fineness)


class Preview(Read):
    revision: int = Field(gt=0)
    targets: list[Requirement] = Field(min_length=1, max_length=2)

    @model_validator(mode="after")
    def unique(self) -> "Preview":
        if len({t.target for t in self.targets}) != len(self.targets):
            raise ValueError("不允许重复选择分析。")
        return self


class Confirm(Preview):
    plan_sha256: Digest
    confirmed: Literal[True]


class Change(Read):
    state_sha256: Digest
    revision: int = Field(gt=0)
    plan_sha256: Digest
    confirmed: Literal[True]
    request_id: RequestId


class Cancel(Change):
    # 与用户已经预览的各分支票据逐项比较，不能撤回后来领取的另一尝试。
    tickets: dict[Target, str] = Field(min_length=1, max_length=2)


class Retry(Change):
    ticket_id: Key


class Spec(Preview):
    project_id: Key
    catalog: Key
    source_sha256: Digest
    source_mesh_id: Digest
    source_revision: Key
    scope_sha256: Digest
    gmsh_version: str = step_mesh.GMSH_VERSION
    resources: Resources = BUDGET

    @property
    def groups(self) -> dict[str, list[Target]]:
        result: dict[str, list[Target]] = {}
        for t in self.targets:
            result.setdefault(t.identity(self.source_sha256), []).append(t.target)
        return result

    @property
    def checksum(self) -> str:
        return digest(self.model_dump())

    def preview(self) -> Data:
        return {
            **self.model_dump(),
            "plan_sha256": self.checksum,
            "groups": self.groups,
        }


class Attempt(Record):
    mesh_id: Digest
    request_id: RequestId
    checkpoint: int
    retry_of: str | None = None
    prior_state: Digest | None = None
    job_id: str = Field(
        default_factory=lambda: "job-" + uuid4().hex, pattern="^job-[0-9a-f]{32}$"
    )
    ticket_id: str = Field(
        default_factory=lambda: "ticket-" + uuid4().hex, pattern="^ticket-[0-9a-f]{32}$"
    )
    status: Literal["queued", "running", "completed", "failed", "canceled"] = "queued"
    submitted_at: str = Field(default_factory=_now)
    started_at: str | None = None
    finished_at: str | None = None
    summary: step_mesh.MeshSummary | None = None
    message: str = ""


class Withdrawal(Cancel):
    at: str = Field(default_factory=_now)


class Plan(Record):
    spec: Spec
    attempts: list[Attempt]
    withdrawals: list[Withdrawal] = Field(default_factory=list)

    def latest(self, mesh_id: str) -> Attempt:
        return next(a for a in reversed(self.attempts) if a.mesh_id == mesh_id)

    def consumers(self, mesh_id: str) -> list[Target]:
        return [
            k
            for k in self.spec.groups[mesh_id]
            if not any(k in w.tickets for w in self.withdrawals)
        ]

    def receipt(self, active: set[str]) -> Data:
        items = []
        for a in self.attempts:
            item = a.model_dump()
            if a.status in ACTIVE and a.job_id not in active:
                item.update(status="unknown", message="原准备任务待核实，未重新派发。")
            items.append(item)
        return {
            **self.spec.preview(),
            "state_sha256": digest(self.model_dump()),
            "attempts": items,
            "withdrawals": [w.model_dump() for w in self.withdrawals],
        }


def folder(workspace: Path) -> Path:
    return workspace.resolve() / "mesh-plans"


@contextmanager
def store(workspace: Path, *, write: bool = False) -> Iterator[sqlite3.Connection]:
    root = folder(workspace)
    if write:
        root.mkdir(parents=True, exist_ok=True)
    r05.check_path(root, directory=True)
    path = root / "plans.sqlite3"
    for suffix in ("", "-journal", "-shm", "-wal"):
        try:
            r05.check_path(path.with_name(path.name + suffix))
        except FileNotFoundError:
            if not suffix and (not write or any(root.glob("job-*"))):
                raise OSError("网格计划库缺失。") from None
    with closing(sqlite3.connect(path)) as db, db:
        if write:
            db.execute(
                "CREATE TABLE IF NOT EXISTS plans (id TEXT PRIMARY KEY, body BLOB NOT NULL, checksum BLOB NOT NULL)"
            )
        db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
        yield db


def save(db: sqlite3.Connection, plan: Plan) -> None:
    raw = plan.model_dump_json().encode()
    db.execute(
        "INSERT INTO plans VALUES(?,?,?) ON CONFLICT(id) DO UPDATE SET body=excluded.body,checksum=excluded.checksum",
        (plan.spec.plan_id, raw, sha256(raw).digest()),
    )


def plans(db: sqlite3.Connection, key: str | None = None) -> Iterator[Plan]:
    query = "SELECT * FROM plans " + ("WHERE id=?" if key else "ORDER BY rowid DESC")
    for identity, raw, checksum in db.execute(query, (key,) if key else ()):
        if not isinstance(raw, bytes) or sha256(raw).digest() != checksum:
            raise OSError("网格计划摘要不一致。")
        plan = Plan.model_validate_json(raw)
        if (
            plan.model_dump_json().encode() != raw
            or plan.spec.plan_id != identity
            or set(plan.spec.groups) != {a.mesh_id for a in plan.attempts}
        ):
            raise OSError("网格准备身份不一致。")
        yield plan


def startup_hold(workspace: Path) -> Literal["unverified", "unreadable"] | None:
    if not folder(workspace).exists():
        return None
    try:
        with store(workspace) as db:
            for plan in plans(db):
                if any(a.status in ACTIVE for a in plan.attempts):
                    return "unverified"
    except (ValueError, OSError, sqlite3.Error):
        return "unreadable"
    return None


def events(workspace: Path, project_id: str) -> list[Data]:
    """仅按原登记投影，准备结束不代表应用选区或已启动求解。"""
    if not folder(workspace).exists():
        return []
    rows: list[Data] = []
    with store(workspace) as db:
        for plan in plans(db):
            s = plan.spec
            if s.project_id != project_id:
                continue
            for a in plan.attempts:
                phases = [
                    ("queued", a.submitted_at, "", a.request_id, a.checkpoint),
                    ("started", a.started_at, "", a.request_id, a.checkpoint),
                    (
                        "prepared" if a.status == "completed" else a.status,
                        a.finished_at,
                        "",
                        a.request_id,
                        a.checkpoint,
                    ),
                ]
                for w in plan.withdrawals:
                    phases.extend(
                        ("target_canceled", w.at, k, w.request_id, w.revision)
                        for k, t in w.tickets.items()
                        if t == a.ticket_id
                    )
                for kind, at, target, request, revision in phases:
                    if not at:
                        continue
                    row = {
                        "project_id": project_id,
                        "system_id": s.system_id,
                        "catalog": s.catalog,
                        "node_id": s.node_id,
                        "plan_id": s.plan_id,
                        "job_id": a.job_id,
                        "ticket_id": a.ticket_id,
                        "request_id": request,
                        "checkpoint": revision,
                        "kind": "mesh." + kind,
                        "at": at,
                        "target": target,
                        "mesh_id": a.mesh_id if kind == "prepared" else "",
                    }
                    rows.append({**row, "id": digest(row)})
    return sorted(rows, key=lambda r: r["at"])
