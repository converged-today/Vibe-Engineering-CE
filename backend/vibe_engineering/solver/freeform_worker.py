"""在受限 Gmsh 进程中核对 STEP 裁剪面、边界环和双向投影。"""

import json
import math
import sys
from dataclasses import dataclass
from itertools import batched
from pathlib import Path
from typing import Any

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from vibe_engineering.solver.model_input import Vector
from vibe_engineering.solver.step_limits import restrict_worker
from vibe_engineering.solver.step_worker import _import_solids, _load_gmsh

type Matrix = tuple[Vector, Vector, Vector]
type Record = dict[str, Any]
type Curve = list[Vector]

TOL = 1e-5
AREA_REL = 1e-7


def _sub(a: Vector, b: Vector) -> Vector:
    return a[0] - b[0], a[1] - b[1], a[2] - b[2]


def _unit(a: Vector) -> Vector:
    length = math.hypot(*a)
    if not length > 1e-10:
        raise ValueError
    return a[0] / length, a[1] / length, a[2] / length


def _cross(a: Vector, b: Vector) -> Vector:
    x, y, z = a
    i, j, k = b
    return y * k - z * j, z * i - x * k, x * j - y * i


def _transpose(m: Matrix) -> Matrix:
    (a, b, c), (d, e, f), (g, h, i) = m
    return (a, d, g), (b, e, h), (c, f, i)


def _rotate(m: Matrix, v: Vector) -> Vector:
    return math.sumprod(m[0], v), math.sumprod(m[1], v), math.sumprod(m[2], v)


def _frame(a: Vector, b: Vector, center: Vector) -> Matrix:
    x = _unit(_sub(b, a))
    z = _unit(_cross(x, _sub(center, a)))
    return x, _cross(z, x), z


@dataclass
class Pose:
    rotation: Matrix
    translation: Vector

    def point(self, v: Vector) -> Vector:
        x, y, z = _rotate(self.rotation, v)
        a, b, c = self.translation
        return x + a, y + b, z + c

    def inverse(self) -> "Pose":
        r = _transpose(self.rotation)
        return Pose(r, _sub((0.0, 0.0, 0.0), _rotate(r, self.translation)))


def _vectors(flat: list[float]) -> list[Vector]:
    if not flat or not all(map(math.isfinite, flat)) or len(flat) % 3:
        raise ValueError
    return [(x, y, z) for x, y, z in batched(flat, 3)]


def _project(
    model: Any, tag: int, points: list[Vector]
) -> tuple[list[Vector], list[float]]:
    xyz, uv = model.getClosestPoint(2, tag, [v for p in points for v in p])
    if (
        len(uv) != 2 * len(points)
        or len(xyz) != 3 * len(points)
        or not all(map(math.isfinite, uv))
    ):
        raise ValueError
    return _vectors(xyz), uv


@dataclass
class Patch:
    number: int
    tag: int
    kind: str
    center: Vector
    area: float
    loops: list[list[Curve]]
    points: list[Vector]
    normals: list[Vector]
    corner_error: float

    def summary(self) -> Record:
        return {
            "id": self.number,
            "kind": self.kind,
            "center_mm": self.center,
            "area_mm2": self.area,
            "point_mm": self.points[0],
            "axis": self.normals[0],
            "max_corner_mm": self.corner_error,
        }


def _curve(model: Any, edge: int) -> Curve:
    (a,), (b,) = model.getParametrizationBounds(1, edge)
    points = _vectors(
        model.getValue(1, edge, [a + (b - a) * i / 16 for i in range(17)])
    )
    if len(points) != 17 or b <= a:
        raise ValueError
    return points


def _normals(model: Any, tag: int, uv: list[float]) -> list[Vector]:
    normals = _vectors(model.getNormal(tag, uv))
    if 2 * len(normals) != len(uv) or any(
        abs(math.hypot(*v) - 1) > 1e-7 for v in normals
    ):
        raise ValueError
    return normals


