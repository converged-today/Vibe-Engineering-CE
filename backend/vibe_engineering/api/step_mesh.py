"""本机 STEP 实体网格。仅接收原始字节和尺寸参数，不启动求解。"""

import re
import sqlite3
from hashlib import sha256
from pathlib import Path
from threading import Lock
from typing import Annotated, Any

import anyio
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import ValidationError
from starlette.requests import ClientDisconnect
from starlette.responses import JSONResponse

from vibe_engineering.api.job_request import workspace_command
from vibe_engineering.application.mesh_plans import MeshPlans
from vibe_engineering.solver import mesh_plans
from vibe_engineering.solver.scheduler import LocalScheduler
from vibe_engineering.solver.step_mesh import (
    REFINED,
    CancelledMesh,
    DamagedMesh,
    MeshSummary,
    RejectedMesh,
    check_gmsh,
    create_mesh,
    mesh_root,
    read_mesh,
    read_topology,
)
from vibe_engineering.solver.step_source import MAX_STEP, InvalidStep
from vibe_engineering.workspace.portable import CorruptBlob, MissingBlob
from vibe_engineering.workspace.project import ResyncRequired

__all__ = ["check_gmsh", "step_mesh_router"]


def _settings(request: Request) -> tuple[float, int, int]:
    query = request.query_params
    if len(query.multi_items()) != len(query) or set(query) - {
        "size_mm",
        "order",
        "fineness",
        "profile",
    }:
        raise HTTPException(422, "仅允许 size_mm、order、fineness 和 profile 各一次。")
    size = query.get("size_mm", "0")
    order = query.get("order", "1")
    fineness = query.get("fineness", "5")
    if (
        len(size) > 32
        or not re.fullmatch(
            r"(?:[0-9]+\.?[0-9]*|\.[0-9]+)(?:[eE][+-]?[0-9]{1,3})?", size
        )
        or not 0 <= float(size) <= 1e9
        or (float(size) == 0 and re.search("[1-9]", re.split("[eE]", size)[0]))
        or order not in ("1", "2")
        or not re.fullmatch("10|[1-9]", fineness)
    ):
        raise HTTPException(
            422, "尺寸须为 0（自动）或正数，阶次为 1 或 2，精细度为 1 至 10。"
        )
    if "profile" in query and (
        query["profile"] not in REFINED or order != "1" or float(size) <= 0
    ):
        raise HTTPException(422, "局部加密须选用已支持的算法、手动正边长和一次四面体。")
    return float(size), int(order), int(fineness)


async def _upload(request: Request) -> bytes:
    source = bytearray()
    async for chunk in request.stream():
        if len(source) + len(chunk) > MAX_STEP:
            raise HTTPException(413, "STEP 超过 8 MiB。")
        source.extend(chunk)
    return bytes(source)


