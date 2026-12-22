"""第 04、10、12 章 C 组独立解析参照。仅接受内存中的 SI 制小模型。

example 对应 AC-048～051，example_ch12 对应 S07、T01～03。
observed 须由调用方从同次完成的原始结果提取，含模型、终态及各采样点。
此处核对传入的绑定和读数，外层负责核验真实运行凭证和原件。
"""

import math
from bisect import bisect_left
from copy import deepcopy
from itertools import pairwise
from typing import Any

type Record = dict[str, Any]
type Pairs = list[tuple[float, float]]

LABELS: dict[str, str] = {
    "sn_curve": "S-N 表 [应力幅 Pa, 允许循环数]",
    "sn_revision": "S-N 曲线修订",
    "levels": "全反复载荷块 [应力幅 Pa, 循环数]",
    "history": "有符号轴向应力历程 [时间 s, 应力 Pa]",
    "target_cycles": "设计寿命（循环数）",
    "mean_correction": "平均应力修正（仅支持 none）",
    "length_m": "长度（m）",
    "area_m2": "截面积（m²）",
    "conductivity_w_mk": "导热率（W/(m·K)）",
    "left_k": "左端温度（K）",
    "right_k": "右端温度（K）",
    "mode": "瞬态模式（adiabatic 绝热开关 / decay 正弦衰减）",
    "density_kg_m3": "密度（kg/m³）",
    "specific_heat_j_kgk": "比热容（J/(kg·K)）",
    "initial_k": "均匀初温（K）",
    "source_w_m3": "开启时体热源（W/m³）",
    "switch_off_s": "关闭热源时刻（s）",
    "end_s": "结束时刻（s）",
    "step_s": "输出步长（s）",
    "boundary_k": "两端恒温（K）",
    "amplitude_k": "正弦初温幅值（K）",
    "steps_per_half": "每半衰期步数",
    "elements": "轴向等长单元数（4 的倍数）",
    "young_pa": "弹性模量（Pa）",
    "alpha_per_k": "线膨胀系数（1/K）",
    "reference_k": "无应力参考温度（K）",
    "region": "目标区域",
    "run_id": "指定热运行标识",
    "time_s": "时刻（s）",
    "case": "算例",
    "kind": "分析类型",
    "revision": "算例协议版本",
    "model": "模型与取值约定",
    "input": "规范输入",
    "state": "完成状态",
    "cycles": "循环及损伤明细",
    "counting": "计数口径",
    "sn_stress_ratio": "曲线应力比",
    "interpolation": "插值方法",
    "block_cycles": "每块循环数",
    "damage": "损伤（无量纲）",
    "life_blocks": "等效寿命（载荷块）",
    "life_cycles": "等效寿命（次）",
    "safety_status": "安全系数适用性",
    "safety_factor": "应力缩放安全系数",
    "turning_points": "转折点",
    "field": "温度场",
    "gradient_k_m": "温度梯度（K/m）",
    "flux_x_w_m2": "轴向热流密度（W/m²）",
    "rate_x_w": "轴向传热率（W）",
    "left_outward_w": "左端流出（W）",
    "right_outward_w": "右端流出（W）",
    "heating_slope_k_s": "升温斜率（K/s）",
    "temperature_k": "温度（K）",
    "energy_above_initial_j": "相对初温的储热（J）",
    "energy_above_boundary_j": "相对边界温度的储热（J）",
    "diffusivity_m2_s": "热扩散率（m²/s）",
    "tau_s": "衰减时间常数（s）",
    "half_life_s": "半衰期（s）",
    "initial_field": "初温场",
    "quarter_k": "四分之一处温度（K）",
    "center_k": "中心温度（K）",
    "three_quarter_k": "四分之三处温度（K）",
    "x_m": "轴向坐标（m）",
    "source_indices": "热网格插值节点下标（从 0 起）",
    "mean_rise_k": "平均温升（K）",
    "free": "左端固定、右端自由",
    "fixed": "两端轴向固定",
    "displacement_x_m": "轴向位移（m）",
    "stress_x_pa": "轴向应力（Pa）",
    "left_reaction_n": "左端反力（N）",
    "right_reaction_n": "右端反力（N）",
    "source": "源热运行、时刻及温度场（m、K）",
}

