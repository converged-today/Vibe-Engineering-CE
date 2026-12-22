"""自带单步实体 INP 的独立入口。仅宿主可配置工作区和本机求解程序。"""

import json
import re
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ValidationError

from vibe_engineering.api.solver_access import saved_system
from vibe_engineering.application.model_batches import BatchService
from vibe_engineering.solver import model_batches as batches
from vibe_engineering.solver import model_paths
from vibe_engineering.solver.job_summary import ModelJobSummary
from vibe_engineering.solver.model_input import MAX_INPUT, InvalidModel
from vibe_engineering.solver.model_jobs import (
    ExtractRequest,
    FrozenModel,
    ModelQueue,
    ModelTicket,
)
from vibe_engineering.solver.scheduler import LocalScheduler
from vibe_engineering.solver.surface_support import SurfaceInput, support_deck

from .job_request import workspace_command
from .tickets import (
    _no_query,
    _request_id,
    register_cancel,
    register_log_pages,
    register_stop,
)

_Payload = Annotated[dict[str, object], Depends(workspace_command)]


def _parse[T: BaseModel](schema: type[T], data: dict[str, object]) -> T:
    try:
        return schema.model_validate(data)
    except ValidationError as exc:
        raise HTTPException(422, "请核对模型、计划或原作业的身份字段。") from exc


async def _surface(request: Request) -> SurfaceInput:
    if (
        request.headers.get("content-type", "").partition(";")[0].strip().lower()
        != "application/json"
    ):
        raise HTTPException(422, "请用 JSON 提交支承。")
    raw = bytearray()
    async for chunk in request.stream():
        if len(raw) + len(chunk) > MAX_INPUT:
            raise HTTPException(413, "支承请求过大。")
        raw.extend(chunk)
    try:
        pairs = json.loads(raw.decode("utf-8"), object_pairs_hook=tuple)
        if isinstance(pairs, tuple) and len(dict(pairs)) == len(pairs):
            return SurfaceInput.model_validate(dict(pairs))
    except (ValidationError, ValueError, RecursionError):
        pass
    raise HTTPException(422, "请核对选面、材料、阶数和网格版本。")


async def _upload(request: Request) -> tuple[str, str]:
    if (
        request.headers.get("content-type", "").partition(";")[0].strip().lower()
        != "application/json"
    ):
        raise HTTPException(422, "请以 JSON 提交模型名称与 INP 原文。")
    raw = bytearray()
    async for chunk in request.stream():
        if len(raw) + len(chunk) > 2 * MAX_INPUT:
            raise HTTPException(413, "模型请求超过 4 MiB。")
        raw.extend(chunk)
    try:
        pairs = json.loads(raw.decode("utf-8"), object_pairs_hook=tuple)
        if isinstance(pairs, tuple) and len(pairs) == 2:
            data = dict(pairs)
            if set(data) == {"name", "content"}:
                name, content = data["name"], data["content"]
                if (
                    isinstance(name, str)
                    and 1 <= len(name) <= 128
                    and name.strip() not in ("", ".", "..")
                    and name.isprintable()
                    and not re.search(r'[\\/:*?"<>|]', name)
                    and isinstance(content, str)
                ):
                    if len(content.encode("utf-8")) > MAX_INPUT:
                        raise HTTPException(413, "INP 原文超过 2 MiB。")
                    return name, content
    except (ValueError, RecursionError):
        pass
    raise HTTPException(422, "仅接受 name 与 content 两个字符串，请勿提供路径。")


@contextmanager
def _storage() -> Iterator[None]:
    try:
        yield
    except InvalidModel as exc:
        raise HTTPException(422, str(exc)) from exc
    except LookupError as exc:
        raise HTTPException(404, "找不到该冻结模型。") from exc
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc
    except (OSError, sqlite3.Error) as exc:
        raise HTTPException(503, "无法核对模型或作业存储，请检查本机工作区。") from exc


class ModelReview(FrozenModel):
    ignored_materials: list[str] | None = None


