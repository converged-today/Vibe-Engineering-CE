"""个人版工作台的本地会话。整份 JSON 仅供恢复界面，不登记运行或派发命令。"""

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, Response
from fastapi.responses import JSONResponse

from vibe_engineering.application.objects import (
    HistoryPage,
    HistoryQuery,
    ObjectsPage,
    ObjectsQuery,
    ProjectId,
)
from vibe_engineering.application.session import (
    DamagedCAD,
    EventPage,
    EventQuery,
    InvalidCommand,
    MissingReceipt,
    Receipt,
    RequestId,
    RequestIdReused,
    SessionCommand,
    SessionService,
)
from vibe_engineering.workspace.project import (
    CheckpointTooLarge,
    Conflict,
    MissingCheckpoint,
    ResyncRequired,
)
from vibe_engineering.workspace.project_files import MAX_BODY_BYTES
from vibe_engineering.workspace.project_state import InvalidPatch, ObjectConflict

__all__ = ["MAX_BODY_BYTES", "personal_router"]


async def _body(request: Request) -> bytearray:
    if (
        request.headers.get("content-type", "").partition(";")[0].lower()
        != "application/json"
    ):
        raise HTTPException(422, "请以 JSON 提交工作台会话。")
    data = bytearray()
    async for chunk in request.stream():
        if len(data) + len(chunk) > MAX_BODY_BYTES:
            raise HTTPException(413, "会话请求超过 1 MiB。")
        data.extend(chunk)
    return data


_ProjectHeader = Annotated[ProjectId | None, Header(alias="X-VE-Project-Id")]
_RequestHeader = Annotated[RequestId, Header(alias="Idempotency-Key")]
_Body = Annotated[bytearray, Depends(_body)]


@contextmanager
def _storage() -> Iterator[None]:
    try:
        yield
    except InvalidCommand as exc:
        raise HTTPException(422, "请核对会话内容、目录与各系统的基版。") from exc
    except DamagedCAD as exc:
        raise HTTPException(422, "CAD 文件缺失或已损坏，未登记本次保存。") from exc
    except MissingReceipt as exc:
        raise HTTPException(404, {"code": "RECEIPT_NOT_FOUND"}) from exc
    except RequestIdReused as exc:
        raise HTTPException(
            409, {"code": "REQUEST_ID_REUSED", "message": "该请求号已用于其他内容。"}
        ) from exc
    except ResyncRequired as exc:
        raise HTTPException(
            409,
            {
                "code": "RESYNC_REQUIRED",
                "message": "工程或游标已变更，请保留编辑后重开。",
            },
        ) from exc
    except ObjectConflict as exc:
        raise HTTPException(
            409,
            {
                "code": "VERSION_CONFLICT",
                "revision": exc.revision,
                "system_id": exc.system,
                "object_ids": exc.keys,
                "message": "节点或关联已变更，请保留本地编辑后重新加载。",
            },
        ) from exc
    except Conflict as exc:
        raise HTTPException(
            409,
            {
                "code": "VERSION_CONFLICT",
                "revision": exc.revision,
                "message": "会话已变更，请重新加载。",
            },
        ) from exc
    except MissingCheckpoint as exc:
        raise HTTPException(404, "未找到该保存点。") from exc
    except InvalidPatch as exc:
        raise HTTPException(
            422, str(exc) or "请核对项目目录、系统与节点数据。"
        ) from exc
    except CheckpointTooLarge as exc:
        raise HTTPException(413, "合并后的工作台保存点超过 16 MiB。") from exc
    except (OSError, sqlite3.Error, ValueError, RecursionError) as exc:
        raise HTTPException(
            503, "无法读写工程，请检查本地存储、保存点及备份。"
        ) from exc


def personal_router(workspace: Path) -> APIRouter:
    router = APIRouter(prefix="/api/personal")
    service = SessionService(workspace)

    def snapshot(revision: int | None = None) -> JSONResponse:
        with _storage():
            saved = service.snapshot(revision)
            headers = {}
            if saved.cursor is not None:
                headers["X-VE-Event-Cursor"] = str(saved.cursor)
            if saved.project_id:
                headers["X-VE-Project-Id"] = saved.project_id
            if saved.cad_damaged:
                headers["X-VE-CAD-Damaged"] = "1"
            return JSONResponse(
                {"revision": saved.revision, "state": saved.state}, headers=headers
            )

    @router.get("/session")
    def read_session() -> JSONResponse:
        return snapshot()

    def submit(
        response: Response,
        method: Literal["PUT", "PATCH"],
        data: bytearray,
        key: str | None,
        project: str | None,
    ) -> dict[str, int]:
        with _storage():
            command = SessionCommand.parse(method, data)
            revision, project = service.execute(command, key, project)
            if project:
                response.headers["X-VE-Project-Id"] = project
            return {"revision": revision}

    @router.patch("/session")
    def patch_session(
        response: Response,
        data: _Body,
        idempotency_key: _RequestHeader,
        project: _ProjectHeader = None,
    ) -> dict[str, int]:
        return submit(response, "PATCH", data, idempotency_key, project)

    @router.put("/session")
    def save_session(
        response: Response,
        data: _Body,
        idempotency_key: Annotated[RequestId | None, Header()] = None,
        project: _ProjectHeader = None,
    ) -> dict[str, int]:
        return submit(response, "PUT", data, idempotency_key, project)

    @router.get("/objects")
    def objects(
        query: Annotated[ObjectsQuery, Query()], project: _ProjectHeader = None
    ) -> ObjectsPage:
        with _storage():
            return service.objects(query, project)

    @router.get("/objects/history")
    def history(
        query: Annotated[HistoryQuery, Query()], project: _ProjectHeader = None
    ) -> HistoryPage:
        with _storage():
            return service.object_history(query, project)

    @router.get("/events")
    def events(
        query: Annotated[EventQuery, Query()], project: _ProjectHeader = None
    ) -> EventPage:
        with _storage():
            return service.events(query, project)

    @router.get("/session/receipt")
    def receipt(
        idempotency_key: _RequestHeader, project: _ProjectHeader = None
    ) -> Receipt:
        with _storage():
            return service.receipt(idempotency_key, project)

    @router.post("/session/receipt")
    def verify_receipt(
        data: _Body,
        idempotency_key: _RequestHeader,
        method: Annotated[Literal["PUT", "PATCH"], Header(alias="X-VE-Method")],
        project: _ProjectHeader = None,
    ) -> Receipt:
        # 只校验回执与原命令是否一致。未命中时绝不代为提交。
        with _storage():
            return service.receipt(
                idempotency_key, project, SessionCommand.parse(method, data)
            )

    @router.get("/recovery")
    def recovery() -> dict[str, object]:
        with _storage():
            return service.recovery()

    @router.get("/recovery/{revision}")
    def checkpoint(revision: int) -> JSONResponse:
        if not 0 < revision < 2**63:
            raise HTTPException(404, "未找到该保存点。")
        return snapshot(revision)

    return router
