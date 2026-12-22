"""断点演练仅接受预置模型和本机演练尝试的标识。"""

import sqlite3
from pathlib import Path
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import ValidationError

from vibe_engineering.api.job_request import workspace_command
from vibe_engineering.solver import restart_drill as drill
from vibe_engineering.workspace.project import ResyncRequired


def restart_drill_router(workspace: Path) -> APIRouter:
    router = APIRouter(prefix="/api/personal/restart-drill")
    commands: dict[str, type[drill.History]] = {
        "history": drill.History,
        "begin": drill.Begin,
        "resume": drill.Resume,
    }

    @router.post("/{operation}")
    def handle(
        operation: str,
        request: Request,
        data: Annotated[dict[str, object], Depends(workspace_command)],
    ) -> dict[str, Any]:
        if operation not in commands:
            raise HTTPException(404, "未知演练操作。")
        projects = request.headers.getlist("x-ve-project-id")
        if (
            len(projects) != 1
            or not projects[0]
            or (operation != "history" and data.get("confirmed") is not True)
        ):
            raise HTTPException(422, "请核对原工程与确认信息。")
        try:
            cmd = commands[operation].model_validate(data)
        except ValidationError as e:
            raise HTTPException(422, "请核对演练请求和检查点标识。") from e
        try:
            return drill.control(workspace, projects[0], cmd)
        except (
            ValueError,
            IndexError,
            KeyError,
            TypeError,
            AttributeError,
            RecursionError,
            ResyncRequired,
            OSError,
            sqlite3.Error,
        ) as e:
            raise HTTPException(
                409, "演练记录、确认或运行环境无法核实，请刷新原工程，切勿重复执行。"
            ) from e

    return router
