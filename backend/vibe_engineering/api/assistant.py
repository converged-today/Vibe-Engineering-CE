"""工程助手本机端点。外部程序仅从服务启动配置解析。"""

import json
import re
import sqlite3
from pathlib import Path
from threading import Lock
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from pydantic import ValidationError
from starlette.concurrency import run_in_threadpool

from vibe_engineering.agent.abaqus import Abaqus
from vibe_engineering.agent.host import Host, lookup_receipt
from vibe_engineering.application.session import (
    DamagedCAD,
    InvalidCommand,
    RequestIdReused,
)
from vibe_engineering.workspace.project import (
    CheckpointTooLarge,
    Conflict,
    ResyncRequired,
)
from vibe_engineering.workspace.project_state import InvalidPatch, decode

_REF = {"id", "digest"}
_CALL = _REF | {"confirmed", "request_id"}
_FIELDS = {
    "abaqus-list": set(),
    "abaqus-check": set(),
    "abaqus-read": {"name"},
    "abaqus-open": {"name", "digest", "confirmed"},
    "rsi": set(),
    "rsi_tick": set(),
    "rsi_review": set(),
    "rsi_import": {"name", "source"},
    "rsi_history": {"report"},
    "rsi_export": {"report"},
    "rsi_settings": {"enabled", "batch", "days"},
    "list": set(),
    "codex-status": set(),
    "codex-connect": {"confirmed", "fingerprint"},
    "memories": set(),
    "recall": set(),
    "remember": {"title", "condition", "evidence", "content", "revision", "active"},
    "preview": {"source"},
    "install": {"source", "digest"},
    **{op: _REF for op in ("probe", "enable", "disable", "default", "uninstall")},
    "invoke": _CALL | {"tool", "arguments"},
    "ask": _CALL | {"question", "node_id", "case_id"},
    "cancel": {"request_id"},
    "grant": {"token"},
    "reject": {"token"},
    "apply": {"grant", "request_id"},
    "revoke": {"grant"},
}


def _validate(op: str, data: dict[str, Any]) -> None:
    required = _FIELDS[op]
    if op == "remember":
        required = required | ({"id"} if "id" in data else set())
    if required != data.keys():
        raise ValueError("请求字段不符合当前操作。")
    if op.startswith("rsi"):
        return  # 复盘服务逐项检查类型、范围，禁止透传工具命令。
    for name, value in data.items():
        if name in ("source", "arguments"):
            if not isinstance(value, dict):
                raise ValueError("请核对来源与参数。")
        elif name == "confirmed":
            if value is not True:
                raise ValueError("请先确认数据范围。")
        elif name in ("active", "revision"):
            continue
        elif (
            not isinstance(value, str)
            or len(value)
            > (4000 if op == "remember" else 1600 if name == "question" else 256)
            or not value.strip()
        ):
            raise ValueError("请检查请求标识和内容长度。")
    if "request_id" in data and not re.fullmatch(
        r"[a-zA-Z0-9_.:-]{1,128}", data["request_id"]
    ):
        raise ValueError("请求号无效。")


