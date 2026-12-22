"""AC-044 至 AC-047 的独立解析参考及同结构读数核对。

仅处理内存中的 SI 小模型。核对只评价所给读数，不证明其运行来源或授权采信。
"""

from __future__ import annotations

import math
from collections.abc import Iterator
from itertools import pairwise
from typing import Any

LABELS: dict[str, str] = {
    "mass_kg": "集中质量 (kg)",
    "stiffness_n_m": "弹簧刚度 (N/m)",
    "damping_ns_m": "黏性阻尼 (N·s/m)",
    "frequencies_hz": "扫频点 (Hz)",
    "excitation_hz": "激励表频率 (Hz)",
    "excitation_n": "余弦力峰值 (N)",
    "initial_displacement_m": "初位移 (m)",
    "initial_velocity_m_s": "初速度 (m/s)",
    "steps_per_period": "每周期步数",
    "length_m": "长度 (m)",
    "area_m2": "截面积 (m²)",
    "young_pa": "弹性模量 (Pa)",
    "yield_pa": "屈服应力 (Pa)",
    "displacements_m": "三步末端位移 (m)",
    "increments_per_step": "每步增量数",
    "side_m": "方截面边长 (m)",
    "elements": "等长梁单元数",
    "reference_load_n": "参考压力合力 (N)",
    "load_version": "参考载荷版本",
    "prestress_version": "预应力对应载荷版本",
    "prestress_pa": "全柱轴向预应力 (Pa，压负)",
    "kind": "分析类型",
    "model": "模型与取值约定",
    "revision": "算例协议版本",
    "input": "规范输入",
    "curve": "采样曲线",
    "converged": "收敛",
    "frequency_hz": "频率 (Hz)",
    "omega_rad_s": "角频率 (rad/s)",
    "force_n": "轴向力 (N)",
    "real_m": "位移实部 (m)",
    "imag_m": "位移虚部 (m)",
    "amplitude_m": "位移幅值 (m)",
    "phase_deg": "相位 (°)",
    "peak_m": "采样位移峰值 (m)",
    "peak_frequency_hz": "采样峰值频率 (Hz)",
    "period_s": "周期 (s)",
    "dt_s": "时间步 (s)",
    "initial_energy_j": "初始机械能 (J)",
    "time_s": "时间 (s)",
    "displacement_m": "位移 (m)",
    "velocity_m_s": "速度 (m/s)",
    "energy_j": "机械能 (J)",
    "step": "加载步",
    "increment": "增量",
    "strain": "总应变",
    "stress_pa": "轴向应力 (Pa)",
    "plastic_strain": "塑性应变",
    "residual_n": "力残差 (N)",
    "yield_displacement_m": "屈服伸长 (m)",
    "peak_force_n": "峰值轴力 (N)",
    "permanent_extension_m": "永久伸长 (m)",
    "unloading_modulus_pa": "卸载模量 (Pa)",
    "final_force_n": "卸载末轴力 (N)",
    "positions_m": "振型采样位置 (m)",
    "inertia_m4": "截面惯性矩 (m⁴)",
    "mode": "阶次",
    "critical_load_n": "线性临界力 (N)",
    "factor": "参考载荷倍率",
    "shape": "横向相对振型",
}


def example(kind: str) -> dict[str, Any]:
    """第 10 章 C 组。动力学两例的刚度均为 400 N/m。"""
    if type(kind) is not str:
        raise ValueError("结构算例类型应为字符串")
    if kind == "harmonic":
        return {
            "mass_kg": 1.0,
            "stiffness_n_m": 400.0,
            "damping_ns_m": 2.0,
            "frequencies_hz": [2.5 * i for i in range(1, 13)],
            "excitation_hz": [0.0, 30.0],
            "excitation_n": [1.0, 1.0],
        }
    if kind == "transient":
        return {
            "mass_kg": 1.0,
            "stiffness_n_m": 400.0,
            "initial_displacement_m": 0.01,
            "initial_velocity_m_s": 0.0,
            "steps_per_period": 400,
        }
    if kind == "plastic":
        return {
            "length_m": 1.0,
            "area_m2": 0.0001,
            "young_pa": 200e9,
            "yield_pa": 250e6,
            "displacements_m": [0.001, 0.002, 0.00075],
            "increments_per_step": 20,
        }
    if kind == "buckling":
        return {
            "length_m": 2.0,
            "side_m": 0.02,
            "young_pa": 200e9,
            "elements": 32,
            "reference_load_n": 1000.0,
            "load_version": 1,
            "prestress_version": 1,
            "prestress_pa": -2.5e6,
        }
    raise ValueError("不支持的结构算例类型")


