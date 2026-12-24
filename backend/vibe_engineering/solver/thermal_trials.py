"""第 10、12 章单轴小模型的本机模拟。只处理内存中的 SI 输入和合成读数。"""

import math
import re
from bisect import bisect_left
from copy import deepcopy
from itertools import accumulate, groupby, pairwise
from typing import Any

from . import thermal_bench as bench

type Data = dict[str, Any]
type Samples = list[list[float]]
ADAPTERS = {
    "fatigue": "rainflow-miner-v1",
    "transient_heat": "bar-heat-step-v1",
    "thermal_stress": "bar-expansion-v1",
}
_CYCLES = ["from_pa", "to_pa", "count", "allowed_cycles"]
_HEATING = ["time_s", "source_w_m3", "temperature_k", "stored_j"]
_DECAY = ["time_s", "quarter_k", "center_k", "three_quarter_k", "stored_j"]
_BAR = ["x_m", "temperature_k", "left_index", "right_index", "free_m", "fixed_m"]


def prepare(kind: str, params: Data) -> Data:
    if (
        not isinstance(kind, str)
        or kind not in ADAPTERS
        or not isinstance(params, dict)
    ):
        raise ValueError("不支持的模拟类型或参数。")
    if kind == "fatigue":
        bench.fatigue_input(params)
    elif kind == "transient_heat":
        bench.transient_times(params)
    else:
        bench.stress_input(params)
    return deepcopy(params)


def _cycles(p: Data) -> tuple[Samples, Samples]:
    if "levels" in p:
        return [], [[-a, a, count] for a, count in p["levels"]]
    # 先合并相邻平台，再用相邻两段的方向提取转折点。保留原始时间。
    path = [
        next(points) for _, points in groupby(p["history"], key=lambda pair: pair[1])
    ]
    turns = [
        point
        for i, point in enumerate(path)
        if i == 0
        or i == len(path) - 1
        or (point[1] > path[i - 1][1]) != (path[i + 1][1] > point[1])
    ]
    residual: list[float] = []
    cycles: Samples = []
    for _, end in turns:
        while len(residual) >= 2:
            a, b = residual[-2:]
            if abs(end - b) < abs(a - b):
                break
            closed = len(residual) > 2
            cycles.append([a, b, 1.0 if closed else 0.5])
            if closed:
                del residual[-2:]
            else:
                residual.pop(0)
        residual.append(end)
    cycles.extend([a, b, 0.5] for a, b in pairwise(residual))
    return turns, cycles


def fatigue_cycles(p: Data) -> Data:
    """逐个载荷级或雨流循环计算允许循环数，保留原始计数和转折点。"""
    bench.fatigue_input(p)
    turns, cycles = _cycles(p)
    curve = p["sn_curve"]
    stresses = [a for a, _ in curve]

    def life(amp: float) -> float:
        if not stresses[0] <= amp <= stresses[-1]:
            raise ValueError("应力幅超出 S-N 曲线有效域。")
        j = bisect_left(stresses, amp)
        x, n = curve[j]
        if x == amp:
            return float(n)
        lo, limit = curve[j - 1]
        w = math.log1p((amp - lo) / lo) / math.log1p((x - lo) / lo)
        return math.exp((1 - w) * math.log(limit) + w * math.log(n))

    loads = [(abs(a - b) / 2, count) for a, b, count in cycles]
    rows = [[*cycle, life(amp)] for cycle, (amp, _) in zip(cycles, loads, strict=True)]
    safety = None
    if loads:
        count = math.fsum(n for _, n in loads)

        def damage(scale: float) -> float:
            # 端点处仅消除除法再乘回产生的舍入偏差。
            terms = (
                n / life(min(stresses[-1], max(stresses[0], a * scale)))
                for a, n in loads
            )
            return math.fsum(terms) * float(p["target_cycles"]) / count

        lo = max(stresses[0] / a for a, _ in loads)
        hi = min(stresses[-1] / a for a, _ in loads)
        if damage(lo) <= 1 + 1e-12 and damage(hi) >= 1 - 1e-12:
            for _ in range(56):
                mid = math.sqrt(lo * hi)
                if damage(mid) < 1:
                    lo = mid
                else:
                    hi = mid
            safety = math.sqrt(lo * hi)
    return {
        "columns": _CYCLES.copy(),
        "samples": rows,
        "turns": turns,
        "safety_factor": safety,
    }