def assistant_router(workspace: Path, root: Path, abaqus: Abaqus) -> APIRouter:
    router = APIRouter(prefix="/api/personal/agent")
    lock = Lock()
    host: Host | None = None
    # 本机配置损坏时停用外部进程，手工工作、方法说明与历史仍然可用。
    config = root / "commands.json"
    commands: dict[str, list[str]] | None = {}
    try:
        if config.exists() or config.is_symlink():
            if (
                config.is_symlink()
                or not config.is_file()
                or config.stat().st_size > 65536
            ):
                raise ValueError
            value = decode(config.read_bytes())
            if not isinstance(value, dict):
                raise ValueError
            commands = value
    except (OSError, ValueError, RecursionError):
        commands = None

    def run(op: str, project: str, body: bytearray) -> dict[str, Any]:
        nonlocal host
        try:
            envelope = decode(body)
            if not isinstance(envelope, dict) or envelope.keys() != {
                "catalog",
                "system",
                "revision",
                "data",
            }:
                raise ValueError("缺少助手上下文。")
            catalog, system, revision, data = (
                envelope[k] for k in ("catalog", "system", "revision", "data")
            )
            if (
                not isinstance(data, dict)
                or not isinstance(catalog, str)
                or not isinstance(system, str)
                or type(revision) is not int
            ):
                raise ValueError("工程上下文无效。")
            _validate(op, data)
            with lock:
                if host is None:
                    host = Host(root, workspace, commands)
            ctx = host.context(project, catalog, system)
            if op.startswith("abaqus-"):
                if ctx.revision != revision:
                    raise ValueError("工程已变更，请回到当前系统重新核对。")
                return abaqus.handle(ctx, op, data)
            if op == "codex-connect" and ctx.revision != revision:
                raise ValueError("工程已变更，请重新确认连接。")
            if (op == "ask" or op.startswith("rsi")) and ctx.revision != revision:
                raise ValueError("工程已变更，请核对外发内容后重新发送。")
            return host.run(ctx, op, data)
        except (Conflict, ResyncRequired, RequestIdReused) as exc:
            raise HTTPException(
                409, "工程版本或请求号冲突，请重新核对后再授权。"
            ) from exc
        except CheckpointTooLarge as exc:
            raise HTTPException(413, "工程保存点过大。") from exc
        except (InvalidCommand, InvalidPatch, DamagedCAD) as exc:
            raise HTTPException(422, "目标设置或 CAD 引用未通过核验。") from exc
        except (
            ValidationError,
            UnicodeError,
            json.JSONDecodeError,
            KeyError,
            TypeError,
            AttributeError,
            RecursionError,
            IndexError,
        ) as exc:
            raise HTTPException(422, "请核对清单、工程数据与请求格式。") from exc
        except ValueError as exc:
            raise HTTPException(
                409, str(exc) or "请核对版本、来源和操作权限。"
            ) from exc
        except (OSError, sqlite3.Error) as exc:
            raise HTTPException(503, "无法访问本机助手目录或工具。") from exc

    @router.get("/receipt")
    def receipt(request: Request) -> dict[str, Any]:
        project = request.headers.get("X-VE-Project-Id")
        if not project or not request.headers.get("X-VE-Workspace"):
            raise HTTPException(409, "请先打开工作区和工程。")
        query = request.query_params
        if (
            set(query) != {"catalog", "system", "request_id"}
            or len(query.multi_items()) != 3
            or any(not value.strip() or len(value) > 256 for value in query.values())
            or not re.fullmatch(r"[a-zA-Z0-9_.:-]{1,128}", query["request_id"])
        ):
            raise HTTPException(422, "请核对工程、系统和原请求号。")
        try:
            return lookup_receipt(
                root,
                workspace,
                project,
                query["catalog"],
                query["system"],
                query["request_id"],
            )
        except (ValueError, ResyncRequired) as exc:
            raise HTTPException(409, "请重新核对工程和系统。") from exc
        except (
            OSError,
            sqlite3.Error,
            KeyError,
            TypeError,
            IndexError,
            RecursionError,
        ) as exc:
            raise HTTPException(503, "暂时无法核对原请求。") from exc

    @router.post("/{operation}")
    async def dispatch(operation: str, request: Request) -> dict[str, Any]:
        if operation not in _FIELDS:
            raise HTTPException(404, "未注册该操作。")
        project = request.headers.get("X-VE-Project-Id")
        if not project or not request.headers.get("X-VE-Workspace"):
            raise HTTPException(409, "请先打开工作区和工程。")
        if request.headers.get("content-type", "").split(";")[0] != "application/json":
            raise HTTPException(415, "请提交 JSON。")
        body = bytearray()
        limit = (
            (3 if operation in ("install", "preview", "invoke", "rsi_import") else 1)
            * 1024
            * 1024
        )
        async for chunk in request.stream():
            if len(body) + len(chunk) > limit:
                raise HTTPException(413, "助手请求过大。")
            body.extend(chunk)
        return await run_in_threadpool(run, operation, project, body)

    return router
