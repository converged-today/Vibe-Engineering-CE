"""从 B5 INP 和 topology.json 重建连接器所在实体、完整圆柱与端部圆周。"""

import json
import math
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from hashlib import sha256
from pathlib import Path

from . import model_input as inp
from . import step_mesh
from .contact_geometry import Strict, _cross, _minus, _Topology, unique_keys
from .model_input import InvalidModel, Vector
from .step_topology import _SIDES

type Side = tuple[int, int]
type Edge = tuple[int, int]
type Points = dict[int, Vector]
# 角点按 CalculiX 顺序，二阶节点沿这六条棱。
_EDGES = ((0, 1), (1, 2), (2, 0), (0, 3), (1, 3), (2, 3))


class Cylinder(Strict):
    axis: Vector
    center_mm: Vector
    radius_mm: float
    length_mm: float
    planes: list[int]


@dataclass
class Rim:
    nodes: set[int]
    sides: set[Side]


@dataclass
class Face:
    id: int
    body: int
    kind: str
    triangles: dict[Side, tuple[int, ...]]
    nodes: set[int]
    cylinder: Cylinder | None = None
    rims: dict[int, Rim] = field(default_factory=dict)
    normal: Vector | None = None
    origin: Vector | None = None


def _scale(a: Vector, k: float) -> Vector:
    return a[0] * k, a[1] * k, a[2] * k


def _dot(a: Vector, b: Vector) -> float:
    return math.sumprod(a, b)


def _edge(i: int, j: int) -> Edge:
    return (i, j) if i < j else (j, i)


def _boundary(model: inp._Input) -> tuple[dict[Side, tuple[int, ...]], dict[int, int]]:
    """重建连通体。重合坐标不等同于共享节点，内部面必须成对。"""
    pending: dict[tuple[int, ...], Side] = {}
    closed: set[tuple[int, ...]] = set()
    external: dict[Side, tuple[int, ...]] = {}
    links: dict[int, list[int]] = defaultdict(list)
    mids: dict[Edge, int] = {}
    corners: set[int] = set()
    for e, (kind, row) in model.elements.items():
        if not model.nodes.keys() >= set(row):
            raise InvalidModel(f"单元 {e} 缺少节点。")
        pts = [model.nodes[n] for n in row]
        inp._geometry(kind, pts)
        if len(row) == 10:
            corners.update(row[:4])
            for (i, j), mid in zip(_EDGES, row[4:], strict=True):
                center = _minus(pts[i], _scale(_minus(pts[i], pts[j]), 0.5))
                if mids.setdefault(_edge(row[i], row[j]), mid) != mid or math.dist(
                    center, model.nodes[mid]
                ) > 1e-7 * math.dist(pts[i], pts[j]):
                    raise InvalidModel(f"单元 {e} 的中间节点与直边不符。")
        for s, indices in enumerate(_SIDES, 1):
            tri = tuple(row[i] for i in indices if i < len(row))
            key = tuple(sorted(tri[:3]))
            if key in closed:
                raise InvalidModel(f"单元 {e} 的 S{s} 非流形。")
            if key in pending:
                pair = pending.pop(key)
                other = pair[0]
                u, v, w = external.pop(pair)[:3]
                # B5 的 S1、S4 顺序与外法向相反，按同一方向比较两侧的角点。
                if (pair[1] in (1, 4)) == (s in (1, 4)):
                    v, w = w, v
                if tri[:3] not in ((u, v, w), (v, w, u), (w, u, v)):
                    raise InvalidModel(f"单元 {e} 与 {other} 内部面方向冲突。")
                closed.add(key)
                links[e].append(other)
                links[other].append(e)
            else:
                pending[key] = e, s
                external[e, s] = tri
    if len(set(mids.values())) != len(mids) or corners.intersection(mids.values()):
        raise InvalidModel("二阶中间节点重复或与角点混用。")
    component: dict[int, int] = {}
    used: set[int] = set()
    for seed in model.elements:
        if seed in component:
            continue
        stack = [seed]
        nodes: set[int] = set()
        while stack:
            cell = stack.pop()
            if cell not in component:
                component[cell] = seed
                nodes.update(model.elements[cell][1])
                stack.extend(links[cell])
        if used & nodes:
            raise InvalidModel("不同实体须使用独立的节点编号。")
        used.update(nodes)
    if used != model.nodes.keys():
        raise InvalidModel("网格中存在孤立节点。")
    return external, component


