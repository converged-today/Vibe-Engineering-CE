"""第 07 章。服务端固定的咨询 CLI 与只读 MCP stdio 适配器。权限由调用方核对。"""

import math
import os
import re
import subprocess
from collections.abc import Callable
from pathlib import Path
from threading import Event, Lock
from uuid import uuid4

from .actions import valid_frequency
from .process import AdapterError, Channel, Data, decode, run

_PROTOCOL = "2025-06-18"
_ID = re.compile(r"[A-Za-z0-9_.-]{1,128}")
_PRIVATE = re.compile(
    r"[\x00-\x08\x0b-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069]|\\|(?:^|[^\w.])/(?!\s)|\.\.?/"
    r"|(?:password|passwd|secret|token|authorization|api[ _-]?key|private[ _-]?key|credential|口令|密钥|令牌)(?:\s*[:=]|\s+)"
    r"|\bbearer\s+|\bsk-[a-z0-9_-]{8,}|-----BEGIN .*PRIVATE KEY",
    re.IGNORECASE,
)


def _id(value: object) -> str:
    if not isinstance(value, str) or not _ID.fullmatch(value):
        raise AdapterError("适配器标识无效。")
    return value


def _text(value: object, limit: int = 4096) -> str:
    if (
        not isinstance(value, str)
        or not value.strip()
        or len(value) > limit
        or _PRIVATE.search(value)
    ):
        raise AdapterError("消息为空、过长或可能包含路径及凭据。")
    return value


def _cli(channel: Channel, request: Data, version: str) -> Data:
    channel.send(request, last=True)
    reply = channel.read()
    if (
        reply.keys() != {"schema", "request_id", "result"}
        or type(reply["schema"]) is not int
        or reply["schema"] != 1
        or reply["request_id"] != request["request_id"]
        or not isinstance(reply["result"], dict)
    ):
        raise AdapterError("CLI 协议或请求号不匹配。")
    result = reply["result"]
    if request["method"] == "probe":
        if (
            result.keys() != {"version", "logged_in", "capabilities"}
            or result["version"] != version
            or type(result["logged_in"]) is not bool
            or result["capabilities"] != ["ask"]
        ):
            raise AdapterError("CLI 版本、登录状态或咨询能力不匹配。")
        return {**result, "cancellable": True}
    if result.keys() not in ({"text"}, {"text", "proposal"}):
        raise AdapterError("CLI 只能返回咨询文本和受支持的建议。")
    answer: Data = {"text": _text(result["text"], 8192)}
    if "proposal" in result:
        proposal = result["proposal"]
        if (
            not isinstance(proposal, dict)
            or proposal.get("tool") != "setup.apply"
            or not (
                proposal.keys() == {"tool", "node_id", "case_id", "modes"}
                and type(proposal["modes"]) is int
                and 1 <= proposal["modes"] <= 24
                or proposal.keys() == {"tool", "node_id", "case_id", "frequency_hz"}
                and valid_frequency(proposal["frequency_hz"])
                and request["payload"]["context"].get("kind") == "谐响应分析"
                and "frequency_hz" in request["payload"]["context"]
            )
        ):
            raise AdapterError("CLI 提议超出支持范围。")
        for key in ("node_id", "case_id"):
            if _id(proposal[key]) != request["payload"][key]:
                raise AdapterError("CLI 提议不属于本次咨询的对象和工况。")
        answer["proposal"] = proposal
    return answer


def _rpc(channel: Channel, seq: int, method: str, params: Data) -> Data:
    channel.send({"jsonrpc": "2.0", "id": seq, "method": method, "params": params})
    reply = channel.read()
    if (
        reply.keys() != {"jsonrpc", "id", "result"}
        or reply["jsonrpc"] != "2.0"
        or type(reply["id"]) is not int
        or reply["id"] != seq
        or not isinstance(reply["result"], dict)
    ):
        raise AdapterError("MCP 响应无效或工具调用失败。")
    result: Data = reply["result"]
    return result


def _check_tool(tool: Data, query: str | None) -> None:
    schema = tool.get("inputSchema", {})
    fields = schema.get("properties", {})
    annotations = tool.get("annotations", {})
    if (
        annotations.get("readOnlyHint") is not True
        or annotations.get("destructiveHint", False) is not False
        or schema.get("type") != "object"
        or schema.get("required") != ["query"]
        or set(fields) != {"query"}
        or fields["query"].get("type") != "string"
        or set(schema)
        - {
            "type",
            "properties",
            "required",
            "additionalProperties",
            "title",
            "description",
            "$schema",
        }
        or schema.get("additionalProperties", False) is not False
    ):
        raise AdapterError("MCP 工具未声明只读或查询参数不匹配。")
    prop = fields["query"]
    low, high = prop.get("minLength", 0), prop.get("maxLength", 1024)
    if (
        set(prop) - {"type", "title", "description", "minLength", "maxLength"}
        or type(low) is not int
        or type(high) is not int
        or not 0 <= low <= high
        or query is not None
        and not low <= len(query) <= high
    ):
        raise AdapterError("MCP 查询不符合工具参数约束。")


