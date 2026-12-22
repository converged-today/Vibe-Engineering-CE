"""本机模拟适配器，无工具入口或执行权限。"""

import sqlite3
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from starlette.concurrency import run_in_threadpool

from vibe_engineering.application.analysis_trials import (
    IDENTITY,
    AnalysisTrials,
    Changed,
)
from vibe_engineering.workspace.project_state import decode

_FIELDS = {
    "preflight": {"params"},
    "freeze": {"params", "input_sha256"},
    "submit": {"freeze_id", "input_sha256", "request_id", "confirmed"},
    "history": set(),
    "extract": IDENTITY,
}


def trials_router(workspace: Path) -> APIRouter:
    router = APIRouter(prefix="/api/personal/analysis-trials")
    service = AnalysisTrials(workspace)

    @router.post("/{op}")
    async def invoke(request: Request, op: str) -> dict[str, Any]:
        if op not in _FIELDS:
            raise HTTPException(404, "不支持的模拟操作。")
        project = request.headers.get("x-ve-project-id")
        if not project or not request.headers.get("x-ve-workspace"):
            raise HTTPException(409, "请先保存并确认本机工作区。")
        raw = bytearray()
        async for block in request.stream():
            if len(raw) + len(block) > 128 * 1024:
                raise HTTPException(413, "模拟输入超出限制。")
            raw.extend(block)
        try:
            obj = decode(raw)
            if not isinstance(obj, dict):
                raise TypeError
            if "group_id" in obj and (
                not isinstance(obj["group_id"], str)
                or not 1 <= len(obj["group_id"]) <= 256
            ):
                raise ValueError
            if obj.keys() - {"group_id"} != _FIELDS[op] | {"revision", "scope"}:
                raise ValueError
        except (ValueError, TypeError, RecursionError) as exc:
            raise HTTPException(422, "请检查 JSON、字段或重复键。") from exc
        try:
            result = await run_in_threadpool(service.execute, op, project, obj)
        except Changed as exc:
            raise HTTPException(409, str(exc)) from exc
        except KeyError as exc:
            raise HTTPException(404, "对应模拟票据或冻结记录不存在。") from exc
        except (OSError, sqlite3.Error) as exc:
            raise HTTPException(409, "无法核验工程或模拟归档，请检查原件。") from exc
        except (ValueError, RecursionError, ArithmeticError, TypeError) as exc:
            raise HTTPException(
                422, str(exc) if type(exc) is ValueError else "模拟输入无效。"
            ) from exc
        return {"source": "simulation", "adoptable": False, **result}

    return router
