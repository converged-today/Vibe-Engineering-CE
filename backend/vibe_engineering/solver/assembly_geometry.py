"""C3D4 实体归属、异网格三角形交叠与法向压紧可行性。"""

import json
import math
from collections import defaultdict
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from hashlib import sha256
from itertools import combinations, product

from .assembly_schema import MAX_PAIRS, Candidate, Guide, Pair
from .contact_geometry import (
    _SIDES,
    Side,
    Triangle,
    _cross,
    _mesh,
    _minus,
    _Topology,
    unique_keys,
)
from .model_input import InvalidModel, Vector, _geometry, _Input
from .step_mesh import MeshSummary
from .step_topology import MAX_TOPOLOGY

type Point = tuple[float, float]
type Bounds = tuple[Vector, Vector]
type Frame = tuple[Vector, Vector, Vector]


@dataclass
class Face:
    body: int
    normal: Vector | None
    triangles: dict[Side, Triangle]
    areas: dict[Side, float]
    nodes: set[int]
    area: float


@dataclass
class Geometry:
    model: _Input
    faces: dict[int, Face]
    elements: dict[int, list[int]]
    nodes: dict[int, set[int]]
    tol: float


@dataclass
class Assembly:
    geometry: Geometry
    candidate: Candidate
    frame: Frame
    origin: Vector
    points: list[Vector]
    height: float


def _unit(v: Vector) -> Vector:
    size = math.hypot(*v)
    if not size:
        raise InvalidModel("面法向或装配坐标方向退化。")
    return v[0] / size, v[1] / size, v[2] / size


def _frame(z: Vector) -> Frame:
    seed = min(
        ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0)),
        key=lambda a: abs(math.sumprod(a, z)),
    )
    y = _unit(_cross(z, seed))
    return _unit(_cross(y, z)), y, z


def _project(p: Vector, frame: Frame) -> Vector:
    return (
        math.sumprod(p, frame[0]),
        math.sumprod(p, frame[1]),
        math.sumprod(p, frame[2]),
    )


def _components(model: _Input) -> tuple[dict[Side, Triangle], dict[int, int]]:
    # 只有反向完整内三角形才能传递体归属。共点或共边不能合并实体。
    parent = list(range(len(model.elements) + 1))

    def root(e: int) -> int:
        while e != parent[e]:
            parent[e] = parent[parent[e]]
            e = parent[e]
        return e

    pending: dict[Triangle, tuple[Side, Triangle]] = {}
    closed: set[Triangle] = set()
    for e, (kind, cell) in model.elements.items():
        if any(n not in model.nodes for n in cell):
            raise InvalidModel(f"单元 {e} 引用了缺失节点。")
        _geometry(kind, [model.nodes[n] for n in cell])
        for s, (i, j, k) in enumerate(_SIDES, 1):
            tri = cell[i], cell[j], cell[k]
            a, b, c = sorted(tri)
            key = a, b, c
            if key in closed:
                raise InvalidModel(f"单元 {e} 的 S{s} 非流形。")
            if key not in pending:
                pending[key] = (e, s), tri
                continue
            (other, _), (x, y, z) = pending.pop(key)
            if tri not in ((x, z, y), (z, y, x), (y, x, z)):
                raise InvalidModel(f"单元 {e}、{other} 重复或内部面方向冲突。")
            parent[root(e)] = root(other)
            closed.add(key)
    return dict(pending.values()), {e: root(e) for e in model.elements}