def example_ch12(kind: str) -> dict[str, Any]:
    """第 12 章 S03–S06。用完整角频率换算，避免抄入舍入后的表格值。"""
    p = example(kind)
    if kind in ("harmonic", "transient"):
        p["stiffness_n_m"] = 100.0
    if kind == "harmonic":
        p["frequencies_hz"] = [w / math.tau for w in (5, 10, 20)]
    return p


# 数值范围限定解析回归适用域，同时约束数组长度及派生量的数量级。
_RANGES = {
    "mass_kg": (1e-6, 1e6),
    "stiffness_n_m": (1e-3, 1e12),
    "damping_ns_m": (1e-6, 1e8),
    "frequencies_hz": (1e-6, 1e6),
    "excitation_hz": (0, 1e6),
    "excitation_n": (1e-6, 1e8),
    "initial_displacement_m": (-10, 10),
    "initial_velocity_m_s": (-1e4, 1e4),
    "length_m": (1e-4, 1e3),
    "side_m": (1e-5, 10),
    "area_m2": (1e-10, 100),
    "young_pa": (1e5, 1e13),
    "yield_pa": (1, 1e11),
    "displacements_m": (-10, 10),
    "reference_load_n": (1e-6, 1e10),
    "prestress_pa": (-1e12, -1e-8),
    "elements": (8, 256),
    "increments_per_step": (2, 256),
    "steps_per_period": (16, 1000),
    "load_version": (1, 2**31 - 1),
    "prestress_version": (1, 2**31 - 1),
}

MODELS = {
    "harmonic": "接地单自由度 X · exp(iωt) · 余弦峰值 · 激励线性插值",
    "transient": "接地单自由度 X · 无阻尼自由振动 · 两周期同步采样",
    "plastic": "左端固定一维杆 · 右端 X 位移控制 · 小应变理想弹塑性 · 轴向积分点",
    "buckling": "二维欧拉梁 · 两端铰支左端轴向固定 · 全柱均匀预压 · 比例加载 · 横向振型",
}


def _number(value: Any, name: str, low: float, high: float) -> float:
    if type(value) not in (int, float) or not low <= value <= high:
        raise ValueError(f"{name} 应为 [{low}, {high}] 内的有限数值")
    return float(value) if value else 0.0


def _standard(kind: str, params: dict[str, Any]) -> dict[str, Any]:
    schema = example(kind)
    if type(params) is not dict:
        raise ValueError("结构参数必须为对象")
    for key in schema:
        if key not in params:
            raise ValueError(f"缺少{LABELS[key]}")
    if len(params) != len(schema):
        raise ValueError("存在不支持的参数或单位")
    p: dict[str, Any] = {}
    for key, sample in schema.items():
        value, name = params[key], LABELS[key]
        low, high = _RANGES[key]
        if isinstance(sample, list):
            if type(value) is not list or not 2 <= len(value) <= 512:
                raise ValueError(f"{name} 须提供 2 至 512 个点")
            p[key] = [_number(x, name, low, high) for x in value]
        elif isinstance(sample, int):
            if type(value) is not int or not low <= value <= high:
                raise ValueError(f"{name} 应为 {low} 至 {high} 的整数")
            p[key] = value
        else:
            p[key] = _number(value, name, low, high)
    return p


