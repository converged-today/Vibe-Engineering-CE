"""端盖孔壁与通用 STEP 准备共享工作区重放锁。预览不注册网格或启动求解。"""

import json
from pathlib import Path
from threading import Lock
from typing import Any

import anyio
from fastapi import APIRouter, HTTPException, Request
from starlette.requests import ClientDisconnect

from vibe_engineering.solver.contact_geometry import unique_keys
from vibe_engineering.solver.cover_replay import ReplayInput, replay
from vibe_engineering.solver.step_mesh import CancelledMesh, DamagedMesh
from vibe_engineering.solver.step_replay import ReplayInput as StepInput
from vibe_engineering.solver.step_replay import replay as replay_step
from vibe_engineering.solver.step_source import InvalidStep


async def _body(request: Request) -> ReplayInput | StepInput:
    if (
        request.query_params
        or request.headers.get("content-type", "").partition(";")[0].strip().lower()
        != "application/json"
    ):
        raise HTTPException(422, "请用 JSON 提交重放历史，不接受查询参数。")
    raw = bytearray()
    async for chunk in request.stream():
        if len(raw) + len(chunk) > 4096:
            raise HTTPException(413, "重放请求超过 4 KiB。")
        raw.extend(chunk)
    try:
        data = json.loads(raw.decode(), object_pairs_hook=unique_keys)
        if request.url.path.endswith("/step-replay"):
            return StepInput.model_validate(data)
        return ReplayInput.model_validate(data)
    except (ValueError, RecursionError) as exc:
        message = (
            "请核对网格、原件摘要和 1 至 8 个几何准备步骤的参数与单位。"
            if request.url.path.endswith("/step-replay")
            else "请核对网格标识、原件摘要和三个不同的 H01 至 H08 孔位。"
        )
        raise HTTPException(422, message) from exc


def cover_replay_router(workspace: Path, gmsh: Path) -> APIRouter:
    router = APIRouter(prefix="/api/personal")
    gmsh = gmsh.absolute()
    active = Lock()

    @router.post("/step-replay")
    @router.post("/cover-replay")
    async def run(request: Request) -> dict[str, Any]:
        if not active.acquire(blocking=False):
            raise HTTPException(429, "已有几何准备正在重放，请稍后重试。")
        try:
            try:
                with anyio.fail_after(60):
                    spec = await _body(request)
            except TimeoutError as exc:
                raise HTTPException(408, "重放请求超时。") from exc

            async def disconnected() -> bool:
                if await request.is_disconnected():
                    return True
                with anyio.move_on_after(0.005):
                    return bool((await request.receive())["type"] == "http.disconnect")
                return False

            if isinstance(spec, StepInput):
                return await replay_step(workspace, gmsh, spec, disconnected)
            return await replay(workspace, gmsh, spec, disconnected)
        except InvalidStep as exc:
            raise HTTPException(422, str(exc)) from exc
        except LookupError as exc:
            raise HTTPException(404, "本机未找到该网格版本。") from exc
        except (CancelledMesh, ClientDisconnect) as exc:
            raise HTTPException(499, "已取消重放。") from exc
        except TimeoutError as exc:
            raise HTTPException(504, "几何重放超时，已停止。") from exc
        except (DamagedMesh, ValueError) as exc:
            raise HTTPException(409, "请核对 STEP 原件、网格和几何记录摘要。") from exc
        except OSError as exc:
            raise HTTPException(503, "请检查本机 Gmsh 环境和工作区。") from exc
        finally:
            active.release()

    return router
