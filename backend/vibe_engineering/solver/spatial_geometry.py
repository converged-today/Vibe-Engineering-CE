"""从 B5 的真实外单元侧识别贴合。曲面逐片裁切，不以一个平均法向取代。"""

import math
from collections import defaultdict
from dataclasses import dataclass
from hashlib import sha256
from itertools import combinations

from .assembly_geometry import (
    Geometry,
    _apart,
    _bounds,
    _clip,
    _frame,
    _geometry_map,
    _matches,
    _project,
    _tetra_overlap,
    _turn,
    _unit,
)
from .assembly_schema import MAX_PAIRS
from .contact_geometry import Side, _cross, _minus, _Topology
from .model_input import InvalidModel, Vector, _det
from .spatial_schema import Candidate, Face, Pair
from .step_mesh import MeshSummary


@dataclass
class Patch:
    pair: Pair
    # 重叠多边形的各顶点、由主体指向从体的外法线，用于刚体模态和传力方向检查。
    samples: list[tuple[Vector, Vector]]


@dataclass
class Model:
    g: Geometry
    candidate: Candidate
    patches: list[Patch]
    center: Vector
    size: float
    rotational: set[int]


@dataclass
class Facet:
    face: int
    side: Side
    points: list[Vector]
    normal: Vector


def _facets(g: Geometry) -> dict[int, list[Facet]]:
    result: dict[int, list[Facet]] = defaultdict(list)
    for i, f in sorted(g.faces.items()):
        for side, tri in sorted(f.triangles.items()):
            points = [g.model.nodes[n] for n in tri]
            a, b, c = points
            normal = _unit(_cross(_minus(b, a), _minus(c, a)))
            result[f.body].append(Facet(i, side, points, normal))
    return result


def _intersect(
    a: Facet, b: Facet, tol: float
) -> tuple[float, float, list[Vector]] | None:
    # 两三角形在同一切平面上且法向相反，允许平面上两侧三角剖分不同。
    normal = a.normal
    if (
        math.sumprod(normal, b.normal) > 0
        or math.hypot(*_cross(normal, b.normal)) > 1e-7
    ):
        return None
    origin = a.points[0]
    frame = _frame(normal)
    left = [_project(_minus(p, origin), frame) for p in a.points]
    right = [_project(_minus(p, origin), frame) for p in reversed(b.points)]
    gap = max((p[2] for p in right), key=abs)
    if abs(gap) > tol:
        return None
    poly = _clip([p[:2] for p in left], [p[:2] for p in right])
    area = math.fsum(
        _turn(poly[0], poly[k - 1], poly[k]) / 2 for k in range(2, len(poly))
    )
    if area <= tol**2:
        return None
    vertices = []
    for x, y in poly:
        u, v, w = (origin[k] + frame[0][k] * x + frame[1][k] * y for k in range(3))
        vertices.append((u, v, w))
    return area, gap, vertices


def _patch(
    g: Geometry,
    i: int,
    j: int,
    overlap: list[tuple[Facet, Facet, float, float, list[Vector]]],
) -> Patch | None:
    a, b = g.faces[i], g.faces[j]
    total = math.fsum(o[2] for o in overlap)
    small = min(a.area, b.area)
    if total <= small * 1e-12:
        return None
    curved = a.normal is None or b.normal is None
    if total > small * (1 + 1e-7) or total < small * 1e-5:
        raise InvalidModel(f"面 {i}、{j} 重叠范围过小或重复。")
    # 曲面错开的弦面可能产生人工初始间隙与穿透，不移动节点或自动修正。
    if curved and total < max(a.area, b.area) * (1 - 1e-7):
        raise InvalidModel(
            f"曲面 {i}、{j} 三角形未完整贴合，请检查间隙、穿透或重新划分。"
        )
    reverse = a.area < b.area * (1 - 1e-7)
    if reverse:
        i, j, a, b = j, i, b, a
    parts = set()
    samples: list[tuple[Vector, Vector]] = []
    for main, other, _, _, polygon in overlap:
        master, slave = (other, main) if reverse else (main, other)
        parts.add(slave.side)
        samples.extend((point, master.normal) for point in polygon)
    pair = Pair(
        master_body=a.body,
        slave_body=b.body,
        master_face=i,
        slave_face=j,
        curved=curved,
        area_mm2=total,
        gap_mm=max((o[3] for o in overlap), key=abs),
        facets=len(parts),
    )
    return Patch(pair, samples)