def harmonic_input(params: dict[str, Any]) -> dict[str, Any]:
    """只验证 SI 输入和激励覆盖，不计算参考曲线。"""
    p = _standard("harmonic", params)
    frequencies, table, forces = (
        p["frequencies_hz"],
        p["excitation_hz"],
        p["excitation_n"],
    )
    if len(table) != len(forces):
        raise ValueError("激励表的频率和力峰值数量不一致")
    for values in (frequencies, table):
        if any(b <= a for a, b in pairwise(values)):
            raise ValueError("扫频点和激励频率须严格递增，不能重复")
    if frequencies[0] < table[0] or frequencies[-1] > table[-1]:
        raise ValueError("激励表覆盖不足，不能外推至所选扫频范围")
    return p


def validated_input(kind: str, params: dict[str, Any]) -> dict[str, Any]:
    """参考解和数值适配器共用输入域，不计算任何响应。"""
    if kind == "harmonic":
        return harmonic_input(params)
    p = _standard(kind, params)
    if kind == "transient":
        w = math.sqrt(p["stiffness_n_m"] / p["mass_kg"])
        if (
            math.hypot(p["initial_displacement_m"], p["initial_velocity_m_s"] / w)
            < 1e-12
        ):
            raise ValueError("初始振幅过小，不能核对相对能量和峰值")
    elif kind == "plastic":
        path, length = p["displacements_m"], p["length_m"]
        yield_m = p["yield_pa"] / p["young_pa"] * length
        if len(path) != 3 or not 0 < path[0] < yield_m < path[1] <= 0.05 * length:
            raise ValueError(
                "须依次给出弹性、超过屈服和卸载三步位移，最大应变不超过 5%"
            )
        if not path[1] - 2 * yield_m < path[2] < path[1]:
            raise ValueError("第三步须为弹性卸载，不支持反向屈服")
        if (
            min(path[0], yield_m - path[0], path[1] - yield_m, path[1] - path[2])
            < 1e-12 * length
        ):
            raise ValueError("加载或卸载应变间隔过小，无法分辨屈服转折和卸载斜率")
    elif kind == "buckling":
        length, side, load = p["length_m"], p["side_m"], p["reference_load_n"]
        if p["load_version"] != p["prestress_version"]:
            raise ValueError("预应力场引用的参考载荷版本已失效")
        if not math.isclose(-p["prestress_pa"] * side**2, load, rel_tol=1e-10):
            raise ValueError("预应力场与当前截面和参考载荷不平衡")
        if length < 10 * side:
            raise ValueError("本算例仅支持长度至少为边长十倍的细长柱")
    return p


def plastic_steps(p: dict[str, Any]) -> Iterator[tuple[int, int, float]]:
    """位移控制的输出网格，第二加载步须准确抵达屈服点。"""
    path, n = p["displacements_m"], p["increments_per_step"]
    yield_m = p["yield_pa"] / p["young_pa"] * p["length_m"]
    start = 0.0
    for step, end in enumerate(path, 1):
        targets = [start + (end - start) * i / n for i in range(1, n)] + [end]
        # 屈服点显式分割增量，保留转折，不在读取结果时插值。
        if step == 2:
            nearest = min(range(len(targets)), key=lambda i: abs(targets[i] - yield_m))
            if nearest < n - 1 and math.isclose(
                targets[nearest], yield_m, rel_tol=1e-13
            ):
                targets[nearest] = yield_m
            else:
                targets.append(yield_m)
                targets.sort()
        for i, u in enumerate(targets, 1):
            yield step, i, u
        start = end


