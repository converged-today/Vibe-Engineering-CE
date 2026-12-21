"""在原始从面上定位 CSTR 行，限定区域内不含任何跨界三角形。"""

import math

from .contact_geometry import Side
from .gap_contact import PressureRows
from .gap_geometry import _surface
from .gap_schema import Frozen, Results
from .model_input import Deck


def _region(
    deck: Deck, surface: dict[Side, list[int]], vector: list[float]
) -> tuple[str, set[Side]]:
    # 比较使用参考构形上的固定物理范围。端点按显示精度定义，避免隐藏的边界差。
    axis = max(range(3), key=lambda i: abs(vector[i]))
    nodes = {n for tri in surface.values() for n in tri}
    labels = []
    selected = nodes.copy()
    for i, label in enumerate("XYZ"):
        if i == axis:
            continue
        coords = [deck.points[n - 1][i] for n in nodes]
        low, high = min(coords), max(coords)
        margin = (high - low) / 4
        a, b = (float(f"{v:.12g}") for v in (low + margin, high - margin))
        if not math.isfinite(b - a) or a >= b:
            raise ValueError("从面在加载主轴的投影范围不足以定位中央区域。")
        labels.append(f"{label} ∈ [{a:.12g}, {b:.12g}] mm")
        selected.intersection_update(
            n for n in nodes if a <= deck.points[n - 1][i] <= b
        )
    sides = {key for key, tri in surface.items() if selected.issuperset(tri)}
    if not sides:
        raise ValueError("从面中央区域内没有完整三角形，请细化网格。")
    return "未变形从面中央区域（完整三角形），" + "，".join(labels), sides


def measure(
    model: Frozen, deck: Deck, results: Results, rows: PressureRows
) -> dict[str, object]:
    final = results.pairs[0]
    if not final.closed:
        raise ValueError("末步未闭合，缺少局部受压积分点。")
    surface = dict(_surface(deck, "S", 1))
    region, sides = _region(deck, surface, model.settings.vector)
    local = [i for i, (side, _) in enumerate(rows) if side in sides]
    if not local:
        raise ValueError("从面中央区域内未采到正压积分点，无法比较局部压力。")
    peak = max(range(len(rows)), key=lambda i: rows[i][1])
    local_peak = max(local, key=lambda i: rows[i][1])
    if len(rows) != final.contact_points or rows[peak][1] != final.max_pressure_mpa:
        raise ValueError("末步压力表与积分点总数或全从面峰值不一致。")
    first = next(h.increment for h in results.history if h.pairs[0].closed)

    def location(index: int) -> str:
        side, _ = rows[index]
        nodes = surface[side]
        xyz = [deck.points[n - 1] for n in nodes]
        limits = "，".join(
            f"{label} [{min(values):.6g}, {max(values):.6g}]"
            for label, values in zip("XYZ", zip(*xyz, strict=True), strict=True)
        )
        return (
            f" CSTR 第 {index + 1} 行，单元 {side[0]} 的 S{side[1]} 侧，节点 {nodes}。"
            f"原始三角形坐标范围（mm）为 {limits}"
        )

    values = [
        ("local_pressure_mpa", "中央区域峰值压力", rows[local_peak][1], "MPa"),
        ("max_pressure_mpa", "全从面峰值压力", final.max_pressure_mpa, "MPa"),
        ("contact_area_mm2", "受压面积", final.contact_area_mm2, "mm²"),
        ("contact_force_n", "接触合力模", final.contact_force_n, "N"),
        ("first_closed_step", "首次传力步", first, "步"),
    ]
    return {
        "region": region,
        "metrics": [
            {"key": key, "label": label, "value": value, "unit": unit}
            for key, label, value, unit in values
        ],
        "details": [
            (
                f"末步从面 {final.slave_face}，中央区域取投影包围盒两向各居中 50%，"
                f"包含 {len(sides)} 个完整三角形、{len(local)} 个受压积分点。"
            ),
            "中央区域原始峰值取自" + location(local_peak) + "。",
            "全从面原始峰值取自" + location(peak) + "。",
            (
                "DAT 只标明积分点所属单元侧，跨界面片不计入局部峰值。"
                "受压面积和接触合力模取末步整对 CF，首次传力步取首次出现正压的采样步。"
            ),
        ],
    }