def _contacts(g: Geometry) -> list[Patch]:
    facets = _facets(g)
    boxes = {body: [_bounds(f.points) for f in faces] for body, faces in facets.items()}
    nodes = g.model.nodes
    bounds = {b: _bounds([nodes[n] for n in ids]) for b, ids in g.nodes.items()}
    patches: list[Patch] = []
    budget = 500000

    def cells(body: int) -> list[list[Vector]]:
        return [[nodes[n] for n in g.model.elements[e][1]] for e in g.elements[body]]

    for a, b in combinations(sorted(g.nodes), 2):
        distance = _apart(bounds[a], bounds[b])
        if distance > g.tol:
            continue
        found: dict[
            tuple[int, int], list[tuple[Facet, Facet, float, float, list[Vector]]]
        ] = defaultdict(list)
        for p, q in _matches(boxes[a], boxes[b], g.tol):
            budget -= 1
            if budget < 0:
                raise InvalidModel("三角形配对检查超出预算，请调粗网格。")
            f, h = facets[a][p], facets[b][q]
            hit = _intersect(f, h, g.tol)
            if hit:
                found[f.face, h.face].append((f, h, *hit))
        previous = len(patches)
        for (i, j), overlap in sorted(found.items()):
            patch = _patch(g, i, j, overlap)
            if patch:
                patches.append(patch)
                if len(patches) > MAX_PAIRS:
                    raise InvalidModel(f"接触对超过 {MAX_PAIRS} 组。")
        # 非凸曲面不能通过单个切平面判断穿透，按相交包围盒遍历跨体四面体。
        if distance >= -g.tol and len(patches) > previous:
            continue
        left, right = cells(a), cells(b)
        touching = False
        for p, q in _matches(
            list(map(_bounds, left)), list(map(_bounds, right)), g.tol
        ):
            budget -= 1
            if budget < 0:
                raise InvalidModel("空间装配穿透检查超出预算，请调粗网格。")
            if _tetra_overlap(left[p], right[q], g.tol):
                raise InvalidModel(
                    f"实体 {a} 单元 {g.elements[a][p]} 与实体 {b} 单元 {g.elements[b][q]} 初始穿透。"
                )
            if previous == len(patches) and not touching:
                touching = _tetra_overlap(left[p], right[q], -g.tol)
        if touching:
            raise InvalidModel(
                f"实体 {a}、{b} 仅线点接触或曲面三角形未贴合，无法验证传力。"
            )
    return patches


def _candidate(
    g: Geometry, mesh_id: str, mesh: bytes, topology: bytes, patches: list[Patch]
) -> Candidate:
    pairs = [p.pair for p in patches]
    reached = {min(g.nodes)}
    for _ in g.nodes:
        for p in pairs:
            if p.master_body in reached or p.slave_body in reached:
                reached.update((p.master_body, p.slave_body))
    if reached != g.nodes.keys():
        raise InvalidModel(
            f"实体 {sorted(set(g.nodes) - reached)} 与实体 {min(g.nodes)} 间有间隙或孤立，须检查贴合。"
        )
    if len({p.slave_face for p in pairs}) != len(pairs):
        raise InvalidModel("同一从面对应多组接触，请分割从面以区分积分点。")
    occupied = {
        n
        for p in pairs
        for i in (p.master_face, p.slave_face)
        for n in g.faces[i].nodes
    }
    faces = [
        Face(face=i, body=f.body, area_mm2=f.area)
        for i, f in sorted(g.faces.items())
        if occupied.isdisjoint(f.nodes)
    ]
    by_body: dict[int, Face] = {}
    for face in sorted(faces, key=lambda a: -a.area_mm2):
        by_body.setdefault(face.body, face)
    if len(by_body) < 2:
        raise InvalidModel("须有两个不同实体各提供一个与接触区不共节点的支承或加载面。")
    c = Candidate(
        mesh_id=mesh_id,
        mesh_sha256=sha256(mesh).hexdigest(),
        topology_sha256=sha256(topology).hexdigest(),
        candidate_sha256="0" * 64,
        bodies=sorted(g.nodes),
        pairs=pairs,
        faces=faces,
        support_face=by_body[min(by_body)].face,
        load_face=by_body[max(by_body)].face,
    )
    c.candidate_sha256 = fingerprint(c)
    return c


def fingerprint(c: Candidate) -> str:
    return sha256(
        b"spatial-v1:"
        + c.model_dump_json(
            include=set(Candidate.model_fields) - {"candidate_sha256"}
        ).encode()
    ).hexdigest()


def _scale(g: Geometry) -> tuple[Vector, float]:
    # 体积形心及最大回转半径在刚体变换下不变，避免旋转后包围盒增大、罚刚度随之改变。
    weights = []
    centers = []
    for _, cell in g.model.elements.values():
        a, b, c, d = (g.model.nodes[n] for n in cell)
        weights.append(_det(_minus(b, a), _minus(c, a), _minus(d, a)))
        centers.append([math.fsum(axis) / 4 for axis in zip(a, b, c, d, strict=True)])
    volume = math.fsum(weights)
    x, y, z = (
        math.sumprod(weights, axis) / volume for axis in zip(*centers, strict=True)
    )
    center = x, y, z
    return center, 2 * max(math.dist(center, p) for p in g.model.nodes.values())


def inspect(
    mesh_id: str, mesh: bytes, topology: bytes, summary: MeshSummary | None = None
) -> Model:
    try:
        if summary and (
            summary.solids < 2 or summary.order != 1 or summary.element_type != "C3D4"
        ):
            raise InvalidModel("空间接触需要至少两个独立实体和一次 C3D4 网格。")
        g = _geometry_map(mesh, topology)
        if summary and (
            summary.nodes != len(g.model.nodes)
            or summary.elements != len(g.model.elements)
            or summary.solids != len(g.nodes)
            or summary.mesh_sha256 != sha256(mesh).hexdigest()
            or summary.topology_sha256 != sha256(topology).hexdigest()
        ):
            raise InvalidModel("网格、拓扑或节点单元统计与归档不一致。")
        patches = _contacts(g)
        c = _candidate(g, mesh_id, mesh, topology, patches)
        center, size = _scale(g)
        # 既有几何映射只区分平面与其他面。另保留回转面标志，避免把弦面误差当成防转约束。
        rotational = {
            f.id
            for f in _Topology.model_validate_json(topology).faces
            if f.kind
            in {"Cylinder", "Cone", "Sphere", "Torus", "Surface of Revolution"}
        }
        return Model(g, c, patches, center, size, rotational)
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
        raise InvalidModel("空间接触网格、单元侧或面拓扑无效，请重新划分。") from exc
