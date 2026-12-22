"""仅在宿主明确配置本机程序和固定公开件时挂载。"""

import json
import re
import sqlite3
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from vibe_engineering.api.job_request import read_job_body, workspace_command
from vibe_engineering.api.solver_access import solver_access
from vibe_engineering.solver import job_log_export, job_stop
from vibe_engineering.solver.job_live_log import LivePage
from vibe_engineering.solver.job_log import Archive, Page
from vibe_engineering.solver.job_summary import TicketSummary
from vibe_engineering.solver.jobs import (
    CancelConflict,
    CancelRequest,
    ExtractRequest,
    Queue,
    RequestReused,
    StopRequest,
    Ticket,
)
from vibe_engineering.solver.model_extraction import MeshExtractRequest, TicketChanged
from vibe_engineering.solver.scheduler import LocalScheduler


def _no_query(request: Request) -> None:
    if request.query_params:
        raise HTTPException(422, "作业接口不接受查询参数。")


async def _request_id(request: Request) -> str:
    # 单个字段，不允许重复键、额外的文件名、命令或求解器参数。
    data = await read_job_body(request)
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


async def _cancel_request(request: Request) -> CancelRequest:
    try:
        return CancelRequest.model_validate(await workspace_command(request))
    except ValueError:
        pass
    raise HTTPException(422, "撤销仅接受票据号、请求号与输入摘要。")


def register_log_pages(
    router: APIRouter,
    path: str,
    load: Callable[[str], Archive],
    get_job: Callable[[str], job_stop.Ticket],
    controller: job_stop.Controller,
) -> None:
    def number(page: str) -> int | None:
        if not re.fullmatch(r"latest|[1-9][0-9]{0,5}", page):
            raise HTTPException(422, "请指定从 1 开始的日志页码或 latest。")
        return None if page == "latest" else int(page)

    @router.get(path + "/{job_id}/log/live/{run_id}/{page}")
    def live_page(job_id: str, run_id: str, page: str) -> LivePage:
        index = number(page)
        if not re.fullmatch(r"run-[0-9a-f]{32}", run_id):
            raise HTTPException(422, "请指定原运行号。")
        ticket = get_job(job_id)
        try:
            return controller.live_page(ticket, run_id, index)
        except LookupError as exc:
            raise HTTPException(404, "该日志页尚不存在。") from exc
        except (ValueError, OSError) as exc:
            raise HTTPException(
                409, "原进程已退出或运行日志无法核实，请刷新作业。"
            ) from exc

    @router.get(path + "/{job_id}/log/export/{run_id}/{log_sha256}")
    def export_log(job_id: str, run_id: str, log_sha256: str) -> job_log_export.Export:
        if not re.fullmatch(r"run-[0-9a-f]{32}", run_id) or not re.fullmatch(
            r"[0-9a-f]{64}", log_sha256
        ):
            raise HTTPException(422, "请指定原运行号和日志摘要。")
        try:
            return job_log_export.export(load(job_id), run_id, log_sha256)
        except LookupError as exc:
            raise HTTPException(404, "未找到本机作业。") from exc
        except (ValueError, OSError) as exc:
            raise HTTPException(409, "归档日志无法核实或超过导出上限。") from exc
        except sqlite3.Error as exc:
            raise HTTPException(503, "无法读取本机作业票据。") from exc

    @router.get(path + "/{job_id}/log/pages/{page}")
    def log_page(job_id: str, page: str) -> Page:
        index = number(page)
        try:
            return load(job_id).page(index)
        except LookupError as exc:
            raise HTTPException(404, "未找到该作业或日志页。") from exc
        except (ValueError, OSError) as exc:
            raise HTTPException(409, "运行尚未结束或原始输入、日志无法核实。") from exc
        except sqlite3.Error as exc:
            raise HTTPException(503, "无法读取本机作业票据。") from exc


def register_mesh_extraction(
    router: APIRouter,
    reextract: Callable[[str, MeshExtractRequest], BaseModel],
    ticket_type: type[BaseModel],
) -> None:
    @router.post("/jobs/{job_id}/extract", response_model=ticket_type)
    def extract_job(
        job_id: str, payload: Annotated[dict[str, object], Depends(workspace_command)]
    ) -> BaseModel:
        try:
            request = MeshExtractRequest.model_validate(payload)
        except ValueError as exc:
            raise HTTPException(
                422, "请核对原票据、运行、冻结模型、网格与失败提取号。"
            ) from exc
        try:
            return reextract(job_id, request)
        except LookupError as exc:
            raise HTTPException(404, "找不到该作业。") from exc
        except (ValueError, TicketChanged) as exc:
            raise HTTPException(
                409, "提取号、原运行或冻结输入输出无法核实，请刷新作业。"
            ) from exc
        except OSError as exc:
            raise HTTPException(
                503, "本机作业提取记录无法读写，请核对原票据。"
            ) from exc


class _ForceRequest(StopRequest):
    stop_requested_at: str = Field(min_length=1, max_length=64)
    force_token: str = Field(pattern="^force-[0-9a-f]{32}$")
    confirmed: bool


