"""AC-061、062 固定报告导出与受管附件按页取文。"""

import json
import subprocess
import sys
from io import BytesIO
from pathlib import Path
from threading import BoundedSemaphore
from typing import Any

from fastapi import APIRouter, HTTPException, Request, Response
from starlette.concurrency import run_in_threadpool

from vibe_engineering.workspace import portable
from vibe_engineering.workspace.project_state import decode

_WORKERS = BoundedSemaphore(2)


def _convert(action: str, data: bytes) -> bytes:
    if not _WORKERS.acquire(blocking=False):
        raise HTTPException(429, "本机正在处理其他 PDF，请稍后重试。")
    try:
        result = subprocess.run(
            [
                sys.executable,
                "-I",
                "-B",
                "-m",
                "vibe_engineering.application.document_pdf",
                action,
            ],
            input=data,
            capture_output=True,
            timeout=25,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise HTTPException(422, "PDF 处理超时，请检查原件。") from exc
    finally:
        _WORKERS.release()
    if result.returncode:
        reason = (
            result.stdout[:256].decode(errors="ignore")
            if result.returncode == 1
            else ""
        )
        raise HTTPException(422, reason or "无法处理 PDF，请检查原件或使用系统打印。")
    return result.stdout


async def _payload(request: Request, fields: set[str]) -> dict[str, Any]:
    if not request.headers.get("x-ve-workspace"):
        raise HTTPException(409, "请先核对工作区。")
    body = bytearray()
    async for block in request.stream():
        if len(body) + len(block) > 1024 * 1024:
            raise HTTPException(413, "PDF 请求超过 1 MiB。")
        body.extend(block)
    try:
        obj = decode(body)
        if (
            not isinstance(obj, dict)
            or obj.keys() != fields
            or any(
                not isinstance(v, str) or not v.strip() or "\0" in v
                for v in obj.values()
            )
        ):
            raise ValueError
        return obj
    except (ValueError, RecursionError) as exc:
        raise HTTPException(422, "请核对文档字段和正文。") from exc


def _extract(store: portable.BlobStore, digest: str) -> dict[str, Any]:
    original = BytesIO()
    try:
        if store.verify(digest) > 16 * 1024 * 1024:
            raise HTTPException(413, "取文仅支持 16 MiB 以内的受管 PDF。")
        store.read(digest, original)
    except portable.Invalid as exc:
        raise HTTPException(422, "附件摘要无效。") from exc
    except portable.MissingBlob as exc:
        raise HTTPException(404, "未找到受管附件。") from exc
    except (portable.CorruptBlob, OSError) as exc:
        raise HTTPException(409, "附件原件或摘要核验失败。") from exc
    result = _convert("text", original.getvalue())
    return {"blob_sha256": digest, "pages": json.loads(result)}


def document_router(workspace: Path) -> APIRouter:
    router = APIRouter(prefix="/api/personal/docs")
    store = portable.BlobStore(workspace)

    @router.post("/pdf")
    async def report(request: Request) -> Response:
        obj = await _payload(request, {"title", "body"})
        if len(obj["title"]) > 300 or len(obj["body"]) > 200000:
            raise HTTPException(413, "标题最多 300 字符，正文最多 20 万字符。")
        data = json.dumps(obj, ensure_ascii=False).encode()
        payload = await run_in_threadpool(_convert, "pdf", data)
        if not payload.startswith(b"%PDF-"):
            raise HTTPException(422, "PDF 输出不完整。")
        return Response(
            payload,
            media_type="application/pdf",
            headers={
                "Content-Disposition": 'attachment; filename="report.pdf"',
                "Cache-Control": "no-store",
            },
        )

    @router.post("/text")
    async def text(request: Request) -> dict[str, Any]:
        obj = await _payload(request, {"blob_sha256"})
        return await run_in_threadpool(_extract, store, obj["blob_sha256"])

    return router
