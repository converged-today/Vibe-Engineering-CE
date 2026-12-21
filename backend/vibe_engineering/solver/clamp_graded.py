"""单级凸台环形法兰的分层一次四面体。仅在显式选用时由 STEP 子进程调用。"""

import math
from collections import defaultdict
from itertools import pairwise
from typing import Any, NamedTuple

from .model_input import MAX_ELEMENTS, MAX_NODES, Vector
from .step_source import InvalidStep

_SHAPE = "孔壁分层需要带完整同轴圆边和单级凸台的环形法兰。"
_BUDGET = "孔壁分层超过节点或单元预算，请增大网格尺寸。"


class _Profile(NamedTuple):
    solid: int
    origin: Vector  # 凸台端面圆心，轴向由此指向另一端
    axis: Vector
    inner: float
    hub: float
    outer: float
    shoulder: float
    height: float
    cylinders: tuple[int, int, int]  # 内孔、凸台外壁、法兰外壁
    planes: tuple[int, int, int]  # 凸台端面、肩面、法兰底面


def _unit(v: Vector) -> Vector:
    length = math.hypot(*v)
    if length <= 0:
        raise InvalidStep(_SHAPE)
    return v[0] / length, v[1] / length, v[2] / length


def _cross(a: Vector, b: Vector) -> Vector:
    return (
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    )


def _profile(model: Any, solid: int) -> _Profile:
    """按 OCC 的圆边邻接关系辨认剖面，不假定轴向、面号或台阶尺寸。"""
    faces = model.getBoundary([(3, solid)], oriented=False)
    if len(faces) != 6:
        raise InvalidStep(_SHAPE)
    planes: dict[int, list[int]] = {}
    walls: dict[int, list[int]] = {}
    for face in faces:
        edges = model.getBoundary([face], combined=False, oriented=False)
        rings = [e for e in edges if model.getType(*e) == "Circle"]
        if (
            len(set(rings)) != 2
            or len(rings) != 2
            or any(
                len(set(model.getBoundary([e], combined=False, oriented=False))) != 1
                for e in rings
            )
        ):
            raise InvalidStep(_SHAPE)
        rims = [e[1] for e in rings]
        seams = [e for e in edges if model.getType(*e) == "Line"]
        if model.getType(*face) == "Plane" and len(edges) == 2:
            planes[face[1]] = rims
        elif (
            model.getType(*face) == "Cylinder"
            and len(edges) == 4
            and len(seams) == 2
            and seams[0] == seams[1]
        ):
            walls[face[1]] = rims
        else:
            raise InvalidStep(_SHAPE)

    owners = {edge: tag for tag, edges in walls.items() for edge in edges}
    if (
        len(walls) != 3
        or len(planes) != 3
        or len(owners) != 6
        or set(owners) != {e for edges in planes.values() for e in edges}
    ):
        raise InvalidStep(_SHAPE)
    by_pair = {
        frozenset(owners[e] for e in edges): tag for tag, edges in planes.items()
    }
    radius = {e: model.occ.getMass(1, e) / math.tau for e in owners}
    bore, boss, rim = sorted(walls, key=lambda tag: radius[walls[tag][0]])
    ri, rh, ro = (radius[walls[tag][0]] for tag in (bore, boss, rim))
    try:
        end = by_pair[frozenset((bore, boss))]
        step = by_pair[frozenset((boss, rim))]
        base = by_pair[frozenset((bore, rim))]
    except KeyError as exc:
        raise InvalidStep(_SHAPE) from exc

    origin, shoulder, bottom = (
        model.occ.getCenterOfMass(2, tag) for tag in (end, step, base)
    )
    height = math.dist(bottom, origin)
    length = math.dist(shoulder, origin)
    axis = _unit((bottom[0] - origin[0], bottom[1] - origin[1], bottom[2] - origin[2]))
    # 偏心孔同样可能有六个面。逐条核实圆心，禁止将此类几何改成同轴件。
    tol = 1e-7 * max(height, ro)
    if not (0 < ri < rh < ro and 0 < length < height):
        raise InvalidStep(_SHAPE)
    for tag, z in ((end, 0.0), (step, length), (base, height)):
        center = [origin[i] + z * axis[i] for i in range(3)]
        for e in planes[tag]:
            if (
                math.dist(model.occ.getCenterOfMass(1, e), center) > tol
                or abs(radius[e] - radius[walls[owners[e]][0]]) > tol
            ):
                raise InvalidStep(_SHAPE)
    return _Profile(
        solid,
        origin,
        axis,
        ri,
        rh,
        ro,
        length,
        height,
        (bore, boss, rim),
        (end, step, base),
    )


class _Grid(NamedTuple):
    sectors: int
    radial: list[float]
    axial: list[float]
    hub: int
    shoulder: int

    @property
    def nodes(self) -> int:
        return self.sectors * (
            len(self.radial) * len(self.axial)
            - (len(self.radial) - 1 - self.hub) * self.shoulder
        )

    @property
    def elements(self) -> int:
        return (
            6
            * self.sectors
            * (
                self.hub * self.shoulder
                + (len(self.radial) - 1) * (len(self.axial) - 1 - self.shoulder)
            )
        )


