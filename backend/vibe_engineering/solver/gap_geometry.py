"""按原始 C3D4 外侧逐片投影，保留弦面离散误差。无共节点、配准或虚拟间隙。"""

import math
from collections import defaultdict
from collections.abc import Iterator
from dataclasses import dataclass, field
from hashlib import sha256

from .assembly_geometry import (
    Bounds,
    Geometry,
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
from .contact_geometry import _SIDES, Side, _cross, _minus
from .gap_schema import Candidate, Pair
from .model_input import Deck, InvalidModel, Vector, _geometry
from .spatial_geometry import Facet, _facets, _scale
from .spatial_schema import Face
from .step_mesh import MeshSummary

_MAX_MATCHES = 500_000


@dataclass
class Patch:
    area: float = 0
    low: float = math.inf
    high: float = -math.inf
    normals: dict[Side, Vector] = field(default_factory=dict)


@dataclass
class Model:
    g: Geometry
    candidate: Candidate
    patches: list[Patch]
    size: float


def _near(
    a: list[list[Vector]],
    b: list[list[Vector]],
    radius: float,
    budget: int = _MAX_MATCHES,
) -> Iterator[tuple[int, int]]:
    for count, hit in enumerate(
        _matches(list(map(_bounds, a)), list(map(_bounds, b)), radius), 1
    ):
        if count > budget:
            raise InvalidModel("跨实体单元或面片匹配超过预算，请简化网格。")
        yield hit


def _separated(g: Geometry, left: int, right: int) -> None:
    # 先查全部四面体，不能用投影面间的平均距离排除穿透、包埋或侧向干涉。
    def cells(body: int) -> list[list[Vector]]:
        return [
            [g.model.nodes[n] for n in g.model.elements[e][1]] for e in g.elements[body]
        ]

    a, b = cells(left), cells(right)
    for i, j in _near(a, b, g.tol):
        if _tetra_overlap(a[i], b[j], -g.tol):
            ids = f"实体 {left} 单元 {g.elements[left][i]}、实体 {right} 单元 {g.elements[right][j]}"
            if _tetra_overlap(a[i], b[j], g.tol):
                raise InvalidModel(f"{ids} 初始穿透，须修正几何或细化弦面。")
            raise InvalidModel(f"{ids} 初始贴合或间隙小于分辨率，本入口要求正间隙。")


def _project_pair(patch: Patch, master: Facet, slave: Facet, limit: float) -> None:
    # 在每个从三角形自身切平面裁切。主三角平面与从侧法线相交的距离是
    # (x,y) 的仿射函数，极值必在交叠多边形顶点，不能只抽查节点或形心。
    cosine = math.sumprod(master.normal, slave.normal)
    if cosine > -0.9:
        return
    origin = slave.points[0]
    frame = _frame(slave.normal)
    a = [_project(_minus(p, origin), frame)[:2] for p in slave.points]
    b = [_project(_minus(p, origin), frame)[:2] for p in reversed(master.points)]
    poly = _clip(a, b)
    area = math.fsum(
        _turn(poly[0], poly[k - 1], poly[k]) / 2 for k in range(2, len(poly))
    )
    if area <= _turn(*a) * 1e-12:
        return
    nx, ny, nz = _project(master.normal, frame)
    offset = math.sumprod(master.normal, _minus(master.points[0], origin))
    gaps = [(offset - nx * x - ny * y) / nz for x, y in poly]
    if min(gaps) > limit or max(gaps) < -limit:
        return
    patch.low = min(patch.low, min(gaps))
    patch.high = max(patch.high, max(gaps))
    patch.area += area
    patch.normals[slave.side] = slave.normal


def _contacts(g: Geometry, size: float) -> tuple[list[Pair], list[Patch]]:
    left, right = sorted(g.nodes)
    _separated(g, left, right)
    facets = _facets(g)
    a, b = facets[left], facets[right]
    limit = 0.02 * size
    found: dict[tuple[int, int], Patch] = defaultdict(Patch)
    for i, j in _near([f.points for f in a], [f.points for f in b], limit):
        master, slave = a[i], b[j]
        if math.sumprod(master.normal, slave.normal) > -0.9:
            continue
        if g.faces[master.face].area < g.faces[slave.face].area * (1 - 1e-8):
            master, slave = slave, master
        _project_pair(found[master.face, slave.face], master, slave, limit)
    pairs = []
    patches = []
    for (main, other), patch in sorted(found.items()):
        if not patch.normals:
            continue
        m, s = g.faces[main], g.faces[other]
        if patch.low <= g.tol or not 1e-5 * s.area < patch.area <= 1.005 * s.area:
            raise InvalidModel(
                f"主面 {main}、从面 {other} 间隙或投影面积含糊，请细化网格或分面。"
            )
        pairs.append(
            Pair(
                master_face=main,
                slave_face=other,
                master_body=m.body,
                slave_body=s.body,
                area_mm2=patch.area,
                gap_mm=patch.low,
                max_gap_mm=patch.high,
                curved=m.normal is None or s.normal is None,
                facets=len(patch.normals),
                master_facets=len(m.triangles),
                slave_facets=len(s.triangles),
            )
        )
        patches.append(patch)
    if not pairs:
        raise InvalidModel(
            f"实体 {left}、{right} 孤立，未在 {limit:.6g} mm 内找到相向重叠面。"
        )
    if len(pairs) > MAX_PAIRS or len({p.slave_face for p in pairs}) != len(pairs):
        raise InvalidModel("接触对过多或从面重复，请分面以独立核对各对传力。")
    return pairs, patches


def fingerprint(c: Candidate) -> str:
    payload = c.model_dump_json(
        include=set(Candidate.model_fields) - {"candidate_sha256"}
    )
    return sha256(b"gap-v1:" + payload.encode()).hexdigest()


def inspect(
    mesh_id: str, mesh: bytes, topology: bytes, summary: MeshSummary | None = None
) -> Model:
    try:
        g = _geometry_map(mesh, topology)
        if len(g.nodes) != 2:
            raise InvalidModel(
                "正间隙初始不传力，仅支持两实体。其他实体会有未约束的刚体运动。"
            )
        mesh_sha, topo_sha = sha256(mesh).hexdigest(), sha256(topology).hexdigest()
        if summary and (
            summary.solids != 2
            or summary.order != 1
            or summary.element_type != "C3D4"
            or summary.nodes != len(g.model.nodes)
            or summary.elements != len(g.model.elements)
            or summary.mesh_sha256 != mesh_sha
            or summary.topology_sha256 != topo_sha
        ):
            raise InvalidModel("网格、拓扑摘要或 C3D4 实体统计与归档不一致。")
        center, size = _scale(g)
        if math.hypot(*center) > 10 * size:
            raise InvalidModel("坐标偏移过大，无法可靠核对界面力矩，请在原点附近建模。")
        pairs, patches = _contacts(g, size)
        occupied = {
            n
            for p in pairs
            for face in (p.master_face, p.slave_face)
            for n in g.faces[face].nodes
        }
        faces = [
            Face(face=i, body=f.body, area_mm2=f.area)
            for i, f in sorted(g.faces.items())
            if occupied.isdisjoint(f.nodes)
        ]
        by_body: dict[int, int] = {}
        for f in sorted(faces, key=lambda f: -f.area_mm2):
            by_body.setdefault(f.body, f.face)
        if len(by_body) != 2:
            raise InvalidModel("两体各需独立整面显式约束，不能与接触面共节点。")
        c = Candidate(
            mesh_id=mesh_id,
            mesh_sha256=mesh_sha,
            topology_sha256=topo_sha,
            candidate_sha256="0" * 64,
            bodies=sorted(g.nodes),
            faces=faces,
            pairs=pairs,
            support_face=by_body[min(g.nodes)],
            load_face=by_body[max(g.nodes)],
        )
        c.candidate_sha256 = fingerprint(c)
        return Model(g, c, patches, size)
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
        raise InvalidModel(
            "网格标识、节点、单元侧或拓扑无效，请核对 STEP 网格。"
        ) from exc


def _surface(deck: Deck, name: str, index: int) -> Iterator[tuple[Side, list[int]]]:
    tag = f"*SURFACE,TYPE=ELEMENT,NAME={name}{index}\n".encode()
    region = deck.normalized.split(tag)[1].partition(b"*")[0]
    for row in region.splitlines():
        e, k = map(int, row.split(b",S"))
        cell = deck.cells[e - 1][1]
        yield (e, k), [cell[i] for i in _SIDES[k - 1]]


@dataclass
class Motion:
    driven: set[int]
    outside: list[tuple[int, int]]
    span: float

    def check(self, deck: Deck, points: list[Vector]) -> None:
        cells = [[points[n - 1] for n in cell] for _, cell in deck.cells]
        for tet in cells:
            _geometry("C3D4", tet)
        for i, j in self.outside:
            if _tetra_overlap(cells[i], cells[j], 1e-8 * self.span):
                raise ValueError(f"变形后单元 {i + 1}、{j + 1} 在接触区之外穿透。")


def motion(deck: Deck, load: set[int], count: int, span: float) -> Motion:
    # 按原连接关系区分尚未传力时的两种刚体运动。每对接触只容许其邻接
    # 单元之间出现有限的罚压入，其余跨体近邻需在每个增量检查干涉。
    links: dict[int, set[int]] = defaultdict(set)
    for _, cell in deck.cells:
        for n in cell:
            links[n].update(cell)
    driven = set(load)
    todo = list(driven)
    while todo:
        neighbors = links[todo.pop()] - driven
        driven.update(neighbors)
        todo.extend(neighbors)
    adjacent: dict[int, set[int]] = defaultdict(set)
    for index in range(1, count + 1):
        for name in ("M", "S"):
            for _, nodes in _surface(deck, name, index):
                for node in nodes:
                    adjacent[node].add(index)
    ids: tuple[list[int], list[int]] = ([], [])
    regions: list[set[int]] = []
    for i, (_, cell) in enumerate(deck.cells):
        ids[int(cell[0] in driven)].append(i)
        regions.append({index for n in cell for index in adjacent[n]})
    left, right = ids
    if not left or not right:
        raise ValueError("边界条件未对应两个独立实体。")
    cells = [[deck.points[n - 1] for n in cell] for _, cell in deck.cells]
    # 只有一对时，两侧都与该界面相邻的组合必定不属于外部干涉检查。
    # 在建树前就排除这些组合。其余两个不相交的搜索区共用同一总预算。
    if count == 1:
        searches = [
            ([i for i in left if not regions[i]], right),
            ([i for i in left if regions[i]], [i for i in right if not regions[i]]),
        ]
    else:
        searches = [(left, right)]
    # 两端每节点各至多移动 0.015D，初始包围盒相距更远的单元不可能相交。
    outside: list[tuple[int, int]] = []
    remaining = _MAX_MATCHES
    for a, b in searches:
        if not a or not b:
            continue
        for i, j in _near(
            [cells[k] for k in a], [cells[k] for k in b], 0.03 * span, remaining
        ):
            remaining -= 1
            if regions[a[i]].isdisjoint(regions[b[j]]):
                outside.append((a[i], b[j]))
    return Motion(driven, outside, span)


def _projection_bounds(slave: Facet, limit: float) -> Bounds:
    # 与从侧相距不超过 limit 的法向投影点必在此包围盒中。留出数值容差，
    # 避免在细长面片的短轴上按完整搜索半径反复裁切不可能重叠的三角形。
    lo, hi = _bounds(slave.points)
    dx, dy, dz = (limit * (abs(v) + 1e-8) for v in slave.normal)
    return (
        (lo[0] - dx, lo[1] - dy, lo[2] - dz),
        (hi[0] + dx, hi[1] + dy, hi[2] + dz),
    )


def deformed_patch(deck: Deck, index: int, points: list[Vector], size: float) -> Patch:
    """从冻结的面集及 DAT 的本增量节点位置独立复测，包含无积分点的增量。"""

    def facets(name: str) -> list[Facet]:
        result = []
        for side, nodes in _surface(deck, name, index):
            tri = [points[n - 1] for n in nodes]
            a, b, c = tri
            normal = _unit(_cross(_minus(b, a), _minus(c, a)))
            result.append(Facet(index, side, tri, normal))
        return result

    master, slave = facets("M"), facets("S")
    patch = Patch()
    limit = 0.04 * size
    boxes = [_bounds(f.points) for f in master]
    projected = [_projection_bounds(f, limit) for f in slave]
    for i, j in _near([f.points for f in master], [f.points for f in slave], limit):
        lo, hi = boxes[i]
        start, end = projected[j]
        if any(hi[k] < start[k] or end[k] < lo[k] for k in range(3)):
            continue
        _project_pair(patch, master[i], slave[j], limit)
    if not patch.normals:
        raise ValueError("变形后的主从面失去可核验的投影范围。")
    return patch