def _harmonic(p: dict[str, Any]) -> dict[str, Any]:
    frequencies, table, forces = (
        p["frequencies_hz"],
        p["excitation_hz"],
        p["excitation_n"],
    )
    curve = []
    j = 0
    for f in frequencies:
        while table[j + 1] < f:
            j += 1
        fraction = (f - table[j]) / (table[j + 1] - table[j])
        force = forces[j] * (1 - fraction) + forces[j + 1] * fraction
        w = math.tau * f
        x = force / complex(
            p["stiffness_n_m"] - p["mass_kg"] * w**2, p["damping_ns_m"] * w
        )
        curve.append(
            {
                "frequency_hz": f,
                "omega_rad_s": w,
                "force_n": force,
                "real_m": x.real,
                "imag_m": x.imag,
                "amplitude_m": abs(x),
                "phase_deg": math.degrees(math.atan2(x.imag, x.real)),
            }
        )
    peak = max(curve, key=lambda row: row["amplitude_m"])
    return {
        "curve": curve,
        "peak_m": peak["amplitude_m"],
        "peak_frequency_hz": peak["frequency_hz"],
    }


def _transient(p: dict[str, Any]) -> dict[str, Any]:
    m, k = p["mass_kg"], p["stiffness_n_m"]
    x0, v0, n = (
        p["initial_displacement_m"],
        p["initial_velocity_m_s"],
        p["steps_per_period"],
    )
    w = math.sqrt(k / m)
    period = math.tau / w
    curve = []
    for i in range(2 * n + 1):
        angle = math.tau * i / n
        x = x0 * math.cos(angle) + v0 / w * math.sin(angle)
        v = v0 * math.cos(angle) - w * x0 * math.sin(angle)
        curve.append(
            {
                "time_s": period * i / n,
                "displacement_m": x,
                "velocity_m_s": v,
                "energy_j": (m * v * v + k * x * x) / 2,
            }
        )
    return {
        "curve": curve,
        "omega_rad_s": w,
        "period_s": period,
        "dt_s": period / n,
        "peak_m": max(abs(row["displacement_m"]) for row in curve),
        "initial_energy_j": curve[0]["energy_j"],
    }


def _plastic(p: dict[str, Any]) -> dict[str, Any]:
    length, area, young, limit = (
        p["length_m"],
        p["area_m2"],
        p["young_pa"],
        p["yield_pa"],
    )
    yield_m = limit / young * length
    plastic = 0.0
    curve = []
    for step, i, u in plastic_steps(p):
        strain = u / length
        trial = young * (strain - plastic)
        if trial > limit:
            plastic = strain - limit / young
            stress = limit
        else:
            stress = trial
        curve.append(
            {
                "step": step,
                "increment": i,
                "displacement_m": u,
                "strain": strain,
                "stress_pa": stress,
                "force_n": stress * area,
                "plastic_strain": plastic,
                "converged": True,
                "residual_n": 0.0,
            }
        )
    return {
        "curve": curve,
        "yield_displacement_m": yield_m,
        "peak_force_n": area * limit,
        "permanent_extension_m": plastic * length,
        "unloading_modulus_pa": young,
        "final_force_n": curve[-1]["force_n"],
    }


def _buckling(p: dict[str, Any]) -> dict[str, Any]:
    length, side, count = p["length_m"], p["side_m"], p["elements"]
    load = p["reference_load_n"]
    inertia = side**4 / 12
    first = math.pi**2 * p["young_pa"] * inertia / length**2
    curve = []
    for mode in (1, 2):
        critical = mode**2 * first
        curve.append(
            {
                "mode": mode,
                "factor": critical / load,
                "critical_load_n": critical,
                "shape": [
                    math.sin(mode * math.pi * i / count) for i in range(count + 1)
                ],
            }
        )
    return {
        "curve": curve,
        "inertia_m4": inertia,
        "positions_m": [length * i / count for i in range(count + 1)],
    }


def calculate(kind: str, params: dict[str, Any]) -> dict[str, Any]:
    """生成规范输入副本与解析参考。converged 表示完整曲线应有的终态。"""
    p = validated_input(kind, params)
    compute = {
        "harmonic": _harmonic,
        "transient": _transient,
        "plastic": _plastic,
        "buckling": _buckling,
    }
    return {
        "kind": kind,
        "model": MODELS[kind],
        "revision": 1,
        "input": p,
        "converged": True,
        **compute[kind](p),
    }


