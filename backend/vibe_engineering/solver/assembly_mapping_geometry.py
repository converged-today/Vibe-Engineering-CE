"""在同一刚体变换下核实整个实体，保留所有可行的对称方向。"""

import math
from dataclasses import dataclass

from . import connector_geometry as geo
from .connector_geometry import _dot, _scale
from .contact_geometry import _cross, _minus
from .model_input import InvalidModel, Vector
from .topology_mapping_geometry import TOL, Region, regions

type Matrix = tuple[Vector, Vector, Vector]
type Edge = tuple[Vector, Vector]


@dataclass
class Transform:
    rotation: Matrix
    translation_mm: Vector
    mapping: dict[int, Region]

    def point(self, p: Vector) -> Vector:
        return _add(_rotate(self.rotation, p), self.translation_mm)


def _rotate(r: Matrix, v: Vector) -> Vector:
    return _dot(r[0], v), _dot(r[1], v), _dot(r[2], v)


def _add(a: Vector, b: Vector) -> Vector:
    return a[0] + b[0], a[1] + b[1], a[2] + b[2]


def _frame(normal: Vector, a: Vector, b: Vector) -> Matrix:
    # 取边的平面分量。以外法向固定右手系，不能用镜像代替旋转。
    y = _cross(normal, _minus(b, a))
    y = _scale(y, 1 / math.hypot(*y))
    return _cross(y, normal), y, normal


def _rotation(old: Matrix, new: Matrix) -> Matrix:
    # 标架向量按行存放，R = newᵀ old。
    def row(i: int) -> Vector:
        def entry(j: int) -> float:
            return math.fsum(new[k][i] * old[k][j] for k in range(3))

        return entry(0), entry(1), entry(2)

    return row(0), row(1), row(2)


def _same_outline(t: Transform, old: tuple[Edge, ...], new: tuple[Edge, ...]) -> bool:
    # 旋转和舍入均可改变端点的字典序。逐边核对，禁止一条线段重复计数。
    if not old or len(old) != len(new):
        return False
    used: set[int] = set()
    for a, b in old:
        p, q = t.point(a), t.point(b)
        matches = [
            i
            for i, (u, v) in enumerate(new)
            if (math.dist(p, u) <= TOL and math.dist(q, v) <= TOL)
            or (math.dist(p, v) <= TOL and math.dist(q, u) <= TOL)
        ]
        if len(matches) != 1 or matches[0] in used:
            return False
        used.add(matches[0])
    return True


def _match(t: Transform, source: list[Region], target: list[Region]) -> bool:
    used: set[int] = set()
    for old in source:
        center = t.point(old.center)
        axis = _rotate(t.rotation, old.axis)
        found = []
        for new in target:
            if math.dist(center, new.center) > TOL:
                continue
            if math.hypot(*_cross(axis, new.axis)) > 1e-6:
                continue
            a, b = old.cylinder, new.cylinder
            if a and b:
                # 孔壁的轴向可反号，内壁方向已在 regions 中逐单元核实。
                if (
                    abs(a.radius_mm - b.radius_mm) <= TOL
                    and abs(a.length_mm - b.length_mm) <= TOL
                ):
                    found.append(new)
            elif (
                not a
                and not b
                and _dot(axis, new.axis) > 0
                and math.isclose(old.area, new.area, rel_tol=1e-6)
                and _same_aperture(t, old, new)
                and _same_outline(t, old.outline, new.outline)
            ):
                found.append(new)
        if len(found) != 1 or found[0].ids[0] in used:
            return False
        used.add(found[0].ids[0])
        t.mapping[old.ids[0]] = found[0]
    return len(t.mapping) == len(target)


