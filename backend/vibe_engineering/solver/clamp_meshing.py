"""供受限 Gmsh 子进程显式选择的内孔圆边加密。"""

import math
from itertools import batched
from typing import Any, NamedTuple

from .model_input import MAX_ELEMENTS, MAX_NODES
from .step_source import InvalidStep


class _Bore(NamedTuple):
    face: int
    seam: int
    first: int
    second: int
    segments: int
    axial: int


def _bores(model: Any, local: float) -> list[_Bore]:
    holes = []
    for face in model.getEntities(2):
        if model.getType(*face) != "Cylinder":
            continue
        edges = model.getBoundary([face], combined=False, oriented=False)
        rims = [e for e in edges if model.getType(*e) == "Circle"]
        lines = [e for e in edges if model.getType(*e) == "Line"]
        if len(edges) != 4 or len(rims) != 2 or len(lines) != 2 or lines[0] != lines[1]:
            continue
        if any(
            len(set(model.getBoundary([e], combined=False, oriented=False))) != 1
            for e in rims
        ):
            continue
        # 完整圆柱的曲面形心在轴线上。区分内孔与外凸圆柱，避免误加密外壁。
        lo, hi = model.getParametrizationBounds(*face)
        uv = [(a + b) / 2 for a, b in zip(lo, hi, strict=True)]
        p = model.getValue(*face, uv)
        center = model.occ.getCenterOfMass(*face)
        normal = model.getNormal(face[1], uv)
        if math.sumprod(normal, [x - y for x, y in zip(center, p, strict=True)]) > 0:
            axial = max(1, math.ceil(model.occ.getMass(*lines[0]) / local))
            count = max(18, 2 * math.ceil(model.occ.getMass(*rims[0]) / (2 * local)))
            holes.append(
                _Bore(face[1], lines[0][1], rims[0][1], rims[1][1], count, axial)
            )
    return holes


def _refine(gmsh: Any, size: float) -> list[_Bore]:
    """沿孔周与轴向同步细分。距圆边 h/3 内同档，至 2h 恢复全局尺寸。"""
    model = gmsh.model
    local = size / 3
    holes = _bores(model, local)
    if not holes:
        raise InvalidStep("孔边加密需要带完整圆边的内圆柱面。")
    if sum(b.segments * (b.axial + 1) for b in holes) > MAX_NODES:
        raise InvalidStep("孔边加密超过节点预算，请增大网格尺寸。")
    rims = []
    for bore in holes:
        model.mesh.setTransfiniteCurve(bore.seam, bore.axial + 1)
        for edge in (bore.first, bore.second):
            rims.append(edge)
            model.mesh.setTransfiniteCurve(edge, bore.segments + 1)
    field = model.mesh.field
    distance = field.add("Distance")
    field.setNumbers(distance, "CurvesList", rims)
    field.setNumber(distance, "Sampling", min(1024, 4 * max(b.segments for b in holes)))
    threshold = field.add("Threshold")
    field.setNumber(threshold, "InField", distance)
    field.setNumber(threshold, "SizeMin", local)
    field.setNumber(threshold, "SizeMax", size)
    field.setNumber(threshold, "DistMin", local)
    field.setNumber(threshold, "DistMax", 2 * size)
    field.setAsBackgroundMesh(threshold)
    return holes