class _Mismatch(ValueError):
    """读数不完整或不可比，停止数值比较。"""


def _first_gap(ref: list[Any], got: list[Any]) -> str:
    """给出首个错位的预期频点或时刻，不补点。"""
    for key, unit in (("frequency_hz", "Hz"), ("time_s", "s")):
        if key not in ref[0]:
            continue
        for i, row in enumerate(ref):
            expected = row[key]
            if i < len(got) and type(got[i]) is dict:
                value = (
                    _number(got[i].get(key), key, -1e60, 1e60)
                    if key in got[i]
                    else None
                )
                if value is not None and math.isclose(expected, value, rel_tol=1e-9):
                    continue
            return f"，首个错位点 [{i}] 应为 {expected} {unit}"
    return ""


def _check_structure(ref: Any, got: Any, path: str, exact: bool = False) -> None:
    # 只沿参考结构遍历，拒绝额外字段、深层负载和不受限的数组。
    if isinstance(ref, dict):
        if type(got) is not dict:
            raise _Mismatch(f"{path} 应为对象")
        for key, value in ref.items():
            if key not in got:
                raise _Mismatch(f"{path} 缺少 {key}")
            _check_structure(value, got[key], f"{path}.{key}", exact or key == "input")
        if len(ref) != len(got):
            raise _Mismatch(f"{path} 含未知字段或单位")
    elif isinstance(ref, list):
        if type(got) is not list:
            raise _Mismatch(f"{path} 应为数组")
        if len(got) != len(ref):
            detail = _first_gap(ref, got) if path == "读数.curve" else ""
            raise _Mismatch(
                f"{path} 采样点缺失或多余，应有 {len(ref)} 点，实有 {len(got)} 点{detail}"
            )
        for i, (a, b) in enumerate(zip(ref, got, strict=True)):
            _check_structure(a, b, f"{path}[{i}]", exact)
    elif type(ref) is float:
        _number(got, path, -1e60, 1e60)
        if exact and got != ref:
            raise _Mismatch(f"{path} 与冻结输入不一致")
    elif type(got) is not type(ref) or got != ref:
        if path.endswith(".converged"):
            raise _Mismatch(f"{path} 未收敛，不能作为完整结果")
        raise _Mismatch(f"{path} 与参考的版本、模型、步或阶次不一致")


class _Comparison:
    """保留各物理量误差占限值比例最大的采样点，避免时程报告无界增长。"""

    def __init__(self) -> None:
        self.worst: dict[str, dict[str, Any]] = {}
        self.failed = 0

    def check(
        self,
        key: str,
        ref: float,
        got: float,
        limit: float,
        index: int | None = None,
        *,
        strict: bool = False,
    ) -> None:
        delta = got - ref
        if key == "phase_deg":
            delta = math.remainder(delta, 360)
        error = abs(delta)
        passed = error < limit if strict else error <= limit
        if not passed:
            self.failed += 1
        old = self.worst.get(key)
        if (
            old
            and (passed or not old["passed"])
            and old["error"] * limit >= error * old["limit"]
        ):
            return
        self.worst[key] = {
            "path": (
                f"positions_m[{index}]"
                if key == "positions_m"
                else key
                if index is None
                else f"curve[{index}].{key}"
            ),
            "field": key,
            "index": index,
            "reference": ref,
            "observed": got,
            "error": error,
            "limit": limit,
            "strict": strict,
            "passed": passed,
        }

    def relative(
        self,
        key: str,
        ref: dict[str, Any],
        got: dict[str, Any],
        ratio: float = 0.01,
        index: int | None = None,
    ) -> None:
        self.check(key, ref[key], got[key], abs(ref[key]) * ratio, index)