_CASES = {
    "fatigue": "S07",
    "steady_heat": "T01",
    "transient_heat": "T02",
    "thermal_stress": "T03",
}


def _check_kind(kind: str) -> None:
    if type(kind) is not str or kind not in _CASES:
        raise ValueError("不支持的疲劳或热分析类型")


def example(kind: str) -> dict[str, Any]:
    """第 10 章。变幅时将 levels 替换为 history，两者互斥。"""
    _check_kind(kind)
    if kind == "fatigue":
        return {
            "sn_curve": [[100e6, 1000000], [200e6, 100000]],
            "sn_revision": "S07-v1",
            "mean_correction": "none",
            "levels": [[200e6, 10000], [100e6, 200000]],
            "target_cycles": 700000,
        }
    geometry = {"length_m": 0.1, "area_m2": 0.01}
    if kind == "steady_heat":
        return dict(geometry, conductivity_w_mk=10, left_k=320, right_k=300)
    if kind == "transient_heat":
        return dict(
            geometry,
            mode="adiabatic",
            density_kg_m3=1000,
            specific_heat_j_kgk=1000,
            initial_k=300,
            source_w_m3=2e6,
            switch_off_s=10,
            end_s=20,
            step_s=1,
        )
    # 仅示例外部均温场。真实绑定需另由调用方核实，不在此处启动上游任务。
    uniform = _steady(dict(example("steady_heat"), right_k=320))["field"]
    return dict(
        geometry,
        elements=8,
        young_pa=200e9,
        alpha_per_k=12e-6,
        reference_k=300,
        left_k=320,
        right_k=320,
        region="bar",
        run_id="reference-uniform",
        time_s=0,
        source={
            "run_id": "reference-uniform",
            "time_s": 0,
            "state": "completed",
            "field": uniform,
        },
    )


def example_ch12(kind: str) -> dict[str, Any]:
    """第 12 章。T03 的示例源为同章 T01 的解析场。"""
    p = example(kind)
    if kind == "fatigue":
        p.update(levels=[[100e6, 200000], [200e6, 30000]], target_cycles=460000)
    elif kind == "steady_heat":
        p.update(conductivity_w_mk=20, left_k=400)
    elif kind == "transient_heat":
        return {
            "mode": "decay",
            "length_m": 0.1,
            "area_m2": 0.01,
            "conductivity_w_mk": 10,
            "density_kg_m3": 1000,
            "specific_heat_j_kgk": 1000,
            "boundary_k": 300,
            "amplitude_k": 100,
            "elements": 40,
            "steps_per_half": 400,
        }
    else:
        p.update(left_k=400, right_k=300, run_id="reference-T01")
        p["source"].update(
            run_id=p["run_id"], field=_steady(example_ch12("steady_heat"))["field"]
        )
    return p


def _keys(obj: Record, expected: set[str], where: str = "输入") -> None:
    if type(obj) is not dict or len(obj) > len(expected) or obj.keys() != expected:
        raise ValueError(f"{where}字段缺失或多余，应为 {'、'.join(sorted(expected))}")


def _number(value: Any, label: str, low: float = -1e30, high: float = 1e30) -> float:
    if type(value) not in (int, float) or not low <= value <= high:
        raise ValueError(f"{label} 必须是 [{low:g}, {high:g}] 内的有限数值")
    return float(value)


def _positive(p: Record, key: str, high: float = 1e12) -> float:
    return _number(p[key], LABELS[key], 1e-12, high)


def _integer(p: Record, key: str, low: int, high: int) -> int:
    value = p[key]
    if type(value) is not int or not low <= value <= high:
        raise ValueError(f"{LABELS[key]} 须为 {low} 至 {high} 的整数")
    return value


def _identifier(value: Any, label: str) -> None:
    if (
        type(value) is not str
        or not 1 <= len(value) <= 128
        or not value.isprintable()
        or value.strip() != value
    ):
        raise ValueError(f"{label}标识缺失或无效")