def _geometry_map(mesh: bytes, raw: bytes) -> Geometry:
    if not raw or len(raw) > MAX_TOPOLOGY:
        raise InvalidModel("网格、面拓扑或版本摘要不符，请重新划分。")
    topo = _Topology.model_validate(
        json.loads(raw.decode("utf-8"), object_pairs_hook=unique_keys)
    )
    model = _mesh(mesh)
    if topo.mesh_sha256 != sha256(mesh).hexdigest():
        raise InvalidModel("面拓扑或节点、单元统计与本次网格不一致。")
    boundary, components = _components(model)
    axes = list(zip(*model.nodes.values(), strict=True))
    length = max(max(a) - min(a) for a in axes)
    if not 0.01 <= length <= 1e5 or max(abs(v) for a in axes for v in a) > 1e4 * length:
        raise InvalidModel("装配跨度或坐标偏移超出当前接触精度范围。")
    tol = min(1.0e-7, max(1.0e-10, length * 1.0e-10))
    faces: dict[int, Face] = {}
    owner: dict[int, int] = {}
    for face in topo.faces:
        tag = f"实体 {face.body} 面 {face.id}"
        if face.id in faces:
            raise InvalidModel(f"{tag} 面号重复。")
        triangles: dict[Side, Triangle] = {}
        areas: dict[Side, float] = {}
        normals: list[Vector] = []
        for e, s in face.sides:
            side = e, s
            if side not in boundary:
                raise InvalidModel(f"{tag} 单元 {e}/S{s} 重复、未知或为内部面。")
            if owner.setdefault(components[e], face.body) != face.body:
                raise InvalidModel(f"{tag} 跨实体归属冲突。")
            tri = triangles[side] = boundary.pop(side)
            a, b, c = (model.nodes[n] for n in tri)
            v = _cross(_minus(b, a), _minus(c, a))
            areas[side] = math.hypot(*v) / 2
            normals.append(v)
        ids = {n for tri in triangles.values() for n in tri}
        normal = None
        if face.kind == "Plane":
            # 面积加权法向，避免由单个瘦长三角形确定整体坐标轴。
            u, v, w = zip(*normals, strict=True)
            normal = _unit((math.fsum(u), math.fsum(v), math.fsum(w)))
            origin = model.nodes[min(ids)]
            if any(math.dist(normal, _unit(q)) > 1e-7 for q in normals) or any(
                abs(math.sumprod(_minus(model.nodes[n], origin), normal)) > tol
                for n in ids
            ):
                raise InvalidModel(f"{tag} 不是同向平面，请检查单元侧。")
        faces[face.id] = Face(
            face.body, normal, triangles, areas, ids, math.fsum(areas.values())
        )
    if (
        boundary
        or not 2 <= len(owner) <= 64
        or len(set(owner.values())) != len(owner)
        or set(owner) != set(components.values())
    ):
        raise InvalidModel("有遗漏外表面、重复归属、孤立分区或实体数不符。")
    elements: dict[int, list[int]] = defaultdict(list)
    nodes: dict[int, set[int]] = defaultdict(set)
    for element, component in components.items():
        body = owner[component]
        elements[body].append(element)
        nodes[body].update(model.elements[element][1])
    if len(set().union(*nodes.values())) != len(model.nodes) or sum(
        map(len, nodes.values())
    ) != len(model.nodes):
        raise InvalidModel("有孤立节点或跨体共用节点，须逐体独立划分。")
    return Geometry(model, faces, dict(elements), dict(nodes), tol)


def _bounds(points: Sequence[Vector]) -> Bounds:
    a, b, c = zip(*points, strict=True)
    return (min(a), min(b), min(c)), (max(a), max(b), max(c))


def _apart(a: Bounds, b: Bounds) -> float:
    return max(max(a[0][i] - b[1][i], b[0][i] - a[1][i]) for i in range(3))


@dataclass
class _Tree:
    bounds: Bounds
    children: list["_Tree"]
    indices: list[int]


def _tree(boxes: list[Bounds], ids: list[int]) -> _Tree:
    bounds = _bounds([p for i in ids for p in boxes[i]])
    if len(ids) <= 6:
        return _Tree(bounds, [], ids)
    k = max(range(3), key=lambda i: bounds[1][i] - bounds[0][i])
    ids.sort(key=lambda i: boxes[i][0][k] + boxes[i][1][k])
    n = len(ids) // 2
    return _Tree(bounds, [_tree(boxes, ids[:n]), _tree(boxes, ids[n:])], [])


def _matches(
    left: list[Bounds], right: list[Bounds], tol: float
) -> Iterator[tuple[int, int]]:
    todo = [
        (_tree(left, list(range(len(left)))), _tree(right, list(range(len(right)))))
    ]
    while todo:
        a, b = todo.pop()
        if _apart(a.bounds, b.bounds) > tol:
            continue
        if a.children or b.children:
            todo.extend(product(a.children or [a], b.children or [b]))
        else:
            for i, j in product(a.indices, b.indices):
                if _apart(left[i], right[j]) <= tol:
                    yield i, j


