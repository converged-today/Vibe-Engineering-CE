"""CE 直边四面体的只读质量报告。Gmsh 隔离进程以 -I -S 运行，只使用标准库。"""

import json
import math
import re
from collections.abc import Sequence, Sized
from hashlib import sha256
from itertools import batched
from numbers import Integral, Real
from typing import Any

_MAX_NODES = 12000
_MAX_CELLS = 30000
_WIDTH = {"C3D4": 4, "C3D10": 10}
_COORD = re.compile(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[Ee][+-]?[0-9]+)?")
# CalculiX 顺序，与 step_worker 的导出和 step_topology 的 S1..S4 对齐。
_EDGES = ((0, 1), (1, 2), (2, 0), (0, 3), (1, 3), (2, 3))
_SIDES = ((0, 1, 2), (0, 1, 3), (1, 2, 3), (0, 2, 3))
type _Vec = tuple[float, float, float]
type _Side = tuple[int, int]


def _number(value: Any) -> float:
    if isinstance(value, Real) and not isinstance(value, bool):
        try:
            result = float(value)
        except OverflowError as exc:
            raise ValueError("网格数值越界。") from exc
        if math.isfinite(result):
            return result
    raise ValueError("网格坐标或质量指标无效。")


def _id(value: Any, limit: int) -> int:
    if type(value) is not int or not 1 <= value <= limit:
        raise ValueError("网格编号无效或越界。")
    return value


def _minus(a: _Vec, b: _Vec) -> _Vec:
    return a[0] - b[0], a[1] - b[1], a[2] - b[2]


def _cross(a: _Vec, b: _Vec) -> _Vec:
    return (
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    )


def _metrics(p: list[_Vec]) -> tuple[float, float, float | None]:
    # 对直边单元，正四面体到实际单元的仿射映射 A 的 SICN 处处相等。
    # 3 det(A) / (||A||F ||adj(A)||F) 可用六边长和四个二倍面积直接求出。
    a, b, c = (_minus(x, p[0]) for x in p[1:4])
    normal = _cross(b, c)
    det = math.sumprod(a, normal)
    lengths = [math.dist(p[i], p[j]) for i, j in _EDGES]
    shortest = min(lengths)
    ratio = _number(max(lengths) / shortest) if shortest else None
    if not det or not shortest:
        return 0.0, 0.0, ratio
    faces = (normal, _cross(a, b), _cross(a, c), _cross(_minus(b, a), _minus(c, a)))
    areas = math.hypot(*(x for n in faces for x in n))
    denom = math.hypot(*lengths) * areas
    if not denom:
        raise ValueError("单元尺度不足以计算 minSICN。")
    sicn = 6 * det / denom
    return sicn, det, ratio


def _components(
    rows: list[list[int]],
) -> tuple[list[int], set[_Side]]:
    """沿共享单元侧建立连通分量。不同体即使贴合，导出节点也各自独立。"""
    sides: dict[tuple[int, ...], _Side | None] = {}
    neighbors: list[list[int]] = [[] for _ in rows]
    seen = set()
    for i, row in enumerate(rows):
        corners = tuple(sorted(row[:4]))
        if corners in seen:
            raise ValueError(f"单元 {i + 1} 的角点连接重复。")
        seen.add(corners)
        for s, indices in enumerate(_SIDES, 1):
            key = tuple(sorted(row[j] for j in indices))
            if key not in sides:
                sides[key] = (i + 1, s)
                continue
            other = sides[key]
            if other is None:
                raise ValueError(f"单元 {i + 1} 的 S{s} 是非流形面。")
            j = other[0] - 1
            neighbors[i].append(j)
            neighbors[j].append(i)
            sides[key] = None
    component = [-1] * len(rows)
    for seed in range(len(rows)):
        if component[seed] != -1:
            continue
        stack = [seed]
        component[seed] = seed
        while stack:
            for j in neighbors[stack.pop()]:
                if component[j] == -1:
                    component[j] = seed
                    stack.append(j)
    return component, {pair for pair in sides.values() if pair is not None}