def _pairs(data: Any, key: str, minimum: int, maximum: int) -> Pairs:
    label = LABELS[key]
    if type(data) is not list or not minimum <= len(data) <= maximum:
        raise ValueError(f"{label} 须有 {minimum} 至 {maximum} 行")
    rows: Pairs = []
    for i, row in enumerate(data):
        if type(row) is not list or len(row) != 2:
            raise ValueError(f"{label} 第 {i + 1} 行须有两列")
        x = _number(row[0], label, 0 if key == "history" else 1e-6, 1e12)
        y = _number(row[1], label, -1e12 if key == "history" else 0.5, 1e12)
        if key == "levels" and not (2 * y).is_integer():
            raise ValueError("循环数只允许整循环或半循环")
        if key == "sn_curve" and y < 1:
            raise ValueError("S-N 允许循环数不能小于 1")
        if rows and key != "levels" and x <= rows[-1][0]:
            raise ValueError(f"{label} 第一列必须严格递增")
        if rows and key == "sn_curve" and y >= rows[-1][1]:
            raise ValueError("S-N 允许循环数必须严格递减")
        rows.append((x, y))
    return rows


def _rainflow(history: Pairs) -> tuple[Pairs, list[tuple[float, float, float]]]:
    # 单调段只留端点，平台保留首次采样。三点法在起点处记半循环，余栈不绕回。
    turns: Pairs = []
    for point in history:
        s = point[1]
        if turns and s == turns[-1][1]:
            continue
        if len(turns) >= 2 and (s > turns[-1][1]) == (turns[-1][1] > turns[-2][1]):
            turns.pop()
        turns.append(point)
    stack: list[float] = []
    cycles = []
    for _, stress in turns:
        stack.append(stress)
        while len(stack) >= 3:
            a, b, c = stack[-3:]
            if abs(b - a) > abs(c - b):
                break
            if len(stack) == 3:
                cycles.append((a, b, 0.5))
                del stack[0]
            else:
                cycles.append((a, b, 1.0))
                del stack[-3:-1]
    cycles.extend((a, b, 0.5) for a, b in pairwise(stack))
    return turns, cycles


def _allowed(sn: Pairs, amplitude: float) -> float:
    if not sn[0][0] <= amplitude <= sn[-1][0]:
        raise ValueError("应力幅超出 S-N 曲线有效域，禁止外推寿命")
    j = bisect_left(sn, (amplitude,))
    b, nb = sn[j]
    if amplitude == b:
        return nb
    a, na = sn[j - 1]
    fraction = math.log(amplitude / a) / math.log(b / a)
    return na * math.exp(fraction * math.log(nb / na))


def _safety(sn: Pairs, rows: list[Record], target: int, count: float) -> Record:
    # 同比例缩放应力，只在所有载荷级共同有效的区间内求目标损伤 1 的根。
    low = sn[0][0] / min(row["amplitude_pa"] for row in rows)
    high = sn[-1][0] / max(row["amplitude_pa"] for row in rows)

    def damage(scale: float) -> float:
        total = []
        for row in rows:
            # 在可行区间端点消除乘除回算的末位误差。
            amp = min(sn[-1][0], max(sn[0][0], scale * row["amplitude_pa"]))
            total.append(row["count"] / _allowed(sn, amp))
        return math.fsum(total) * target / count

    if damage(low) > 1 + 1e-12 or damage(high) < 1 - 1e-12:
        return {"safety_status": "目标寿命对应的应力缩放超出 S-N 有效域"}
    for _ in range(64):
        mid = (low + high) / 2
        if damage(mid) < 1:
            low = mid
        else:
            high = mid
    return {
        "safety_status": "按目标循环数等比缩放应力",
        "safety_factor": (low + high) / 2,
    }


def fatigue_input(p: Record) -> tuple[Pairs, Pairs, list[tuple[float, float, float]]]:
    """核对谱、计数口径和材料有效域，预检不产生损伤与寿命。"""
    loading = "history" if "history" in p else "levels"
    _keys(p, {"sn_curve", "sn_revision", "mean_correction", "target_cycles", loading})
    _identifier(p["sn_revision"], "S-N 修订")
    if p["mean_correction"] != "none":
        raise ValueError("仅支持有符号单轴应力且关闭平均应力修正")
    _integer(p, "target_cycles", 1, 10**12)
    sn = _pairs(p["sn_curve"], "sn_curve", 2, 128)
    turns: Pairs = []
    if loading == "history":
        turns, cycles = _rainflow(_pairs(p["history"], loading, 2, 1024))
    else:
        levels = _pairs(p["levels"], loading, 1, 128)
        cycles = [(-a, a, n) for a, n in levels]
    if any(not sn[0][0] <= abs(b - a) / 2 <= sn[-1][0] for a, b, _ in cycles):
        raise ValueError("应力幅超出 S-N 曲线有效域，禁止外推寿命")
    return sn, turns, cycles