def _transient(p: Data) -> Data:
    times = bench.transient_times(p)
    capacity = p["density_kg_m3"] * p["specific_heat_j_kgk"]
    volume = p["length_m"] * p["area_m2"]
    rows: Samples = []
    if p["mode"] == "adiabatic":
        # 逐段积累体热源做功，到关断时刻先结算上一段，再记录新功率。
        stored = 0.0
        power = p["source_w_m3"]
        previous = 0.0
        for t in times:
            stored += power * volume * (t - previous)
            if t >= p["switch_off_s"]:
                power = 0.0
            rows.append(
                [t, power, p["initial_k"] + stored / (volume * capacity), stored]
            )
            previous = t
        return {"columns": _HEATING.copy(), "samples": rows}
    # 恒温端点奇延拓下，正弦初温恰为四阶中心差分的单一特征向量。
    # 对离散特征值做 Crank–Nicolson 时间推进，储热以 Simpson 求积。
    n = p["elements"]
    dx = p["length_m"] / n
    mode = [0.0] + [math.sin(math.pi * i / n) for i in range(1, n)] + [0.0]
    s = math.sin(math.pi / (2 * n)) ** 2
    rate = (p["conductivity_w_mk"] / capacity) * 4 * s * (1 + s / 3) / (dx * dx)
    integral = dx / 3 * math.fsum((4 if i % 2 else 2) * v for i, v in enumerate(mode))
    base, height = p["boundary_k"], p["amplitude_k"]
    initial = [[p["length_m"] * (i / n), base + height * v] for i, v in enumerate(mode)]
    previous = 0.0
    for t in times:
        h = (t - previous) * rate / 2
        height *= (1 - h) / (1 + h)
        temps = [base + height * mode[j * n // 4] for j in (1, 2, 3)]
        rows.append([t, *temps, capacity * p["area_m2"] * integral * height])
        previous = t
    return {"columns": _DECAY.copy(), "samples": rows, "initial": initial}


def _stress(p: Data) -> Data:
    length, area, n, young, alpha, reference = bench.stress_input(p)
    field = p["source"]["field"]
    xs, temps = field["x_m"], field["temperature_k"]
    grid = [length * (i / n) for i in range(n + 1)]

    def interpolate(x: float) -> tuple[float, int, int]:
        j = max(1, bisect_left(xs, x))
        w = (x - xs[j - 1]) / (xs[j] - xs[j - 1])
        return temps[j - 1] + w * (temps[j] - temps[j - 1]), j - 1, j

    # 两套网格的断点全部保留。把子段看作轴向串联杆，由零总伸长解约束轴力。
    knots = sorted(set(grid).union(xs))
    ext = []
    compliance = []
    for a, b in pairwise(knots):
        temp = (interpolate(a)[0] + interpolate(b)[0]) / 2
        ext.append(alpha * (temp - reference) * (b - a))
        compliance.append((b - a) / (young * area))
    force = -math.fsum(ext) / math.fsum(compliance)
    free = dict(zip(knots, accumulate(ext, initial=0.0), strict=True))
    dx = (u + force * c for u, c in zip(ext, compliance, strict=True))
    fixed = dict(zip(knots, accumulate(dx, initial=0.0), strict=True))
    fixed[length] = 0.0
    return {
        "columns": _BAR.copy(),
        "samples": [[x, *interpolate(x), free[x], fixed[x]] for x in grid],
        "free_force_n": 0.0,
        "fixed_force_n": force,
    }


def simulate(kind: str, p: Data) -> Data:
    inputs = prepare(kind, p)
    if kind == "fatigue":
        return fatigue_cycles(inputs)
    if kind == "transient_heat":
        return _transient(inputs)
    return _stress(inputs)


def _rows(value: Any, size: int, width: int) -> Samples:
    if (
        not isinstance(value, list)
        or len(value) != size
        or any(
            not isinstance(row, list)
            or len(row) != width
            or any(type(v) not in (float, int) or not -1e100 <= v <= 1e100 for v in row)
            for row in value
        )
    ):
        raise ValueError("原始采样缺失、列数不符或含无效数值。")
    return value


def _read_fatigue(p: Data, raw: Data) -> Data:
    sn, turns, cycles = bench.fatigue_input(p)
    points = _rows(raw["turns"], len(turns), 2)
    samples = _rows(raw["samples"], len(cycles), len(_CYCLES))
    if points != [list(pt) for pt in turns]:
        raise ValueError("转折点与冻结历程不一致。")
    rows = []
    for (a, b, count, allowed), cycle in zip(samples, cycles, strict=True):
        if (a, b, count) != cycle or not sn[-1][1] <= allowed <= sn[0][1]:
            raise ValueError("循环计数、顺序或允许循环数无效。")
        rows.append(
            {
                "min_pa": min(a, b),
                "max_pa": max(a, b),
                "range_pa": abs(a - b),
                "amplitude_pa": abs(a - b) / 2,
                "mean_pa": (a + b) / 2,
                "count": count,
                "allowed_cycles": allowed,
                "damage": count / allowed,
            }
        )
    total = math.fsum(r["count"] for r in rows)
    damage = math.fsum(r["damage"] for r in rows)
    result: Data = {
        "cycles": rows,
        "damage": damage,
        "block_cycles": total,
        "sn_stress_ratio": -1,
        "interpolation": "log-log",
        "counting": "全反复显式计数",
    }
    if points:
        result.update(
            counting="三点雨流，余栈逐段计半循环",
            turning_points=[{"time_s": t, "stress_pa": s} for t, s in points],
        )
    scale = raw["safety_factor"]
    if damage:
        result.update(life_blocks=1 / damage, life_cycles=total / damage)
    if scale is not None:
        if not damage or type(scale) not in (float, int) or not 0 < scale <= 1e18:
            raise ValueError("安全系数无效。")
        result.update(safety_status="按目标循环数等比缩放应力", safety_factor=scale)
    elif damage:
        result.update(safety_status="目标寿命对应的应力缩放超出 S-N 有效域")
    else:
        result.update(safety_status="零损伤，无法确定寿命及安全系数")
    return result


def _read_transient(p: Data, raw: Data) -> Data:
    times = bench.transient_times(p)
    rows = _rows(raw["samples"], len(times), len(raw["columns"]))
    if [row[0] for row in rows] != times:
        raise ValueError("传热时刻与冻结输出步不一致。")
    cols = list(zip(*rows, strict=True))
    if p["mode"] == "adiabatic":
        time, source, temperature, energy = cols
        if any(
            q != (p["source_w_m3"] if t < p["switch_off_s"] else 0)
            for t, q in zip(time, source, strict=True)
        ):
            raise ValueError("热源开关与冻结输入不一致。")
        stop = time.index(p["switch_off_s"])
        return {
            "time_s": list(time),
            "source_w_m3": list(source),
            "temperature_k": list(temperature),
            "energy_above_initial_j": list(energy),
            "heating_slope_k_s": (temperature[stop] - temperature[0]) / time[stop],
        }
    n = p["elements"]
    initial = _rows(raw["initial"], n + 1, 2)
    if any(x != p["length_m"] * (i / n) for i, (x, _) in enumerate(initial)):
        raise ValueError("初始温度场位置不一致。")
    time, quarter, center, three, energy = cols
    threshold = p["boundary_k"] + p["amplitude_k"] / 2
    for i, (a, b) in enumerate(pairwise(center)):
        if a > threshold >= b:
            half = time[i] + (time[i + 1] - time[i]) * (a - threshold) / (a - b)
            break
    else:
        raise ValueError("中心温度未经过半衰点。")
    return {
        "time_s": list(time),
        "quarter_k": list(quarter),
        "center_k": list(center),
        "three_quarter_k": list(three),
        "energy_above_boundary_j": list(energy),
        "half_life_s": half,
        "initial_field": {
            "x_m": [x for x, _ in initial],
            "temperature_k": [v for _, v in initial],
        },
        "step_s": time[1],
        "diffusivity_m2_s": p["conductivity_w_mk"]
        / (p["density_kg_m3"] * p["specific_heat_j_kgk"]),
        "tau_s": time[-1] / (2 * math.log(2)),
    }


def _read_stress(p: Data, raw: Data) -> Data:
    length, area, n, _, alpha, _ = bench.stress_input(p)
    rows = _rows(raw["samples"], n + 1, len(_BAR))
    xs = p["source"]["field"]["x_m"]
    for i, (x, _, a, b, _, _) in enumerate(rows):
        j = max(1, bisect_left(xs, x))
        if (
            x != length * (i / n)
            or type(a) is not int
            or type(b) is not int
            or (a, b) != (j - 1, j)
        ):
            raise ValueError("结构节点或温度插值来源错位。")
    result: Data = {
        "x_m": [r[0] for r in rows],
        "temperature_k": [r[1] for r in rows],
        "source_indices": [r[2:4] for r in rows],
        "mean_rise_k": rows[-1][4] / (alpha * length),
    }
    for i, name in enumerate(("free", "fixed"), 4):
        force = raw[name + "_force_n"]
        if type(force) not in (int, float) or not -1e50 <= force <= 1e50:
            raise ValueError("支座轴力无效。")
        result[name] = {
            "displacement_x_m": [r[i] for r in rows],
            "stress_x_pa": force / area,
            "left_reaction_n": -force,
            "right_reaction_n": force,
        }
    return result


def extract(kind: str, p: Data, raw: Data) -> Data:
    prepare(kind, p)
    fields = {"adapter", "status", "input_sha256", "columns", "samples"}
    if kind == "fatigue":
        fields.update(("safety_factor", "turns"))
        columns, read = _CYCLES, _read_fatigue
    elif kind == "thermal_stress":
        fields.update(("free_force_n", "fixed_force_n"))
        columns, read = _BAR, _read_stress
    elif p["mode"] == "decay":
        fields.add("initial")
        columns, read = _DECAY, _read_transient
    else:
        columns, read = _HEATING, _read_transient
    if (
        not isinstance(raw, dict)
        or raw.keys() != fields
        or raw["columns"] != columns
        or raw["adapter"] != ADAPTERS[kind]
        or raw["status"] != "completed"
        or not isinstance(raw["input_sha256"], str)
        or not re.fullmatch("[0-9a-f]{64}", raw["input_sha256"])
    ):
        raise ValueError("原始输出、适配器或采样列不匹配。")
    return {**bench.description(kind, p), **read(p, raw)}
