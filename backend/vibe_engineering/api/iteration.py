"""仅在启动时显式配置本机端盖工具时注册。"""

import json
import logging
import sqlite3
from pathlib import Path
from typing import Annotated, Any

from fastapi import APIRouter, Body, HTTPException, Request, Response
from fastapi.responses import JSONResponse

from vibe_engineering.api.modal import ModalArchive
from vibe_engineering.api.validation import validation_router
from vibe_engineering.cad.iteration import Iterations


def _check_query(request: Request, fields: set[str]) -> None:
    query = request.query_params
    if set(query) - fields or len(query.multi_items()) != len(query):
        raise HTTPException(422, "请提供唯一的提案编号和对应版本，勿附加其他参数。")


def iteration_router(workspace: Path, base: Path, archive: ModalArchive) -> APIRouter:
    service = Iterations(workspace, base, json.loads(archive.read(None))["r04"])
    router = APIRouter(prefix="/api/iteration")
    router.include_router(validation_router(service))

    @router.get("")
    def state(request: Request, id: str | None = None) -> Response:
        _check_query(request, {"id"})
        try:
            return JSONResponse(service.read(id))
        except (OSError, KeyError, ValueError, TypeError, sqlite3.Error) as exc:
            raise HTTPException(
                409, "提案快照不可用，请核对提案编号、基线和本地文件。"
            ) from exc

    @router.get("/matching")
    def matching(request: Request, id: str, version: int) -> Response:
        _check_query(request, {"id", "version"})
        try:
            return JSONResponse(service.matching(id, version))
        except (OSError, KeyError, ValueError, TypeError, sqlite3.Error) as exc:
            raise HTTPException(409, "无法核对本提案的两次运行与振型场。") from exc

    @router.get("/model/{kind}")
    def model(request: Request, kind: str, id: str, version: int) -> Response:
        _check_query(request, {"id", "version"})
        try:
            return JSONResponse(service.model(kind, id, version))
        except (OSError, KeyError, ValueError, TypeError, sqlite3.Error) as exc:
            logging.getLogger(__name__).exception("无法加载指定版本的模型")
            raise HTTPException(
                409, "模型无法核验，请刷新并检查对应版本的工程文件。"
            ) from exc

    @router.post("/{action}")
    def mutate(
        action: str, request: Request, payload: Annotated[dict[str, Any], Body()]
    ) -> Response:
        if (
            request.headers.get("content-type", "").partition(";")[0].lower()
            != "application/json"
            or request.query_params
        ):
            raise HTTPException(422, "请仅提交 JSON 请求体。")
        key, version = payload.pop("id", None), payload.pop("version", None)
        if not isinstance(key, str) or type(version) is not int:
            raise HTTPException(422, "请指定提案和版本。")
        try:
            return JSONResponse(service.apply(action, key, version, payload))
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc
        except (OSError, KeyError, TypeError, sqlite3.Error) as exc:
            raise HTTPException(409, "无法写入提案，请检查工程目录和文件。") from exc

    return router