def _fatigue(p: Record) -> Record:
    sn, turns, cycles = fatigue_input(p)
    result: Record = {"interpolation": "log-log", "sn_stress_ratio": -1}
    if "history" in p:
        result.update(
            counting="三点雨流，余栈逐段计半循环",
            turning_points=[{"time_s": t, "stress_pa": s} for t, s in turns],
        )
    else:
        result["counting"] = "全反复显式计数"
    rows: list[Record] = []
    for a, b, n in cycles:
        amp = abs(b - a) / 2
        allowed = _allowed(sn, amp)
        rows.append(
            {
                "min_pa": min(a, b),
                "max_pa": max(a, b),
                "range_pa": 2 * amp,
                "amplitude_pa": amp,
                "mean_pa": (a + b) / 2,
                "count": n,
                "allowed_cycles": allowed,
                "damage": n / allowed,
            }
        )
    count = math.fsum(row["count"] for row in rows)
    damage = math.fsum(row["damage"] for row in rows)
    result.update(cycles=rows, block_cycles=count, damage=damage)
    if damage == 0:
        result["safety_status"] = "零损伤，无法确定寿命及安全系数"
    else:
        result.update(life_blocks=1 / damage, life_cycles=count / damage)
        result.update(_safety(sn, rows, p["target_cycles"], count))
    return result


def _geometry(p: Record) -> tuple[float, float]:
    return _positive(p, "length_m", 1e4), _positive(p, "area_m2", 1e6)


def _elements(p: Record) -> int:
    n = _integer(p, "elements", 4, 512)
    if n % 4:
        raise ValueError("等长网格须覆盖四分点，单元数必须是 4 的倍数")
    return n


STEADY_MODEL = "一维等截面导热，侧面绝热，无体热源，沿 +x 为正"


def steady_input(p: Record) -> Record:
    """只核对几何、材料和两端温度，供模拟和解析参考共用。"""
    _keys(p, {"length_m", "area_m2", "conductivity_w_mk", "left_k", "right_k"})
    length, area = _geometry(p)
    k = _positive(p, "conductivity_w_mk")
    left, right = _positive(p, "left_k", 1e5), _positive(p, "right_k", 1e5)
    return {
        "length_m": length,
        "area_m2": area,
        "conductivity_w_mk": k,
        "left_k": left,
        "right_k": right,
    }


def _steady(p: Record) -> Record:
    values = steady_input(p)
    length, area = values["length_m"], values["area_m2"]
    k = values["conductivity_w_mk"]
    left, right = values["left_k"], values["right_k"]
    gradient = (right - left) / length
    flux = -k * gradient
    rate = area * flux
    return {
        "field": {
            "region": "bar",
            "axis": "+x",
            "unit": "K",
            "area_m2": area,
            "x_m": [length * (i / 4) for i in range(5)],
            "temperature_k": [left * (1 - i / 4) + right * (i / 4) for i in range(5)],
        },
        "gradient_k_m": gradient,
        "flux_x_w_m2": flux,
        "rate_x_w": rate,
        "left_outward_w": -rate,
        "right_outward_w": rate,
    }


_THERMAL = {"length_m", "area_m2", "mode", "density_kg_m3", "specific_heat_j_kgk"}


