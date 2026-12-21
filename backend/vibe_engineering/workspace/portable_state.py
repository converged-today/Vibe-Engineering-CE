"""便携包的界面数据契约。校验当前系统与历史快照，不接受本机执行上下文。"""

import json
import re
from typing import Any

from . import portable
from .project_files import MAX_BODY_BYTES
from .project_state import decode

# 对应 work.js 的 exportState。几何 pid、需求 mode 和冻结运行输入仍是工程数据。
_LOCAL_KEYS = frozenset(
    [
        "constructor",
        "prototype",
        "jobs",
        "request",
        "requestid",
        "externalsubmissions",
        "ticket",
        "ticketid",
        "tickets",
        "process",
        "processid",
        "session",
        "sessionid",
        "chatdraft",
        "memory",
        "messages",
        "convos",
        "conversations",
        "auth",
        "authorization",
        "authorized",
        "granted",
        "grants",
        "grant",
        "permissions",
        "permission",
        "executiongrant",
        "executiongrants",
        "executionauth",
        "executionauthorization",
        "credentials",
        "credential",
        "secret",
        "secrets",
        "password",
        "passwd",
        "apikey",
        "privatekey",
        "token",
        "tokens",
        "accesstoken",
        "refreshtoken",
        "cookies",
        "cookie",
        "command",
        "executable",
        "autostart",
        "autorun",
        "workspace",
        "workspacepath",
    ]
)


def _connector_path(path: tuple[str | None, ...]) -> bool:
    while path[:3] == ("snaps", None, "data"):
        path = path[3:]
    return path == ("nodes", None, "stepMesh", "versions", None, "connectors", None)


def _walk(
    value: object,
    references: set[str],
    path: tuple[str | None, ...] = (),
    *,
    numerics: bool = False,
) -> None:
    if len(path) > 64:
        raise portable.Invalid("系统数据嵌套过深。")
    if isinstance(value, list):
        for child in value:
            _walk(child, references, (*path, None))
    if not isinstance(value, dict):
        return
    if "blob_sha256" in value:
        references.add(portable.checked_digest(value["blob_sha256"]))
        if "text" in value or "key" in value:
            raise portable.Invalid("CAD 引用不能同时包含多个来源。")
        if len(references) > portable.MAX_BLOBS:
            raise portable.TooLarge("随包 CAD 文件数量超过限制。")
    if "key" in value and (
        (path and path[-1] in {"scDraft", "modelRef", "preview", "ref"})
        or (
            len(value) == 1
            and isinstance(value["key"], str)
            and re.fullmatch("(sc|shot)[a-z0-9]+", value["key"])
        )
    ):
        raise portable.Invalid("仍有原浏览器的 CAD 索引，请先迁移文件。")
    for key, child in value.items():
        # 仅网格版本下的连接器开关是工程数据。其他 enabled 仍须是禁用的插件字典。
        if key == "enabled" and _connector_path(path):
            if type(child) is not bool or value.get("type") not in ("pin", "bolt"):
                raise portable.Invalid("连接器类型或启用状态无效。")
            continue
        # cae.js 的 MUMPS 内存选项属于 numerics 节点的 v。
        # archiveApplied 还会把 v 单独存为 ceData.appliedParts 中的共享块。
        if (
            key == "memory"
            and child in ("自动", "内存内", "磁盘辅助", "仅估算内存")
            and (numerics or path[-3:] == ("ceData", "appliedParts", None))
        ):
            continue
        field = key.casefold().replace("_", "").replace("-", "")
        if (
            field in _LOCAL_KEYS
            or (field == "allowed" and child is not False)
            or (field == "extconfig" and child != {})
            or (field == "plugevents" and child != [])
            or (
                field == "enabled"
                and (
                    not isinstance(child, dict)
                    or any(flag is not False for flag in child.values())
                )
            )
            or (
                field.endswith("path")
                and isinstance(child, str)
                and re.match(
                    r"^(?:[A-Za-z]:|[/\\]|file:)", child.strip(), re.IGNORECASE
                )
            )
        ):
            raise portable.Invalid("备份含本机配置、会话或执行授权，请先清理。")
        _walk(
            child,
            references,
            (*path, key),
            numerics=(
                path[-2:] == ("nodes", None)
                and key == "v"
                and value.get("id") == "numerics"
            ),
        )


def _system(state: object) -> None:
    if (
        not isinstance(state, dict)
        or state.keys() & {"states", "systems", "catalog"}
        or state.get("mode", "只读") != "只读"
        or not isinstance(state.get("runs"), list)
        or not isinstance(state.get("cadVersions"), list)
        or not isinstance(state.get("enabled"), dict)
        or not isinstance(state.get("snaps", []), list)
    ):
        raise portable.Invalid("请提供单个已清理的系统，包含运行、设计和插件状态。")
    nodes = state.get("nodes")
    if not isinstance(nodes, list) or not nodes:
        raise portable.Invalid("系统缺少工程节点。")
    seen: set[str] = set()
    for node in nodes:
        key = node.get("id") if isinstance(node, dict) else None
        if (
            not isinstance(key, str)
            or not re.fullmatch("[A-Za-z0-9_-]+", key)
            or key in {"__proto__", "prototype", "constructor"}
            or key in seen
            or (not seen and key != "engine")
        ):
            raise portable.Invalid("系统节点标识无效或重复。")
        seen.add(key)
    for snapshot in state.get("snaps", []):
        _system(snapshot.get("data") if isinstance(snapshot, dict) else None)


def encode(value: object) -> bytes:
    return json.dumps(
        value, ensure_ascii=False, allow_nan=False, separators=(",", ":")
    ).encode("utf-8")


def parse(data: bytes, *, envelope: bool = False) -> tuple[dict[str, Any], set[str]]:
    if len(data) > MAX_BODY_BYTES:
        raise portable.TooLarge("系统数据超过 1 MiB。")
    state = decode(data)
    if envelope:
        if not isinstance(state, dict) or state.keys() != {"state"}:
            raise portable.Invalid("导出请求只接受 state。")
        state = state["state"]
    if not isinstance(state, dict):
        raise portable.Invalid("系统数据必须是对象。")
    references: set[str] = set()
    _walk(state, references)
    _system(state)
    # 同时拒绝非有限数值、未配对的 UTF-16 代理以及不可回传的超大状态。
    if len(encode(state)) > MAX_BODY_BYTES:
        raise portable.TooLarge("系统数据超过 1 MiB。")
    return state, references