def _tetra_overlap(a: list[Vector], b: list[Vector], tol: float) -> bool:
    # 凸四面体分离轴定理，包括两体各自面法向和所有边对的叉积，覆盖完全包埋。
    def separated(axis: Vector) -> bool:
        norm = math.hypot(*axis)
        if not norm:
            return False
        u = [math.sumprod(p, axis) for p in a]
        v = [math.sumprod(p, axis) for p in b]
        return min(max(u) - min(v), max(v) - min(u)) <= tol * norm

    for cell in (a, b):
        for i, j, k in _SIDES:
            if separated(_cross(_minus(cell[j], cell[i]), _minus(cell[k], cell[i]))):
                return False
    for p, q in combinations(a, 2):
        for r, s in combinations(b, 2):
            if separated(_cross(_minus(p, q), _minus(r, s))):
                return False
    return True


def _turn(a: Point, b: Point, p: Point) -> float:
    return (b[0] - a[0]) * (p[1] - a[1]) - (b[1] - a[1]) * (p[0] - a[0])


def _clip(subject: list[Point], tool: list[Point]) -> list[Point]:
    # 逆时针三角形逐边裁切；顶点/边相接的零面积结果不作接触。
    for i, b in enumerate(tool):
        a = tool[i - 1]
        if not subject:
            break
        out = []
        p = subject[-1]
        h = _turn(a, b, p)
        for q in subject:
            k = _turn(a, b, q)
            if (h < 0) != (k < 0):
                t = h / (h - k)
                out.append((p[0] + t * (q[0] - p[0]), p[1] + t * (q[1] - p[1])))
            if k >= 0:
                out.append(q)
            p, h = q, k
        subject = out
    return subject


@dataclass
class Patch:
    pair: Pair
    polygon: list[Vector]


def _patch(g: Geometry, i: int, j: int, *, diagnose_gap: bool = False) -> Patch | None:
    a, b = g.faces[i], g.faces[j]
    u, v = a.normal, b.normal
    if not u or not v or math.hypot(*_cross(u, v)) > 1e-8 or math.sumprod(u, v) > 0:
        return None
    points = g.model.nodes
    origin = points[min(a.nodes)]
    gap = math.sumprod(_minus(points[min(b.nodes)], origin), u)
    if diagnose_gap:
        if gap <= g.tol:
            return None
        # 只在诊断副本上沿法向投影，以免把错开的两面误报为有间隙的贴合面。
        offset = (gap * u[0], gap * u[1], gap * u[2])
        points = {n: points[n] for n in a.nodes} | {
            n: _minus(points[n], offset) for n in b.nodes
        }
    elif abs(gap) > g.tol:
        return None
    left = [_bounds([points[n] for n in t]) for t in a.triangles.values()]
    right = [_bounds([points[n] for n in t]) for t in b.triangles.values()]
    frame = _frame(u)
    local = {n: _project(_minus(points[n], origin), frame) for n in a.nodes | b.nodes}
    if any(abs(p[2]) > g.tol for p in local.values()):
        raise InvalidModel(f"面 {i} 与面 {j} 存在楔形间隙，须检查初始贴合。")
    first = [[local[n][:2] for n in tri] for tri in a.triangles.values()]
    second = [[local[n][:2] for n in reversed(tri)] for tri in b.triangles.values()]
    vertices: list[Vector] = []
    areas = []
    for count, (p, q) in enumerate(_matches(left, right, g.tol)):
        if count > 500000:
            raise InvalidModel("接触三角形配对超出计算预算。")
        poly = _clip(first[p], second[q])
        area = math.fsum(
            _turn(poly[0], poly[k - 1], poly[k]) / 2 for k in range(2, len(poly))
        )
        if area <= g.tol**2:
            continue
        areas.append(area)
        for x, y in poly:
            px, py, pz = (
                origin[k] + frame[0][k] * x + frame[1][k] * y for k in range(3)
            )
            vertices.append((px, py, pz))
    total = math.fsum(areas)
    small = min(a.area, b.area)
    if total <= 1e-12 * small:
        return None
    if total > small * (1 + 1e-7) or total < 1e-5 * small:
        raise InvalidModel(f"面 {i} 与面 {j} 有重复或过窄的贴合区域。")
    # 大面优先作主面，便于局部接触，允许同一主面支承多个独立从面。
    normal_dot = max(-1.0, math.sumprod(u, v))
    if a.area < b.area:
        i, j, a, b, u = j, i, b, a, v
    pair = Pair(
        master_face=i,
        slave_face=j,
        master_body=a.body,
        slave_body=b.body,
        normal=list(u),
        normal_dot=normal_dot,
        gap_mm=gap,
        area_mm2=total,
        master_area_mm2=a.area,
        slave_area_mm2=b.area,
        partial=total < max(a.area, b.area) * (1 - 1.0e-7),
    )
    return Patch(pair, vertices)


