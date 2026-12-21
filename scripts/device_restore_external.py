"""只读复算 external-mesh-check.js 的自包含实体网格摘要，不解释求解卡片。"""

import math
import re
from typing import Any
from zipfile import ZipFile

from device_restore_binding import Mesh, inspect_binding
from device_restore_elements import SIDES, check_edges, metrics
from vibe_engineering.workspace.portable import Invalid, checked_digest

type Row = dict[str, Any]
type Point = list[float]
_PARAMETERS = {
    "HEADING": (),
    "NODE": ("NSET", "SYSTEM"),
    "ELEMENT": ("TYPE", "ELSET"),
    "NSET": ("NSET", "GENERATE"),
    "ELSET": ("ELSET", "GENERATE"),
    "SURFACE": ("TYPE", "NAME"),
}
_SCALE = {"mm": 1, "cm": 10, "m": 1000}
_LABEL = re.compile(r"[A-Z_][A-Z0-9_.-]{0,79}")
_NUMBER = re.compile(r"[+-]?(?:[0-9]+\.?[0-9]*|\.[0-9]+)(?:[eEdD][+-]?[0-9]+)?")


def _check(ok: object) -> None:
    if not ok:
        raise Invalid("请核对外部网格的原文件、单位、只读检查摘要与未映射状态。")


def _identifier(value: str) -> int:
    _check(value.isascii() and value.isdigit())
    digits = value.lstrip("0")
    _check(0 < len(digits) <= 16 and int(digits) < 2**53)
    return int(digits)


def _coordinate(value: str, scale: int) -> float:
    _check(_NUMBER.fullmatch(value))
    raw = value.upper().replace("D", "E")
    x = float(raw)
    _check(
        math.isfinite(x * scale) and (x or not re.search("[1-9]", raw.split("E")[0]))
    )
    return x


def _header(fields: list[str]) -> tuple[str, str, str, bool, int]:
    kind = fields[0][1:].upper()
    _check(kind in _PARAMETERS)
    options = {}
    for field in fields[1:]:
        key, sep, value = field.upper().partition("=")
        key, value = key.strip(), value.strip()
        _check(key in _PARAMETERS[kind] and key not in options and "=" not in value)
        _check(not sep if key == "GENERATE" else value)
        options[key] = value
    _check(options.get("SYSTEM", "R") == "R")
    width = 0
    if kind == "ELEMENT":
        width = {"C3D4": 4, "C3D8": 8, "C3D10": 10}.get(options.get("TYPE", ""), 0)
        _check(width)
    if kind == "SURFACE":
        _check(options.get("TYPE", "ELEMENT") == "ELEMENT")
    group = {"NODE": "NSET", "ELEMENT": "ELSET"}.get(kind, kind)
    name = options.get("NAME" if kind == "SURFACE" else group, "")
    if name or kind in ("NSET", "ELSET", "SURFACE"):
        _check(_LABEL.fullmatch(name))
    return kind, group, name, "GENERATE" in options, width


def _geometry(
    nodes: dict[int, Point], cells: dict[int, list[int]], scale: int
) -> tuple[Row, set[int]]:
    _check(nodes and cells)
    check_edges(cells)
    axes = list(zip(*nodes.values(), strict=True))
    low = [min(a) * scale for a in axes]
    high = [max(a) * scale for a in axes]
    _check(all(math.isfinite(x - y) for x, y in zip(high, low, strict=True)))
    minimum, first = math.inf, 0
    ratios = {}
    for key, refs in cells.items():
        _check(all(i in nodes for i in refs))
        det, ratio = metrics([nodes[i] for i in refs])
        _check(det > 0 and math.isfinite(det * scale**3))
        if det < minimum:
            minimum, first = det, key
        ratios[key] = ratio
        _check(math.isfinite(ratios[key]))
    worst = max(ratios.values())
    # V8 的 Math.hypot 与 math.dist 可相差末位，并列时保留浏览器记录的单元号。
    tied = {
        k for k, ratio in ratios.items() if math.isclose(ratio, worst, rel_tol=1e-14)
    }
    return {
        "points": len(nodes),
        "count": len(cells),
        "minDet": minimum,
        "minElement": first,
        "bounds_mm": low + high,
        "worst": worst,
    }, tied