def _output(result: Data, unit: str) -> Data:
    if result.get("isError", False) is not False or set(result) - {
        "content",
        "structuredContent",
        "isError",
        "_meta",
    }:
        raise AdapterError("MCP 查询失败或输出格式无效。")
    value = result.get("structuredContent")
    content = result.get("content", [])
    if content != []:
        if (
            not isinstance(content, list)
            or len(content) != 1
            or content[0].get("type") != "text"
            or not isinstance(content[0].get("text"), str)
        ):
            raise AdapterError("MCP 需要一个结构化查询结果。")
        plain = decode(content[0]["text"])
        if "structuredContent" in result and plain != value:
            raise AdapterError("MCP 文本与结构化输出不一致。")
        if value is None:
            value = plain
    if (
        not isinstance(value, dict)
        or value.keys() != {"value", "unit"}
        or value["unit"] != unit
    ):
        raise AdapterError("MCP 输出字段或单位不匹配。")
    item = value["value"]
    if isinstance(item, str) and unit == "1":
        item = _text(item)
    elif (
        type(item) not in (int, float)
        or not math.isfinite(item)
        or abs(item) > 2**53 - 1
    ):
        raise AdapterError("MCP 数值无效或越界。")
    return {"value": item, "unit": unit}


def _mcp(
    channel: Channel,
    version: str,
    units: dict[str, str],
    tool: str | None,
    query: str | None,
) -> Data:
    init = _rpc(
        channel,
        1,
        "initialize",
        {
            "protocolVersion": _PROTOCOL,
            "capabilities": {},
            "clientInfo": {"name": "Vibe Engineering CE", "version": "1.0.0"},
        },
    )
    if (
        init.get("protocolVersion") != _PROTOCOL
        or not isinstance(init.get("serverInfo", {}).get("name"), str)
        or init.get("serverInfo", {}).get("version") != version
        or not isinstance(init.get("capabilities", {}).get("tools"), dict)
    ):
        raise AdapterError("MCP 版本或工具能力不匹配。")
    channel.send({"jsonrpc": "2.0", "method": "notifications/initialized"})
    listing = _rpc(channel, 2, "tools/list", {})
    tools = listing.get("tools")
    if not isinstance(tools, list) or listing.get("nextCursor") is not None:
        raise AdapterError("MCP 工具清单不完整。")
    # 只在本次子进程协商清单中核对已授权项。额外工具不注册也不返回。
    for name in units:
        matches = [t for t in tools if t.get("name") == name]
        if len(matches) != 1:
            raise AdapterError("MCP 授权工具缺失或重名。")
        _check_tool(matches[0], query if name == tool else None)
    if tool is None:
        return {
            "version": version,
            "logged_in": True,
            "capabilities": list(units),
            "cancellable": True,
        }
    result = _rpc(
        channel, 3, "tools/call", {"name": tool, "arguments": {"query": query}}
    )
    return _output(result, units[tool])