def _compare_harmonic(c: _Comparison, r: dict[str, Any], o: dict[str, Any]) -> None:
    c.relative("peak_m", r, o)
    c.relative("peak_frequency_hz", r, o, 1e-9)
    for i, (a, b) in enumerate(zip(r["curve"], o["curve"], strict=True)):
        for key in ("frequency_hz", "omega_rad_s", "force_n"):
            c.relative(key, a, b, 1e-9, i)
        for key in ("real_m", "imag_m", "amplitude_m"):
            c.check(key, a[key], b[key], 0.01 * a["amplitude_m"], i)
        _number(b["phase_deg"], "相位 (°)", -1e9, 1e9)
        c.check("phase_deg", a["phase_deg"], b["phase_deg"], 1, i)
        z = complex(b["real_m"], b["imag_m"])
        c.check(
            "复位移幅值一致性_m", abs(z), b["amplitude_m"], 1e-5 * a["amplitude_m"], i
        )
        phase = math.degrees(math.atan2(z.imag, z.real))
        c.check("phase_deg", phase, b["phase_deg"], 1, i)
    c.check(
        "采样峰值_m",
        max(b["amplitude_m"] for b in o["curve"]),
        o["peak_m"],
        1e-5 * r["peak_m"],
    )


def _compare_transient(c: _Comparison, r: dict[str, Any], o: dict[str, Any]) -> None:
    for key in ("period_s", "dt_s", "omega_rad_s"):
        c.relative(key, r, o, 1e-9)
    c.relative("peak_m", r, o)
    c.relative("initial_energy_j", r, o)
    p, energy = r["input"], r["initial_energy_j"]
    amplitude = math.sqrt(2 * energy / p["stiffness_n_m"])
    for i, (a, b) in enumerate(zip(r["curve"], o["curve"], strict=True)):
        c.check("time_s", a["time_s"], b["time_s"], r["dt_s"] * 1e-5, i)
        x, v = b["displacement_m"], b["velocity_m_s"]
        c.check(
            "displacement_m", a["displacement_m"], x, amplitude * 0.01, i, strict=True
        )
        c.check(
            "velocity_m_s", a["velocity_m_s"], v, amplitude * r["omega_rad_s"] * 0.01, i
        )
        computed = (p["mass_kg"] * v**2 + p["stiffness_n_m"] * x**2) / 2
        c.check("energy_j", energy, b["energy_j"], energy * 0.01, i)
        c.check("机械能守恒_J", energy, computed, energy * 0.01, i)
        c.check("机械能一致性_J", computed, b["energy_j"], energy * 1e-5, i)
    peak = max(abs(b["displacement_m"]) for b in o["curve"])
    c.check("采样峰值_m", peak, o["peak_m"], amplitude * 1e-5)


def _compare_plastic(c: _Comparison, r: dict[str, Any], o: dict[str, Any]) -> None:
    for key in (
        "yield_displacement_m",
        "peak_force_n",
        "permanent_extension_m",
        "unloading_modulus_pa",
    ):
        c.relative(key, r, o)
    p, peak = r["input"], r["peak_force_n"]
    max_plastic = r["permanent_extension_m"] / p["length_m"]
    # S05 末端零轴力的绝对容差为 25 N，其他尺寸按屈服力的千分之一折算。
    residual_limit = 0.001 * peak
    for i, (a, b) in enumerate(zip(r["curve"], o["curve"], strict=True)):
        for key in ("displacement_m", "strain"):
            c.relative(key, a, b, 1e-9, i)
        tol = max(residual_limit, abs(a["force_n"]) * 0.01)
        c.check(
            "force_n", a["force_n"], b["force_n"], tol, i, strict=tol == residual_limit
        )
        c.check("stress_pa", a["stress_pa"], b["stress_pa"], tol / p["area_m2"], i)
        c.check(
            "轴力一致性_N",
            b["stress_pa"] * p["area_m2"],
            b["force_n"],
            residual_limit,
            i,
        )
        c.check(
            "plastic_strain",
            a["plastic_strain"],
            b["plastic_strain"],
            0.01 * max_plastic,
            i,
        )
        c.check("residual_n", 0, b["residual_n"], residual_limit, i, strict=True)
    last = o["curve"][-1]
    c.check(
        "final_force_n",
        r["final_force_n"],
        o["final_force_n"],
        residual_limit,
        strict=True,
    )
    c.check("末步轴力_N", last["force_n"], o["final_force_n"], residual_limit)
    top = o["curve"][-1 - p["increments_per_step"]]
    span = top["strain"] - last["strain"]
    if span < 1e-16:
        raise _Mismatch("卸载应变间隔无效")
    slope = (top["stress_pa"] - last["stress_pa"]) / span
    c.check("卸载斜率_Pa", p["young_pa"], slope, 0.01 * p["young_pa"])


