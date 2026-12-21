"""双块压紧。候选、明确确认后预检、运行三个独立操作。"""

import json
from collections.abc import Iterator
from contextlib import contextmanager
from hashlib import sha256
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import ValidationError

from vibe_engineering.solver import r05
from vibe_engineering.solver.contact import Conditions, Frozen
from vibe_engineering.solver.contact_geometry import (
    Candidate,
    MeshRef,
    read_stack,
    unique_keys,
)
from vibe_engineering.solver.contact_jobs import Conflict, ContactQueue, Ticket
from vibe_engineering.solver.job_summary import JobSummary
from vibe_engineering.solver.model_input import InvalidModel
from vibe_engineering.solver.scheduler import LocalScheduler
from vibe_engineering.solver.step_mesh import DamagedMesh

from .tickets import _no_query, _request_id, register_cancel

_FIELDS = {
    "mesh_id": "需要本机网格版本号，请重新选择网格。",
    "candidate_sha256": "缺少有效的配对摘要，请重新检测。",
    "master_face": "主面须为有效面号。",
    "slave_face": "从面须为有效面号。",
    "support_face": "支承须指定下块底面。",
    "load_face": "合力须指定上块顶面。",
    "confirmed": "请明确确认接触配对与工况。",
    "guide": "仅支持两体 X 最小面约束 Ux、Y 最小面约束 Uy。",
    "young_mpa": "两体共用的弹性模量须在 100 至 1000000 MPa 之间。",
    "poisson": "泊松比须在 0 至 0.45 之间。",
    "force_n": "请用正数指定沿 −Z 方向的压紧合力大小（N）。",
}


async def _body(request: Request) -> dict[str, object]:
    return await contact_json(request, 4096)


async def contact_json(request: Request, limit: int) -> dict[str, object]:
    if (
        request.headers.get("content-type", "").partition(";")[0].strip().lower()
        != "application/json"
    ):
        raise HTTPException(422, "请以 JSON 提交接触参数。")
    raw = bytearray()
    async for chunk in request.stream():
        if len(raw) + len(chunk) > limit:
            raise HTTPException(413, "接触请求过大。")
        raw.extend(chunk)
    try:
        data = json.loads(raw.decode("utf-8"), object_pairs_hook=unique_keys)
        if isinstance(data, dict):
            return data
    except (ValueError, RecursionError):
        pass
    raise HTTPException(422, "接触参数无效，禁止重复字段。")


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
        key = str(errors[0]["loc"][0]) if errors[0]["loc"] else ""
        raise HTTPException(422, _FIELDS.get(key, "请核对接触参数与单位。")) from exc
    except LookupError as exc:
        raise HTTPException(404, "未找到网格或冻结的接触模型。") from exc
    except Conflict as exc:
        raise HTTPException(409, str(exc)) from exc
    except (DamagedMesh, ValueError) as exc:
        raise HTTPException(409, "网格、拓扑或接触作业记录缺失或变更。") from exc
    except OSError as exc:
        raise HTTPException(503, "无法读取接触模型或作业，请检查本机工作区。") from exc


def contact_router(
    workspace: Path, solver: Path, *, scheduler: LocalScheduler | None = None
) -> APIRouter:
    router = APIRouter(
        prefix="/api/personal/contact", dependencies=[Depends(_no_query)]
    )
    queue = ContactQueue(workspace, solver)
    queue.scheduler = scheduler
    register_cancel(router, "/jobs", queue.cancel, Ticket)

    @router.post("/candidates")
    def candidates(data: Annotated[dict[str, object], Depends(_body)]) -> Candidate:
        with _storage():
            ref = MeshRef.model_validate(data)
            return read_stack(queue.meshes, ref.mesh_id)[0].candidate

    @router.post("/preflight")
    def preflight(data: Annotated[dict[str, object], Depends(_body)]) -> Frozen:
        with _storage():
            return queue.freeze(Conditions.model_validate(data))

    @router.get("/models/{model_id}")
    def frozen(model_id: str) -> Frozen:
        with _storage():
            return queue.frozen(model_id)[0]

    @router.post("/models/{model_id}/jobs")
    def submit(
        model_id: str, request_id: Annotated[str, Depends(_request_id)]
    ) -> Ticket:
        with _storage():
            return queue.submit(model_id, request_id)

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
            raise HTTPException(404, "未找到接触作业。")
        return matches[0]

    @router.get("/jobs/{job_id}/log")
    def log(job_id: str) -> dict[str, str]:
        job = get_job(job_id)
        if not job.run_id or "ccx.log" not in job.outputs_sha256:
            raise HTTPException(409, "该运行尚无可校验的日志。")
        folder = queue.root / job.job_id
        try:
            r05.check_path(queue.root, directory=True)
            r05.check_path(folder, directory=True)
            r05.check_path(folder / "run", directory=True)
            if (
                r05.digest(folder / "run" / "started.json")
                != sha256(job.identity()).hexdigest()
            ):
                raise ValueError
            text = r05.log_tail(folder, job.outputs_sha256["ccx.log"])
        except (OSError, ValueError) as exc:
            raise HTTPException(409, "本次运行身份或日志校验失败。") from exc
        return {"job_id": job_id, "run_id": job.run_id, "text": text}

    return router
