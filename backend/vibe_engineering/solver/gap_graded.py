"""双体圆柱面独立布点，协调弦向节距，并向体内逐渐放大目标边长。"""

import math
from typing import Any, NamedTuple

from .model_input import MAX_ELEMENTS, MAX_NODES
from .step_source import InvalidStep


class _Patch(NamedTuple):
    face: int
    arcs: list[int]
    lines: list[int]
    arc: float
    chord: float
    height: float


def _patch(model: Any, face: int) -> _Patch:
    edges = model.getBoundary([(2, face)], combined=False, oriented=False)
    arcs = [t for d, t in edges if model.getType(d, t) == "Circle"]
    lines = [t for d, t in edges if model.getType(d, t) == "Line"]
    if len(set(edges)) != 4 or len(edges) != 4 or len(arcs) != 2 or len(lines) != 2:
        raise InvalidStep("仅支持两条圆弧和两条直母线构成的四边圆柱面。")

    def length(tags: list[int]) -> float:
        a, b = (model.occ.getMass(1, t) for t in tags)
        if not (
            0 < a < math.inf and 0 < b < math.inf and math.isclose(a, b, rel_tol=1e-7)
        ):
            raise InvalidStep("圆柱面对边长度无效或不一致。")
        return float(max(a, b))

    ends = model.getBoundary([(1, arcs[0])], oriented=False)
    if len(ends) != 2:
        raise InvalidStep("圆柱面必须具有开口圆弧。")
    chord = math.dist(*(model.getValue(d, t, []) for d, t in ends))
    if not 0 < chord < math.inf:
        raise InvalidStep("圆柱面弦长无效。")
    return _Patch(face, arcs, lines, length(arcs), chord, length(lines))


def _divisions(a: _Patch, b: _Patch, size: float) -> tuple[int, int]:
    """周向目标 h/6。取偶数段保留中央母线，各自按本体弧长均分。"""
    # 从短弦侧枚举，交换实体顺序不影响分段。以半弧段数计算。
    if (a.chord, a.arc) > (b.chord, b.arc):
        right, left = _divisions(b, a, size)
        return left, right
    x, y = 3 * a.arc / size, 3 * b.arc / size
    if max(x, y, a.height / size, b.height / size) > MAX_NODES:
        raise InvalidStep("圆柱面加密超过节点预算，请增大尺寸。")
    # 很粗的网格可能没有位于目标 ±10% 的整数，此时各自取最近的正整数。
    counts = (max(1, round(x)), max(1, round(y)))
    low, high = max(1, math.ceil(0.9 * y)), math.floor(1.1 * y)
    if low > high:
        return counts[0] * 2, counts[1] * 2
    best = (math.inf, math.inf)
    for i in range(max(1, math.ceil(0.9 * x)), math.floor(1.1 * x) + 1):
        # 最小化弦向平均节距之比的对数绝对值。最优解必在等节距两侧
        # 或可选区间端点。忽略浮点尾差，再以偏离目标的相对量择优。
        ideal = max(low, min(high, i * b.chord / a.chord))
        for j in (math.floor(ideal), math.ceil(ideal)):
            ratio = a.chord * j / (b.chord * i)
            score = (round(abs(math.log(ratio)), 10), abs(i - x) / x + abs(j - y) / y)
            if score < best:
                best, counts = score, (i, j)
    return counts[0] * 2, counts[1] * 2


def _seed(model: Any, size: float) -> dict[int, int]:
    solids = model.getEntities(3)
    if len(solids) != 2:
        raise InvalidStep("圆柱面渐变加密仅支持双实体。")
    patches = []
    for solid in solids:
        faces = [
            t
            for d, t in model.getBoundary([solid], oriented=False)
            if model.getType(d, t) == "Cylinder"
        ]
        if len(faces) != 1:
            raise InvalidStep("每个实体须有一个四边圆柱面。")
        patches.append(_patch(model, faces[0]))
    if patches[0].face == patches[1].face:
        raise InvalidStep("渐变加密仅支持有独立圆柱面的双实体。")
    widths = _divisions(patches[0], patches[1], size)
    edges: dict[int, int] = {}
    expected: dict[int, int] = {}
    nodes = 0
    for patch, n in zip(patches, widths, strict=True):
        m = math.ceil(patch.height / size)
        nodes += (n + 1) * (m + 1)
        expected[patch.face] = 2 * n * m
        for tag in patch.arcs + patch.lines:
            if tag in edges:
                raise InvalidStep("圆柱面存在共边，请核对独立实体。")
            edges[tag] = n if tag in patch.arcs else m
    if nodes > MAX_NODES:
        raise InvalidStep("圆柱面加密超过节点预算，请增大尺寸。")
    for edge, n in edges.items():
        model.mesh.setTransfiniteCurve(edge, n + 1)
    for face in expected:
        model.mesh.setTransfiniteSurface(face)
    return expected


def generate(gmsh: Any, size: float) -> None:
    """仅对工作进程已导入的 STEP 划分一次四面体。质量和拓扑由公共入口复核。"""
    try:
        if not math.isfinite(size) or size <= 0:
            raise InvalidStep("圆柱面网格尺寸无效。")
        mesh = gmsh.model.mesh
        expected = _seed(gmsh.model, size)
        for option, value in (
            ("Mesh.MeshSizeMax", size),
            ("Mesh.Algorithm", 6),
            ("Mesh.MeshSizeMin", size / 7),
            ("Mesh.MeshSizeFromCurvature", 18),
            ("Mesh.MinimumCirclePoints", 18),
            ("Mesh.MeshSizeExtendFromBoundary", 0),
            ("Mesh.SecondOrderLinear", 1),
        ):
            gmsh.option.setNumber(option, value)
        # 曲面分带由上面的边界约束确定。邻面及体网格按到最近圆柱面
        # 的距离从 h/2 线性过渡至 h，避免周向短边延伸到整个体内。
        field = mesh.field
        distance = field.add("Distance")
        field.setNumbers(distance, "FacesList", list(expected))
        transition = field.add("Threshold")
        for key, value in (
            ("InField", distance),
            ("SizeMin", 0.5 * size),
            ("SizeMax", size),
            ("DistMin", 0),
            ("DistMax", 2 * size),
        ):
            field.setNumber(transition, key, value)
        field.setAsBackgroundMesh(transition)
        for dim in (1, 2, 3):
            mesh.generate(dim)
            if mesh.getMaxNodeTag() > MAX_NODES:
                raise InvalidStep("圆柱面加密超过节点预算，请增大尺寸。")
        for face, count in expected.items():
            kinds, ids, _ = mesh.getElements(2, face)
            if list(kinds) != [2] or len(ids[0]) != count:
                raise InvalidStep(f"圆柱面 {face} 未按指定分段生成三角形。")
        kinds, ids, _ = mesh.getElements(3)
        if list(kinds) != [4] or not len(ids[0]):
            raise InvalidStep("渐变加密未生成一次四面体实体网格。")
        if len(ids[0]) > MAX_ELEMENTS:
            raise InvalidStep("圆柱面加密超过单元预算，请增大尺寸。")
    except InvalidStep:
        raise
    except Exception as exc:
        raise InvalidStep("圆柱面渐变加密失败，请核对圆弧、母线与相邻面。") from exc
