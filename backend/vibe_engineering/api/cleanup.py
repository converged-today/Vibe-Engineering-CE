"""第 08 章 AC-072。两步清理未登记的会话文件，浏览器不能指定文件或目录。"""

import re
import sqlite3
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from starlette.concurrency import run_in_threadpool

from vibe_engineering.workspace.cleanup import Cleanup
from vibe_engineering.workspace.project import ProjectStore, ResyncRequired
from vibe_engineering.workspace.project_state import decode


def cleanup_router(workspace: Path) -> APIRouter:
    router = APIRouter(prefix="/api/personal/cleanup")
    cleanup = Cleanup(ProjectStore(workspace))

    @router.post("/{operation}")
    async def invoke(operation: str, request: Request) -> dict[str, Any]:
        if operation not in ("preview", "confirm"):
            raise HTTPException(404, "没有该清理操作。")
        project = request.headers.get("x-ve-project-id")
        if not project or not request.headers.get("x-ve-workspace"):
            raise HTTPException(409, "请先保存并核对当前工程。")
        raw = bytearray()
        async for block in request.stream():
            if len(raw) + len(block) > 1024:
                raise HTTPException(413, "清理请求超出大小限制。")
            raw.extend(block)
        try:
            obj = decode(raw)
            if not isinstance(obj, dict) or not obj:
                raise ValueError
            if operation == "preview":
                if (
                    obj.keys() != {"revision"}
                    or type(obj["revision"]) is not int
                    or not 0 < obj["revision"] < 2**63
                ):
                    raise ValueError
                return await run_in_threadpool(
                    cleanup.preview, project, obj["revision"]
                )
            if (
                obj.keys() != {"preview_id", "confirmed"}
                or obj["confirmed"] is not True
                or not isinstance(obj["preview_id"], str)
                or not re.fullmatch(r"cleanup-[a-f0-9]{32}", obj["preview_id"])
            ):
                raise ValueError
            return await run_in_threadpool(cleanup.confirm, project, obj["preview_id"])
        except (ValueError, RecursionError) as exc:
            raise HTTPException(422, "请核对清理预览及确认信息。") from exc
        except ResyncRequired as exc:
            raise HTTPException(409, "工程已变化或预览已失效，请重新预览。") from exc
        except (OSError, sqlite3.Error) as exc:
            raise HTTPException(
                409, "无法核对工程历史或文件，请检查工作区并重新预览。"
            ) from exc

    return router
