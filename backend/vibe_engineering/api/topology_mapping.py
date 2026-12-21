"""本机工作区的 STEP 支承映射候选与逐位置复核。"""

import json
from pathlib import Path
from threading import Lock
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import ValidationError

from vibe_engineering.solver.contact_geometry import unique_keys
from vibe_engineering.solver.model_input import InvalidModel
from vibe_engineering.solver.step_mesh import DamagedMesh
from vibe_engineering.solver.topology_mapping import MappingInput, preflight


async def _body(request: Request) -> MappingInput:
    if (
        request.query_params
        or request.headers.get("content-type", "").partition(";")[0].strip().lower()
        != "application/json"
    ):
        raise HTTPException(422, "请以 JSON 提交映射，不接受查询参数。")
    raw = bytearray()
    async for chunk in request.stream():
        if len(raw) + len(chunk) > 1024**2:
            raise HTTPException(413, "支承映射超过 1 MiB。")
        raw.extend(chunk)
    try:
        return MappingInput.model_validate(
            json.loads(raw.decode(), object_pairs_hook=unique_keys)
        )
    except (ValueError, RecursionError) as exc:
        raise HTTPException(
            422, "请核对版本、选区与映射字段，禁止重复或额外字段。"
        ) from exc


def mapping_router(workspace: Path, gmsh: Path | None = None) -> APIRouter:
    router = APIRouter(prefix="/api/personal/topology-mapping")
    active = Lock()
    if gmsh is not None:
        gmsh = gmsh.absolute()

    @router.post("")
    def check(spec: Annotated[MappingInput, Depends(_body)]) -> dict[str, object]:
        if not active.acquire(blocking=False):
            raise HTTPException(429, "已有支承映射正在复核，请稍后重试。")
        try:
            return preflight(workspace, spec, gmsh)
        except InvalidModel as exc:
            raise HTTPException(422, str(exc)) from exc
        except LookupError as exc:
            raise HTTPException(
                404, "本机缺少网格或面拓扑，请按原设置重新生成并复核。"
            ) from exc
        except (
            DamagedMesh,
            ValidationError,
            ArithmeticError,
            ValueError,
            RecursionError,
        ) as exc:
            raise HTTPException(409, "原件、网格或面拓扑异常，已停止映射。") from exc
        except OSError as exc:
            raise HTTPException(503, "无法读取本机网格，请检查工作区。") from exc
        finally:
            active.release()

    return router