def _unique(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("面拓扑字段重复。")
    return obj


def _bodies(data: bytes, topology: bytes | None, rows: list[list[int]]) -> list[int]:
    if not isinstance(topology, bytes) or not 0 < len(topology) <= 4 * 1024**2:
        raise ValueError("缺少有效面拓扑，无法核实单元所属实体。")
    try:
        mapping = json.loads(topology.decode("utf-8"), object_pairs_hook=_unique)
    except RecursionError as exc:
        raise ValueError("面拓扑嵌套过深。") from exc
    if (
        not isinstance(mapping, dict)
        or mapping.keys() != {"schema", "mesh_sha256", "faces"}
        or _id(mapping["schema"], 1) != 1
        or mapping["mesh_sha256"] != sha256(data).hexdigest()
        or not isinstance(mapping["faces"], list)
        or not 1 <= len(mapping["faces"]) <= 4 * len(rows)
    ):
        raise ValueError("面拓扑与网格不匹配。")
    component, exterior = _components(rows)
    owners: dict[int, int] = {}
    for i, face in enumerate(mapping["faces"], 1):
        if (
            not isinstance(face, dict)
            or face.keys() != {"id", "body", "kind", "sides"}
            or _id(face["id"], i) != i
            or not isinstance(face["kind"], str)
            or not face["kind"].strip()
            or not isinstance(face["sides"], list)
            or not face["sides"]
        ):
            raise ValueError(f"面 {i} 的拓扑数据无效。")
        body = _id(face["body"], 64)
        for pair in face["sides"]:
            if not isinstance(pair, list) or len(pair) != 2:
                raise ValueError(f"面 {i} 的单元侧无效。")
            e, s = _id(pair[0], len(rows)), _id(pair[1], 4)
            if (e, s) not in exterior:
                raise ValueError(f"单元 {e} 的 S{s} 重复或属于内部面。")
            exterior.remove((e, s))
            key = component[e - 1]
            if owners.setdefault(key, body) != body:
                raise ValueError(f"单元 {e} 的实体归属冲突。")
    if exterior or owners.keys() != set(component):
        raise ValueError("面拓扑未完整覆盖网格外表面或存在无归属单元。")
    if len(set(owners.values())) != len(owners):
        raise ValueError("同一实体对应多个不连通的网格。")
    return [owners[k] for k in component]


def _report(
    points: list[list[float]],
    rows: list[list[int]],
    bodies: list[int],
    width: int,
    sicn: Sequence[float] | None = None,
) -> dict[str, Any]:
    if not 4 <= len(points) <= _MAX_NODES or not 1 <= len(rows) <= _MAX_CELLS:
        raise ValueError("网格为空或超过节点、单元上限。")
    xyz: list[_Vec] = []
    for i, point in enumerate(points, 1):
        if not isinstance(point, list) or len(point) != 4 or _id(point[0], i) != i:
            raise ValueError(f"节点 {i} 编号或坐标不完整。")
        x, y, z = map(_number, point[1:])
        if max(abs(x), abs(y), abs(z)) > 1e30:
            raise ValueError(f"节点 {i} 坐标越界。")
        xyz.append((x, y, z))
    node_body = [0] * len(points)
    mids: dict[tuple[int, int], int] = {}
    corners: set[int] = set()
    cells = []
    for i, (row, body) in enumerate(zip(rows, bodies, strict=True), 1):
        _id(body, 64)
        if not isinstance(row, list) or len(row) != width:
            raise ValueError(f"单元 {i} 的节点数无效。")
        for n in row:
            _id(n, len(points))
            if node_body[n - 1] not in (0, body):
                raise ValueError(f"节点 {n} 归属多个实体。")
            node_body[n - 1] = body
        if len(set(row)) != width:
            raise ValueError(f"单元 {i} 节点编号重复。")
        p = [xyz[n - 1] for n in row]
        if width == 10:
            corners.update(row[:4])
            for (j, k), mid in zip(_EDGES, row[4:], strict=True):
                edge = min(row[j], row[k]), max(row[j], row[k])
                center = tuple((a + b) / 2 for a, b in zip(p[j], p[k], strict=True))
                if mids.setdefault(edge, mid) != mid or math.dist(
                    center, xyz[mid - 1]
                ) > 1e-7 * math.dist(p[j], p[k]):
                    raise ValueError(f"单元 {i} 的中间节点与直边不匹配。")
        q, det, ratio = _metrics(p)
        if sicn is not None:
            value = _number(sicn[i - 1])
            if abs(value) > 1 + 1e-12 or not math.isclose(
                value, q, rel_tol=1e-7, abs_tol=1e-9
            ):
                raise ValueError(f"单元 {i} 的 minSICN 与坐标不匹配。")
            q = value
        cells.append(
            {
                "id": i,
                "body": body,
                "nodes": row,
                "min_sicn": q,
                "det_jac_mm3": det,
                "edge_ratio": ratio,
            }
        )
    if corners.intersection(mids.values()) or len(set(mids.values())) != len(mids):
        raise ValueError("二阶中间节点重复或与角点混用。")
    if node_body != sorted(node_body) or set(node_body) != set(
        range(1, max(bodies) + 1)
    ):
        raise ValueError("存在孤立节点或实体编号与导出节点不符。")
    if sicn is not None:
        # INP 的面拓扑已在 _bodies 中核实。临时报告只有单元归属，须独立核查连通性。
        component, _ = _components(rows)
        if len(set(component)) != len(set(bodies)):
            raise ValueError("实体编号与网格连通性不符。")
    return {
        "schema": 1,
        "element_type": f"C3D{width}",
        "points": points,
        "cells": cells,
    }


def from_inp(data: bytes, topology: bytes | None) -> dict[str, Any]:
    """只读 CE 导出的两个数据段，体号来自该网格的完整外表面映射。"""
    if not isinstance(data, bytes) or not 0 < len(data) <= 2 * 1024**2:
        raise ValueError("网格文件为空或过大。")
    lines = iter(data.decode("ascii").splitlines())
    if next(lines, None) != "*NODE":
        raise ValueError("缺少网格节点段。")
    points: list[list[float]] = []
    for i, line in enumerate(lines, 1):
        if line.startswith("*"):
            break
        fields = line.split(",")
        if (
            len(fields) != 4
            or fields[0] != str(i)
            or i > _MAX_NODES
            or not all(_COORD.fullmatch(v) for v in fields[1:])
        ):
            raise ValueError(f"节点 {i} 编号、数量或坐标异常。")
        points.append([i, *map(float, fields[1:])])
    else:
        raise ValueError("缺少网格单元段。")
    headers = {f"*ELEMENT,TYPE={kind},ELSET=SOLID": w for kind, w in _WIDTH.items()}
    if line not in headers:
        raise ValueError("仅支持 CE 导出的 C3D4 或直边 C3D10。")
    width = headers[line]
    rows = []
    for i, line in enumerate(lines, 1):
        fields = line.split(",")
        if (
            len(fields) != width + 1
            or fields[0] != str(i)
            or i > _MAX_CELLS
            or not all(n.isdecimal() for n in fields[1:])
        ):
            raise ValueError(f"单元 {i} 编号或连接异常。")
        rows.append([_id(int(n), len(points)) for n in fields[1:]])
    return _report(points, rows, _bodies(data, topology, rows), width)


def _tag(value: int) -> int:
    # Gmsh 可返回整数数组。导出 JSON 仅保留内建整数和浮点数。
    if isinstance(value, bool) or not isinstance(value, Integral) or value <= 0:
        raise ValueError("Gmsh 标签须为正整数。")
    return int(value)


def from_worker(
    labels: Sequence[int],
    coords: Sequence[float],
    flat: Sequence[int],
    bodies: Sequence[int],
    width: int,
    sicn: Sequence[float],
) -> dict[str, Any]:
    """截取当前 Gmsh 尝试，沿用 _write_mesh 的按体拆点和单元编号。"""
    if (
        not all(isinstance(a, Sized) for a in (labels, coords, flat, bodies, sicn))
        or type(width) is not int
        or width not in (4, 10)
        or not 4 <= len(labels) <= _MAX_NODES
        or not 1 <= len(bodies) <= _MAX_CELLS
        or len(coords) != 3 * len(labels)
        or len(flat) != width * len(bodies)
        or len(sicn) != len(bodies)
    ):
        raise ValueError("Gmsh 网格数组长度或类型异常。")
    raw = dict(zip(map(_tag, labels), batched(map(_number, coords), 3), strict=True))
    bodies = list(map(_tag, bodies))
    flat = list(map(_tag, flat))
    if len(raw) != len(labels) or not raw.keys() >= set(flat):
        raise ValueError("Gmsh 节点标签重复或缺失。")
    used = sorted(
        {
            (b, n)
            for b, row in zip(bodies, batched(flat, width), strict=True)
            for n in row
        }
    )
    if len(used) > _MAX_NODES:
        raise ValueError("按实体拆分后超过节点上限。")
    ids = {key: i for i, key in enumerate(used, 1)}
    points = [[i, *raw[n]] for (_, n), i in ids.items()]
    rows = []
    for body, cell in zip(bodies, batched(flat, width), strict=True):
        row = [ids[body, n] for n in cell]
        if width == 10:
            row[8], row[9] = row[9], row[8]
        rows.append(row)
    return _report(points, rows, bodies, width, sicn)


def validate_report(report: dict[str, Any]) -> None:
    """复核临时 JSON 的编号、实体、单元连接和三项指标，保留失败单元的有向值。"""
    if (
        not isinstance(report, dict)
        or report.keys() != {"schema", "element_type", "points", "cells"}
        or _id(report["schema"], 1) != 1
        or not isinstance(report["element_type"], str)
        or report["element_type"] not in _WIDTH
        or not isinstance(report["points"], list)
        or not isinstance(report["cells"], list)
        or not 1 <= len(report["cells"]) <= _MAX_CELLS
    ):
        raise ValueError("网格质量报告结构异常。")
    width = _WIDTH[report["element_type"]]
    rows, bodies, sicn = [], [], []
    for i, cell in enumerate(report["cells"], 1):
        if (
            not isinstance(cell, dict)
            or cell.keys()
            != {"id", "body", "nodes", "min_sicn", "det_jac_mm3", "edge_ratio"}
            or _id(cell["id"], i) != i
        ):
            raise ValueError(f"单元 {i} 的质量记录异常。")
        rows.append(cell["nodes"])
        bodies.append(cell["body"])
        sicn.append(cell["min_sicn"])
    check = _report(report["points"], rows, bodies, width, sicn)
    for cell, actual in zip(report["cells"], check["cells"], strict=True):
        for key in ("det_jac_mm3", "edge_ratio"):
            if actual[key] is None and cell[key] is None:
                continue
            if actual[key] is None or not math.isclose(
                _number(cell[key]), actual[key], rel_tol=1e-12
            ):
                raise ValueError(f"单元 {cell['id']} 的质量指标与坐标不符。")
