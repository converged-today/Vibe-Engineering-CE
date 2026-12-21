"""Flow 端口声明和当前工况的服务端核验，与 flow-bindings.js 使用同一组物理量。"""

import re
from typing import Any

from .project_state import InvalidPatch, _canonical

type Data = dict[str, Any]
_UNITS = {"geometry": "mm", "stress": "MPa", "temperature": "°C", "modes": "Hz"}
_BINDING_FIELDS = {
    "input",
    "rev",
    "vtSnap",
    "mesh",
    "inputVersion",
    "flowMissing",
    "status",
    "value",
    "vtRun",
    "exampleValue",
    "cases",
}


def _ports(state: Data, node: Data, output: bool) -> list[Data]:
    category = node.get("type")
    if category == "plugin":
        ports = node.get("manifest", {}).get("outputs" if output else "inputs")
        if ports is not None:
            if not isinstance(ports, list) or any(
                not isinstance(port, dict) for port in ports
            ):
                raise InvalidPatch("插件端口声明无效。")
            return ports
        if not output and "疲劳" in node.get("name", ""):
            return [{"type": "stress", "unit": "MPa", "name": "stress"}]
    if output and category in ("part", "assembly"):
        return [
            {"type": "geometry", "name": "geometry", "unit": node.get("unit") or "mm"}
        ]
    if output and category == "req":
        return [{"type": "verdict", "name": "verdict", "unit": "1"}]
    if not output and category == "req":
        rows = state.get("lib", {}).get("req", {}).get(node["id"], {}).get("list", [])
        return (
            [{"type": "metric", "name": "metric", "unit": rows[0].get("unit")}]
            if len(rows) == 1
            else []
        )
    if category != "analysis":
        return []
    kind = node.get("kind", "")
    pairs = (
        (
            ("静力|热应力", "stress", "stress"),
            ("传热", "temperature", "temperature"),
            ("模态", "modes", "modes"),
        )
        if output
        else (
            ("", "geometry", "geometry"),
            ("屈曲", "stress", "prestress"),
            ("疲劳", "stress", "stress"),
            ("热应力", "temperature", "temperature"),
            ("谐响应|瞬态", "modes", "modes"),
        )
    )
    values = [
        {"type": t, "unit": _UNITS[t], "name": name}
        for pattern, t, name in pairs
        if re.search(pattern, kind)
    ]
    if output:
        suffix = re.search(r"[\d.]\s*([^\s\d.].*)$", str(node.get("value", "")))
        unit = (
            node.get("metricUnit")
            or node.get("unit")
            or (suffix[1] if suffix else None)
            or (values[0]["unit"] if values else None)
        )
        if unit:
            values.append({"type": "metric", "unit": unit, "name": "metric"})
    return values


def verify(state: Data, edge: Data, source: Data, target: Data) -> None:
    if not all(
        isinstance(edge.get(k), str) and edge[k].strip()
        for k in ("id", "input", "output", "dataType", "unit")
    ):
        raise InvalidPatch("数据连接缺少端口、类型或单位。")
    for prefix, node in (("source", source), ("target", target)):
        version = edge.get(prefix + "Version")
        cases = node.get("cases") or []
        active = state.get("activeCase", {}).get(node["id"])
        case = next(
            (row for row in cases if row.get("id") == active), cases[0] if cases else {}
        )
        if (
            type(version) is not int
            or version < 0
            or version != (node.get("inputVersion") or 0)
            or edge.get(prefix + "Rev") != (node.get("rev") or "")
            or edge.get(prefix + "CaseId") != case.get("id")
            or active
            and active != (case.get("id") or "default")
            or node.get("readOnly")
            or node.get("historic")
            or node.get("standalone")
            or node.get("type") == "plugin"
            and state.get("enabled", {}).get(node.get("plugin") or node.get("name"))
            is False
            or case.get("readOnly")
            or case.get("historic")
            or any(
                row.get(field)
                for row in (node, case)
                for field in (
                    "externalCase",
                    "externalMesh",
                    "externalBinding",
                    "externalSubmissions",
                )
            )
        ):
            raise InvalidPatch("连接的对象版本或工况已过期，或工况不可编辑。")
    if edge.get("sourceSnap") != source.get("vtSnap"):
        raise InvalidPatch("上游快照已过期。")
    sources = _ports(state, source, True)
    targets = _ports(state, target, False)
    options = []
    for port in sources:
        if target.get("type") == "doc":
            targets = [
                {"name": "evidence", "type": port.get("type"), "unit": port.get("unit")}
            ]
        for into in targets:
            if (
                port.get("type") == into.get("type")
                and port.get("unit")
                and port.get("unit") == into.get("unit")
                and all(
                    port.get(k) == into.get(k)
                    for k in ("frame", "coordinate", "format", "scope")
                )
            ):
                options.append(
                    (
                        port.get("name"),
                        into.get("name"),
                        port.get("type"),
                        port.get("unit"),
                    )
                )
                if len(options) > 1 and target.get("type") != "doc":
                    raise InvalidPatch("匹配到多个端口，请明确唯一输入。")
    if (edge["output"], edge["input"], edge["dataType"], edge["unit"]) not in options:
        raise InvalidPatch("连接端口、类型、作用域或单位不匹配。")


def version(node: Data) -> int:
    value = node.get("inputVersion", 0)
    if type(value) is not int or value < 0:
        raise InvalidPatch("输入版本无效。")
    return value


def verify_restore(previous: Data, current: Data) -> None:
    if _canonical(
        {k: v for k, v in previous.items() if k in _BINDING_FIELDS}
    ) != _canonical({k: v for k, v in current.items() if k in _BINDING_FIELDS}):
        raise InvalidPatch("撤销恢复的对象与原保存点不一致。")
