"""个人版工作台的本地会话。整份 JSON 仅供恢复界面，不登记运行或派发命令。"""

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from fastapi.responses import JSONResponse

from vibe_engineering.workspace.portable import (
    BlobStore,
    CorruptBlob,
    Invalid,
    MissingBlob,
    checked_digest,
)
from vibe_engineering.workspace.project import Conflict, MissingCheckpoint, ProjectStore
from vibe_engineering.workspace.project_files import MAX_BODY_BYTES
from vibe_engineering.workspace.project_state import decode, encode_state

__all__ = ["MAX_BODY_BYTES", "personal_router"]


async def _body(request: Request) -> bytearray:
    if (
        request.headers.get("content-type", "").partition(";")[0].lower()
        != "application/json"
    ):
        raise HTTPException(422, "请以 JSON 提交工作台会话。")
    data = bytearray()
    async for chunk in request.stream():
        if len(data) + len(chunk) > MAX_BODY_BYTES:
            raise HTTPException(413, "会话请求超过 1 MiB。")
        data.extend(chunk)
    return data


def _parse(data: bytearray) -> tuple[int, bytes]:
    try:
        payload = decode(data)
        if not isinstance(payload, dict) or payload.keys() != {
            "expected_revision",
            "state",
        }:
            raise ValueError
        expected, state = payload["expected_revision"], payload["state"]
        if type(expected) is not int or expected < 0:
            raise ValueError
        return expected, encode_state(state)
    except (ValueError, RecursionError) as exc:
        raise HTTPException(422, "请核对会话版本、项目目录、系统与节点数据。") from exc


@contextmanager
def _storage() -> Iterator[None]:
    try:
        yield
    except Conflict as exc:
        raise HTTPException(
            409, {"revision": exc.revision, "message": "会话已变更，请重新加载。"}
        ) from exc
    except MissingCheckpoint as exc:
        raise HTTPException(404, "未找到该保存点。") from exc
    except (OSError, sqlite3.Error, ValueError, RecursionError) as exc:
        raise HTTPException(
            503, "无法读写工程，请检查本地存储、保存点及备份。"
        ) from exc


def _cad_refs(value: object) -> Iterator[str]:
    if isinstance(value, dict):
        if "blob_sha256" in value:
            yield checked_digest(value["blob_sha256"])
        for item in value.values():
            yield from _cad_refs(item)
    elif isinstance(value, list):
        for item in value:
            yield from _cad_refs(item)


def personal_router(workspace: Path) -> APIRouter:
    router = APIRouter(prefix="/api/personal")
    store = ProjectStore(workspace)
    cad = BlobStore(workspace)

    def intact(state: object) -> bool:
        # 每份文件按实际字节核对一次，快照与当前草稿可能共用同一内容。
        try:
            for digest in set(_cad_refs(state)):
                cad.verify(digest)
        except (MissingBlob, CorruptBlob, Invalid, OSError):
            return False
        return True

    def snapshot(revision: int | None = None) -> JSONResponse:
        with _storage():
            selected, body = store.read(revision)
            state = decode(body) if body else None
            result = JSONResponse({"revision": selected, "state": state})
            if not intact(state):
                # 仍可查阅工程索引并导出完好的旧保存点，禁止用示例覆盖原件。
                result.headers["X-VE-CAD-Damaged"] = "1"
            return result

    @router.get("/session")
    def read_session() -> JSONResponse:
        return snapshot()

    @router.put("/session")
    def save_session(
        data: Annotated[bytearray, Depends(_body)],
        idempotency_key: Annotated[
            str | None, Header(pattern=r"^[!-~]{1,128}$")
        ] = None,
    ) -> dict[str, int]:
        expected, body = _parse(data)
        with _storage():
            if b'"blob_sha256"' in body and not intact(decode(body)):
                raise HTTPException(422, "CAD 文件缺失或已损坏，未登记本次保存。")
            revision = store.save(expected, body, idempotency_key)
        return {"revision": revision}

    @router.get("/recovery")
    def recovery() -> dict[str, object]:
        with _storage():
            return store.recovery()

    @router.get("/recovery/{revision}")
    def checkpoint(revision: int) -> JSONResponse:
        if not 0 < revision < 2**63:
            raise HTTPException(404, "未找到该保存点。")
        return snapshot(revision)

    return router
