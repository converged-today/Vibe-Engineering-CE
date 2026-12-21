"""自带单步实体 INP 的独立入口。仅宿主可配置工作区和本机求解程序。"""

import json
import re
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import ValidationError

from vibe_engineering.solver.model_input import MAX_INPUT, InvalidModel
from vibe_engineering.solver.model_jobs import FrozenModel, ModelQueue, ModelTicket
from vibe_engineering.solver.surface_support import SurfaceInput, support_deck

from .tickets import _no_query, _request_id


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


def model_router(workspace: Path, solver: Path) -> APIRouter:
    """analysis 取 frequency 或 static。两份摘要分别对应原文和实际求解输入。"""
    router = APIRouter(prefix="/api/personal", dependencies=[Depends(_no_query)])
    queue = ModelQueue(workspace, solver)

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
        model_id: str, request_id: Annotated[str, Depends(_request_id)]
    ) -> ModelTicket:
        with _storage():
            return queue.submit(model_id, request_id)

    @router.post("/surface-models")
    def freeze_surface(spec: Annotated[SurfaceInput, Depends(_surface)]) -> FrozenModel:
        with _storage():
            return queue.freeze(spec.name, support_deck(workspace, spec))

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
        return matches[0]

    return router