def _penetration(g: Geometry, a: int, b: int, patches: list[Patch]) -> None:
    nodes = g.model.nodes
    # 先试实际贴合面的全体分离，旋转的平板也可直接排除穿透。
    for patch in patches:
        pair = patch.pair
        if max(
            math.sumprod(nodes[n], pair.normal) for n in g.nodes[pair.master_body]
        ) <= (
            min(math.sumprod(nodes[n], pair.normal) for n in g.nodes[pair.slave_body])
            + g.tol
        ):
            return

    def cells(body: int) -> list[list[Vector]]:
        return [[nodes[n] for n in g.model.elements[e][1]] for e in g.elements[body]]

    left, right = cells(a), cells(b)
    unsupported = False
    for k, (p, q) in enumerate(
        _matches(list(map(_bounds, left)), list(map(_bounds, right)), g.tol)
    ):
        if k > 200000:
            raise InvalidModel(f"实体 {a}、{b} 穿透检查超过预算，请简化网格。")
        if _tetra_overlap(left[p], right[q], g.tol):
            raise InvalidModel(
                f"实体 {a} 单元 {g.elements[a][p]} 与实体 {b} 单元 {g.elements[b][q]} 初始穿透。"
            )
        if not patches and not unsupported:
            unsupported = _tetra_overlap(left[p], right[q], -g.tol)
    if unsupported:
        raise InvalidModel(
            f"实体 {a}、{b} 存在线点或不支持的曲面接触，无法排除孤立与不稳定。"
        )


def _contacts(g: Geometry) -> list[Patch]:
    bounds = {
        i: _bounds([g.model.nodes[n] for n in nodes]) for i, nodes in g.nodes.items()
    }
    by_body: dict[int, list[int]] = defaultdict(list)
    boxes = {
        i: _bounds([g.model.nodes[n] for n in f.nodes]) for i, f in g.faces.items()
    }
    for i, f in sorted(g.faces.items()):
        if f.normal:
            by_body[f.body].append(i)
    patches: list[Patch] = []
    count = 0
    for a, b in combinations(sorted(g.nodes), 2):
        distance = _apart(bounds[a], bounds[b])
        if distance > g.tol:
            continue
        found = []
        ids, others = by_body[a], by_body[b]
        if ids and others:
            for p, q in _matches(
                [boxes[i] for i in ids], [boxes[j] for j in others], g.tol
            ):
                count += 1
                if count > 200000:
                    raise InvalidModel("装配候选面检查超过预算，请简化几何。")
                patch = _patch(g, ids[p], others[q])
                if patch:
                    found.append(patch)
                    if len(patches) + len(found) > MAX_PAIRS:
                        raise InvalidModel(f"接触对超过 {MAX_PAIRS} 组。")
        if distance < -g.tol or not found:
            _penetration(g, a, b, found)
        patches.extend(found)
    touched = {i for p in patches for i in (p.pair.master_body, p.pair.slave_body)}
    isolated = set(g.nodes) - touched
    if isolated:
        # 有限诊断预算，优先查相邻实体。投影只给出间隙信息，绝不平移求解模型。
        neighbors = sorted(
            (_apart(bounds[a], bounds[b]), a, b)
            for a, b in combinations(sorted(g.nodes), 2)
            if a in isolated or b in isolated
        )
        budget = 20000
        for _, a, b in neighbors:
            if budget <= 0:
                break
            for i, j in product(by_body[a], by_body[b]):
                budget -= len(g.faces[i].triangles) + len(g.faces[j].triangles)
                if budget < 0:
                    break
                measured = _patch(g, i, j, diagnose_gap=True)
                if measured:
                    raise InvalidModel(
                        f"孤立实体 {sorted(isolated)}，面 {i} 与面 {j} 投影有重叠，"
                        f"初始间隙 {measured.pair.gap_mm:.8g} mm。"
                    )
        raise InvalidModel(
            f"孤立实体 {sorted(isolated)} 无有效平面贴合，请检查间隙、线点接触或不支持的曲面接触。"
        )
    return sorted(patches, key=lambda p: (p.pair.master_face, p.pair.slave_face))


