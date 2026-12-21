"""Gmsh 圆柱面分带。只控制曲线的段数，不改变 CAD、初始间隙或体间连接。"""

import math
from typing import Any

from .model_input import MAX_ELEMENTS, MAX_NODES
from .step_source import InvalidStep


def _seed_cylinders(model: Any, size: float) -> dict[int, int]:
    """在一维划分前调用。沿弧边缩小步长，直母线仍按普通尺寸等分。"""
    if not math.isfinite(size) or size <= 0:
        raise InvalidStep("圆柱面网格尺寸无效。")
    counts: dict[int, int] = {}
    faces: dict[int, int] = {}
    interior = 0
    for face in model.getEntities(2):
        if model.getType(*face) != "Cylinder":
            continue
        edges = model.getBoundary([face], combined=False, oriented=False)
        arcs = [e for e in edges if model.getType(*e) == "Circle"]
        lines = [e for e in edges if model.getType(*e) == "Line"]
        if len(edges) != 4 or len(set(edges)) != 4 or len(arcs) != 2 or len(lines) != 2:
            raise InvalidStep("仅支持两条圆弧、两条直母线围成的四边圆柱面。")
        divisions = []
        for pair, density in ((arcs, 6), (lines, 1)):
            lengths = [model.occ.getMass(*edge) for edge in pair]
            if not all(math.isfinite(v) and v > 0 for v in lengths) or not math.isclose(
                *lengths, rel_tol=1e-7
            ):
                raise InvalidStep("圆柱面对边长度无效或不一致。")
            # 周向弦高误差近似正比于弧段长度的平方。两体各自依弧长定段数。
            n = math.ceil(density * max(lengths) / size)
            for _, tag in pair:
                if counts.setdefault(tag, n) != n:
                    raise InvalidStep("共边圆柱面分段数冲突。")
            divisions.append(n)
        interior += (divisions[0] - 1) * (divisions[1] - 1)
        faces[face[1]] = 2 * math.prod(divisions)
    if not faces:
        raise InvalidStep("未发现可沿周向加密的四边圆柱面。")
    if interior + sum(n - 1 for n in counts.values()) > MAX_NODES:
        raise InvalidStep("圆柱面加密超过节点预算，请增大尺寸。")
    for tag, n in counts.items():
        model.mesh.setTransfiniteCurve(tag, n + 1)
    for tag in faces:
        model.mesh.setTransfiniteSurface(tag)
    return faces


def generate(gmsh: Any, size: float) -> None:
    """已导入两个实体的隔离工作进程。完成后仍须走公共质量、体积和拓扑检查。"""
    try:
        model = gmsh.model
        if len(model.getEntities(3)) != 2:
            raise InvalidStep("圆柱面间隙加密只支持双体模型。")
        mesh = model.mesh
        for option, value in (
            ("Mesh.MeshSizeMax", size),
            ("Mesh.Algorithm", 6),
            ("Mesh.MeshSizeMin", size / 6),
            ("Mesh.MeshSizeFromCurvature", 18),
            ("Mesh.MinimumCirclePoints", 18),
            ("Mesh.MeshSizeExtendFromBoundary", 0),
            ("Mesh.SecondOrderLinear", 1),
        ):
            gmsh.option.setNumber(option, value)
        expected = _seed_cylinders(model, size)
        for dim in (1, 2, 3):
            mesh.generate(dim)
            if mesh.getMaxNodeTag() > MAX_NODES:
                raise InvalidStep("圆柱面加密超过节点预算，请增大尺寸。")
        for face, count in expected.items():
            kinds, ids, _ = mesh.getElements(2, face)
            if list(kinds) != [2] or len(ids[0]) != count:
                raise InvalidStep(f"圆柱面 {face} 未按周向分段生成三角形。")
        kinds, ids, _ = mesh.getElements(3)
        if list(kinds) != [4] or not ids[0]:
            raise InvalidStep("圆柱面加密未生成一次四面体实体网格。")
        if len(ids[0]) > MAX_ELEMENTS:
            raise InvalidStep("圆柱面加密超过单元预算，请增大尺寸。")
    except InvalidStep:
        raise
    except Exception as exc:
        raise InvalidStep("圆柱面周向加密失败，请核对圆弧、母线与相邻面。") from exc
