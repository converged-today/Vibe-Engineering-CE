"""先只读复核提交前的保存点和本机票据，再持工程写锁登记。没有派发或停止入口。"""

import os
from hashlib import sha256
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from vibe_engineering.solver import mesh_plans
from vibe_engineering.solver.job_catalog import registrations, timestamp
from vibe_engineering.workspace.job_origins import associate
from vibe_engineering.workspace.project import ProjectStore
from vibe_engineering.workspace.project_activity import Activity, Row
from vibe_engineering.workspace.project_state import decode


class SyncCommand(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    command: Literal["project.events.sync"]
    expected_revision: int = Field(gt=0, lt=2**63)


class ActivityQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")
    after: int | None = Field(default=None, ge=0, lt=2**63)
    anchor: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")
    limit: int = Field(default=30, ge=1, le=100)
    topic: Literal["session", "project", "job", "mesh", "result"] | None = None


class ActivityService:
    def __init__(
        self, workspace: Path, solver: Path | None, deck: Path | None, gmsh: Path | None
    ) -> None:
        self.store = ProjectStore(workspace)
        root = self.store.root
        self.workspace = sha256(os.fsencode(os.path.normcase(root))).hexdigest()
        self.jobs = (
            registrations(root, solver, deck=deck, mesh=gmsh is not None)
            if solver
            else None
        )

    def page(self, project: str, query: ActivityQuery) -> Row:
        with self.store._open(expected_id=project) as p:
            return Activity(p.db, project, p.revision).page(
                query.after, query.limit, query.topic, query.anchor
            )

    def _mesh(self, project: str) -> list[Row]:
        records = mesh_plans.events(self.store.root, project)
        last = 0
        systems: dict[str, str] = {}
        parts: set[tuple[str, str]] = set()
        for row in sorted(records, key=lambda e: e["checkpoint"]):
            revision = row["checkpoint"]
            if (
                type(revision) is not int
                or revision <= 0
                or row["project_id"] != project
            ):
                raise ValueError("准备事件与工程不匹配")
            if revision != last:
                with self.store._open(expected_id=project) as p:
                    state = decode(p.read(revision))
                if not isinstance(state, dict):
                    raise ValueError("保存点损坏")
                systems = {k: c for k, c, *_ in state["systems"]}
                parts = {
                    (s, n["id"])
                    for s, item in state["states"].items()
                    for n in item["nodes"]
                    if n["type"] == "part"
                }
                last = revision
            if (
                systems.get(row["system_id"]) != row["catalog"]
                or (row["system_id"], row["node_id"]) not in parts
            ):
                raise ValueError("准备事件与系统不匹配")
        return records

    def collect(self, project: str) -> list[Row]:
        records = self._mesh(project)
        if self.jobs:
            for job, origin in associate(
                self.store, self.workspace, project, list(self.jobs())
            ):
                if not origin:
                    continue
                t = job.ticket
                for event in job.evidence():
                    records.append(
                        {
                            **event,
                            "job_id": t["job_id"],
                            "ticket_id": t["ticket_id"],
                            "request_id": t["request_id"],
                            "input_sha256": t["input_sha256"],
                            "run_id": None
                            if event["kind"] == "job.submitted"
                            else t["run_id"],
                            "checkpoint": origin["checkpoint"],
                            "catalog": origin["catalog"],
                            "system_id": origin["system"],
                            "node_id": origin["node"],
                            "case_id": origin["case_id"],
                            "revision": origin["revision"],
                            "source": job.source,
                        }
                    )
        return sorted(records, key=lambda e: timestamp(e["at"]))

    def sync(
        self, project: str, request: str, command: SyncCommand, *, preview: bool
    ) -> Row:
        expected = command.expected_revision
        with self.store._open(expected_id=project) as p:
            old = Activity(p.db, project, p.revision).preflight(request, expected)
            if old:
                return {"project_id": project, **old}
            p.read(expected)
        # 预检不分配序号，不访问外部程序。执行时重新核对，任何异常整批回滚。
        records = self.collect(project)
        if preview:
            return {
                "project_id": project,
                "checkpoint": expected,
                "request_id": request,
                "evidence_count": len(records),
            }
        with self.store._open(write=True, expected_id=project) as p:
            activity = Activity(p.db, project, p.revision)
            return {"project_id": project, **activity.sync(request, expected, records)}