def _read_face(model: Any, tag: int, record: Record) -> Patch:
    corners = record["corners"]
    projected, uv = _project(model, tag, corners)
    residual = max(math.dist(p, q) for p, q in zip(corners, projected, strict=True))
    if residual > TOL or model.isInside(2, tag, uv, True) != len(corners):
        raise ValueError("角点超出所属裁剪面")
    _, wires = model.occ.getCurveLoops(tag)
    if not wires or not all(wires) or sum(map(len, wires)) > 128:
        raise ValueError
    loops = [[_curve(model, abs(edge)) for edge in wire] for wire in wires]
    low, high = model.getParametrizationBounds(2, tag)
    # 裁剪面参数域不一定为矩形。只保留修剪范围内的点，优先取中部点作标记。
    n = 3 if record["kind"] == "Plane" else 13
    grid = [((i + 0.5) / n, (j + 0.5) / n) for i in range(n) for j in range(n)]
    grid.sort(key=lambda p: math.dist(p, (0.5, 0.5)))
    samples = [
        [a + (b - a) * t for a, b, t in zip(low, high, p, strict=True)] for p in grid
    ]
    uv = [v for p in samples if model.isInside(2, tag, p, True) == 1 for v in p]
    if len(uv) < 6:
        raise ValueError("曲面内部采样不足")
    points = _vectors(model.getValue(2, tag, uv))
    normals = _normals(model, tag, uv)
    area = model.occ.getMass(2, tag)
    if len(normals) != len(points) or not area > 0:
        raise ValueError
    return Patch(
        record["id"],
        tag,
        record["kind"],
        model.occ.getCenterOfMass(2, tag),
        area,
        loops,
        points,
        normals,
        residual,
    )


def _read(
    model: Any, solids: list[tuple[int, int]], records: list[Record]
) -> dict[int, list[Patch]]:
    bodies: dict[int, list[Patch]] = {}
    index = 0
    for number, solid in enumerate(solids, 1):
        # 与 step_topology.topology_bytes 一致，随后按本机 INP 角点独立核实归属。
        for dim, tag in sorted(model.getBoundary([solid], oriented=False)):
            item = records[index]
            index += 1
            if (item["id"], item["body"], item["kind"]) != (
                index,
                number,
                model.getType(dim, tag),
            ):
                raise ValueError
            if "corners" in item:
                bodies.setdefault(number, []).append(_read_face(model, tag, item))
    if index != len(records):
        raise ValueError
    return bodies


def _similar(old: Patch, new: Patch) -> bool:
    return (
        old.kind == new.kind
        and math.isclose(old.area, new.area, rel_tol=AREA_REL)
        and sorted(map(len, old.loops)) == sorted(map(len, new.loops))
    )


def _poses(source: list[Patch], target: list[Patch]) -> list[Pose]:
    # 枚举同类曲面上对应边的两个方向，端点与面积中心构造右手标架。
    # 只用来提名。没有非退化基准或存在多解时，绝不取最近的一组代替复核。
    if len(source) != len(target):
        return []

    def quality(f: Patch, edge: Curve) -> float:
        return math.hypot(*_cross(_sub(edge[-1], edge[0]), _sub(f.center, edge[0])))

    face, line = max(
        ((f, e) for f in source for loop in f.loops for e in loop),
        key=lambda item: quality(*item),
    )
    a, b = line[0], line[-1]
    if quality(face, line) <= TOL * max(1.0, math.dist(a, b)):
        return []
    basis = _transpose(_frame(a, b, face.center))
    output = []
    for other in target:
        if not _similar(face, other):
            continue
        for edge in (e for loop in other.loops for e in loop):
            if (
                abs(math.dist(edge[0], edge[-1]) - math.dist(a, b)) > 2 * TOL
                or quality(other, edge) < 1e-9
            ):
                continue
            for p, q in ((edge[0], edge[-1]), (edge[-1], edge[0])):
                frame = _transpose(_frame(p, q, other.center))
                r: Matrix = (
                    _rotate(basis, frame[0]),
                    _rotate(basis, frame[1]),
                    _rotate(basis, frame[2]),
                )
                t = Pose(r, _sub(p, _rotate(r, a)))
                if math.dist(t.point(face.center), other.center) <= TOL:
                    output.append(t)
    return output


def _boundary(t: Pose, old: Patch, new: Patch) -> float:
    # 允许环和边重排、边参数反向。每条边必须一一对应且不能跨环拼接。
    used: set[tuple[int, int]] = set()
    owners: set[int] = set()
    worst = 0.0
    for loop in old.loops:
        paired = set()
        for edge in loop:
            points = [t.point(p) for p in edge]
            matches = []
            for i, wire in enumerate(new.loops):
                if len(wire) != len(loop):
                    continue
                for j, line in enumerate(wire):
                    error = min(
                        max(map(math.dist, points, order))
                        for order in (line, reversed(line))
                    )
                    if error <= TOL:
                        matches.append((i, j, error))
            if len(matches) != 1:
                return math.inf
            i, j, error = matches[0]
            if (i, j) in used or i in owners:
                return math.inf
            used.add((i, j))
            paired.add(i)
            worst = max(worst, error)
        if len(paired) != 1:
            return math.inf
        owners.update(paired)
    return worst


