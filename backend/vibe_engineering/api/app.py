"""本机单用户入口。工程路径只能在启动服务时指定。"""

import os
import re
import sqlite3
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from hashlib import sha256
from pathlib import Path

from fastapi import FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from vibe_engineering.agent.abaqus import Abaqus
from vibe_engineering.api.analysis_bench import router as analysis_bench_router
from vibe_engineering.api.analysis_trials import trials_router
from vibe_engineering.api.archive_media import archive_media_router
from vibe_engineering.api.assistant import assistant_router
from vibe_engineering.api.capabilities import Capabilities, Feature, capabilities
from vibe_engineering.api.cleanup import cleanup_router
from vibe_engineering.api.document_pdf import document_router
from vibe_engineering.api.kit import kit_help
from vibe_engineering.api.material_library import material_library_router
from vibe_engineering.api.modal import ModalArchive
from vibe_engineering.api.personal import personal_router
from vibe_engineering.api.portable import portable_router
from vibe_engineering.api.project_events import project_events_router
from vibe_engineering.api.restart_drill import restart_drill_router
from vibe_engineering.api.scheduler import scheduler_router
from vibe_engineering.application.validation_runs import ValidationRuns
from vibe_engineering.core.errors import Refused
from vibe_engineering.core.tool_result import ToolResult
from vibe_engineering.evidence import read_run_evidence
from vibe_engineering.solver.scheduler import LocalScheduler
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
    agent_home: Path | None = None,
    modal_archive: Path | None = None,
    design_base: Path | None = None,
    web_dist: Path | None = None,
    personal_kit: Path | None = None,
    solver: Path | None = None,
    deck: Path | None = None,
    gmsh: Path | None = None,
    desktop: bool = False,
    unavailable: tuple[str, ...] = (),
) -> FastAPI:
    scheduler = LocalScheduler() if solver is not None else None

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        try:
            yield
        finally:
            if scheduler is not None:
                scheduler.shutdown(wait=False)

    app = FastAPI(
        title="Vibe Engineering CE", docs_url=None, redoc_url=None, lifespan=lifespan
    )
    app.state.scheduler = scheduler
    workspace = workspace.resolve()
    project = sha256(os.fsencode(os.path.normcase(workspace))).hexdigest()
    archive = ModalArchive(modal_archive) if modal_archive is not None else None
    app.include_router(personal_router(workspace))
    app.include_router(
        project_events_router(workspace, solver=solver, deck=deck, gmsh=gmsh)
    )
    app.include_router(analysis_bench_router)
    app.include_router(trials_router(workspace))
    validation = ValidationRuns(workspace, solver, scheduler)
    app.include_router(trials_router(workspace, validation))
    app.include_router(document_router(workspace))
    app.include_router(cleanup_router(workspace))
    app.include_router(archive_media_router(workspace))
    agent_root = (
        agent_home or Path.home() / ".vibe-engineering" / "assistants" / project
    ).resolve()
    if agent_root.is_relative_to(workspace):
        raise ValueError("助手目录必须独立于工程工作区。")
    abaqus = Abaqus(agent_root)
    app.include_router(assistant_router(workspace, agent_root, abaqus))
    app.include_router(material_library_router(workspace))

    app.include_router(portable_router(workspace))
    replay_sources: list[str] = []
    if gmsh is not None:
        from vibe_engineering.api.connector import connector_router
        from vibe_engineering.api.cover_replay import cover_replay_router
        from vibe_engineering.api.mesh_quality import quality_router
        from vibe_engineering.api.step_edit import step_edit_router
        from vibe_engineering.api.step_mesh import check_gmsh, step_mesh_router
        from vibe_engineering.api.topology_mapping import mapping_router
        from vibe_engineering.solver.cover_replay import REPLAY_SOURCES

        check_gmsh(gmsh)
        app.include_router(step_mesh_router(workspace, gmsh, scheduler=scheduler))
        app.include_router(step_edit_router(workspace, gmsh))
        app.include_router(quality_router(workspace))
        app.include_router(mapping_router(workspace, gmsh))
        app.include_router(cover_replay_router(workspace, gmsh))
        replay_sources = list(REPLAY_SOURCES)
        app.include_router(connector_router(workspace))
    if deck is not None and solver is None:
        raise ValueError("八孔输入需要同时指定 CalculiX。")
    deck_sha = ""
    if solver is not None:
        from vibe_engineering.api.job_browser import job_browser_router
        from vibe_engineering.api.models import model_router
        from vibe_engineering.solver import r05
        from vibe_engineering.solver.job_catalog import startup_hold

        r05.check_solver(solver)
        assert scheduler is not None
        hold = startup_hold(workspace, solver, deck=deck, mesh=gmsh is not None)
        validation_hold = validation.store.startup_hold()
        if validation_hold == "unreadable" or not hold:
            hold = validation_hold
        if gmsh is not None:
            from vibe_engineering.solver.mesh_plans import startup_hold as mesh_hold

            preparation = mesh_hold(workspace)
            if preparation == "unreadable" or not hold:
                hold = preparation
        app.include_router(scheduler_router(scheduler, hold))
        app.include_router(restart_drill_router(workspace))
        app.include_router(job_browser_router(workspace, solver, deck=deck, gmsh=gmsh))
        app.include_router(model_router(workspace, solver, scheduler=scheduler))
        if gmsh is not None:
            from vibe_engineering.api.contact import contact_router
            from vibe_engineering.api.mechanics import mechanics_router
            from vibe_engineering.solver.mechanics_jobs import KINDS

            app.include_router(contact_router(workspace, solver, scheduler=scheduler))
            for kind in KINDS:
                app.include_router(
                    mechanics_router(workspace, solver, kind, scheduler=scheduler)
                )
    if solver is not None and deck is not None:
        from vibe_engineering.api.tickets import ticket_router

        deck_sha = r05.digest(deck)
        if deck_sha not in r05.INPUTS:
            raise ValueError("仅支持已核对的 R05 八孔模态输入。")
        app.include_router(ticket_router(workspace, solver, deck, scheduler=scheduler))

    if personal_kit is not None:
        # 仅挂载指定的编辑器与开发手册，避免暴露上级目录和本机工程。
        # 保留旧版工作台的帮助 URL，公开包仅提供本机使用说明。
        manual = kit_help(personal_kit)
        app.mount("/SolidCraft", StaticFiles(directory=personal_kit / "SolidCraft"))

        @app.get("/02-开发文档.html")
        def development_manual() -> FileResponse:
            return FileResponse(manual)

    catalog = capabilities(
        abaqus=abaqus.ready,
        gmsh=gmsh is not None,
        solver=solver is not None,
        kit=personal_kit is not None,
        archive=archive is not None,
        replay_sources=replay_sources,
        deck=deck_sha or None,
    )
    catalog.desktop = desktop
    if "kit" in unavailable and not personal_kit:
        catalog.unavailable.append("kit")
    if "gmsh" in unavailable and not gmsh:
        catalog.unavailable.append("gmsh")
    if "ccx" in unavailable and not solver:
        catalog.unavailable.append("ccx")
    session_headers = catalog.legacy_headers()

    @app.get("/api/personal/capabilities")
    def get_capabilities() -> Capabilities:
        ready = abaqus.ready
        if ready == catalog.features["abaqus-odb"].available:
            return catalog
        feature = Feature(available=ready, missing=[] if ready else ["abaqus-le"])
        return catalog.model_copy(
            update={"features": {**catalog.features, "abaqus-odb": feature}}
        )

    store = FlowStore(workspace, initialize=False)

    @app.middleware("http")
    async def local_only(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        host = request.headers.get("host", "").lower()
        origin = request.headers.get("origin")
        if (
            any(
                len(request.headers.getlist(name)) > 1
                for name in ("host", "origin", "sec-fetch-site")
            )
            or not re.fullmatch(r"(127\.0\.0\.1|localhost)(:\d{1,5})?", host)
            or (origin is not None and origin.lower() != "http://" + host)
            or request.headers.get("sec-fetch-site") == "cross-site"
        ):
            return _response(
                ToolResult.failure(
                    "ORIGIN", "仅允许本机同源访问。", "请从本机工作台打开。"
                )
            )
        path = request.url.path
        personal = path.startswith("/api/personal/")
        if personal:
            # 同一标识即使取值相同也不可重复，避免代理、框架和业务入口各取不同值。
            controls = [
                name.lower()
                for name, _ in request.scope["headers"]
                if name.lower().startswith(b"x-ve-")
                or name.lower()
                in (b"idempotency-key", b"content-type", b"content-length")
            ]
            if len(controls) != len(set(controls)):
                return JSONResponse(
                    {"detail": "工作区、操作标识或请求头重复，请重新核对。"},
                    status_code=422,
                )
        if personal and request.headers.get("x-ve-workspace", project) != project:
            return JSONResponse({"detail": "本机工作区已切换。"}, status_code=409)
        if (
            (
                path == "/api/personal/jobs"
                or (
                    path.startswith("/api/personal/jobs/")
                    and path.endswith(("/extract", "/stop", "/force-stop"))
                )
            )
            and request.method == "POST"
            and deck_sha
            and request.headers.get("x-ve-deck", deck_sha) != deck_sha
        ):
            return JSONResponse(
                {"detail": "冻结输入已切换，请重开工作台。"}, status_code=409
            )
        response = await call_next(request)
        if personal:
            response.headers["X-VE-Workspace"] = project
        if path == "/api/personal/session":
            response.headers.update(session_headers)
            response.headers["X-VE-Abaqus-Odb"] = "1" if abaqus.ready else "0"
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        policy = "default-src 'self'; object-src 'none'; frame-ancestors 'none'; base-uri 'none'"
        if response.headers.get("content-type", "").startswith("text/html"):
            policy += (
                "; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:"
                "; font-src 'self' data:; worker-src 'self' blob:; frame-src 'self' blob: data:"
                "; script-src 'self' 'wasm-unsafe-eval'"
            )
            if path in {"/", "/index.html"}:
                # 沙箱内的 V2.7 只读手册继承父页策略。仅放行固定的四段脚本与入口。
                policy += (
                    " 'sha256-PhBSqd3zv+81AOTJqwLajPFVGPS7pbtVapKbdfoHHjA='"
                    " 'sha256-E5lJCfj4RYAHgp7svE1z0XBi6/v2vdbFHm6pMu19IRU='"
                    " 'sha256-a8635ZhcQivhvrTvB9mHyIo6ERp1KhqRDZnY/+TGcpw='"
                    " 'sha256-qbmlutrFWkMMhT2rWSz1a+UlFUaGqIxL1bF8+Ghc67Q='"
                    " 'sha256-+LI/Q0SUqRkUZQ0zF/ClpWj/NJ6xZTOswPu+CC+uVKc='"
                )
            if personal_kit:
                # V1 SolidCraft 0.64.0 在 srcdoc 中启动固定的 moduleSource。
                policy += " 'sha256-Bi543RqmiUo7jhP+lea0Ni4GwCjhwRjbZ1Z2tqMIa9I='"
            if request.url.path == "/02-开发文档.html":
                policy = (
                    "sandbox allow-scripts; default-src 'none'; img-src data:;"
                    " style-src 'unsafe-inline'; script-src 'unsafe-inline'; frame-ancestors 'none'"
                )
        response.headers["Content-Security-Policy"] = policy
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
        return _response(execute(store, "status", {}))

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
        return _response(execute(store, name, params))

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