def _inside(points: list[Point], center: Point, tol: float) -> bool:
    # 无摩擦压紧只能通过凸包内部的合力抵抗倾覆。边界上的合力没有稳定裕量。
    def half(seq: Iterator[Point]) -> list[Point]:
        result: list[Point] = []
        for p in seq:
            while len(result) >= 2 and _turn(result[-2], result[-1], p) <= 0:
                result.pop()
            result.append(p)
        return result[:-1]

    ordered = sorted(set(points))
    hull = half(iter(ordered)) + half(reversed(ordered))
    return len(hull) >= 3 and all(
        _turn(hull[i - 1], p, center) > tol * math.dist(hull[i - 1], p)
        for i, p in enumerate(hull)
    )


def _ends(
    g: Geometry, patches: list[Patch]
) -> tuple[int, int, Vector, list[tuple[int, int]]]:
    # 先按接触法向确定传力图。两端的平行外表面确定实际压紧轴。
    first = patches[0].pair
    axis = g.faces[first.master_face].normal
    assert axis
    if axis[max(range(3), key=lambda d: abs(first.normal[d]))] < 0:
        axis = _minus((0.0, 0.0, 0.0), axis)
    edges = []
    for patch in patches:
        p = patch.pair
        if abs(math.sumprod(p.normal, axis)) < math.cos(math.radians(30)) - 1e-10:
            raise InvalidModel(
                f"面 {p.master_face}、{p.slave_face} 的法向不平行且夹角过大，请检查压紧方向。"
            )
        a, b = p.master_body, p.slave_body
        edges.append((a, b) if math.sumprod(p.normal, axis) > 0 else (b, a))
    source = set(g.nodes) - {b for a, b in edges}
    sink = set(g.nodes) - {a for a, b in edges}
    if len(source) != 1 or len(sink) != 1:
        raise InvalidModel(
            f"有孤立分组或无支承传力路径，端部实体 {sorted(source)}、{sorted(sink)}。"
        )
    participants = {i for p in patches for i in (p.pair.master_face, p.pair.slave_face)}

    seed_axis = axis
    limit = math.cos(math.radians(15)) - 1e-10

    def ends(body: int, d: float) -> list[tuple[int, Vector]]:
        return [
            (i, normal)
            for i, f in g.faces.items()
            if i not in participants
            and f.body == body
            and (normal := f.normal) is not None
            and d * math.sumprod(normal, seed_axis) >= limit
            and all(abs(math.sumprod(normal, p.pair.normal)) >= limit for p in patches)
        ]

    a, b = source.pop(), sink.pop()
    lower, upper = ends(a, -1), ends(b, 1)
    if len(lower) * len(upper) > 200000:
        raise InvalidModel("支承及载荷候选面过多，请简化端部。")
    options = [
        (i, j, v) for i, u in lower for j, v in upper if math.sumprod(u, v) < -1 + 1e-12
    ]
    if not options:
        raise InvalidModel(
            f"实体 {a}、{b} 缺少匹配的平行端面，接触面相对端面倾角须在 15° 以内。"
        )
    base, top, normal = max(
        options, key=lambda t: (g.faces[t[0]].area, g.faces[t[1]].area, -t[0], -t[1])
    )
    if math.dist(normal, axis) > 1e-8:
        axis = normal
    if g.faces[base].area < g.faces[top].area * (1 - 1e-8):
        return top, base, _minus((0.0, 0.0, 0.0), axis), [(b, a) for a, b in edges]
    return base, top, axis, edges


def _stability(
    g: Geometry,
    base: int,
    top: int,
    patches: list[Patch],
    edges: list[tuple[int, int]],
    frame: Frame,
) -> None:
    # 沿有向图逐个剥离已支承体，任一传力截面都须能承受上端合力。
    load = g.faces[top]
    points = {n: _project(pt, frame) for n, pt in g.model.nodes.items()}

    def center(d: int) -> float:
        return (
            math.fsum(
                load.areas[s] * math.fsum(points[n][d] for n in tri) / 3
                for s, tri in load.triangles.items()
            )
            / load.area
        )

    xy = center(0), center(1)
    if not _inside([points[n][:2] for n in g.faces[base].nodes], xy, g.tol):
        raise InvalidModel(f"加载面 {top} 合力落在支承面 {base} 的稳定范围外。")
    unvisited = set(g.nodes)
    while len(unvisited) > 1:
        roots = unvisited - {b for a, b in edges if a in unvisited}
        if not roots:
            raise InvalidModel(
                f"实体 {sorted(unvisited)} 传力路径成环或孤立，无法确认支承。"
            )
        unvisited -= roots
        section = [
            p
            for (a, b), p in zip(edges, patches, strict=True)
            if a not in unvisited and b in unvisited
        ]
        vertices = [_project(v, frame)[:2] for p in section for v in p.polygon]
        if not _inside(vertices, xy, g.tol):
            raise InvalidModel(
                f"实体 {sorted(roots)} 接触区不足，合力偏心使装配倾覆不稳定。"
            )