def _check_patch(triangles: dict[Side, tuple[int, ...]]) -> None:
    """同一 OCC 面必须沿边连通，排除不同面互换三角片而总覆盖不变。"""
    pending: dict[Edge, Side] = {}
    graph: dict[Side, list[Side]] = defaultdict(list)
    for side, tri in triangles.items():
        for i in range(3):
            key = _edge(tri[i], tri[(i + 1) % 3])
            if key in pending:
                other = pending.pop(key)
                graph[side].append(other)
                graph[other].append(side)
            else:
                pending[key] = side
    stack = [next(iter(triangles))]
    seen: set[Side] = set()
    while stack:
        current = stack.pop()
        if current not in seen:
            seen.add(current)
            stack.extend(graph[current])
    if len(seen) != len(triangles):
        raise InvalidModel("面拓扑存在不连通的单元侧。")


def _loops(face: Face) -> list[list[int]]:
    # 半圆缺口只有一个轮廓，横向开孔会增加或切断轮廓。
    counts: Counter[Edge] = Counter()
    for tri in face.triangles.values():
        a, b, c = tri[:3]
        counts.update((_edge(a, b), _edge(b, c), _edge(c, a)))
    links: dict[int, list[int]] = defaultdict(list)
    for (i, j), count in counts.items():
        if count == 1:
            links[i].append(j)
            links[j].append(i)
        elif count != 2:
            return []
    if any(len(v) != 2 for v in links.values()):
        return []
    loops: list[list[int]] = []
    while links:
        first = node = next(iter(links))
        loop: list[int] = []
        previous = -1
        while node in links:
            loop.append(node)
            a, b = links.pop(node)
            previous, node = node, b if a == previous else a
        if node != first or len(loop) < 3 or len(loops) >= 2:
            return []
        loops.append(loop)
    return loops


def _cylinder(face: Face, pts: Points, loops: list[list[int]]) -> Cylinder | None:
    if len(loops) != 2:
        return None
    # 只用角点拟合。直边 C3D10 的中间节点在弦上，不在圆周上。
    ring = [pts[i] for i in loops[0]]
    a = ring[0]
    u = _minus(max(ring, key=lambda p: math.dist(p, a)), a)
    v = max((_minus(p, a) for p in ring), key=lambda w: math.hypot(*_cross(u, w)))
    n = _cross(u, v)
    norm = math.hypot(*n)
    if norm <= 1e-12 * _dot(u, u):
        return None
    axis = _scale(n, 1 / norm)
    offset = _scale(
        _minus(_scale(_cross(v, n), _dot(u, u)), _scale(_cross(u, n), _dot(v, v))),
        0.5 / norm**2,
    )
    origin = _minus(a, _scale(offset, -1))
    radius = math.hypot(*offset)
    tol = max(1e-8, radius * 1e-6)
    length = _dot(axis, _minus(pts[loops[1][0]], origin))
    if abs(length) <= tol:
        return None
    if length < 0:
        axis = _scale(axis, -1)
        length = -length
    for loop, height in zip(loops, (0.0, length), strict=True):
        circle: list[Vector] = []
        for i in loop:
            p = _minus(pts[i], origin)
            if abs(_dot(axis, p) - height) > tol:
                return None
            circle.append(_minus(p, _scale(axis, height)))
        turns = [
            math.atan2(_dot(axis, _cross(p, q)), _dot(p, q))
            for p, q in zip(circle, circle[1:] + circle[:1], strict=True)
        ]
        if min(turns) * max(turns) <= 0 or abs(abs(math.fsum(turns)) - math.tau) > 1e-6:
            return None
    for i in {i for tri in face.triangles.values() for i in tri[:3]}:
        p = _minus(pts[i], origin)
        if (
            not -tol <= _dot(axis, p) <= length + tol
            or abs(math.hypot(*_cross(p, axis)) - radius) > tol
        ):
            return None
    center = _minus(origin, _scale(axis, -0.5 * length))
    return Cylinder(
        axis=axis, center_mm=center, radius_mm=radius, length_mm=length, planes=[]
    )


def coaxial(a: Cylinder, b: Cylinder) -> bool:
    return math.hypot(*_cross(a.axis, b.axis)) <= 1e-6 and math.hypot(
        *_cross(_minus(a.center_mm, b.center_mm), a.axis)
    ) <= max(1e-8, min(a.radius_mm, b.radius_mm) * 1e-6)


