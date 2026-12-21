"""带凸台环形法兰的孔口和接触面分层。保留原同轴识别及 C3D4 扫掠。"""

import math
from typing import Any

from .clamp_graded import _Grid, _Profile, _profile, _sweep
from .model_input import MAX_ELEMENTS, MAX_NODES
from .step_source import InvalidStep

_BUDGET = "螺栓夹紧过渡加密超过节点或单元预算，请增大网格尺寸。"


def _layers(
    span: float, h: float, *, first: float, minimum: int, power: float = 1.0
) -> list[float]:
    """保留受力边的首层。剩余距离按幂律过渡，分层取整只作用于过渡区。"""
    first = min(first, span / minimum)
    # 过渡段以平均层厚不超过 1.5h 分配，扣除 OCC 在整数分界的浮点尾差。
    n = max(minimum - 1, math.ceil((span - first) / (1.5 * h) - 1e-10))
    if n > MAX_NODES:
        raise InvalidStep(_BUDGET)
    return (
        [0.0] + [first + (span - first) * (i / n) ** power for i in range(n)] + [span]
    )


def _grid(p: _Profile, h: float) -> _Grid:
    # 孔口周向弧长不超过 h/2.75，外壁不超过 2h。
    half = math.pi * max(p.inner * 2.75, p.outer / 2) / h
    if half > MAX_NODES / 2:
        raise InvalidStep(_BUDGET)
    sectors = max(18, 2 * math.ceil(half))
    # 孔口径向至少四层、轴向至少三层，防止粗档跨一层直接连至肩部。
    bore = _layers(p.hub - p.inner, h, first=h / 3, minimum=4, power=1.3)
    boss = _layers(p.shoulder, h, first=h / 3, minimum=3, power=1.3)
    # 肩部向外、底面向内各保留首层，板厚方向至少四层。
    rim = _layers(p.outer - p.hub, h, first=0.75 * h, minimum=4)
    plate = _layers(p.height - p.shoulder, h, first=0.75 * h, minimum=4)
    radial = (
        [p.inner + r for r in bore[:-1]] + [p.hub + r for r in rim[:-1]] + [p.outer]
    )
    axial = boss + [p.height - z for z in reversed(plate[:-1])]
    return _Grid(sectors, radial, axial, len(bore) - 1, len(boss) - 1)


def generate(gmsh: Any, size: float) -> None:
    """按用户手动尺寸生成两体独立网格，写入前核对合计预算。"""
    if not math.isfinite(size) or size <= 0:
        raise InvalidStep("螺栓夹紧过渡加密需要正的手动网格尺寸。")
    try:
        model = gmsh.model
        solids = model.getEntities(3)
        if len(solids) != 2:
            raise InvalidStep("螺栓夹紧过渡加密仅支持两个独立实体。")
        try:
            profiles = [_profile(model, tag) for _, tag in solids]
        except InvalidStep as exc:
            raise InvalidStep(
                "螺栓夹紧过渡加密需要带完整同轴圆边和单级凸台的环形法兰。"
            ) from exc
        if len({tag for p in profiles for tag in (*p.planes, *p.cylinders)}) != 12:
            raise InvalidStep("螺栓夹紧过渡加密需要两个无共用面的独立法兰。")
        grids = [_grid(p, size) for p in profiles]
        if (
            sum(g.nodes for g in grids) > MAX_NODES
            or sum(g.elements for g in grids) > MAX_ELEMENTS
        ):
            raise InvalidStep(_BUDGET)
        offset = 0
        for p, grid in zip(profiles, grids, strict=True):
            _sweep(model.mesh, p, grid, offset)
            offset += grid.nodes
        model.mesh.reclassifyNodes()
    except InvalidStep:
        raise
    except Exception as exc:
        raise InvalidStep("螺栓夹紧过渡加密失败，请检查阶梯法兰几何和尺寸。") from exc