def _divisions(span: float, h: float) -> int:
    # OCC 长度的浮点尾差不应在整数分界处额外生成一层。
    n = max(1, math.ceil(span / h - 1e-10))
    if n > MAX_NODES:
        raise InvalidStep(_BUDGET)
    return n


def _layers(
    lo: float, step: float, hi: float, h: float, *, radial: bool
) -> tuple[list[float], int]:
    """孔口首层 h/3。径向留一个额外过渡层，肩部以外等分。"""
    start = lo + h / 3
    if step - lo <= 2 * h / 3:
        layers = [lo, step]
    else:
        n = _divisions(step - (lo if radial else start), h)
        layers = [lo] + [start + (step - start) * (i / n) ** 1.3 for i in range(n + 1)]
    index = len(layers) - 1
    n = _divisions(hi - step, h)
    layers.extend(step + (hi - step) * i / n for i in range(1, n + 1))
    return layers, index


def _grid(p: _Profile, h: float) -> _Grid:
    # 全剖面共用偶数扇区，孔壁弧长目标 h/2.75，外圆弧长上限 2h。
    sectors = max(18, 2 * math.ceil(math.pi * max(p.inner * 2.75, p.outer / 2) / h))
    radial, hub = _layers(p.inner, p.hub, p.outer, h, radial=True)
    axial, shoulder = _layers(0, p.shoulder, p.height, h, radial=False)
    return _Grid(sectors, radial, axial, hub, shoulder)


def _sweep(mesh: Any, p: _Profile, grid: _Grid, offset: int) -> None:
    sectors, radial, axial, hub, shoulder = grid
    nr, nz = len(radial) - 1, len(axial) - 1
    axis = p.axis
    u = _unit(_cross(axis, (0.0, 1.0, 0.0) if abs(axis[1]) < 0.9 else (1.0, 0.0, 0.0)))
    v = _cross(axis, u)
    coords: list[float] = []
    starts: dict[tuple[int, int], int] = {}
    for k, z in enumerate(axial):
        for i, r in enumerate(radial):
            if i > hub and k < shoulder:
                continue
            starts[i, k] = offset + len(coords) // 3 + 1
            for j in range(sectors):
                t = math.tau * j / sectors
                coords.extend(
                    p.origin[a]
                    + z * axis[a]
                    + r * (u[a] * math.cos(t) + v[a] * math.sin(t))
                    for a in range(3)
                )
    mesh.addNodes(3, p.solid, list(range(offset + 1, offset + grid.nodes + 1)), coords)
    tris: dict[int, list[int]] = defaultdict(list)
    tets: list[int] = []
    for k in range(nz):
        for i in range(hub if k < shoulder else nr):
            # ABCD 在靠底面一侧，EFGH 在靠凸台一侧。沿 AG 一致剖分，
            # 相邻扇区共用面及对角线，凸台端孔口各节点邻接四个实体单元。
            for j in range(sectors):
                a, b, e, f = [
                    starts[x, y] + j
                    for x, y in ((i, k + 1), (i + 1, k + 1), (i, k), (i + 1, k))
                ]
                inc = (j - 1) % sectors - j
                d, c, h, g = a + inc, b + inc, e + inc, f + inc
                for left, right in pairwise((b, c, d, h, e, f, b)):
                    tets.extend((a, left, right, g))
                if i == 0:
                    tris[p.cylinders[0]].extend((a, e, h, a, h, d))
                if i + 1 == hub and k < shoulder:
                    tris[p.cylinders[1]].extend((b, c, g, b, g, f))
                if i + 1 == nr:
                    tris[p.cylinders[2]].extend((b, c, g, b, g, f))
                if k == 0:
                    tris[p.planes[0]].extend((e, f, g, e, g, h))
                if k == shoulder and i >= hub:
                    tris[p.planes[1]].extend((e, f, g, e, g, h))
                if k + 1 == nz:
                    tris[p.planes[2]].extend((a, c, b, a, d, c))
    for tag, conn in tris.items():
        mesh.addElementsByType(tag, 2, [], conn)
    mesh.addElementsByType(p.solid, 4, [], tets)


def generate(gmsh: Any, size: float) -> None:
    """先检查两体总预算，分体写入 OCC 面和实体，后续由 step_worker 核对质量及拓扑。"""
    if not math.isfinite(size) or size <= 0:
        raise InvalidStep("孔壁分层需要正的手动网格尺寸。")
    try:
        model = gmsh.model
        solids = model.getEntities(3)
        if len(solids) != 2:
            raise InvalidStep("孔壁分层仅支持两个独立实体。")
        profiles = [_profile(model, tag) for _, tag in solids]
        if len({tag for p in profiles for tag in (*p.planes, *p.cylinders)}) != 12:
            raise InvalidStep("孔壁分层需要两个无共用面的独立法兰。")
        grids = [_grid(p, size) for p in profiles]
        if (
            sum(g.nodes for g in grids) > MAX_NODES
            or sum(g.elements for g in grids) > MAX_ELEMENTS
        ):
            raise InvalidStep(_BUDGET)
        offset = 0
        for p, g in zip(profiles, grids, strict=True):
            _sweep(model.mesh, p, g, offset)
            offset += g.nodes
        model.mesh.reclassifyNodes()
    except InvalidStep:
        raise
    except Exception as exc:
        raise InvalidStep("孔壁分层失败，请检查阶梯法兰几何和尺寸。") from exc
