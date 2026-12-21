"""从两步完整运行读取末态全域峰值和同一物理方位上的圆边位移。"""

import math
from collections.abc import Sequence
from pathlib import Path

from .clamp_results import verified_field
from .clamp_schema import Frozen
from .connector import Bolt
from .connector_geometry import _scale
from .contact_geometry import _cross, _minus
from .joint_results import Field
from .joint_schema import Link
from .model_input import Deck, Vector


def _xyz(values: Sequence[float]) -> str:
    return "(" + ", ".join(f"{x:.12g}" for x in values) + ")"


def _probe(link: Link, points: list[Vector], u: Field) -> tuple[Vector, str]:
    """头部圆心在已复核的螺栓轴线上。固定全局方向，避开网格相关的局部基。"""
    a, b, c = link.axis
    axis = (a, b, c)
    x, y, z = link.origin_mm
    origin = (x, y, z)
    alternate = abs(a) > 0.9
    ref: Vector = (0.0, 1.0, 0.0) if alternate else (1.0, 0.0, 0.0)
    tangent = _cross(axis, ref)
    tangent = _scale(tangent, 1.0 / math.hypot(*tangent))
    radial = _cross(tangent, axis)
    offsets = {n: _minus(points[n - 1], origin) for n in link.first}
    if len(offsets) < 3 or len(offsets) != len(link.first):
        raise ValueError("头部圆边节点不足或重复。")
    heights = [math.sumprod(p, axis) for p in offsets.values()]
    radii = [math.hypot(*_cross(p, axis)) for p in offsets.values()]
    radius = math.fsum(radii) / len(radii)
    height = math.fsum(heights) / len(heights)
    if (
        radius <= 0
        or height >= 0
        or max(radii) - min(radii) > max(1e-8, 2e-6 * radius)
        or max(heights) - min(heights) > max(1e-8, 2e-6 * radius)
    ):
        raise ValueError("螺栓头部圆边与冻结轴线不符。")
    angles = sorted(
        (math.atan2(math.sumprod(p, tangent), math.sumprod(p, radial)), n)
        for n, p in offsets.items()
    )
    label = "+Y" if alternate else "+X"
    nearest, node = min(angles, key=lambda entry: abs(entry[0]))
    if abs(nearest) <= 1e-10:
        position = _xyz(points[node - 1])
        return u[node], f"全局 {label} 投影定点 {position} mm，节点 {node} 原值。"
    # 在原始圆边的参数域内插值。取最近点或沿弦内插会改变跨网格的物理位置。
    if angles[0][0] >= 0 or angles[-1][0] <= 0:
        raise ValueError("头部圆边没有覆盖指定方位。")
    lo, left = max(item for item in angles if item[0] < 0)
    hi, right = min(item for item in angles if item[0] > 0)
    if hi - lo >= math.pi:
        raise ValueError("头部圆边在指定方位缺少有效相邻节点。")
    weight = -lo / (hi - lo)
    delta = _minus(u[right], u[left])
    value = _minus(u[left], _scale(delta, -weight))
    center = _minus(origin, _scale(axis, -height))
    target = _minus(center, _scale(radial, -radius))
    return value, (
        f"全局 {label} 投影定点 {_xyz(target)} mm，节点 {left}、{right} 三分量按圆周角线性插值，"
        f"后者权重 {weight:.12g}。"
    )


def precision(run: Path, model: Frozen, deck: Deck) -> dict[str, object]:
    """仅供已核实身份的原始运行。各档独立提取，保持 B8 票据和结果不变。"""
    items = [item for item in model.settings.connectors if item.enabled]
    if (
        len(model.pairs) != 1
        or len(items) != 1
        or not isinstance(items[0], Bolt)
        or not items[0].headEdge
        or not items[0].nutEdge
    ):
        raise ValueError(
            "夹紧精度对比仅支持单接触对、单根启用螺栓且头部和螺母均选圆边。"
        )
    result, u = verified_field(run, model, deck)
    link = model.links[0]
    vector, method = _probe(link, deck.points, u)

    def norm(n: int) -> float:
        return math.hypot(*u[n])

    # DAT 也含弹簧及锁定调节量。全域与 B8 提取器严格采用同一实体节点范围。
    peak = max(range(1, model.nodes + 1), key=norm)
    head = max(link.first, key=norm)
    contact = result.pairs[0]
    metrics = [
        ("peak", "两实体原始峰值位移", result.max_displacement_mm, "mm"),
        ("head_peak", "头部圆边峰值位移", norm(head), "mm"),
        ("probe", "定点位移模", math.hypot(*vector), "mm"),
        ("probe_x", "定点位移 X", vector[0], "mm"),
        ("probe_y", "定点位移 Y", vector[1], "mm"),
        ("probe_z", "定点位移 Z", vector[2], "mm"),
        ("axial", "螺栓轴力", result.connectors[0].axial_force_n, "N"),
        ("contact", "接触合力", contact.contact_force_n, "N"),
        ("area", "受压面积", contact.contact_area_mm2, "mm²"),
        ("balance", "整体与逐体最大平衡误差", 100 * result.balance_error, "%"),
    ]
    first = result.preload
    return {
        "region": "外载步 · 两实体全域、螺栓头部圆边及其固定方位点",
        "metrics": [
            {"key": key, "label": label, "value": value, "unit": unit}
            for key, label, value, unit in metrics
        ],
        "details": [
            f"全域峰值节点 {peak}，原坐标 {_xyz(deck.points[peak - 1])} mm，位移 {_xyz(u[peak])} mm。",
            f"头部圆边共 {len(link.first)} 个节点，峰值节点 {head}，原坐标 {_xyz(deck.points[head - 1])} mm。",
            method,
            (
                f"预紧步轴力 {first.connectors[0].axial_force_n:.8g} N，接触合力 {first.pairs[0].contact_force_n:.8g} N，"
                f"平衡误差 {100 * first.balance_error:.6g}%。"
            ),
            f"外载步支承反力 {_xyz(result.reaction_n)} N，接触峰值压力 {contact.max_pressure_mpa:.8g} MPa。",
        ],
    }