def _read(data: bytes, scale: int) -> tuple[Row, set[int], Mesh]:
    nodes: dict[int, Point] = {}
    cells: dict[int, list[int]] = {}
    connections: set[tuple[int, ...]] = set()
    # 冻结输入按 INP 中首次出现的顺序写出，不能用无序集合。
    groups: dict[tuple[str, str], tuple[int, dict[int | str, None]]] = {}
    section = ""
    pending = False
    continued: list[str] = []
    members = 0
    for line, raw in enumerate(re.split(r"\r\n?|\n", data.decode("utf-8-sig")), 1):
        raw = raw.strip()
        if not raw or raw.startswith("**"):
            continue
        _check(
            len(raw.encode("utf-16-le")) <= 16384
            and not re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", raw)
        )
        fields = [f.strip() for f in raw.removesuffix(",").split(",")]
        if raw.startswith("*"):
            _check(not pending and not continued)
            section, kind, name, generate, width = _header(fields)
            pending = section != "HEADING"
            if name:
                group = groups.setdefault((kind, name), (line, {}))[1]
                _check(len(groups) <= 256)
            continue
        _check(section)
        if section == "HEADING":
            continue
        if section == "ELEMENT" and width == 10:
            fields = continued + fields
            continued = []
            if len(fields) < 11 and raw.endswith(","):
                continued = fields
                continue
        pending = False
        added: list[int | str] | range
        if section in ("NODE", "ELEMENT"):
            key = _identifier(fields[0])
            if section == "NODE":
                _check(len(fields) == 4 and key not in nodes)
                nodes[key] = [_coordinate(v, scale) for v in fields[1:]]
            else:
                _check(len(fields) == width + 1 and key not in cells)
                refs = [_identifier(v) for v in fields[1:]]
                _check(len(set(refs)) == width)
                # 只取角点。更换单元号、局部顺序或四面体阶次均不能重复占用同一体积。
                corners = tuple(sorted(refs[: 8 if width == 8 else 4]))
                if corners in connections:
                    raise Invalid("外部网格存在角点连接重复的实体单元。")
                connections.add(corners)
                cells[key] = refs
            if not name:
                continue
            added = [key]
        elif section == "SURFACE":
            _check(len(fields) == 2 and re.fullmatch("S[1-6]", fields[1].upper()))
            label = fields[0].upper()
            if not _LABEL.fullmatch(label):
                label = str(_identifier(label))
            added = [label + "," + fields[1].upper()]
        elif generate:
            _check(len(fields) in (2, 3))
            start, end, step = [_identifier(v) for v in fields] + (
                [1] if len(fields) == 2 else []
            )
            _check(end >= start and (end - start) % step == 0)
            added = range(start, end + 1, step)
        else:
            added = [_identifier(v) for v in fields]
        members += len(added)
        _check(members <= 500000)
        group.update(dict.fromkeys(added))
    _check(not pending and not continued)
    sets = []
    max_side = {
        name: min(
            (len(SIDES[len(cells[i])]) for i in items if type(i) is int and i in cells),
            default=0,
        )
        for (kind, name), (_, items) in groups.items()
        if kind == "ELSET"
    }
    for (kind, name), (line, items) in groups.items():
        if kind == "SURFACE":
            for item in items:
                target, side = str(item).split(",")
                if target.isdigit():
                    _check(
                        int(target) in cells
                        and int(side[1]) <= len(SIDES[len(cells[int(target)])])
                    )
                else:
                    _check(int(side[1]) <= max_side.get(target, 0))
        else:
            _check(all(i in (nodes if kind == "NSET" else cells) for i in items))
        sets.append({"kind": kind, "name": name, "line": line, "count": len(items)})
    summary, tied = _geometry(nodes, cells, scale)
    kinds = sorted({f"C3D{len(ids)}" for ids in cells.values()})
    if kinds != ["C3D4"]:
        summary["element_types"] = kinds
    summary.update(
        sets=sets,
        issues=[],
        errors=0,
        bad=0,
        element_type=kinds[0] if len(kinds) == 1 else "MIXED",
        bound=False,
        mapped=False,
    )
    return (
        summary,
        tied,
        Mesh(
            {i: [x * scale for x in xyz] for i, xyz in nodes.items()},
            cells,
            {
                kind + ":" + name: list(items)
                for (kind, name), (_, items) in groups.items()
            },
        ),
    )