def _assemble(mesh_id: str, mesh: bytes, topology: bytes) -> Assembly:
    g = _geometry_map(mesh, topology)
    patches = _contacts(g)
    base, top, axis, edges = _ends(g, patches)
    frame = _frame(axis)
    _stability(g, base, top, patches, edges, frame)
    origin = g.model.nodes[min(g.faces[base].nodes)]
    local = [_project(_minus(p, origin), frame) for p in g.model.nodes.values()]
    guides = []
    heights = []
    for body, ids in sorted(g.nodes.items()):
        lo = min(ids, key=lambda n: (local[n - 1][0], n))
        hi = max(ids, key=lambda n: (local[n - 1][0], -n))
        h = [local[n - 1][2] for n in ids]
        if min(local[hi - 1][0] - local[lo - 1][0], max(h) - min(h)) < 100 * g.tol:
            raise InvalidModel(f"实体 {body} 导向节点重合或高度不足。")
        heights.append(max(h) - min(h))
        guides.append(Guide(body=body, xy_node=lo, y_node=hi))
        # 已由接触平面封闭三个刚体模态；余下绕法向的转动须能由第二导向点的 Uy 消除。
        delta = _minus(local[hi - 1], local[lo - 1])
        for (_, upper), patch in zip(edges, patches, strict=True):
            if upper != body:
                continue
            n = patch.pair.normal
            arm = delta[0] * math.sumprod(n, frame[2]) - delta[2] * math.sumprod(
                n, frame[0]
            )
            if abs(arm) < 1e-5 * math.hypot(*delta):
                raise InvalidModel(
                    f"实体 {body} 的导向与接触法向冲突，仍有自由刚体转动。"
                )
    # 摘要由原网格、拓扑及复核项共同确定，离线恢复不依赖 Gmsh 或原生 STEP。
    candidate = Candidate(
        mesh_id=mesh_id,
        mesh_sha256=sha256(mesh).hexdigest(),
        topology_sha256=sha256(topology).hexdigest(),
        candidate_sha256="0" * 64,
        bodies=sorted(g.nodes),
        pairs=[p.pair for p in patches],
        support_face=base,
        load_face=top,
        axis=list(axis),
        guides=guides,
    )
    candidate.candidate_sha256 = sha256(
        b"assembly-v1:"
        + candidate.model_dump_json(exclude={"candidate_sha256"}).encode("ascii")
    ).hexdigest()
    return Assembly(g, candidate, frame, origin, local, min(heights))


def inspect(
    mesh_id: str, mesh: bytes, topology: bytes, summary: MeshSummary | None = None
) -> Assembly:
    try:
        if summary and (
            summary.solids < 2 or summary.order != 1 or summary.element_type != "C3D4"
        ):
            raise InvalidModel("装配接触需要至少两个独立实体和一次 C3D4 网格。")
        assembly = _assemble(mesh_id, mesh, topology)
        c = assembly.candidate
        if summary and (
            summary.nodes != len(assembly.points)
            or summary.elements != len(assembly.geometry.model.elements)
            or summary.solids != len(c.bodies)
            or summary.mesh_sha256 != c.mesh_sha256
            or summary.topology_sha256 != c.topology_sha256
        ):
            raise InvalidModel("网格、拓扑、实体数或节点单元统计与归档不一致。")
        return assembly
    except InvalidModel:
        raise
    except (
        ValueError,
        TypeError,
        RecursionError,
        IndexError,
        KeyError,
        ArithmeticError,
    ) as exc:
        raise InvalidModel("网格、单元侧或面拓扑无效，请重新生成网格。") from exc