def register_stop(
    router: APIRouter,
    path: str,
    get_job: Callable[[str], job_stop.Ticket],
    controller: job_stop.Controller,
    ticket_type: type[BaseModel],
) -> None:
    def original(job_id: str, request: StopRequest) -> job_stop.Ticket:
        ticket = get_job(job_id)
        if (
            ticket.job_id != job_id
            or ticket.ticket_id != request.ticket_id
            or ticket.request_id != request.request_id
            or ticket.input_sha256 != request.input_sha256
            or ticket.run_id != request.run_id
        ):
            raise HTTPException(409, "停止请求与原运行不匹配。")
        return ticket

    @router.post(path + "/{job_id}/stop", response_model=ticket_type)
    def stop_job(
        job_id: str, payload: Annotated[dict[str, object], Depends(workspace_command)]
    ) -> job_stop.Ticket:
        try:
            request = StopRequest.model_validate(payload)
        except ValueError as exc:
            raise HTTPException(
                422, "停止仅接受票据号、请求号、运行号与输入摘要。"
            ) from exc
        ticket = original(job_id, request)
        try:
            controller.request(ticket)
        except (ValueError, OSError, sqlite3.Error) as exc:
            raise HTTPException(
                409, "无法核实本机受管进程或登记停止请求，请刷新作业。"
            ) from exc
        return get_job(job_id)

    @router.post(path + "/{job_id}/force-stop", response_model=ticket_type)
    def force_stop(
        job_id: str, payload: Annotated[dict[str, object], Depends(workspace_command)]
    ) -> job_stop.Ticket:
        try:
            request = _ForceRequest.model_validate(payload)
            if not request.confirmed:
                raise ValueError
        except ValueError as exc:
            raise HTTPException(422, "请单独确认强制终止并核对本次超时记录。") from exc
        ticket = original(job_id, request)
        if ticket.stop_requested_at != request.stop_requested_at:
            raise HTTPException(409, "停止请求与原运行不匹配。")
        try:
            controller.force(ticket, request.force_token)
        except (ValueError, OSError, sqlite3.Error) as exc:
            raise HTTPException(
                409, "正常停止尚未超时，或无法核对本次受管进程和授权。请刷新作业。"
            ) from exc
        return get_job(job_id)


def register_cancel(
    router: APIRouter,
    path: str,
    cancel: Callable[[str, CancelRequest], BaseModel],
    ticket_type: type[BaseModel],
) -> None:
    @router.post(path + "/{job_id}/cancel", response_model=ticket_type)
    def cancel_job(
        job_id: str, data: Annotated[CancelRequest, Depends(_cancel_request)]
    ) -> BaseModel:
        try:
            return cancel(job_id, data)
        except LookupError as exc:
            raise HTTPException(404, "未找到本机作业。") from exc
        except CancelConflict as exc:
            raise HTTPException(409, str(exc)) from exc
        except (ValueError, OSError, sqlite3.Error) as exc:
            raise HTTPException(409, "作业票据无法核实，请刷新作业状态。") from exc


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


def ticket_router(
    workspace: Path,
    solver: Path,
    deck: Path,
    *,
    scheduler: LocalScheduler | None = None,
) -> APIRouter:
    router = APIRouter(prefix="/api/personal", dependencies=[Depends(_no_query)])
    queue = Queue(workspace, solver, deck)
    queue.scheduler = scheduler
    register_cancel(router, "/jobs", queue.cancel, Ticket)

    @router.post("/jobs/{job_id}/extract")
    def reextract(
        job_id: str, payload: Annotated[dict[str, object], Depends(workspace_command)]
    ) -> Ticket:
        try:
            request = ExtractRequest.model_validate(payload)
        except ValueError as exc:
            raise HTTPException(
                422, "请核对原票据、请求、运行、输入和失败提取号。"
            ) from exc
        try:
            return queue.reextract(job_id, request)
        except LookupError as exc:
            raise HTTPException(404, "找不到该作业。") from exc
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc
        except (OSError, sqlite3.Error) as exc:
            raise HTTPException(503, "无法核对或更新本次提取记录。") from exc

    @router.post("/jobs")
    def submit(
        request: Request, request_id: Annotated[str, Depends(_request_id)]
    ) -> Ticket:
        with _storage():
            return queue.submit(request_id, admission=solver_access(workspace, request))

    @router.get("/job-summaries")
    def job_summaries() -> dict[str, list[TicketSummary]]:
        with _storage():
            return {"jobs": queue.summaries()}

    @router.get("/jobs")
    def jobs() -> dict[str, list[Ticket]]:
        with _storage():
            return {"jobs": queue.read()}

    @router.get("/jobs/{job_id}")
    def get_job(job_id: str) -> Ticket:
        with _storage():
            matches = queue.read(job_id=job_id)
        if not matches:
            raise HTTPException(404, "找不到该作业。")
        ticket = matches[0]
        queue.stops.describe(ticket)
        return ticket

    register_log_pages(router, "/jobs", queue.archived_log, get_job, queue.stops)
    register_stop(router, "/jobs", get_job, queue.stops, Ticket)

    @router.get("/jobs/{job_id}/log")
    def get_log(job_id: str) -> dict[str, str]:
        job = get_job(job_id)
        if job.status != "completed" or job.run_id is None:
            raise HTTPException(409, "仅可读取已通过完整性校验的成功运行日志。")
        try:
            return queue.archived_log(job_id).tail()
        except (LookupError, ValueError, OSError, sqlite3.Error) as exc:
            raise HTTPException(409, "本次求解日志缺失或摘要不符。") from exc

    return router