def model_router(
    workspace: Path, solver: Path, *, scheduler: LocalScheduler | None = None
) -> APIRouter:
    """analysis 取 frequency 或 static。两份摘要分别对应原文和实际求解输入。"""
    router = APIRouter(prefix="/api/personal", dependencies=[Depends(_no_query)])
    queue = ModelQueue(workspace, solver)
    queue.scheduler = scheduler
    register_cancel(router, "/model-jobs", queue.cancel, ModelTicket)

    service = BatchService(workspace, queue)

    @contextmanager
    def admission(request: Request, request_id: str) -> Iterator[batches.Scope | None]:
        with saved_system(workspace, request) as saved:
            # 普通 INP 和 STEP 没有 externalSubmissions。仅分析关联请求需回查原确认。
            if saved is None or not re.fullmatch(
                r"inp\.[a-f0-9-]{36}\.[a-f0-9]{64}", request_id
            ):
                yield None
                return
            project, system_id, system = saved
            matches = [
                (node["id"], row)
                for node in system["nodes"]
                if isinstance(node.get("externalSubmissions"), list)
                for row in node["externalSubmissions"]
                if isinstance(row, dict) and row.get("request_id") == request_id
            ]
            if len(matches) != 1:
                raise ValueError("请先保存当前分析唯一的提交确认。")
            node_id, record = matches[0]
            try:
                scope = batches.Scope.model_validate(record.get("scope"))
            except ValidationError as exc:
                raise ValueError("原分析的确认信息不完整。") from exc
            if (
                scope.project_id != project
                or scope.system_id != system_id
                or scope.analysis_id != node_id
                or scope.request(request_id.split(".")[1]) != request_id
                or record.get("job_id")
                or record.get("ticket_id")
            ):
                raise ValueError("提交确认与当前工程或分析不符。")
            yield scope

    @router.post("/model-batches/{operation}")
    def batch(operation: str, request: Request, data: _Payload) -> dict[str, object]:
        projects = request.headers.getlist("x-ve-project-id")
        if len(projects) != 1 or not projects[0].strip():
            raise HTTPException(422, "请携带当前工程标识。")
        project = projects[0]
        with _storage():
            if operation == "plan":
                return service.preview(project, _parse(batches.Preview, data))
            if operation == "submit":
                return service.submit(project, _parse(batches.Confirm, data))
            if operation == "read":
                try:
                    return service.history(project, _parse(batches.Read, data))
                except LookupError as exc:
                    raise HTTPException(404, "当前系统没有登记这个批次。") from exc
            if operation == "cancel":
                return service.cancel(project, _parse(batches.Withdraw, data))
            if operation == "history":
                return service.history(project, _parse(batches.History, data))
            raise HTTPException(404, "未知批次操作。")

    @router.post("/models", response_model_exclude_none=True)
    def freeze(upload: Annotated[tuple[str, str], Depends(_upload)]) -> ModelReview:
        with _storage():
            model, ignored = queue.freeze_for_review(*upload)
            return ModelReview(
                **model.model_dump(),
                ignored_materials=list(ignored) if ignored else None,
            )

    @router.post("/models/{model_id}/jobs")
    def submit(
        request: Request,
        model_id: str,
        request_id: Annotated[str, Depends(_request_id)],
    ) -> ModelTicket:
        with _storage():
            return queue.submit(
                model_id, request_id, admission=admission(request, request_id)
            )

    @router.post("/surface-models")
    def freeze_surface(spec: Annotated[SurfaceInput, Depends(_surface)]) -> FrozenModel:
        with _storage():
            return queue.freeze(spec.name, support_deck(workspace, spec))

    @router.post("/models/{model_id}/report-plan")
    def preview(model_id: str, data: _Payload) -> model_paths.Plan:
        with _storage():
            return queue.plan_report(model_id, _parse(model_paths.PlanRequest, data))

    @router.post("/models/{model_id}/report-jobs")
    def submit_report(request: Request, model_id: str, data: _Payload) -> ModelTicket:
        command = _parse(model_paths.Submission, data)
        with _storage():
            return queue.submit(
                model_id,
                command.request_id,
                report=command,
                admission=admission(request, command.request_id),
            )

    @router.post("/model-jobs/{job_id}/cancel-target")
    def cancel_target(job_id: str, data: _Payload) -> ModelTicket:
        with _storage():
            return queue.cancel_target(job_id, _parse(model_paths.CancelTarget, data))

    @router.get("/model-jobs/{job_id}/report")
    def report(job_id: str) -> model_paths.Report:
        with _storage():
            tickets = queue.read(job_id)
            if not tickets:
                raise HTTPException(404, "找不到该模型作业。")
            return model_paths.report(tickets[0])

    @router.post("/model-jobs/{job_id}/extract")
    def extract(job_id: str, data: _Payload) -> ModelTicket:
        with _storage():
            return queue.with_targets(
                queue.reextract(job_id, _parse(ExtractRequest, data))
            )

    @router.get("/model-job-summaries")
    def job_summaries() -> dict[str, list[ModelJobSummary]]:
        with _storage():
            return {"jobs": queue.summaries()}

    @router.get("/model-jobs")
    def jobs() -> dict[str, list[ModelTicket]]:
        with _storage():
            return {"jobs": queue.read()}

    @router.get("/model-jobs/{job_id}")
    def get_job(job_id: str) -> ModelTicket:
        with _storage():
            matches = queue.read(job_id)
        if not matches:
            raise HTTPException(404, "找不到该模型作业。")
        ticket = matches[0]
        queue.stops.describe(ticket)
        return ticket

    register_log_pages(router, "/model-jobs", queue.archived_log, get_job, queue.stops)
    register_stop(router, "/model-jobs", get_job, queue.stops, ModelTicket)

    return router
