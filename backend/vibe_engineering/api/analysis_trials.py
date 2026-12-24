"""独立模拟与本机实算使用不同路由、归档和执行权限。"""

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
from vibe_engineering.application.validation_runs import ValidationRuns
from vibe_engineering.workspace.project_state import decode

_FIELDS = {
    "preflight": {"params"},
    "freeze": {"params", "input_sha256"},
    "submit": {"freeze_id", "input_sha256", "request_id", "confirmed"},
    "history": set(),
    "extract": IDENTITY,
}


def trials_router(workspace: Path, runs: ValidationRuns | None = None) -> APIRouter:
    route = "validation-runs" if runs else "analysis-trials"
    source = "validation" if runs else "simulation"
    router = APIRouter(prefix="/api/personal/" + route)
    service = runs or AnalysisTrials(workspace)
    fields = {**_FIELDS, "sources": set(), "cancel": IDENTITY} if runs else _FIELDS

    @router.post("/{op}")
    async def invoke(request: Request, op: str) -> dict[str, Any]:
        if op not in fields:
            raise HTTPException(404, "不支持的算例操作。")
        project = request.headers.get("x-ve-project-id")
        if not project or not request.headers.get("x-ve-workspace"):
            raise HTTPException(409, "请先保存并确认本机工作区。")
        raw = bytearray()
        async for block in request.stream():
            if len(raw) + len(block) > 128 * 1024:
                raise HTTPException(413, "算例输入超出限制。")
            raw.extend(block)
        try:
            obj = decode(raw)
            if not isinstance(obj, dict):
                raise TypeError
            if "group_id" in obj and (
                runs is not None or not isinstance(obj["group_id"], str)
                or not 1 <= len(obj["group_id"]) <= 256
            ):
                raise ValueError
            if obj.keys() - {"group_id"} != fields[op] | {"revision", "scope"}:
                raise ValueError
            if runs and any(
                not isinstance(obj[k], str) and not (op == "cancel" and obj[k] is None)
                for k in IDENTITY & obj.keys()
            ):
                raise ValueError
        except (ValueError, TypeError, RecursionError) as exc:
            raise HTTPException(422, "请检查 JSON、字段或重复键。") from exc
        try:
            result = await run_in_threadpool(service.execute, op, project, obj)
        except Changed as exc:
            raise HTTPException(409, str(exc)) from exc
        except KeyError as exc:
            raise HTTPException(404, "对应算例票据或冻结记录不存在。") from exc
        except (OSError, sqlite3.Error) as exc:
            raise HTTPException(409, "无法核验工程或算例归档，请检查原件。") from exc
        except (ValueError, RecursionError, ArithmeticError, TypeError) as exc:
            raise HTTPException(
                422, str(exc) if type(exc) is ValueError and str(exc) else "算例输入或原件无效。"
            ) from exc
        return {**result, "source": source, "adoptable": False}

    return router