def _compare_buckling(c: _Comparison, r: dict[str, Any], o: dict[str, Any]) -> None:
    c.relative("inertia_m4", r, o, 1e-8)
    p = r["input"]
    for i, (x, y) in enumerate(zip(r["positions_m"], o["positions_m"], strict=True)):
        c.check("positions_m", x, y, p["length_m"] * 1e-9, i)
    for i, (a, b) in enumerate(zip(r["curve"], o["curve"], strict=True)):
        for key in ("critical_load_n", "factor"):
            c.relative(key, a, b, 0.01 * a["mode"], i)
        c.check(
            "倍率换算_N",
            b["factor"] * p["reference_load_n"],
            b["critical_load_n"],
            1e-5 * a["critical_load_n"],
            i,
        )
        # 同一组采样位置，消除特征向量的任意幅值及整体反号。
        scale = max(map(abs, b["shape"]))
        if scale == 0:
            raise _Mismatch(f"第 {i + 1} 阶振型全零")
        shape = [x / scale for x in b["shape"]]
        ref = a["shape"]
        dot = math.sumprod(ref, shape)
        mac = dot**2 / (math.sumprod(ref, ref) * math.sumprod(shape, shape))
        c.check("振型相关度", 1, mac, 0.01, i)
        c.check("铰支端归一化横移", 0, max(abs(shape[0]), abs(shape[-1])), 1e-6, i)


def _last_converged(
    ref: dict[str, Any], observed: dict[str, Any]
) -> dict[str, int] | None:
    """仅定位连续完整且标记收敛的增量，不将部分曲线判为成功。"""
    rows = observed.get("curve")
    if type(rows) is not list or len(rows) > len(ref["curve"]):
        return None
    last = None
    for a, b in zip(ref["curve"], rows, strict=False):
        try:
            _check_structure(a, b, "增量")
        except ValueError:
            break
        if b["displacement_m"] != a["displacement_m"]:
            break
        last = {"step": a["step"], "increment": a["increment"]}
    return last


def verify(
    kind: str, params: dict[str, Any], observed: dict[str, Any]
) -> dict[str, Any]:
    """同结构读数逐点对照。无效参数或非法数值抛出 ValueError，缺失和偏差返回失败详情。"""
    ref = calculate(kind, params)
    compare = {
        "harmonic": _compare_harmonic,
        "transient": _compare_transient,
        "plastic": _compare_plastic,
        "buckling": _compare_buckling,
    }
    c = _Comparison()
    try:
        _check_structure(ref, observed, "读数")
        compare[kind](c, ref, observed)
    except _Mismatch as exc:
        message = str(exc)
        failure: dict[str, Any] = {
            "passed": False,
            "differences": [],
            "difference_count": 1,
            "reasons": [message],
            "reason": message,
        }
        if kind == "plastic" and message.startswith(("读数.converged", "读数.curve")):
            failure["last_converged"] = _last_converged(ref, observed)
        return failure
    differences = list(c.worst.values())
    reasons = [
        f"{LABELS.get(d['field'], d['field'])} 误差超限"
        for d in differences
        if not d["passed"]
    ]
    return {
        "passed": not reasons,
        "differences": differences,
        "difference_count": c.failed,
        "reasons": reasons,
        "reason": reasons[0] if reasons else "参考模型、采样及物理量核对通过",
    }
