"""力学模块共用受限请求与票据协议。每个路由只绑定一种计算模块。"""

from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import ValidationError

from vibe_engineering.api.solver_access import solver_access
from vibe_engineering.solver.contact_geometry import MeshRef
from vibe_engineering.solver.convergence import Selection, compare
from vibe_engineering.solver.job_summary import JobSummary
from vibe_engineering.solver.mechanics_jobs import (
    VALIDATABLE,
    Conflict,
    Kind,
    MechanicsQueue,
    Ticket,
)
from vibe_engineering.solver.model_input import InvalidModel
from vibe_engineering.solver.scheduler import LocalScheduler
from vibe_engineering.solver.step_mesh import DamagedMesh

from .contact import contact_json
from .tickets import (
    _no_query,
    _request_id,
    register_cancel,
    register_log_pages,
    register_mesh_extraction,
    register_stop,
)


async def _body(request: Request) -> dict[str, object]:
    return await contact_json(request, 65536)


@contextmanager
def _storage() -> Iterator[None]:
    try:
        yield
    except InvalidModel as exc:
        raise HTTPException(422, str(exc)) from exc
    except ValidationError as exc:
        errors = exc.errors(include_input=False)
        if any(e["type"] == "extra_forbidden" for e in errors):
            raise HTTPException(422, "不接受额外字段、文件路径或求解命令。") from exc
        field = errors[0]["loc"]
        key = str(field[0]) if field else ""
        messages = {
            "mesh_id": "请重新选择本机网格版本。",
            "candidate_sha256": "请重新检测候选。",
            "confirmed": "请明确确认候选与工况。",
            "pairs": "请逐对复核主从面并确认。",
            "mu": "请核对库仑摩擦系数。",
            "t_penalty_n_mm3": "请核对切向罚系数与单位。",
            "compression_mm": "压紧量须为正，请核对单位。",
            "tangential_mm": "请核对切向位移和方向。",
            "mode": "请选择力或位移控制。",
            "vector": "请按全局 XYZ 提供三个有限数值，力用 N，位移用 mm。",
            "support_face": "请核对当前网格的支承面编号。",
            "support_faces": "请核对静力固定支承面编号，不能重复。",
            "load_face": "请核对当前网格的加载面编号。",
            "loads": "请核对静力载荷面与合力（N）或压力（MPa）。",
            "force_n": "请核对合力，单位为 N。",
            "connectors": "请核对连接器的类型、网格版本、选区与生效字段。",
            "materials": "请核对各实体的材料、密度、单位和温度曲线。",
            "temperature_c": "材料取值温度应在所有曲线的有效温度范围内。",
            "gravity": "请核对重力加速度（m/s²）和非零全局方向。",
            "job_ids": "请选择本次作业或三次不同的网格运行。",
        }
        if key == "pairs" and len(field) > 1 and isinstance(field[1], int):
            reason = messages.get(str(field[-1]), messages["pairs"])
            raise HTTPException(422, f"第 {field[1] + 1} 对主从面。{reason}") from exc
        if key == "connectors" and len(field) > 1 and isinstance(field[1], int):
            raise HTTPException(
                422, f"第 {field[1] + 1} 个连接器。{messages[key]}"
            ) from exc
        if key == "materials" and len(field) > 1 and isinstance(field[1], int):
            where = f"第 {field[1] + 1} 项材料。"
            if len(field) > 3 and field[2] == "curve" and isinstance(field[3], int):
                where += f"温度曲线第 {field[3] + 1} 行。"
            raise HTTPException(422, where + messages[key]) from exc
        if key == "loads" and len(field) > 1 and isinstance(field[1], int):
            raise HTTPException(
                422, f"第 {field[1] + 1} 组载荷。{messages[key]}"
            ) from exc
        raise HTTPException(
            422, messages.get(key, "请核对工况参数、材料与单位。")
        ) from exc
    except LookupError as exc:
        raise HTTPException(404, "未找到本机网格、冻结模型或作业。") from exc
    except Conflict as exc:
        raise HTTPException(409, str(exc)) from exc
    except (DamagedMesh, ValueError) as exc:
        raise HTTPException(409, "网格、拓扑或作业记录缺失或变更。") from exc
    except OSError as exc:
        raise HTTPException(503, "无法读取本机工作区。") from exc


def mechanics_router(
    workspace: Path,
    solver: Path,
    kind: Kind,
    *,
    scheduler: LocalScheduler | None = None,
) -> APIRouter:
    router = APIRouter(
        prefix=f"/api/personal/{kind}", dependencies=[Depends(_no_query)]
    )
    queue = MechanicsQueue(workspace, solver, kind)
    queue.scheduler = scheduler
    register_cancel(router, "/jobs", queue.cancel, Ticket)
    register_mesh_extraction(router, queue.reextract, Ticket)

    async def settings_body(request: Request) -> dict[str, object]:
        # 连接器和逐体材料可包含多条曲线、显示单位等，沿用连接器接口的上限。
        return await contact_json(
            request, 1024**2 if kind in ("joint", "clamp", "statics") else 65536
        )

    @router.post("/candidates")
    def candidates(
        data: Annotated[dict[str, object], Depends(_body)],
    ) -> dict[str, object]:
        with _storage():
            ref = MeshRef.model_validate(data)
            return queue.detect(ref.mesh_id).model_dump(mode="json")

    if kind in VALIDATABLE:

        @router.post("/validate")
        def validate(
            data: Annotated[dict[str, object], Depends(settings_body)],
        ) -> dict[str, object]:
            with _storage():
                return queue.validate(data)

    @router.post("/preflight")
    def preflight(
        data: Annotated[dict[str, object], Depends(settings_body)],
    ) -> dict[str, object]:
        with _storage():
            return queue.freeze(data).model_dump(mode="json")

    @router.get("/models/{model_id}")
    def frozen(model_id: str) -> dict[str, object]:
        with _storage():
            return queue.model(model_id).model_dump(mode="json")

    @router.post("/models/{model_id}/jobs")
    def submit(
        request: Request,
        model_id: str,
        request_id: Annotated[str, Depends(_request_id)],
    ) -> Ticket:
        with _storage():
            return queue.submit(
                model_id, request_id, admission=solver_access(workspace, request)
            )

    @router.get("/job-summaries")
    def job_summaries() -> dict[str, list[JobSummary]]:
        with _storage():
            return {"jobs": queue.summaries()}

    @router.get("/jobs")
    def jobs() -> dict[str, list[Ticket]]:
        with _storage():
            return {"jobs": queue.read()}

    @router.get("/jobs/{job_id}")
    def get_job(job_id: str) -> Ticket:
        with _storage():
            matches = queue.read(job_id)
        if not matches:
            raise HTTPException(404, "未找到本机作业。")
        ticket = matches[0]
        queue.stops.describe(ticket)
        return ticket

    register_log_pages(router, "/jobs", queue.archived_log, get_job, queue.stops)
    register_stop(router, "/jobs", get_job, queue.stops, Ticket)

    @router.get("/jobs/{job_id}/log")
    def log(job_id: str) -> dict[str, str]:
        with _storage():
            return queue.log(job_id)

    if kind in ("gap", "clamp"):

        @router.post("/convergence")
        def convergence(
            data: Annotated[dict[str, object], Depends(_body)],
        ) -> dict[str, object]:
            with _storage():
                return compare(queue, Selection.model_validate(data))

    if kind == "statics":

        @router.get("/jobs/{job_id}/field")
        def field(job_id: str) -> dict[str, object]:
            with _storage():
                return queue.field(job_id)

    return router