def _features(faces: dict[int, Face], pts: Points) -> None:
    # 一条圆边由相邻平面和圆柱面唯一指认，只接受整圈同属一个平面的情形。
    planes: dict[Edge, tuple[int, Side, int | None]] = {}
    for f in faces.values():
        if f.kind != "Plane":
            continue
        a, b, c = (pts[i] for i in next(iter(f.triangles.values()))[:3])
        normal = _cross(_minus(b, a), _minus(c, a))
        f.normal = _scale(normal, 1 / math.hypot(*normal))
        f.origin = a
        if any(
            abs(_dot(_minus(pts[i], a), f.normal))
            > 1e-7 * max(1.0, math.dist(pts[i], a))
            for i in f.nodes
        ):
            raise InvalidModel(f"面 {f.id} 与平面类型不符。")
        for side, tri in f.triangles.items():
            for i in range(3):
                planes[_edge(tri[i], tri[(i + 1) % 3])] = (
                    f.id,
                    side,
                    tri[i + 3] if len(tri) == 6 else None,
                )
    for f in faces.values():
        if f.kind != "Cylinder":
            continue
        loops = _loops(f)
        f.cylinder = _cylinder(f, pts, loops)
        if f.cylinder is None:
            continue
        for loop in loops:
            edges = [
                _edge(i, j) for i, j in zip(loop, loop[1:] + loop[:1], strict=True)
            ]
            if not all(e in planes for e in edges):
                continue
            ids = {planes[e][0] for e in edges}
            if len(ids) == 1:
                plane = ids.pop()
                nodes = set(loop)
                nodes.update(mid for e in edges if (mid := planes[e][2]) is not None)
                f.rims[plane] = Rim(nodes, {planes[e][1] for e in edges})
        f.cylinder.planes = sorted(f.rims)


def inspect(mesh: bytes, topology: bytes, solids: int | None = None) -> dict[int, Face]:
    """也供便携包恢复在无本机 STEP 缓存时对原始字节进行复核。"""
    data = _Topology.model_validate(json.loads(topology, object_pairs_hook=unique_keys))
    if data.mesh_sha256 != sha256(mesh).hexdigest():
        raise InvalidModel("面拓扑与网格不符。")
    model = inp._Input()
    cards = list(inp._cards(mesh.decode("ascii")))
    if (
        len(cards) != 2
        or cards[0][1:3] != ("NODE", {})
        or cards[1][1] != "ELEMENT"
        or cards[1][2]
        not in ({"TYPE": "C3D4", "ELSET": "SOLID"}, {"TYPE": "C3D10", "ELSET": "SOLID"})
    ):
        raise InvalidModel("连接器需使用 STEP 一次或二次四面体纯网格。")
    for _, key, args, rows in cards:
        model.card(key, args, rows)
    external, component = _boundary(model)
    if solids is None:
        solids = len(set(component.values()))
    if not 1 <= solids <= 64:
        raise InvalidModel("实体数无效。")
    owners: dict[int, int] = {}
    faces: dict[int, Face] = {}
    for face in data.faces:
        if face.id in faces or face.body > solids:
            raise InvalidModel(f"面 {face.id} 编号重复或实体错误。")
        triangles: dict[Side, tuple[int, ...]] = {}
        for pair in face.sides:
            if len(pair) != 2 or (pair[0], pair[1]) not in external:
                raise InvalidModel(f"面 {face.id} 单元侧重复、缺失或属于内部面。")
            e, s = pair
            if owners.setdefault(face.body, component[e]) != component[e]:
                raise InvalidModel(f"面 {face.id} 跨越不同实体。")
            triangles[e, s] = external.pop((e, s))
        _check_patch(triangles)
        faces[face.id] = Face(
            face.id,
            face.body,
            face.kind,
            triangles,
            {n for tri in triangles.values() for n in tri},
        )
    if (
        external
        or len(set(owners.values())) != solids
        or len(set(component.values())) != solids
    ):
        raise InvalidModel("面拓扑未完整覆盖各实体外表面。")
    _features(faces, model.nodes)
    return faces


def read(
    workspace: Path, mesh_id: str
) -> tuple[step_mesh.MeshSummary, dict[int, Face]]:
    root = step_mesh.mesh_root(workspace)
    summary, mesh = step_mesh.read_mesh(root, mesh_id)
    topology = step_mesh.read_topology(root, mesh_id)
    if sha256(topology).hexdigest() != summary.topology_sha256:
        raise step_mesh.DamagedMesh
    return summary, inspect(mesh, topology, summary.solids)