def _surface(
    model: Any, t: Pose, old: Patch, new: Patch
) -> tuple[float, float, Vector, Vector]:
    points = [t.point(p) for p in old.points]
    hits, uv = _project(model, new.tag, points)
    distances = list(map(math.dist, points, hits))
    normals = _normals(model, new.tag, uv)
    errors = [
        math.dist(_rotate(t.rotation, n), v)
        for n, v in zip(old.normals, normals, strict=True)
    ]
    if model.isInside(2, new.tag, uv, True) != len(points):
        raise ValueError("投影超出裁剪范围")
    return max(distances), max(errors), hits[0], normals[0]


def _common(occ: Any, t: Pose, old: Patch, new: Patch) -> float:
    # 独立副本求交，防止有限采样间的局部改型或裁剪缺口蒙混过关。
    a = occ.copy([(2, old.tag)])
    b = occ.copy([(2, new.tag)])
    matrix = [
        x for row, v in zip(t.rotation, t.translation, strict=True) for x in (*row, v)
    ]
    occ.affineTransform(a, matrix)
    result, _ = occ.intersect(a, b)
    area = math.fsum(occ.getMass(d, i) for d, i in result if d == 2)
    if result:
        occ.remove(result, recursive=True)
    return area


def _match(
    model: Any, t: Pose, source: list[Patch], target: list[Patch]
) -> list[Record]:
    found: list[tuple[Patch, Patch, float]] = []
    for old in source:
        center = t.point(old.center)
        possible = [
            (new, _boundary(t, old, new))
            for new in target
            if _similar(old, new) and math.dist(center, new.center) <= TOL
        ]
        pairs = [(p, d) for p, d in possible if d <= TOL]
        if len(pairs) != 1:
            return []
        found.append((old, *pairs[0]))
    if len({p.number for _, p, _ in found}) != len(target):
        return []
    rows = []
    for old, new, error in found:
        try:
            forward, n1, point, normal = _surface(model, t, old, new)
            reverse, n2, _, _ = _surface(model, t.inverse(), new, old)
            if max(forward, reverse) > TOL or max(n1, n2) > 1e-5:
                return []
            common = _common(model.occ, t, old, new)
        except ValueError:
            # 裁剪域不一致或投影无效。内核内部异常则中止整次枚举。
            return []
        if not all(math.isclose(common, f.area, rel_tol=AREA_REL) for f in (old, new)):
            return []
        edges = sum(map(len, old.loops))
        rows.append(
            {
                "source": old.number,
                "target": new.number,
                "point_mm": point,
                "axis": normal,
                "loops": len(old.loops),
                "edges": edges,
                "boundary_samples": edges * 17,
                "surface_samples": len(old.points) + len(new.points),
                "max_surface_mm": max(forward, reverse),
                "max_normal_error": max(n1, n2),
                "max_boundary_mm": error,
                "common_area_mm2": common,
            }
        )
    return rows


def _run(gmsh: Any) -> Record:
    src, dst = json.loads(Path("faces.json").read_bytes())
    model = gmsh.model
    _import_solids(gmsh)
    solids = model.getEntities(3)
    source = _read(model, solids, src)
    model.occ.importShapes("target.step", format="step")
    model.occ.synchronize()
    target = _read(model, sorted(set(model.getEntities(3)) - set(solids)), dst)
    options = []
    work = 0
    for number, old in source.items():
        for other, new in target.items():
            poses = _poses(old, new)
            work += len(poses) * len(old) ** 2
            if work > 500000:
                raise ValueError
            for pose in poses:
                rows = _match(model, pose, old, new)
                if rows:
                    options.append(
                        {
                            "source_body": number,
                            "target_body": other,
                            "rotation": pose.rotation,
                            "translation_mm": pose.translation,
                            "faces": rows,
                        }
                    )
    return {
        "source": [f.summary() for body in source.values() for f in body],
        "target": [f.summary() for body in target.values() for f in body],
        "options": options,
    }


def main() -> None:
    restrict_worker()
    gmsh = _load_gmsh()
    gmsh.initialize([], readConfigFiles=False)
    try:
        result = _run(gmsh)
    finally:
        gmsh.finalize()
    with Path("result.json").open("x", encoding="ascii") as output:
        json.dump(result, output, allow_nan=False)


if __name__ == "__main__":
    main()
