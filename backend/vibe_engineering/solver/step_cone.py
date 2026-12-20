"""完整回转尖锥的备用表面网格。保留 OCC 曲面、锥顶、整条圆边和母线网格。"""

import math
from itertools import batched
from typing import Any, NamedTuple

from .model_input import MAX_NODES
from .step_source import InvalidStep


class Cone(NamedTuple):
    face: int
    seam: int
    circle: int
    tip: int


def find_cones(model: Any) -> list[Cone]:
    cones = []
    for face in model.getEntities(2):
        if model.getType(*face) != "Cone":
            continue
        # 只处理一整圈，从顶点到圆边的直母线正反出现两次。截锥和带孔锥面不适用。
        edges = model.getBoundary([face], combined=False, oriented=False)
        if len(edges) != 4 or len(set(edges)) != 3:
            continue
        by_type = {model.getType(*e): e for e in edges}
        if by_type.keys() != {"Circle", "Line", "Unknown"}:
            continue
        line, circle, pole = by_type["Line"], by_type["Circle"], by_type["Unknown"]
        if edges.count(line) != 2 or model.occ.getMass(*pole) > 1e-7:
            continue
        tip = set(model.getBoundary([pole], combined=False, oriented=False))
        base = set(model.getBoundary([circle], combined=False, oriented=False))
        ends = set(model.getBoundary([line], combined=False, oriented=False))
        if len(tip) == len(base) == 1 and len(ends) == 2 and tip | base == ends:
            cones.append(Cone(face[1], line[1], circle[1], tip.pop()[1]))
    return cones


def seed_cones(model: Any, cones: list[Cone]) -> None:
    """在一维网格上连接各圈相邻节点，避开锥顶处重合的参数点。"""
    mesh = model.mesh
    labels, xyz, _ = mesh.getNodes()
    coords = dict(zip(labels, batched(xyz, 3), strict=True))
    next_tag = mesh.getMaxNodeTag() + 1
    for cone in cones:
        kinds, _, conn = mesh.getElements(1, cone.circle)
        if list(kinds) != [1]:
            raise InvalidStep("锥底圆边缺少线单元。")
        base = conn[0][::2]
        if len(base) < 3 or conn[0][1::2] != base[1:] + base[:1]:
            raise InvalidStep("锥底圆边网格不连续。")
        tip = mesh.getNodes(0, cone.tip)[0][0]
        apex = coords[tip]
        length = math.dist(apex, coords[base[0]])
        seam = mesh.getNodes(1, cone.seam)[0]
        if next_tag - 1 + len(seam) * (len(base) - 1) > MAX_NODES:
            raise InvalidStep("锥面加密超过节点预算。")
        nodes: list[int] = []
        points: list[float] = []
        triangles: list[int] = []
        ring = base
        for tag in sorted(seam, key=lambda n: -math.dist(apex, coords[n])):
            scale = math.dist(apex, coords[tag]) / length
            if not 0 < scale < 1:
                raise InvalidStep("锥面母线节点超出范围。")
            row = [tag]
            # 沿各条直母线插值，任意轴向均适用。第一列复用 OCC 接缝节点。
            for vertex in base[1:]:
                points.extend(
                    a + scale * (b - a)
                    for a, b in zip(apex, coords[vertex], strict=True)
                )
                nodes.append(next_tag)
                row.append(next_tag)
                next_tag += 1
            for i in range(len(ring)):
                triangles.extend(
                    (ring[i - 1], ring[i], row[i], row[i], row[i - 1], ring[i - 1])
                )
            ring = row
        for i in range(len(ring)):
            triangles.extend((ring[i - 1], ring[i], tip))
        if nodes:
            uv = model.getParametrization(2, cone.face, points)
            mesh.addNodes(2, cone.face, nodes, points, uv)
        mesh.addElementsByType(cone.face, 2, [], triangles)