def transient_times(p: Record) -> list[float]:
    """按事件和步长固定输出时刻。衰减模式按标称半衰期安排采样。"""
    if p.get("mode") == "adiabatic":
        _keys(
            p,
            _THERMAL | {"initial_k", "source_w_m3", "switch_off_s", "end_s", "step_s"},
        )
    elif p.get("mode") == "decay":
        _keys(
            p,
            _THERMAL
            | {
                "conductivity_w_mk",
                "boundary_k",
                "amplitude_k",
                "elements",
                "steps_per_half",
            },
        )
    else:
        raise ValueError("瞬态模式须为 adiabatic（绝热开关）或 decay（正弦衰减）")
    length, _ = _geometry(p)
    capacity = _positive(p, "density_kg_m3") * _positive(p, "specific_heat_j_kgk")
    if p["mode"] == "adiabatic":
        initial = _positive(p, "initial_k", 1e5)
        source = _positive(p, "source_w_m3")
        off, end, step = (
            _positive(p, key) for key in ("switch_off_s", "end_s", "step_s")
        )
        if (
            not step <= off < end
            or step > end - off + 1e-12 * step
            or end / step > 4096
        ):
            raise ValueError("开、关段各需至少一步，总步数不得超过 4096")
        slope = source / capacity
        if not initial < initial + slope * off <= 1e5:
            raise ValueError("绝热温升超出可分辨范围或温度上限")
        # 两段分别从事件时刻起采样，尾步缩短，开关瞬间取右极限。
        times = []
        for start, stop in ((0.0, off), (off, end)):
            for j in range(math.ceil((stop - start) / step)):
                t = start + j * step
                if t < stop and not math.isclose(t, stop, rel_tol=1e-13):
                    times.append(t)
        times.append(end)
        # 温度差至少要能在双精度下分辨到斜率校验所需的 1%。
        resolution = math.ulp(initial + slope * off)
        if any(
            (b - a) * slope <= 200 * resolution for a, b in pairwise(times) if a < off
        ):
            raise ValueError("单步温升低于斜率核验所需精度，请调整步长或热源")
        return times
    conductivity = _positive(p, "conductivity_w_mk")
    base, amplitude = _positive(p, "boundary_k", 1e5), _positive(p, "amplitude_k", 1e5)
    if base + amplitude > 1e5 or amplitude <= 1000 * math.ulp(base + amplitude):
        raise ValueError("初始温升超出可分辨范围或温度上限")
    _elements(p)
    steps = _integer(p, "steps_per_half", 2, 1600)
    half = length**2 / (math.pi**2 * (conductivity / capacity)) * math.log(2)
    return [i / steps * half for i in range(2 * steps + 1)]


def _transient(p: Record) -> Record:
    times = transient_times(p)
    length, area = _geometry(p)
    capacity = float(p["density_kg_m3"]) * p["specific_heat_j_kgk"]
    volume = area * length
    if p["mode"] == "adiabatic":
        initial, source, off = (
            p["initial_k"],
            float(p["source_w_m3"]),
            p["switch_off_s"],
        )
        slope = source / capacity
        return {
            "time_s": times,
            "heating_slope_k_s": slope,
            "source_w_m3": [source if t < off else 0.0 for t in times],
            "temperature_k": [initial + slope * min(t, off) for t in times],
            "energy_above_initial_j": [source * volume * min(t, off) for t in times],
        }

    base, amplitude = float(p["boundary_k"]), float(p["amplitude_k"])
    elements, steps = p["elements"], p["steps_per_half"]
    diffusivity = p["conductivity_w_mk"] / capacity
    tau = length**2 / (math.pi**2 * diffusivity)
    half = tau * math.log(2)
    samples = [i / steps for i in range(2 * steps + 1)]
    peak = [amplitude * 2 ** (-s) for s in samples]
    quarter = [base + h / math.sqrt(2) for h in peak]
    return {
        "diffusivity_m2_s": diffusivity,
        "tau_s": tau,
        "half_life_s": half,
        "step_s": half / steps,
        "time_s": times,
        "initial_field": {
            "x_m": [length * (i / elements) for i in range(elements + 1)],
            "temperature_k": [
                base + amplitude * math.sin(math.pi * i / elements)
                if 0 < i < elements
                else base
                for i in range(elements + 1)
            ],
        },
        "quarter_k": quarter,
        "center_k": [base + h for h in peak],
        "three_quarter_k": quarter.copy(),
        # 正弦沿杆积分得到相对于边界温度的储热。
        "energy_above_boundary_j": [2 * capacity * volume * h / math.pi for h in peak],
    }


