"""工程事件的只读增量与显式登记。浏览器不提供任何执行证据或命令行参数。"""

from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request

from vibe_engineering.api.personal import _body, _storage
from vibe_engineering.application.objects import ProjectId
from vibe_engineering.application.session import RequestId
from vibe_engineering.application.session_activity import (
    ActivityQuery,
    ActivityService,
    SyncCommand,
)
from vibe_engineering.workspace.project_activity import Row
from vibe_engineering.workspace.project_events import ResyncRequired
from vibe_engineering.workspace.project_state import decode

_Project = Annotated[ProjectId, Header(alias="X-VE-Project-Id")]
_Workspace = Annotated[str, Header(alias="X-VE-Workspace")]
_Key = Annotated[RequestId, Header(alias="Idempotency-Key")]
_Body = Annotated[bytearray, Depends(_body)]


def project_events_router(
    workspace: Path,
    *,
    solver: Path | None = None,
    deck: Path | None = None,
    gmsh: Path | None = None,
) -> APIRouter:
    router = APIRouter(prefix="/api/personal/project-events")
    service = ActivityService(workspace, solver, deck, gmsh)

    @contextmanager
    def scope(request: Request, workspace_id: str) -> Iterator[None]:
        headers = ["x-ve-project-id", "x-ve-workspace"]
        if request.method == "POST":
            headers += ["idempotency-key", "content-type"]
            if request.query_params:
                raise HTTPException(422, "命令不接受查询参数。")
        if any(len(request.headers.getlist(h)) != 1 for h in headers) or any(
            len(request.query_params.getlist(k)) != 1 for k in request.query_params
        ):
            raise HTTPException(422, "请勿重复指定查询范围。")
        with _storage():
            if workspace_id != service.workspace or not service.store._exists():
                raise ResyncRequired
            try:
                yield
            except (LookupError, TypeError, OverflowError) as exc:
                raise HTTPException(503, "工程事件无法核验。") from exc

    @router.get("")
    def query(
        request: Request,
        workspace_id: _Workspace,
        project: _Project,
        q: Annotated[ActivityQuery, Query()],
    ) -> Row:
        with scope(request, workspace_id):
            return service.page(project, q)

    @router.post("/validate")
    @router.post("/sync")
    def submit(
        request: Request,
        workspace_id: _Workspace,
        project: _Project,
        key: _Key,
        data: _Body,
    ) -> Row:
        with scope(request, workspace_id):
            try:
                command = SyncCommand.model_validate(decode(data))
            except (ValueError, RecursionError) as exc:
                raise HTTPException(422, "请核对登记命令和基准保存点。") from exc
            return service.sync(
                project, key, command, preview=request.url.path.endswith("/validate")
            )

    return router
