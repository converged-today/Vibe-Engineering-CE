"""第 08 章 AC-072。请求只含原工程身份、清单条目指纹和用户选择的原件字节。"""

import re
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from starlette.concurrency import run_in_threadpool

from vibe_engineering.api.portable import Temporary, _receive
from vibe_engineering.workspace.archive_media import MAX_ATTACHMENT, ArchiveMedia
from vibe_engineering.workspace.portable import CorruptBlob, Invalid
from vibe_engineering.workspace.project import MissingCheckpoint, ResyncRequired


@contextmanager
def _scope(request: Request, revision: int) -> Iterator[str]:
    project = request.headers.getlist("x-ve-project-id")
    workspace = request.headers.getlist("x-ve-workspace")
    if len(project) != 1 or len(workspace) != 1 or not workspace[0] or not project[0]:
        raise HTTPException(409, "请先重新打开并核对工程。")
    allowed = {"offset"} if request.method == "GET" else set()
    if (
        not 0 < revision < 2**63
        or set(request.query_params) - allowed
        or len(request.query_params.getlist("offset")) > 1
    ):
        raise HTTPException(422, "请核对工程保存点和清单。")
    try:
        yield project[0]
    except Invalid as exc:
        raise HTTPException(422, "文件内容与原件摘要或长度不符，未补回。") from exc
    except (ResyncRequired, MissingCheckpoint, CorruptBlob) as exc:
        raise HTTPException(409, "工程、保存点或原件状态已变化，请刷新清单。") from exc
    except (OSError, sqlite3.Error, ValueError, RecursionError) as exc:
        raise HTTPException(409, "无法核对工程或介质，请检查原件及备份。") from exc


def archive_media_router(workspace: Path) -> APIRouter:
    router = APIRouter(prefix="/api/personal/archive-media")
    media = ArchiveMedia(workspace)

    @router.get("/{revision}")
    def manifest(request: Request, revision: int, offset: int = 0) -> dict[str, Any]:
        with _scope(request, revision) as project:
            if not 0 <= offset < 2**31:
                raise HTTPException(422, "请核对清单位置。")
            return media.manifest(project, revision, offset)

    @router.put("/{revision}/{record}")
    async def relocate(
        request: Request, revision: int, record: str, stream: Temporary
    ) -> dict[str, Any]:
        with _scope(request, revision) as project:
            if not re.fullmatch("[0-9a-f]{64}", record):
                raise HTTPException(422, "请核对原件清单条目。")
            if request.headers.get("content-type") != "application/octet-stream":
                raise HTTPException(415, "请选择归档原件。")
            await _receive(request, stream, MAX_ATTACHMENT)
            return await run_in_threadpool(
                media.relocate, project, revision, record, stream
            )

    return router