def stress_input(p: Record) -> tuple[float, float, int, float, float, float]:
    """核对源温度场身份、区域和覆盖，未通过前不插值。"""
    _keys(
        p,
        {
            "length_m",
            "area_m2",
            "elements",
            "young_pa",
            "alpha_per_k",
            "reference_k",
            "region",
            "run_id",
            "time_s",
            "source",
            "left_k",
            "right_k",
        },
    )
    length, area = _geometry(p)
    n = _elements(p)
    young, alpha = _positive(p, "young_pa", 1e14), _positive(p, "alpha_per_k", 1)
    reference = _positive(p, "reference_k", 1e5)
    left, right = _positive(p, "left_k", 1e5), _positive(p, "right_k", 1e5)
    source = p["source"]
    _keys(source, {"run_id", "time_s", "state", "field"}, "源热运行")
    for obj in (p, source):
        _identifier(obj["run_id"], "热运行")
        _number(obj["time_s"], "热场时刻（s）", 0, 1e12)
    if (
        source["state"] != "completed"
        or source["run_id"] != p["run_id"]
        or source["time_s"] != p["time_s"]
    ):
        raise ValueError("热运行未完成或运行标识、时刻不匹配")
    field = source["field"]
    _keys(
        field, {"region", "axis", "unit", "area_m2", "x_m", "temperature_k"}, "源温度场"
    )
    _identifier(p["region"], "目标区域")
    if field["region"] != p["region"] or field["unit"] != "K" or field["axis"] != "+x":
        raise ValueError("源温度场区域、温标或轴向错位")
    if _positive(field, "area_m2", 1e6) != area:
        raise ValueError("源温度场截面与结构截面不一致")
    xs, temps = field["x_m"], field["temperature_k"]
    if (
        type(xs) is not list
        or type(temps) is not list
        or not 2 <= len(xs) <= 513
        or len(xs) != len(temps)
    ):
        raise ValueError("热场须提供 2 至 513 个一一对应的坐标与温度")
    for i, (x, temp) in enumerate(zip(xs, temps, strict=True)):
        _number(x, "源轴向坐标（m）", 0, length)
        _number(temp, "源温度（K）", 1e-12, 1e5)
        if i and x <= xs[i - 1]:
            raise ValueError("热场坐标重复或方向错位")
        if abs(temp - (left * (1 - x / length) + right * x / length)) > 0.1:
            raise ValueError("温度场方向错位或偏离指定线性温度场超过 0.1 K")
    if xs[0] != 0 or xs[-1] != length:
        raise ValueError("源热场未覆盖整个结构区域")
    if left != right and (temps[0] - temps[-1]) * (left - right) <= 0:
        raise ValueError("源温度场温差方向错位或丢失")
    return length, area, n, young, alpha, reference


def _stress(p: Record) -> Record:
    length, area, n, young, alpha, reference = stress_input(p)
    field = p["source"]["field"]
    xs, temps = field["x_m"], field["temperature_k"]

    # 一维同轴异网格，逐点留存插值区间。积分用源节点与目标节点的并集，
    # 不丢掉位于两个结构节点之间的热网格断点。
    positions = [length * (i / n) for i in range(n + 1)]
    mapped, brackets, integrals = [], [], []
    j = 1
    integral = 0.0
    for x in positions:
        while xs[j] < x:
            integral += ((temps[j - 1] + temps[j]) / 2 - reference) * (
                xs[j] - xs[j - 1]
            )
            j += 1
        weight = (x - xs[j - 1]) / (xs[j] - xs[j - 1])
        t = temps[j - 1] * (1 - weight) + temps[j] * weight
        mapped.append(t)
        brackets.append([j - 1, j])
        integrals.append(
            integral + ((temps[j - 1] + t) / 2 - reference) * (x - xs[j - 1])
        )
    free = [alpha * value for value in integrals]
    strain = free[-1] / length
    stress = -young * strain
    force = stress * area
    fixed = [u - strain * x for u, x in zip(free, positions, strict=True)]
    fixed[-1] = 0.0
    return {
        "x_m": positions,
        "temperature_k": mapped,
        "source_indices": brackets,
        "mean_rise_k": integrals[-1] / length,
        "free": {
            "displacement_x_m": free,
            "stress_x_pa": 0.0,
            "left_reaction_n": 0.0,
            "right_reaction_n": 0.0,
        },
        "fixed": {
            "displacement_x_m": fixed,
            "stress_x_pa": stress,
            "left_reaction_n": -force,
            "right_reaction_n": force,
        },
    }