def transforms(source: list[Region], target: list[Region]) -> list[Transform]:
    """两端均须传入一个实体的完整区域。以最长直边为基准，验证所有面。"""
    if len(source) != len(target) or len(source) < 2:
        return []
    edges = [(r, e) for r in source if not r.cylinder for e in r.outline]
    if not edges:
        return []
    anchor, (a, b) = max(edges, key=lambda pair: math.dist(*pair[1]))
    length = math.dist(a, b)
    if length <= 2 * TOL:
        return []
    old = _frame(anchor.axis, a, b)
    candidates = [
        (face, u, v)
        for face in target
        if not face.cylinder
        and len(face.outline) == len(anchor.outline)
        and math.isclose(face.area, anchor.area, rel_tol=1e-6)
        for p, q in face.outline
        if abs(math.dist(p, q) - length) <= 2 * TOL
        for u, v in ((p, q), (q, p))
    ]
    # 禁止截断枚举后把仅剩的候选当作唯一解。
    work = len(source) ** 2 + sum(len(r.outline) ** 2 for r in source)
    if len(candidates) * work > 5_000_000:
        raise InvalidModel("单个实例的对称方向或边界过多，请缩小映射范围。")
    result = []
    for face, u, v in candidates:
        rotation = _rotation(old, _frame(face.axis, u, v))
        offset = _minus(u, _rotate(rotation, a))
        t = Transform(rotation, offset, {})
        if math.dist(t.point(anchor.center), face.center) > TOL:
            continue
        if _match(t, source, target):
            result.append(t)
    result.sort(key=lambda t: (t.rotation, t.translation_mm))
    return result


@dataclass(kw_only=True)
class _PiercedPlane(Region):
    rim_center_mm: Vector
    radius_mm: float

    def describe(self) -> dict[str, object]:
        return {
            **super().describe(),
            "rim_center_mm": self.rim_center_mm,
            "rim_radius_mm": self.radius_mm,
        }


def _same_aperture(t: Transform, old: Region, new: Region) -> bool:
    if isinstance(old, _PiercedPlane) and isinstance(new, _PiercedPlane):
        return (
            math.dist(t.point(old.rim_center_mm), new.rim_center_mm) <= TOL
            and abs(old.radius_mm - new.radius_mm) <= TOL
        )
    return type(old) is type(new)


def _aperture(
    face: Region, ring: frozenset[geo.Edge], hole: geo.Cylinder, points: geo.Points
) -> Region:
    # 只处理与完整孔壁逐边相连的平面内环。圆底盲孔的底面法向相反。
    normal = face.axis
    if math.hypot(*_cross(normal, hole.axis)) > 1e-6:
        return face
    center = _add(hole.center_mm, _scale(normal, hole.length_mm / 2))
    if abs(_dot(normal, _minus(face.center, center))) > TOL:
        return face
    chords = set()
    polygon = 0.0
    moment = _scale(_minus(face.center, center), face.area)
    for i, j in sorted(ring):
        p, q = points[i], points[j]
        chords.add((min(p, q), max(p, q)))
        a, b = _minus(p, center), _minus(q, center)
        # 恢复弦围成的多边形，再扣去解析圆面积。以圆心为矩心。
        area = abs(_dot(normal, _cross(a, b))) / 2
        polygon += area
        moment = _add(moment, _scale(_add(a, b), area / 3))
    net = face.area + polygon - math.pi * hole.radius_mm**2
    outline = tuple(e for e in face.outline if e not in chords)
    if (
        net <= 0
        or len(outline) < 3
        or len(outline) + len(ring) != len(face.outline)
        or len(chords) != len(ring)
    ):
        return face
    return _PiercedPlane(
        face.ids,
        _add(center, _scale(moment, 1 / net)),
        face.axis,
        net,
        outline=outline,
        label=face.label,
        rim_center_mm=center,
        radius_mm=hole.radius_mm,
    )


def body_regions(faces: dict[int, geo.Face], points: geo.Points) -> list[Region]:
    """只在完整孔壁与平面共用整圈单元边时才按圆孔核对，避免误认正多边形。"""
    result = regions(faces, points, None)
    if not any(r.cylinder for r in result):
        return result

    def rings(r: Region) -> list[frozenset[geo.Edge]]:
        i = r.ids[0]
        tris = {k: v for f in r.ids for k, v in faces[f].triangles.items()}
        patch = geo.Face(i, faces[i].body, faces[i].kind, tris, set())
        return [
            frozenset(geo._edge(j, loop[k - 1]) for k, j in enumerate(loop))
            for loop in geo._loops(patch)
        ]

    rims = {ring: r.cylinder for r in result if r.cylinder for ring in rings(r)}
    for i, face in enumerate(result):
        if face.cylinder:
            continue
        loops = rings(face)
        openings = [loop for loop in loops if loop in rims]
        if len(loops) == 2 and len(openings) == 1:
            ring = openings[0]
            result[i] = _aperture(face, ring, rims[ring], points)
    return result
