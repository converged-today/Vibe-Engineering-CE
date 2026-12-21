"""在已登记网格的原件副本上偏移平面。预览不注册网格或启动求解。"""

import json
from pathlib import Path
from threading import Lock
from typing import Any

import anyio
from fastapi import APIRouter, HTTPException, Request
from starlette.requests import ClientDisconnect

from vibe_engineering.solver.contact_geometry import unique_keys
from vibe_engineering.solver.step_edit import EditInput, replay
from vibe_engineering.solver.step_mesh import CancelledMesh, DamagedMesh
from vibe_engineering.solver.step_source import InvalidStep


async def _body(request: Request) -> EditInput:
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
        return EditInput.model_validate(data)
    except (ValueError, RecursionError, OverflowError) as exc:
        raise HTTPException(
            422,
            "请核对网格与原件、拓扑摘要和 1 至 8 个移面步骤。面号须为正整数，偏移绝对值为 0.0001 至 1,000,000 mm。",
        ) from exc


def step_edit_router(workspace: Path, gmsh: Path) -> APIRouter:
    router = APIRouter(prefix="/api/personal")
    gmsh = gmsh.absolute()
    active = Lock()

    @router.post("/step-edit")
    async def run(request: Request) -> dict[str, Any]:
        if not active.acquire(blocking=False):
            raise HTTPException(429, "已有 STEP 直接编辑正在重放，请稍后重试。")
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
            raise HTTPException(
                409, "缺少有效证据，请核对 STEP 原件、网格、面拓扑和版本摘要。"
            ) from exc
        except OSError as exc:
            raise HTTPException(503, "请检查本机 Gmsh 环境和工作区。") from exc
        finally:
            active.release()

    return router
