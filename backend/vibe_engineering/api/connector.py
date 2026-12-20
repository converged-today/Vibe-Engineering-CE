"""连接器设置复核接口，无作业和求解器入口。"""

import json
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import ValidationError

from vibe_engineering.solver import connector
from vibe_engineering.solver.contact_geometry import MeshRef, unique_keys
from vibe_engineering.solver.model_input import InvalidModel
from vibe_engineering.solver.step_mesh import DamagedMesh

from .tickets import _no_query


async def _body(request: Request) -> dict[str, object]:
    if (
        request.headers.get("content-type", "").partition(";")[0].strip().lower()
        != "application/json"
    ):
        raise HTTPException(422, "请以 JSON 提交连接器设置。")
    raw = bytearray()
    async for chunk in request.stream():
        if len(raw) + len(chunk) > 1024**2:
            raise HTTPException(413, "连接器设置超过 1 MiB。")
        raw.extend(chunk)
    try:
        data = json.loads(raw.decode("utf-8"), object_pairs_hook=unique_keys)
        if isinstance(data, dict):
            return data
    except (ValueError, RecursionError):
        pass
    raise HTTPException(422, "连接器参数无效，禁止重复字段。")


type Body = Annotated[dict[str, object], Depends(_body)]


@contextmanager
def _check() -> Iterator[None]:
    try:
        yield
    except InvalidModel as exc:
        raise HTTPException(422, str(exc)) from exc
    except ValidationError as exc:
        error = exc.errors(include_input=False)[0]
        loc = error["loc"]
        key = loc[-1] if loc else ""
        labels = {
            "diameter": "杆径（m）",
            "young": "弹性模量（Pa）",
            "density": "密度（kg/m³）",
            "force": "预紧力（N）",
            "torsion": "扭转刚度（N·m/rad）",
            "stiffness": "轴向刚度（N/m）",
        }
        detail = "请核对网格版本、连接器字段和单位。"
        if error["type"] == "value_error":
            detail = str(error["ctx"]["error"])
        elif error["type"] == "extra_forbidden":
            detail = "连接器不接受额外字段、路径或命令。"
        elif key in labels:
            detail = f"{labels[key]}须为正数。"
        elif key == "poisson":
            detail = "泊松比须大于 −1 且小于 0.5。"
        elif key in ("faces", "head", "nut", "thread"):
            detail = "请先选取所需的 CAD 面或端部圆边。"
        raise HTTPException(422, detail) from exc
    except LookupError as exc:
        raise HTTPException(
            404, "未找到原网格或面拓扑，请在本机按相同设置重新生成。"
        ) from exc
    except (DamagedMesh, ValueError, ArithmeticError, RecursionError) as exc:
        raise HTTPException(409, "原件、网格或拓扑缺失或变更，请重新生成。") from exc
    except OSError as exc:
        raise HTTPException(503, "无法读取连接器网格，请检查本机工作区。") from exc


def connector_router(workspace: Path) -> APIRouter:
    router = APIRouter(
        prefix="/api/personal/connectors", dependencies=[Depends(_no_query)]
    )

    @router.post("/candidates")
    def candidates(data: Body) -> dict[str, object]:
        with _check():
            return connector.candidates(workspace, MeshRef.model_validate(data).mesh_id)

    @router.post("/validate")
    def validate(data: Body) -> dict[str, object]:
        with _check():
            return connector.validate(
                workspace, connector.ConnectorSet.model_validate(data)
            )

    return router