class Runtime:
    def __init__(self, config: dict[str, list[str]]) -> None:
        self._commands: dict[str, tuple[str, ...]] = {}
        if not isinstance(config, dict):
            raise AdapterError("请核对本机适配器配置。")
        for name, argv in config.items():
            if (
                not isinstance(argv, list)
                or not 1 <= len(argv) <= 64
                or any(
                    not isinstance(a, str) or "\0" in a or len(a) > 8192 for a in argv
                )
                or not Path(argv[0]).is_absolute()
                or os.name == "nt"
                and Path(argv[0]).suffix.lower() != ".exe"
            ):
                raise AdapterError("适配器需要本机配置的绝对程序路径和固定参数。")
            self._commands[_id(name)] = tuple(argv)
        self._lock = Lock()
        self._active: dict[str, Event] = {}

    def cancel(self, request_id: str) -> bool:
        with self._lock:
            stop = self._active.get(request_id)
            if stop is None or stop.is_set():
                return False
            stop.set()
            return True

    def _invoke(
        self, manifest: Data, request_id: str, talk: Callable[[Channel], Data]
    ) -> Data:
        argv = self._commands.get(_id(manifest.get("id")))
        if not argv:
            raise AdapterError("本机未配置此适配器。")
        timeout = manifest.get("timeout_ms", 10000)
        if (
            type(timeout) is not int
            or not 1 <= timeout <= 60000
            or not isinstance(request_id, str)
            or not re.fullmatch(r"[a-zA-Z0-9_.:-]{1,128}", request_id)
        ):
            raise AdapterError("请求号或超时配置无效。")
        stop = Event()
        with self._lock:
            if request_id in self._active or len(self._active) >= 8:
                raise AdapterError("请求已在执行或适配器繁忙。")
            self._active[request_id] = stop
        try:
            result = run(argv, timeout, stop, talk)
        except AdapterError:
            raise
        except (OSError, ValueError, RuntimeError, subprocess.SubprocessError):
            raise AdapterError("无法运行本机适配器，请检查配置。") from None
        finally:
            with self._lock:
                self._active.pop(request_id)
        if stop.is_set():
            raise AdapterError("本次适配器请求已取消。")
        return result

    def probe(self, manifest: Data) -> Data:
        request_id = uuid4().hex
        if manifest.get("kind") == "cli":
            return self._consult(manifest, {}, request_id, "probe")
        return self._query(manifest, None, None, request_id)

    def ask(self, manifest: Data, payload: Data, request_id: str) -> Data:
        if (
            not isinstance(payload, dict)
            or payload.keys() != {"question", "node_id", "case_id", "context"}
            or not isinstance(payload["context"], dict)
        ):
            raise AdapterError("咨询上下文无效。")
        context = dict(payload["context"])
        digests = {
            "mesh_digest",
            "step_mesh_id",
            "step_mesh_digest",
            "topology_digest",
            "step_digest",
            "external_mesh_digest",
        }
        if (
            set(context)
            - digests
            - {
                "type",
                "kind",
                "rev",
                "evidence",
                "modes",
                "frequency_hz",
                "mapping",
                "mapping_source",
                "mapping_position",
            }
        ):
            raise AdapterError("咨询仅接受选中对象的摘要。")
        if (
            any(
                not isinstance(context[k], str)
                or not re.fullmatch("[0-9a-f]{64}", context[k])
                for k in digests & context.keys()
            )
            or ("mapping" in context and context["mapping"] != "映射有歧义，需人工复核")
            or (
                "mapping_source" in context
                and (
                    "mapping" not in context
                    or context["mapping_source"]
                    not in ("选中对象", "当前工况", "几何来源")
                )
            )
            or (
                "mapping_position" in context
                and (
                    "mapping_source" not in context
                    or not isinstance(context["mapping_position"], str)
                    or not re.fullmatch(r"H[0-9]{2,4}", context["mapping_position"])
                )
            )
        ):
            raise AdapterError("网格与映射摘要无效。")
        for key, value in context.items():
            if key == "frequency_hz":
                if context.get("kind") != "谐响应分析" or not valid_frequency(value):
                    raise AdapterError("激励频率或适用工况无效。")
                continue
            if key == "modes" and type(value) is int and 1 <= value <= 24:
                continue
            if value != "":
                _text(value, 100)
        summary = {
            "node_id": _id(payload["node_id"]),
            "case_id": _id(payload["case_id"]),
            "question": _text(payload["question"]),
            "context": context,
        }
        return self._consult(manifest, summary, request_id, "ask")

    def _consult(
        self, manifest: Data, payload: Data, request_id: str, method: str
    ) -> Data:
        if manifest.get("kind") != "cli" or manifest.get("capabilities") != ["ask"]:
            raise AdapterError("该清单未声明 CLI 咨询能力。")
        version = _id(manifest.get("version"))
        request = {
            "schema": 1,
            "method": method,
            "request_id": request_id,
            "payload": payload,
        }
        return self._invoke(manifest, request_id, lambda c: _cli(c, request, version))

    def call(self, manifest: Data, tool: str, arguments: Data, request_id: str) -> Data:
        if not isinstance(arguments, dict) or arguments.keys() != {"query"}:
            raise AdapterError("只接受一个查询参数。")
        return self._query(
            manifest, _id(tool), _text(arguments["query"], 1024), request_id
        )

    def _query(
        self, manifest: Data, tool: str | None, query: str | None, request_id: str
    ) -> Data:
        version = _id(manifest.get("version"))
        tools = manifest.get("tools")
        if (
            manifest.get("kind") != "mcp"
            or not isinstance(tools, list)
            or not 1 <= len(tools) <= 64
        ):
            raise AdapterError("该清单未声明只读 MCP 工具。")
        units = {}
        for item in tools:
            if not isinstance(item, dict):
                raise AdapterError("MCP 工具声明无效。")
            units[_id(item.get("name"))] = _text(item.get("unit"), 32)
        if (
            len(units) != len(tools)
            or not isinstance(manifest.get("capabilities"), list)
            or not all(isinstance(name, str) for name in manifest["capabilities"])
            or sorted(units) != sorted(manifest["capabilities"])
            or tool is not None
            and tool not in units
        ):
            raise AdapterError("MCP 工具未获授权或清单不一致。")
        return self._invoke(
            manifest, request_id, lambda c: _mcp(c, version, units, tool, query)
        )
