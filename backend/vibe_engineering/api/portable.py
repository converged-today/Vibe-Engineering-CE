"""个人版 CAD 原始字节和单系统便携包。导入只返回状态，不替用户登记工程。"""

import os
import re
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from hashlib import sha256 as fingerprint
from io import BytesIO
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import IO, Annotated
from zipfile import BadZipFile, LargeZipFile

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import JSONResponse, StreamingResponse
from starlette.concurrency import run_in_threadpool
from starlette.requests import ClientDisconnect

from vibe_engineering.workspace import portable
from vibe_engineering.workspace.blob_chunks import BlobChunks, Manifest, SnapshotExpired
from vibe_engineering.workspace.portable_zip import export_package, import_package
from vibe_engineering.workspace.project_files import MAX_BODY_BYTES


@contextmanager
def _errors() -> Iterator[None]:
    try:
        yield
    except portable.TooLarge as exc:
        raise HTTPException(413, str(exc)) from exc
    except portable.Invalid as exc:
        raise HTTPException(422, str(exc)) from exc
    except portable.MissingBlob as exc:
        raise HTTPException(404, f"未找到 CAD 文件（{exc}）。") from exc
    except portable.CorruptBlob as exc:
        raise HTTPException(409, f"本机 CAD 文件已损坏（{exc}）。") from exc
    except SnapshotExpired as exc:
        raise HTTPException(409, "文件已变化或分块清单已过期，请重新打开。") from exc
    except (BadZipFile, LargeZipFile, EOFError, NotImplementedError) as exc:
        raise HTTPException(422, "便携包损坏或 ZIP 格式不受支持。") from exc
    except (OSError, sqlite3.Error) as exc:
        raise HTTPException(503, "无法读写 CAD 文件，请检查本机存储。") from exc
    except (ValueError, RecursionError, OverflowError) as exc:
        raise HTTPException(422, "无效的系统状态或便携包。") from exc


def _temporary() -> Iterator[IO[bytes]]:
    # 请求结束（含客户端断开）时关闭临时文件，下载前已经完整校验。
    with _errors(), NamedTemporaryFile() as stream:
        yield stream.file


Temporary = Annotated[IO[bytes], Depends(_temporary)]


async def _receive(request: Request, stream: IO[bytes], limit: int) -> None:
    length = request.headers.get("content-length")
    if request.headers.get("content-encoding", "identity").lower() != "identity":
        raise HTTPException(415, "请直接发送原始字节。")
    if length is not None:
        if not length.isascii() or not length.isdecimal() or len(length) > 20:
            raise HTTPException(400, "请求长度无效。")
        if int(length) > limit:
            raise HTTPException(413, "请求超过大小限制。")
    size = 0
    try:
        async for chunk in request.stream():
            size += len(chunk)
            if size > limit:
                raise HTTPException(413, "请求超过大小限制。")
            if chunk and await run_in_threadpool(stream.write, chunk) != len(chunk):
                raise OSError("请求未写完")
    except ClientDisconnect as exc:
        raise HTTPException(400, "上传中断。") from exc
    if length is not None and int(length) != size:
        raise HTTPException(400, "请求长度与实际字节数不符。")
    if not size:
        raise HTTPException(422, "上传内容为空。")
    await run_in_threadpool(stream.seek, 0)


def _download(stream: IO[bytes], size: int, name: str, mime: str) -> StreamingResponse:
    def chunks() -> Iterator[bytes]:
        stream.seek(0)
        while block := stream.read(portable.CHUNK_SIZE):
            yield block

    return StreamingResponse(
        chunks(),
        media_type=mime,
        headers={
            "Content-Disposition": f'attachment; filename="{name}"',
            "Content-Length": str(size),
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )


def portable_router(workspace: Path) -> APIRouter:
    router = APIRouter(prefix="/api/personal")
    store = portable.BlobStore(workspace)
    chunks = BlobChunks(store)
    identity = fingerprint(
        os.fsencode(os.path.normcase(workspace.resolve()))
    ).hexdigest()

    def scope(request: Request) -> None:
        if request.headers.getlist("x-ve-workspace") != [identity]:
            raise HTTPException(409, "请重新核对工作区。")
        if request.query_params or "range" in request.headers:
            raise HTTPException(422, "请按清单中的分块序号读取。")

    def describe(manifest: Manifest) -> JSONResponse:
        return JSONResponse(
            manifest.describe(),
            headers={"X-VE-Blob-Manifest": "1", "Cache-Control": "no-store"},
        )

    @router.put("/blobs/{sha256}")
    async def put_blob(
        sha256: str, request: Request, stream: Temporary
    ) -> dict[str, object]:
        with _errors():
            portable.checked_digest(sha256)
            await _receive(request, stream, portable.MAX_BLOB_BYTES)
            size = await run_in_threadpool(store.put, sha256, stream)
            return {"sha256": sha256, "size": size}

    @router.get("/blobs/{sha256}")
    def get_blob(sha256: str, request: Request, stream: Temporary) -> Response:
        with _errors():
            if "x-ve-accept-manifest" in request.headers:
                scope(request)
                if request.headers.getlist("x-ve-accept-manifest") != ["1"]:
                    raise HTTPException(422, "不支持此分块清单版本。")
                if manifest := chunks.manifest(sha256, large_only=True):
                    return describe(manifest)
            size = store.read(sha256, stream)
            return _download(stream, size, sha256, "application/octet-stream")

    @router.get("/blobs/{sha256}/chunks")
    def get_chunks(sha256: str, request: Request) -> Response:
        scope(request)
        with _errors():
            manifest = chunks.manifest(sha256)
            assert manifest is not None
            return describe(manifest)

    @router.get("/blobs/{sha256}/chunks/{index}")
    def get_chunk(sha256: str, index: str, request: Request) -> Response:
        scope(request)
        snapshots = request.headers.getlist("x-ve-blob-snapshot")
        if (
            len(snapshots) != 1
            or not re.fullmatch("[0-9a-f]{32}", snapshots[0])
            or not re.fullmatch("0|[1-9][0-9]{0,2}", index)
        ):
            raise HTTPException(422, "请核对文件分块的清单和序号。")
        with _errors():
            data, checksum = chunks.read(sha256, snapshots[0], int(index))
            return Response(
                data,
                media_type="application/octet-stream",
                headers={
                    "X-VE-Blob-Snapshot": snapshots[0],
                    "X-VE-Chunk-SHA256": checksum,
                    "X-VE-Chunk-Index": index,
                    "X-VE-Blob-SHA256": sha256,
                    "Cache-Control": "no-store",
                    "X-Content-Type-Options": "nosniff",
                    "Content-Disposition": 'attachment; filename="'
                    + sha256
                    + "."
                    + index
                    + '"',
                },
            )

    @router.post("/portable/export")
    async def export_system(request: Request, stream: Temporary) -> StreamingResponse:
        mime = request.headers.get("content-type", "").partition(";")[0]
        if mime.strip().lower() != "application/json":
            raise HTTPException(415, "请以 JSON 提交单个系统。")
        with _errors():
            data = BytesIO()
            await _receive(request, data, MAX_BODY_BYTES)
            size = await run_in_threadpool(
                export_package, store, data.getvalue(), stream
            )
            return _download(stream, size, "VE-P1.zip", "application/zip")

    @router.post("/portable/import")
    async def import_system(request: Request, stream: Temporary) -> dict[str, object]:
        with _errors():
            await _receive(request, stream, portable.MAX_PACKAGE_BYTES)
            state = await run_in_threadpool(import_package, store, stream)
            return {"state": state}

    return router