def step_mesh_router(
    workspace: Path, gmsh: Path, *, scheduler: LocalScheduler | None = None
) -> APIRouter:
    router = APIRouter(prefix="/api/personal/step-mesh")
    root = mesh_root(workspace)
    gmsh = gmsh.absolute()
    active = Lock()
    if scheduler is not None:
        plans = MeshPlans(workspace, gmsh, scheduler, active)
        commands: dict[str, type[mesh_plans.History]] = {
            "preview": mesh_plans.Preview,
            "submit": mesh_plans.Confirm,
            "read": mesh_plans.Read,
            "history": mesh_plans.History,
            "cancel": mesh_plans.Cancel,
            "retry": mesh_plans.Retry,
        }

        @router.post("/plans/{operation}")
        def plan(
            operation: str,
            request: Request,
            data: Annotated[dict[str, object], Depends(workspace_command)],
        ) -> dict[str, Any]:
            projects = request.headers.getlist("x-ve-project-id")
            if operation not in commands:
                raise HTTPException(404, "未知准备操作。")
            if (
                len(projects) != 1
                or not projects[0]
                or ("confirmed" in data and data["confirmed"] is not True)
            ):
                raise HTTPException(422, "请核对工程标识与明确确认。")
            try:
                command = commands[operation].model_validate(data)
            except ValidationError as exc:
                raise HTTPException(422, "请核对准备要求、尺寸和请求号。") from exc
            try:
                return plans.control(projects[0], command)
            except (
                KeyError,
                IndexError,
                TypeError,
                AttributeError,
                ResyncRequired,
                ValidationError,
                MissingBlob,
                CorruptBlob,
                DamagedMesh,
            ) as exc:
                raise HTTPException(
                    409, "请核对原工程、网格版本与 STEP 原件。"
                ) from exc
            except LookupError as exc:
                raise HTTPException(404, "未找到网格计划或网格资料。") from exc
            except ValueError as exc:
                raise HTTPException(409, str(exc)) from exc
            except (OSError, sqlite3.Error) as exc:
                raise HTTPException(503, "请检查 Gmsh 环境与网格准备记录。") from exc

    @router.post("", response_model=MeshSummary)
    async def generate(request: Request) -> MeshSummary | JSONResponse:
        size, order, fineness = _settings(request)
        if not active.acquire(blocking=False):
            raise HTTPException(429, "已有网格正在生成，请稍后重试。")
        try:
            try:
                with anyio.fail_after(60):
                    source = await _upload(request)
            except TimeoutError as exc:
                raise HTTPException(408, "STEP 上传超时。") from exc

            async def disconnected() -> bool:
                if await request.is_disconnected():
                    return True
                # local_only 中间件在 receive 前有异步切换，立即取消式探测可能遗漏断连。
                # 请求体已读完，此时下一条 ASGI 消息只可能是断连。
                with anyio.move_on_after(0.005):
                    return bool((await request.receive())["type"] == "http.disconnect")
                return False

            return await create_mesh(
                root,
                gmsh,
                source,
                size,
                order,
                fineness,
                disconnected,
                profile=request.query_params.get("profile"),
            )
        except RejectedMesh as exc:
            if request.headers.get("x-ve-mesh-quality") != "1":
                raise HTTPException(422, str(exc)) from exc
            detail = str(exc)
            diagnostic = {
                **exc.report,
                "status": "rejected",
                "reason": detail,
                "input_sha256": sha256(source).hexdigest(),
                "mesh_id": None,
                "mesh_sha256": None,
                "topology_sha256": None,
                "settings": {
                    "size_mm": size,
                    "order": order,
                    "fineness": fineness,
                    "profile": request.query_params.get("profile"),
                },
            }
            return await anyio.to_thread.run_sync(
                JSONResponse, {"detail": detail, "quality": diagnostic}, 422
            )
        except InvalidStep as exc:
            raise HTTPException(422, str(exc)) from exc
        except (CancelledMesh, ClientDisconnect) as exc:
            raise HTTPException(499, "已取消网格生成。") from exc
        except TimeoutError as exc:
            raise HTTPException(
                504, "Gmsh 超时，已终止生成。请简化几何或增大网格尺寸。"
            ) from exc
        except DamagedMesh as exc:
            raise HTTPException(409, "网格文件或摘要异常，未覆盖原记录。") from exc
        except (OSError, ValueError) as exc:
            raise HTTPException(503, "请核对本机 Gmsh 环境和工作区。") from exc
        finally:
            active.release()

    def download(mesh_id: str, request: Request, *, topology: bool) -> Response:
        if request.query_params:
            raise HTTPException(422, "下载网格不接受查询参数。")
        try:
            if topology:
                return Response(
                    read_topology(root, mesh_id), media_type="application/json"
                )
            _, data = read_mesh(root, mesh_id)
        except LookupError as exc:
            raise HTTPException(404, "未找到对应网格或面拓扑。") from exc
        except DamagedMesh as exc:
            raise HTTPException(409, "原件、网格、面拓扑或摘要缺失或已变更。") from exc
        except OSError as exc:
            raise HTTPException(503, "无法读取网格，请检查本机工作区。") from exc
        return Response(
            data,
            media_type="text/plain",
            headers={"Content-Disposition": 'attachment; filename="mesh.inp"'},
        )

    @router.get("/{mesh_id}/mesh.inp")
    def mesh_file(mesh_id: str, request: Request) -> Response:
        return download(mesh_id, request, topology=False)

    @router.get("/{mesh_id}/topology.json")
    def topology_file(mesh_id: str, request: Request) -> Response:
        return download(mesh_id, request, topology=True)

    return router
