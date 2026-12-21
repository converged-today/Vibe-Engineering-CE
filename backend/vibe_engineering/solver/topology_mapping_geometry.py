"""在单实体 STEP 的真实外表面上识别完整支承区域。"""

import math
from collections import defaultdict
from dataclasses import dataclass

from . import connector_geometry as geo
from .contact_geometry import _cross, _minus
from .model_input import InvalidModel, Vector

# CE 的 STEP 网格统一以 mm 表示。容差只消化导出和拟合的数值误差。
TOL = 1e-5


@dataclass
class Region:
    ids: list[int]
    center: Vector
    axis: Vector
    area: float
    cylinder: geo.Cylinder | None = None
    outline: tuple[tuple[Vector, Vector], ...] = ()
    label: str = ""

    def same_shape(self, other: "Region") -> bool:
        a, b = self.cylinder, other.cylinder
        if a and b:
            return (
                abs(a.radius_mm - b.radius_mm) <= TOL
                and abs(a.length_mm - b.length_mm) <= TOL
                and math.hypot(*_cross(self.axis, other.axis)) <= 1e-6
            )
        return (
            not a
            and not b
            and math.isclose(self.area, other.area, rel_tol=1e-6)
            and math.hypot(*_cross(self.axis, other.axis)) <= 1e-6
        )

    def matches(self, other: "Region") -> bool:
        if not self.same_shape(other) or math.dist(self.center, other.center) > TOL:
            return False
        if self.cylinder:
            return True
        # 平面以外法向和所有边界线段核对，不能仅凭面积和质心。
        return (
            geo._dot(self.axis, other.axis) > 0
            and len(self.outline) == len(other.outline)
            and all(
                math.dist(a, b) <= TOL
                for pair, match in zip(self.outline, other.outline, strict=True)
                for a, b in zip(pair, match, strict=True)
            )
        )

    def describe(self) -> dict[str, object]:
        shape: dict[str, object] = {
            "kind": "Cylinder" if self.cylinder else "Plane",
            "center_mm": self.center,
            "axis": self.axis,
            "area_mm2": self.area,
        }
        if self.cylinder:
            shape.update(
                radius_mm=self.cylinder.radius_mm, length_mm=self.cylinder.length_mm
            )
        return shape


def _normal(pts: geo.Points, side: geo.Side, tri: tuple[int, ...]) -> Vector:
    a, b, c = (pts[n] for n in tri[:3])
    normal = _cross(_minus(b, a), _minus(c, a))
    return geo._scale(normal, -1.0 if side[1] in (1, 4) else 1.0)


def _hole(ids: list[int], face: geo.Face, pts: geo.Points) -> Region | None:
    # 在并集上复查两个完整端环、周向绕数、轴向范围和每个角点。
    cylinder = geo._cylinder(face, pts, geo._loops(face))
    if cylinder is None:
        return None
    center, axis = cylinder.center_mm, cylinder.axis
    if axis[max(range(3), key=lambda i: abs(axis[i]))] < 0:
        axis = geo._scale(axis, -1)
    for side, tri in face.triangles.items():
        v = _minus(pts[tri[0]], center)
        radial = _minus(v, geo._scale(axis, geo._dot(axis, v)))
        if geo._dot(radial, _normal(pts, side, tri)) >= 0:
            return None  # 外凸圆柱和反向片不能冒充安装孔壁。
    area = math.tau * cylinder.radius_mm * cylinder.length_mm
    return Region(ids, center, axis, area, cylinder)


def _plane(ids: list[int], face: geo.Face, pts: geo.Points) -> Region | None:
    loops = geo._loops(face)
    if not loops:
        return None
    side, tri = next(iter(face.triangles.items()))
    n = _normal(pts, side, tri)
    axis = geo._scale(n, 1 / math.hypot(*n))
    segments = []
    for loop in loops:
        vertices = []
        for i, node in enumerate(loop):
            p = pts[node]
            a = _minus(p, pts[loop[i - 1]])
            b = _minus(pts[loop[(i + 1) % len(loop)]], p)
            if math.hypot(*_cross(a, b)) > 1e-7 * math.hypot(*a) * math.hypot(*b):
                vertices.append(p)
        if len(vertices) < 3:
            return None
        for a, b in zip(vertices, vertices[1:] + vertices[:1], strict=True):
            segments.append((min(a, b), max(a, b)))
    area, moment = 0.0, [0.0] * 3
    for side, tri in face.triangles.items():
        weight = geo._dot(_normal(pts, side, tri), axis) / 2
        if weight <= 0:
            return None
        area += weight
        for k in range(3):
            moment[k] += weight * sum(pts[i][k] for i in tri[:3]) / 3
    center = geo._scale((moment[0], moment[1], moment[2]), 1 / area)
    return Region(ids, center, axis, area, outline=tuple(sorted(segments)))


def regions(
    faces: dict[int, geo.Face], pts: geo.Points, selected: list[int] | None
) -> list[Region]:
    """先沿共享边归并同类面。未贯通的半孔、断开的面片和部分选取均不能补齐。"""
    owner: dict[geo.Edge, int] = {}
    neighbors: dict[int, set[int]] = defaultdict(set)
    for f in faces.values():
        if f.kind not in ("Cylinder", "Plane"):
            continue
        for tri in f.triangles.values():
            for j in range(3):
                edge = geo._edge(tri[j], tri[(j + 1) % 3])
                other = owner.setdefault(edge, f.id)
                if other == f.id or faces[other].kind != f.kind:
                    continue
                if f.kind == "Plane":
                    n = faces[other].normal
                    if not n or not f.normal or math.hypot(*_cross(n, f.normal)) > 1e-7:
                        continue
                neighbors[f.id].add(other)
                neighbors[other].add(f.id)

    wanted = set(selected or [])
    visited: set[int] = set()
    output = []
    for first in sorted(faces):
        if first in visited or faces[first].kind not in ("Cylinder", "Plane"):
            continue
        group: set[int] = set()
        stack = [first]
        while stack:
            current = stack.pop()
            if current not in group:
                group.add(current)
                stack.extend(neighbors[current])
        visited.update(group)
        ids = sorted(group)
        triangles = {s: t for i in ids for s, t in faces[i].triangles.items()}
        united = geo.Face(first, 1, faces[first].kind, triangles, set())
        region = (_hole if united.kind == "Cylinder" else _plane)(ids, united, pts)
        if group & wanted and (not region or not group <= wanted):
            raise InvalidModel(
                f"源面 {first} 无法验证完整安装孔壁或平面，请核对拆面、法向和边界环。"
            )
        if region:
            output.append(region)
    output.sort(key=position_key)
    # 按源件全体安装位置编号。只选择四孔时不可把 H03 改称 H02。
    counters = {"H": 0, "P": 0}
    for r in output:
        prefix = "H" if r.cylinder else "P"
        counters[prefix] += 1
        r.label = f"{prefix}{counters[prefix]:02}"
    if selected is None:
        return output
    output = [r for r in output if r.ids[0] in wanted]
    if wanted != {i for r in output for i in r.ids}:
        raise InvalidModel("源支承须使用完整 CAD 孔壁或平面，不能沿用局部单元侧。")
    return output


def position_key(r: Region) -> tuple[float, ...]:
    # 前端盖按 +Y 起顺时针编号，独立于 OCC 枚举次序及用户点选顺序。
    x, y, z = r.center
    angle = round(math.atan2(x, y), 9) % math.tau
    return (0 if r.cylinder else 1, -round(math.hypot(x, y), 5), angle, z, r.area)
