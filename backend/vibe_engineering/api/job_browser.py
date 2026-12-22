"""工作区作业的只读快照。游标绑定工程、查询和不可变列表，过期后必须显式刷新。"""

import os
import secrets
import sqlite3
import time
from collections import OrderedDict
from dataclasses import dataclass
from datetime import datetime
from hashlib import sha256
from pathlib import Path
from threading import Lock
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Header, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, Field, model_validator

from vibe_engineering.application.objects import Identifier, ProjectId
from vibe_engineering.solver.job_catalog import TERMINAL, registrations, timestamp
from vibe_engineering.solver.job_summary import JobStatus
from vibe_engineering.workspace.job_origins import associate
from vibe_engineering.workspace.project import (
    MissingCheckpoint,
    ProjectStore,
    ResyncRequired,
)

_STAGES = {
    "job.submitted": "submitted",
    "job.started": "started",
    "job.stop_requested": "stop_requested",
    **{"job." + status: "terminal" for status in TERMINAL},
}
_ORDER = {"submitted": 0, "started": 1, "stop_requested": 2, "terminal": 3}


class BrowserQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")
    mode: Literal["jobs", "events", "timeline", "unassigned"] = "jobs"
    stage: Literal["submitted", "started", "stop_requested", "terminal"] | None = None
    catalog: Identifier | None = None
    system: Identifier | None = None
    node: Identifier | None = None
    case_id: Identifier | None = None
    status: JobStatus | None = None
    limit: int = Field(default=20, ge=1, le=100)
    cursor: str | None = Field(
        default=None, pattern=r"^[0-9a-f]{32}\.(0|[1-9][0-9]{0,8})$"
    )

    @model_validator(mode="after")
    def check(self) -> "BrowserQuery":
        if self.stage and self.mode != "timeline":
            raise ValueError("阶段筛选只适用于作业时间线")
        if self.mode == "unassigned" and (
            self.catalog or self.system or self.node or self.case_id
        ):
            raise ValueError("未关联作业没有工程对象范围")
        return self


@dataclass(frozen=True)
class _Snapshot:
    project: str
    revision: int
    filters: dict[str, Any]
    items: list[dict[str, Any]]
    expires: float


def job_browser_router(
    workspace: Path, solver: Path, *, deck: Path | None = None, gmsh: Path | None = None
) -> APIRouter:
    router = APIRouter(prefix="/api/personal")
    root = workspace.resolve()
    identity = sha256(os.fsencode(os.path.normcase(root))).hexdigest()
    store = ProjectStore(root)
    read = registrations(root, solver, deck=deck, mesh=gmsh is not None)
    snapshots: OrderedDict[str, _Snapshot] = OrderedDict()
    lock = Lock()

    def collect(project: str, q: BrowserQuery, filters: dict[str, Any]) -> _Snapshot:
        records = [
            j
            for j in read()
            if (not q.status or j.ticket["status"] == q.status)
            and (q.mode != "events" or j.event)
        ]
        revision, _, current, _ = store.snapshot()
        if current != project:
            raise ResyncRequired
        items: list[dict[str, Any]] = []
        for job, origin in associate(store, identity, project, records):
            if (origin is None) != (q.mode == "unassigned"):
                continue
            if origin and any(
                filters[k] and origin[k] != filters[k]
                for k in ("catalog", "system", "node", "case_id")
            ):
                continue
            item = {"source": job.source, "ticket": job.ticket, "origin": origin}
            if q.mode == "timeline":
                # 先按原请求关联唯一保存点，再展开已有时间证据，分页不得按票据去重。
                item["ticket"] = {
                    **job.ticket,
                    "started_at": job.started_at,
                    "finished_at": job.finished_at,
                }
                for event in job.timeline():
                    stage = _STAGES[event["kind"]]
                    if not q.stage or q.stage == stage:
                        items.append({**item, "event": event})
                continue
            if q.mode == "events":
                item["event"] = job.event
            items.append(item)

        def order(row: dict[str, Any]) -> tuple[datetime, str, int]:
            event = row.get("event")
            ticket = row["ticket"]
            if event:
                stage = _STAGES[event["kind"]]
                return timestamp(event["at"]), ticket["job_id"], _ORDER[stage]
            return timestamp(ticket["submitted_at"]), ticket["job_id"], 0

        items.sort(key=order, reverse=True)
        return _Snapshot(project, revision, filters, items, time.monotonic() + 300)

    @router.get("/job-browser")
    def browse(
        request: Request,
        q: Annotated[BrowserQuery, Query()],
        workspace_id: Annotated[str, Header(alias="X-VE-Workspace")],
        project: Annotated[ProjectId, Header(alias="X-VE-Project-Id")],
    ) -> dict[str, Any]:
        if any(
            len(request.headers.getlist(k)) != 1
            for k in ("x-ve-workspace", "x-ve-project-id")
        ) or any(
            len(request.query_params.getlist(k)) != 1 for k in request.query_params
        ):
            raise HTTPException(422, "查询范围不能重复。")
        if workspace_id != identity:
            raise HTTPException(409, "工作区已切换。")
        filters = q.model_dump(exclude={"cursor"})
        try:
            if q.cursor:
                token, offset = q.cursor.split(".")
                start = int(offset)
                with lock:
                    page = snapshots.get(token)
                if (
                    not page
                    or page.project != project
                    or page.filters != filters
                    or page.expires <= time.monotonic()
                    or start >= len(page.items)
                    or start % q.limit
                ):
                    raise ResyncRequired
            else:
                start = 0
                token = secrets.token_hex(16)
                page = collect(project, q, filters)
            with store._open(expected_id=project) as current:
                if current.revision < page.revision:
                    raise ResyncRequired
            end = start + q.limit
            if end < len(page.items) and not q.cursor:
                with lock:
                    snapshots[token] = page
                    while len(snapshots) > 12:
                        snapshots.popitem(last=False)
            return {
                "project_id": project,
                "revision": page.revision,
                "mode": q.mode,
                "items": page.items[start:end],
                "previous_cursor": f"{token}.{start - q.limit}" if start else None,
                "cursor": f"{token}.{end}" if end < len(page.items) else None,
            }
        except (ResyncRequired, MissingCheckpoint) as exc:
            raise HTTPException(409, "工程或游标已变化，请刷新本机作业。") from exc
        except (
            OSError,
            ValueError,
            LookupError,
            TypeError,
            sqlite3.Error,
            OverflowError,
            RecursionError,
        ) as exc:
            raise HTTPException(409, "票据或保存点无法核验，请检查原始记录。") from exc

    return router
