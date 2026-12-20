"""仅在宿主明确配置本机程序和固定公开件时挂载。"""

import json
import re
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request

from vibe_engineering.solver import r05
from vibe_engineering.solver.jobs import Queue, RequestReused, Ticket


def _no_query(request: Request) -> None:
    if request.query_params:
        raise HTTPException(422, "作业接口不接受查询参数。")


async def _request_id(request: Request) -> str:
    # 单个字段，不允许重复键、额外的文件名、命令或求解器参数。
    if (
        request.headers.get("content-type", "").partition(";")[0].strip().lower()
        != "application/json"
    ):
        raise HTTPException(422, "请以 JSON 提交请求号。")
    data = bytearray()
    async for chunk in request.stream():
        if len(data) + len(chunk) > 4096:
            raise HTTPException(413, "作业请求过大。")
        data.extend(chunk)
    try:
        pairs = json.loads(data.decode("utf-8"), object_pairs_hook=tuple)
        if isinstance(pairs, tuple) and len(pairs) == 1:
            key, value = pairs[0]
            if (
                key == "request_id"
                and isinstance(value, str)
                and re.fullmatch(r"[\w][\w.:-]{0,127}", value)
            ):
                return value
    except (ValueError, RecursionError):
        pass
    raise HTTPException(422, "仅接受一个有效的字符串 request_id。")


@contextmanager
def _storage() -> Iterator[None]:
    try:
        yield
    except RequestReused as exc:
        raise HTTPException(
            409, {"code": "REQUEST_ID_REUSED", "message": str(exc)}
        ) from exc
    except ValueError as exc:
        raise HTTPException(
            409, "请核对 R05 八孔输入及 CalculiX 2.24 程序摘要。"
        ) from exc
    except (OSError, sqlite3.Error) as exc:
        raise HTTPException(503, "无法访问本机作业，请检查配置与票据存储。") from exc


def ticket_router(workspace: Path, solver: Path, deck: Path) -> APIRouter:
    router = APIRouter(prefix="/api/personal/jobs", dependencies=[Depends(_no_query)])
    queue = Queue(workspace, solver, deck)

    @router.post("")
    def submit(request_id: Annotated[str, Depends(_request_id)]) -> Ticket:
        with _storage():
            return queue.submit(request_id)

    @router.get("")
    def jobs() -> dict[str, list[Ticket]]:
        with _storage():
            return {"jobs": queue.read()}

    @router.get("/{job_id}")
    def get_job(job_id: str) -> Ticket:
        with _storage():
            matches = queue.read(job_id=job_id)
        if not matches:
            raise HTTPException(404, "找不到该作业。")
        return matches[0]

    @router.get("/{job_id}/log")
    def get_log(job_id: str) -> dict[str, str]:
        job = get_job(job_id)
        if job.status != "completed" or job.run_id is None:
            raise HTTPException(409, "仅可读取已通过完整性校验的成功运行日志。")
        try:
            text = r05.log_tail(queue.folder(job), job.outputs_sha256["ccx.log"])
        except (ValueError, OSError) as exc:
            raise HTTPException(409, "本次求解日志缺失或摘要不符。") from exc
        return {"job_id": job.job_id, "run_id": job.run_id, "text": text}

    return router