def calculate(kind: str, params: dict[str, Any]) -> dict[str, Any]:
    """按给定的单轴模型生成独立参考结果，无文件或进程操作。"""
    _check_kind(kind)
    if type(params) is not dict:
        raise ValueError("参数必须为对象")
    calculate_case = {
        "fatigue": _fatigue,
        "steady_heat": _steady,
        "transient_heat": _transient,
        "thermal_stress": _stress,
    }
    values = calculate_case[kind](params)
    return {**description(kind, params), **values}


def description(kind: str, params: Record) -> Record:
    """结果协议中的算例和冻结输入。无参考读数。"""
    model = {
        "fatigue": "单轴有符号应力，Miner 线性累积损伤",
        "steady_heat": STEADY_MODEL,
        "transient_heat": (
            "均匀初温，全表面绝热，热源开关时取右极限"
            if params.get("mode") == "adiabatic"
            else "一维正弦初温衰减，侧面绝热，两端恒温，无体热源"
        ),
        "thermal_stress": "一维同轴线性插值，单向传递，侧向自由，拉正压负",
    }
    return {
        "case": _CASES[kind],
        "state": "completed",
        "kind": kind,
        "revision": 1,
        "model": model[kind],
        "input": deepcopy(params),
    }


def _limit(kind: str, key: str, expected: float) -> float:
    """第 12 章建议限值。身份、计数、位置、时刻和未列出的字段逐值核对。"""
    scale = abs(expected)
    if key == "x_m":
        return 1e-12 * scale
    if kind == "fatigue":
        if key == "damage":
            return math.nextafter(min(1e-6, scale), 0.0)
        if key in {"life_cycles", "life_blocks", "allowed_cycles", "safety_factor"}:
            return 1e-6 * scale
    elif kind == "steady_heat":
        if key == "temperature_k":
            return 0.1
        if key in {
            "gradient_k_m",
            "flux_x_w_m2",
            "rate_x_w",
            "left_outward_w",
            "right_outward_w",
        }:
            return 0.005 * scale
    elif kind == "transient_heat":
        if key in {"center_k", "quarter_k", "three_quarter_k", "temperature_k"}:
            return 0.3
        if key in {
            "half_life_s",
            "energy_above_boundary_j",
            "energy_above_initial_j",
            "heating_slope_k_s",
        }:
            return scale * 0.01
        if key in {"step_s", "time_s", "diffusivity_m2_s", "tau_s"}:
            return scale * 1e-10
    elif kind == "thermal_stress":
        if key in {"temperature_k", "mean_rise_k"}:
            return 0.1
        if key == "stress_x_pa":
            return 0.01 * scale if scale else math.nextafter(120000.0, 0.0)
        if key in {"left_reaction_n", "right_reaction_n"}:
            return 0.01 * scale if scale else 1e-6
        if key == "displacement_x_m":
            return 0.01 * scale if scale > 1e-12 else 1e-12
    return 0.0


class _Comparison:
    """按参考结构限制读取深度和规模。只保留有限条定位信息及各量最大误差。"""

    def __init__(self, kind: str) -> None:
        self.kind = kind
        self.failures: list[Record] = []
        self.errors: Record = {}
        self.failed = 0

    def fail(self, path: str, reason: str) -> None:
        self.failed += 1
        if len(self.failures) < 32:
            self.failures.append({"path": path, "reason": reason})

    def check(
        self, path: str, key: str, ref: float, value: float, limit: float
    ) -> None:
        error = abs(value - ref)
        passed = error <= limit
        old = self.errors.get(key)
        if (
            old is None
            or (not passed and old["passed"])
            or (passed == old["passed"] and error > old["error"])
        ):
            self.errors[key] = {
                "field": key,
                "path": path,
                "reference": ref,
                "observed": value,
                "error": error,
                "limit": limit,
                "passed": passed,
            }
        if not passed:
            self.fail(path, "读数偏差超限" if limit else "模型、计数或采样值不一致")

    def compare(self, ref: Any, obs: Any, path: str = "结果", key: str = "") -> None:
        if type(ref) is dict:
            if type(obs) is not dict or obs.keys() != ref.keys():
                missing = [k for k in ref if type(obs) is not dict or k not in obs]
                self.fail(
                    path,
                    "结果缺少 " + "、".join(missing) if missing else "结果包含多余字段",
                )
                return
            for name, value in ref.items():
                self.compare(value, obs[name], f"{path}.{name}", name)
        elif type(ref) is list:
            if type(obs) is not list or len(obs) != len(ref):
                self.fail(path, f"缺失或长度不符，须有 {len(ref)} 项")
                return
            for i, (a, b) in enumerate(zip(ref, obs, strict=True)):
                self.compare(a, b, f"{path}[{i}]", key)
        elif type(ref) is str:
            if type(obs) is not str or len(obs) > 128:
                raise ValueError(f"{path} 应为有效短文本")
            if ref != obs:
                self.fail(path, "状态、来源、单位或方法不一致")
        else:
            value = _number(obs, path, -1e100, 1e100)
            if path.startswith("结果.input."):
                if obs != ref:
                    self.fail(path, "模型输入与参考不一致")
            else:
                self.check(path, key, ref, value, _limit(self.kind, key, ref))

    def report(self) -> Record:
        reasons = [f"{item['path']} {item['reason']}" for item in self.failures]
        return {
            "passed": self.failed == 0,
            "differences": list(self.errors.values()),
            "difference_count": self.failed,
            "reasons": reasons,
            "reason": reasons[0] if reasons else "参考模型、采样及物理量核对通过",
        }


