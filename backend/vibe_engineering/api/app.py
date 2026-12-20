"""本机单用户入口。工程路径只能在启动服务时指定。"""

import re
import sqlite3
from collections.abc import Awaitable, Callable
from functools import cache
from pathlib import Path

from fastapi import FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from vibe_engineering.api.modal import ModalArchive
from vibe_engineering.core.errors import Refused
from vibe_engineering.core.tool_result import ToolResult
from vibe_engineering.evidence import read_run_evidence
from vibe_engineering.tools.registry import execute
from vibe_engineering.workspace.store import FlowStore


def _response(result: ToolResult) -> JSONResponse:
    status = 200
    if result.error:
        status = {
            "UNKNOWN_COMMAND": 404,
            "RUN_NOT_FOUND": 404,
            "MODE_NOT_FOUND": 404,
            "MODAL_NOT_FOUND": 404,
            "EVIDENCE_CORRUPT": 409,
            "FIELD_CORRUPT": 409,
            "INVALID_EVIDENCE_PATH": 409,
            "STALE": 409,
            "INVALID_ARGUMENT": 422,
            "STORAGE_ERROR": 503,
            "INVALID_PROJECT": 409,
            "ORIGIN": 403,
        }.get(result.error.code, 400)
    return JSONResponse(result.model_dump(mode="json"), status_code=status)


def create_app(
    workspace: Path,
    *,
    modal_archive: Path | None = None,
    design_base: Path | None = None,
    web_dist: Path | None = None,
) -> FastAPI:
    app = FastAPI(title="Vibe Engineering CE", docs_url=None, redoc_url=None)
    workspace = workspace.resolve()
    archive = ModalArchive(modal_archive) if modal_archive is not None else None

    @cache
    def store() -> FlowStore:
        # 仅工作台的状态与命令入口初始化工程，直接查询历史证据不创建工作区。
        return FlowStore(workspace)

    @app.middleware("http")
    async def local_only(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        host = request.headers.get("host", "").lower()
        origin = request.headers.get("origin")
        if (
            not re.fullmatch(r"(127\.0\.0\.1|localhost)(:\d{1,5})?", host)
            or (origin is not None and origin.lower() != "http://" + host)
            or request.headers.get("sec-fetch-site") == "cross-site"
        ):
            return _response(
                ToolResult.failure(
                    "ORIGIN", "仅允许本机同源访问。", "请从本机工作台打开。"
                )
            )
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; object-src 'none'; frame-ancestors 'none'; base-uri 'none'"
        )
        return response

    @app.exception_handler(RequestValidationError)
    async def invalid_request(
        request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        return _response(
            ToolResult.failure(
                "INVALID_ARGUMENT", "无法读取请求。", "请提供 JSON 参数对象。"
            )
        )

    @app.get("/api/status")
    def status() -> JSONResponse:
        return _response(execute(store(), "status", {}))

    @app.get("/api/modal-comparison")
    @app.get("/api/modal-comparison/{revision}")
    def modal_comparison(request: Request, revision: str | None = None) -> Response:
        if archive is None:
            return _response(
                ToolResult.failure(
                    "MODAL_NOT_FOUND",
                    "尚未配置模态对比包。",
                    "启动时请指定 --modal-archive。",
                )
            )
        if request.query_params:
            return _response(
                ToolResult.failure(
                    "INVALID_ARGUMENT",
                    "模态查证不接受查询参数。",
                    "请使用固定的修订入口。",
                )
            )
        try:
            return Response(archive.read(revision), media_type="application/json")
        except Refused as exc:
            return _response(ToolResult.failure(exc.code, str(exc), exc.suggestion))

    @app.get("/api/run-evidence")
    def run_evidence(request: Request) -> JSONResponse:
        query = request.query_params
        mode = query.get("mode", "1")
        if (
            set(query) - {"run_id", "mode"}
            or len(query.multi_items()) != len(query)
            or not re.fullmatch(r"[0-9]{1,16}", mode)
        ):
            return _response(
                ToolResult.failure(
                    "INVALID_ARGUMENT",
                    "运行查证参数无效。",
                    "请提供唯一的 run_id 和可选的正整数 mode。",
                )
            )
        try:
            data = read_run_evidence(workspace, query.get("run_id", ""), int(mode))
            return JSONResponse({"ok": True, "data": data})
        except Refused as exc:
            return _response(ToolResult.failure(exc.code, str(exc), exc.suggestion))
        except (sqlite3.Error, OSError):
            return _response(
                ToolResult.failure(
                    "STORAGE_ERROR", "无法读取运行证据。", "请检查本机磁盘与文件权限。"
                )
            )

    @app.post("/api/commands/{name}")
    def command(name: str, params: dict[str, object]) -> JSONResponse:
        return _response(execute(store(), name, params))

    dist = web_dist or Path(__file__).resolve().parents[3] / "frontend" / "dist"
    if design_base is not None:
        from vibe_engineering.api.iteration import iteration_router

        if archive is None:
            raise ValueError("本机设计模式需要 R04 基线归档")
        app.include_router(iteration_router(workspace, design_base, archive))
        if dist.is_dir():

            @app.get("/")
            @app.get("/index.html")
            def design_index() -> HTMLResponse:
                html = (dist / "index.html").read_text(encoding="utf-8")
                return HTMLResponse(
                    html.replace(
                        "<head>", '<head><meta name="ve-iteration" content="1">', 1
                    )
                )

    if dist.is_dir():
        app.mount("/", StaticFiles(directory=dist, html=True), name="frontend")
    else:

        @app.get("/")
        def build_hint() -> dict[str, str]:
            return {
                "message": "请在项目根目录执行 npm --prefix frontend run build 后重启服务。"
            }

    return app
