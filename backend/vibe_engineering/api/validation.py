"""演练用的工况和评审接口。客户端仅传动作及所见版本，判定取本机证据。"""

import json
import logging
import sqlite3
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Request

from vibe_engineering.cad.iteration import Iterations
from vibe_engineering.flow.validation import Validation

_FAILURES = (
    OSError,
    KeyError,
    ValueError,
    TypeError,
    sqlite3.Error,
    RuntimeError,
    IndexError,
    ArithmeticError,
)


def _query(request: Request, required: set[str]) -> None:
    keys = [k for k, _ in request.query_params.multi_items()]
    if len(keys) != len(required) or set(keys) != required:
        raise HTTPException(422, "请提供唯一的提案及相应版本。")


def _unique(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    data = dict(pairs)
    if len(data) != len(pairs):
        raise ValueError("请求包含重名字段")
    return data


async def _payload(request: Request) -> dict[str, Any]:
    _query(request, set())
    if (
        request.headers.get("content-type", "").partition(";")[0].lower()
        != "application/json"
    ):
        raise HTTPException(422, "仅接受 JSON 请求体。")
    try:
        data = json.loads(await request.body(), object_pairs_hook=_unique)
        if not isinstance(data, dict):
            raise TypeError
        json.dumps(data, allow_nan=False, ensure_ascii=False).encode("utf-8")
        return data
    except (ValueError, TypeError, RecursionError) as exc:
        raise HTTPException(422, "请提交字段唯一、数值有效的 JSON 对象。") from exc


def validation_router(service: Iterations) -> APIRouter:
    router = APIRouter(prefix="/validation")

    @router.get("")
    def state(request: Request, id: str) -> dict[str, Any]:
        _query(request, {"id"})
        try:
            return Validation(service).read(id)
        except _FAILURES as exc:
            logging.getLogger(__name__).exception("复核工况来源失败")
            raise HTTPException(
                409, "当前提案尚未发布或证据核对失败，请核对发布件、运行和评审记录。"
            ) from exc

    @router.get("/{name}")
    def asset(name: str, request: Request, id: str, version: int) -> dict[str, Any]:
        _query(request, {"id", "version"})
        if name not in {"eight", "four", "pairing"}:
            raise HTTPException(404, "没有此查阅项。")
        try:
            return Validation(service).asset(id, version, name)
        except _FAILURES as exc:
            logging.getLogger(__name__).exception("核对运行或振型场失败")
            raise HTTPException(
                409, "无法核对此版本的工况或振型场，请刷新并检查输入、运行号与场文件。"
            ) from exc

    @router.post("/{action}")
    def mutate(
        action: str, payload: Annotated[dict[str, Any], Depends(_payload)]
    ) -> dict[str, Any]:
        key, version, release = (
            payload.pop("id", None),
            payload.pop("version", None),
            payload.pop("release_id", None),
        )
        if (
            not isinstance(key, str)
            or type(version) is not int
            or not isinstance(release, str)
        ):
            raise HTTPException(422, "请明确提案、记录版本与发布编号。")
        try:
            return Validation(service).apply(key, version, release, action, payload)
        except ValueError as exc:
            logging.getLogger(__name__).warning("验证动作被拒绝，%s", exc)
            raise HTTPException(
                409, "该操作与当前记录不符。请刷新并核对判据、复核输入和运行版本。"
            ) from exc
        except _FAILURES as exc:
            logging.getLogger(__name__).exception("验证动作失败")
            raise HTTPException(
                409, "验证记录或作业不可用，请先核对本机文件。"
            ) from exc

    return router