def _check_transient(c: _Comparison, p: Record, ref: Record, obs: Record) -> None:
    times = obs["time_s"]
    if any(b <= a for a, b in pairwise(times)):
        c.fail("time_s", "输出时刻没有严格递增")
        return
    if p["mode"] == "adiabatic":
        temps, energy = obs["temperature_k"], obs["energy_above_initial_j"]
        switch = ref["time_s"].index(p["switch_off_s"])
        slope = ref["heating_slope_k_s"]
        stored = ref["energy_above_initial_j"][switch]
        for i in range(1, switch + 1):
            measured = (temps[i] - temps[i - 1]) / (times[i] - times[i - 1])
            c.check(f"temperature_k[{i}]", "slope_k_s", slope, measured, slope * 0.01)
        for i in range(switch + 1, len(times)):
            c.check(
                f"energy_above_initial_j[{i}]",
                "drift_j",
                0,
                energy[i] - energy[switch],
                stored * 0.01,
            )
            c.check(f"temperature_k[{i}]", "drift_k", 0, temps[i] - temps[switch], 0.3)
        return

    # 即使文件给出了半衰期，仍由同一中心时程线性求首次过半时刻。
    threshold = p["boundary_k"] + p["amplitude_k"] / 2
    for i, (a, b) in enumerate(pairwise(obs["center_k"])):
        if a > threshold >= b:
            crossing = times[i] + (times[i + 1] - times[i]) * (
                (a - threshold) / (a - b)
            )
            half = ref["half_life_s"]
            c.check("center_k", "interpolated_half_s", half, crossing, 0.01 * half)
            return
    c.fail("center_k", "中心温度曲线未穿过半衰温度")


def verify(
    kind: str, params: dict[str, Any], observed: dict[str, Any]
) -> dict[str, Any]:
    """类型错误、非有限值抛出 ValueError。缺项或读数超差返回失败报告。"""
    ref = calculate(kind, params)
    c = _Comparison(kind)
    c.compare(ref, observed)
    if c.failed:
        return c.report()
    if kind == "steady_heat":
        balance = observed["left_outward_w"] + observed["right_outward_w"]
        c.check("两端流出之和", "imbalance_w", 0.0, balance, math.nextafter(0.2, 0.0))
        integrated = observed["flux_x_w_m2"] * params["area_m2"]
        c.check(
            "横截面热流积分",
            "integral_w",
            observed["rate_x_w"],
            integrated,
            abs(ref["rate_x_w"]) * 0.005,
        )
    elif kind == "transient_heat":
        _check_transient(c, params, ref, observed)
    elif kind == "thermal_stress":
        for name in ("free", "fixed"):
            support = observed[name]
            resultant = support["left_reaction_n"] + support["right_reaction_n"]
            c.check(
                f"{name} 支座反力和",
                "imbalance_n",
                0.0,
                resultant,
                max(1e-6, abs(ref[name]["left_reaction_n"]) * 0.01),
            )
    return c.report()