def inspect_external(state: Row, archive: ZipFile, roles: dict[int, str]) -> None:
    pending: dict[tuple[str, str], list[Row]] = {}
    systems = [state]
    while systems:
        current = systems.pop()
        systems.extend(snapshot["data"] for snapshot in current.get("snaps", []))
        inputs = {
            node["id"]
            for node in current["nodes"]
            if node["type"] in {"assembly", "part"}
        }
        nodes = {node["id"]: node for node in current["nodes"]}
        sources = [(current, current), *((node, node) for node in nodes.values())]
        for part in current.get("vt", {}).get("parts", {}).values():
            for entry in part["entries"].values():
                for key, cached in entry["states"].items():
                    sources.append((nodes[key], cached))
        # V/T 缓存独立保存每个方案的输入，但分析类别仍由原节点确定。
        for node, record in sources.copy():
            if "externalCaseSchema" in record:
                schema = record["externalCaseSchema"]
                _check(
                    node.get("type") == "analysis"
                    and type(schema) is int
                    and schema == 1
                )
            for index, case in enumerate(record.get("cases", [])):
                if any(
                    k in case
                    for k in ("externalCase", "externalMesh", "externalBinding")
                ):
                    _check(
                        index > 0
                        and node.get("type") == "analysis"
                        and case.get("externalCase") is True
                        and not case.get("historic")
                        and not case.get("value")
                    )
                    sources.append((node, case))
        for node, owner in sources:
            if "externalMesh" not in owner:
                _check("externalBinding" not in owner)
                continue
            if node is not current and node["type"] == "analysis":
                _check(
                    node.get("input") in inputs and node["input"] == node.get("parent")
                )
                kind = {"静力分析": "static", "模态分析": "frequency"}.get(
                    node.get("kind", "")
                )
                _check(kind is not None)
                if "externalBinding" in owner:
                    binding = owner["externalBinding"]
                    _check(
                        isinstance(binding, dict) and binding.get("analysis") == kind
                    )
            else:
                _check(node is current or node["type"] == "part")
            item = owner["externalMesh"]
            _check(isinstance(item, dict))
            name, ref, unit = item.get("name"), item.get("source"), item.get("unit")
            _check(
                isinstance(name, str)
                and re.fullmatch(r"[^/\\:\x00-\x1f]*\.(?:inp|txt)", name, re.IGNORECASE)
            )
            _check(isinstance(unit, str) and unit in _SCALE)
            _check(isinstance(ref, dict) and ref.keys() == {"blob_sha256"})
            digest = checked_digest(ref["blob_sha256"])
            # 同一份 INP 可被单独复查，其只读摘要仍不得成为 STEP 版本或求解输入。
            roles[id(ref)] = "mesh"
            pending.setdefault((digest, unit), []).append(owner)
    for (digest, unit), owners in pending.items():
        try:
            entry = archive.getinfo("blobs/" + digest)
            _check(0 < entry.file_size <= 2 * 1024 * 1024)
            expected, tied, mesh = _read(archive.read(entry), _SCALE[unit])
        except (UnicodeDecodeError, KeyError) as exc:
            raise Invalid("外部网格文件缺失或编码错误。") from exc
        for owner in owners:
            item = owner["externalMesh"]
            name, ref = item["name"], item["source"]
            worst, cell = item.get("worst"), item.get("worstElement")
            _check(
                type(worst) in (int, float)
                and math.isclose(worst, expected["worst"], rel_tol=1e-14)
            )
            _check(type(cell) is int and cell in tied)
            _check(item.get("mapped") is False and item.get("bound") is False)
            # Python 中 True == 1，不能把布尔值误当作检查统计或坐标。
            _check(
                all(
                    type(item.get(k)) is int
                    for k in ("points", "count", "minElement", "errors", "bad")
                )
            )
            _check(type(item.get("minDet")) in (int, float))
            _check(
                item
                == dict(
                    expected,
                    name=name,
                    source=ref,
                    unit=unit,
                    worst=worst,
                    worstElement=cell,
                )
            )
            _check(all(type(x) in (int, float) for x in item["bounds_mm"]))
            _check(
                all(
                    type(s["line"]) is int and type(s["count"]) is int
                    for s in item["sets"]
                )
            )
            if "externalBinding" in owner:
                inspect_binding(owner["externalBinding"], mesh, digest, unit)