def _seed(model: Any, holes: list[_Bore]) -> None:
    """完整周期面不适用四角映射。复用 OCC 圆边与接缝，沿直母线补齐各圈。"""
    mesh = model.mesh
    labels, xyz, _ = mesh.getNodes()
    coords = dict(zip(labels, batched(xyz, 3), strict=True))
    tag = mesh.getMaxNodeTag() + 1
    for b in holes:
        rings: list[list[int]] = []
        for edge in (b.first, b.second):
            kinds, _, conn = mesh.getElements(1, edge)
            if list(kinds) != [1] or len(conn[0]) != 2 * b.segments:
                raise InvalidStep("完整孔边分段数不符。")
            ring = list(conn[0][::2])
            if list(conn[0][1::2]) != ring[1:] + ring[:1]:
                raise InvalidStep("孔边网格不连续。")
            rings.append(ring)
        first, last = rings
        if math.dist(coords[first[1]], coords[last[-1]]) < math.dist(
            coords[first[1]], coords[last[1]]
        ):
            last[1:] = reversed(last[1:])
        start, end = coords[first[0]], coords[last[0]]
        length = math.dist(start, end)
        direction = [v - u for u, v in zip(start, end, strict=True)]
        if length <= 0 or any(
            math.dist(
                direction, [v - u for u, v in zip(coords[i], coords[j], strict=True)]
            )
            > 1e-7 * length
            for i, j in zip(first, last, strict=True)
        ):
            raise InvalidStep("孔边无法沿圆柱母线对齐。")
        seams = sorted(
            mesh.getNodes(1, b.seam)[0], key=lambda i: math.dist(start, coords[i])
        )
        if (
            len(seams) != b.axial - 1
            or tag - 1 + len(seams) * (b.segments - 1) > MAX_NODES
        ):
            raise InvalidStep("孔壁分段无效或超出节点预算。")
        ids: list[int] = []
        points: list[float] = []
        tris: list[int] = []
        prev = first
        for layer in range(b.axial):
            if layer == len(seams):
                row = last
            else:
                seam = seams[layer]
                row = [seam]
                t = math.dist(coords[seam], start) / length
                if not 0 < t < 1:
                    raise InvalidStep("孔壁接缝节点超出母线范围。")
                for i, j in zip(first[1:], last[1:], strict=True):
                    row.append(tag)
                    ids.append(tag)
                    tag += 1
                    points.extend(
                        x + t * (y - x)
                        for x, y in zip(coords[i], coords[j], strict=True)
                    )
            for k in range(b.segments):
                tris.extend(
                    [prev[k - 1], prev[k], row[k], row[k], row[k - 1], prev[k - 1]]
                )
            prev = row
        if ids:
            mesh.addNodes(
                2, b.face, ids, points, model.getParametrization(2, b.face, points)
            )
        mesh.addElementsByType(b.face, 2, [], tris)


def generate(gmsh: Any, size: float) -> None:
    """由 step_worker 完成 STEP 导入、尺度预检和最终单元质量与拓扑检查。"""
    if not math.isfinite(size) or size <= 0:
        raise InvalidStep("孔边加密需要正的手动网格尺寸。")
    try:
        if len(gmsh.model.getEntities(3)) != 2:
            raise InvalidStep("夹紧孔边加密仅支持两个独立实体。")
        holes = _refine(gmsh, size)
        for option, value in (
            ("Mesh.MeshSizeMax", size),
            ("Mesh.Algorithm", 6),
            ("Mesh.MeshSizeMin", size / 6),
            ("Mesh.MeshSizeFromCurvature", 18),
            ("Mesh.MinimumCirclePoints", 18),
            ("Mesh.MeshSizeExtendFromBoundary", 0),
        ):
            gmsh.option.setNumber(option, value)
        mesh = gmsh.model.mesh
        for dim in (1, 2, 3):
            if dim == 2:
                _seed(gmsh.model, holes)
                gmsh.option.setNumber("Mesh.MeshOnlyEmpty", 1)
            mesh.generate(dim)
            if mesh.getMaxNodeTag() > MAX_NODES:
                raise InvalidStep("孔边加密超过节点预算，请增大网格尺寸。")
        kinds, tags, _ = mesh.getElements(3)
        if list(kinds) != [4] or not tags[0]:
            raise InvalidStep("夹紧孔边加密未生成纯一次四面体网格。")
        if len(tags[0]) > MAX_ELEMENTS:
            raise InvalidStep("孔边加密超过单元预算，请增大网格尺寸。")
    except InvalidStep:
        raise
    except Exception as exc:
        raise InvalidStep("孔边加密失败，请核对完整圆柱孔、几何和尺寸。") from exc
