"""AC-045 至 AC-047。本机小模型的数值模拟和原始数据读取，不生成工程运行。"""

import math
import re
from typing import Any

from vibe_engineering.solver import structural_bench as bench

type Data = dict[str, Any]
type Vector = list[float]
type Matrix = list[Vector]

ADAPTERS: dict[str, str] = {
    "transient": "sdof-rk4-v1",
    "plastic": "bar-return-map-v1",
    "buckling": "pinned-hermite-v1",
}

_COLUMNS = {
    "transient": ("time_s", "displacement_m", "velocity_m_s", "energy_j"),
    "plastic": (
        "step",
        "increment",
        "displacement_m",
        "stress_pa",
        "plastic_strain",
        "force_n",
        "residual_n",
        "converged",
    ),
    "buckling": ("mode", "factor", "shape", "scaled_rotation"),
}
_SOURCE = ("load_version", "prestress_version", "prestress_pa")


def prepare(kind: str, params: Data) -> Data:
    if type(kind) is not str or kind not in ADAPTERS:
        raise ValueError("不支持的结构模拟类型。")
    return bench.validated_input(kind, params)


def _vibrate(p: Data) -> Data:
    # 经典四阶 Runge–Kutta 稳定多项式作用于 (x,v)，二者在同一时刻输出。
    m, k, n = p["mass_kg"], p["stiffness_n_m"], p["steps_per_period"]
    x, v = p["initial_displacement_m"], p["initial_velocity_m_s"]
    period = math.tau / math.sqrt(k / m)
    dt = period / n
    q = (k / m) * dt**2
    if q >= 8:
        raise ValueError("时间步超出 RK4 的无阻尼振动稳定范围。")
    c, s = 1 - q / 2 + q * q / 24, dt * (1 - q / 6)
    rows = []
    for i in range(2 * n + 1):
        rows.append([period * i / n, x, v, (m * v * v + k * x * x) / 2])
        x, v = c * x + s * v, c * v - (k / m) * s * x
    return {"samples": rows}


def _load(p: Data) -> Data:
    # 一维位移控制。上一步应力作弹性预测，屈服时一致性条件给出塑性乘子。
    length, area = p["length_m"], p["area_m2"]
    young, limit = p["young_pa"], p["yield_pa"]
    previous = stress = plastic = 0.0
    rows = []
    for step, increment, u in bench.plastic_steps(p):
        trial = stress + young * ((u - previous) / length)
        if abs(trial) > limit:
            stress = math.copysign(limit, trial)
            plastic += (trial - stress) / young
        else:
            stress = trial
        force = area * stress
        residual = abs(young * (u / length - plastic) - stress) * area
        converged = residual < 0.001 * area * limit
        rows.append([step, increment, u, stress, plastic, force, residual, converged])
        if not converged:
            break
        previous = u
    return {"samples": rows}


# 三次 Hermite 梁的局部自由度为 [横移, h*转角]。两端横移消元，保留转角。
# 分别提取 EI/h³ 和 P/(30h) 后的弯曲刚度、初应力几何刚度。
_BEND = ((12, 6, -12, 6), (6, 4, -6, 2), (-12, -6, 12, -6), (6, 2, -6, 4))
_GEOM = ((36, 3, -36, 3), (3, 4, -3, -1), (-36, -3, 36, -3), (3, -1, -3, 4))


def _assemble(n: int, local: tuple[tuple[int, ...], ...]) -> Matrix:
    # 半带宽为 3。两个受约束的横移保留为单位对角占位，不参与迭代。
    a = [[0.0] * 7 for _ in range(2 * n + 2)]
    pinned = (0, 2 * n)
    for base in range(0, 2 * n, 2):
        for i, row in enumerate(local):
            if base + i not in pinned:
                for j, value in enumerate(row):
                    if base + j not in pinned:
                        a[base + i][3 + j - i] += value
    if local is _BEND:
        for i in pinned:
            a[i][3] = 1.0
    return a


def _multiply(a: Matrix, x: Vector) -> Vector:
    pad = [0.0] * 3 + x + [0.0] * 3
    return [math.sumprod(row, pad[i : i + 7]) for i, row in enumerate(a)]


def _factor(a: Matrix) -> Matrix:
    """带状 Cholesky 分解。第 i 行第 d 项存放 L(i,i-d)。"""
    lower = [[0.0] * 4 for _ in a]
    for i, row in enumerate(a):
        start = max(0, i - 3)
        for j in range(start, i + 1):
            value = row[3 + j - i] - sum(
                lower[i][i - k] * lower[j][j - k] for k in range(start, j)
            )
            lower[i][i - j] = math.sqrt(value) if i == j else value / lower[j][0]
    return lower


def _solve(lower: Matrix, b: Vector) -> Vector:
    x = b.copy()
    for i, row in enumerate(lower):
        x[i] = (x[i] - sum(row[i - j] * x[j] for j in range(max(i - 3, 0), i))) / row[0]
    for i in reversed(range(len(x))):
        x[i] = (
            x[i] - sum(lower[j][j - i] * x[j] for j in range(i + 1, min(i + 4, len(x))))
        ) / lower[i][0]
    return x


def _mode(lower: Matrix, geom: Matrix, mode: int) -> Vector:
    # 均匀铰支柱的前两阶分别为对称和反对称。对称子空间内作逆迭代，
    # 用投影抑制舍入误差引入的另一阶分量，不用解析正弦振型初始化。
    n = len(lower) // 2 - 1
    sign = 1 if mode == 1 else -1
    x = [0.0] * len(lower)
    x[2 * (n // 4)] = 1
    x[2 * (n - n // 4)] = sign
    for _ in range(60):
        z = _solve(lower, _multiply(geom, x))
        for i in range(0, n + 1, 2):
            j = 2 * n - i
            u, r = z[i] + sign * z[j], z[i + 1] - sign * z[j + 1]
            z[i], z[j] = u, sign * u
            z[i + 1], z[j + 1] = r, -sign * r
        scale = max(map(abs, z[::2]))
        y = [v / scale for v in z]
        if max(abs(a - b) for a, b in zip(x, y, strict=True)) < 1e-11:
            return y
        x = y
    raise ValueError(f"第 {mode} 阶梁屈曲反迭代未收敛。")


def _buckle(p: Data) -> Data:
    n, length = p["elements"], p["length_m"]
    bend, geom = _assemble(n, _BEND), _assemble(n, _GEOM)
    lower = _factor(bend)
    ei = p["young_pa"] * p["side_m"] ** 4 / 12
    compression = -p["prestress_pa"] * p["side_m"] ** 2
    rows = []
    for i in (1, 2):
        x = _mode(lower, geom, i)
        ratio = math.sumprod(x, _multiply(bend, x)) / math.sumprod(
            x, _multiply(geom, x)
        )
        factor = ratio * 30 * ei / ((length / n) ** 2 * compression)
        rows.append([i, factor, x[::2], x[1::2]])
    return {
        "samples": rows,
        "positions_m": [length * i / n for i in range(n + 1)],
        **{k: p[k] for k in _SOURCE},
    }


def simulate(kind: str, p: Data) -> Data:
    p = prepare(kind, p)
    solve = {"transient": _vibrate, "plastic": _load, "buckling": _buckle}
    return {"columns": list(_COLUMNS[kind]), **solve[kind](p)}


def _number(x: Any) -> float:
    if type(x) not in (int, float) or not -1e60 <= x <= 1e60:
        raise ValueError("原始输出含无效数值。")
    return float(x)


def _row(value: Any, size: int) -> list[Any]:
    if type(value) is not list or len(value) != size:
        raise ValueError(f"原始输出应有 {size} 项，不能补齐缺失项。")
    return value


def _history(p: Data, raw: Data) -> Data:
    m, k, n = p["mass_kg"], p["stiffness_n_m"], p["steps_per_period"]
    omega = math.sqrt(k / m)
    period = math.tau / omega
    curve: list[Data] = []
    for i, row in enumerate(_row(raw["samples"], 2 * n + 1)):
        t, x, v, energy = map(_number, _row(row, 4))
        if t != period * i / n:
            raise ValueError(f"第 {i} 个时间步缺失或与冻结时间不一致。")
        if not i and (
            x != p["initial_displacement_m"] or v != p["initial_velocity_m_s"]
        ):
            raise ValueError("初始位移或速度不匹配。")
        if not math.isclose((m * v * v + k * x * x) / 2, energy, rel_tol=1e-12):
            raise ValueError(f"第 {i} 个时间步的位移、速度与机械能不一致。")
        if i:
            x0, v0 = curve[-1]["displacement_m"], curve[-1]["velocity_m_s"]
            phase = math.atan2(omega * (x * v0 - v * x0), omega**2 * x * x0 + v * v0)
            if not math.isclose(phase, math.tau / n, rel_tol=1e-3):
                raise ValueError(f"第 {i} 个时间步的相位变化与时间步长不一致。")
        curve.append(
            {"time_s": t, "displacement_m": x, "velocity_m_s": v, "energy_j": energy}
        )
    return {
        "curve": curve,
        "period_s": curve[n]["time_s"],
        "dt_s": curve[1]["time_s"],
        "omega_rad_s": math.tau / curve[n]["time_s"],
        "peak_m": max(abs(r["displacement_m"]) for r in curve),
        "initial_energy_j": curve[0]["energy_j"],
    }


def _increments(p: Data, raw: Data) -> Data:
    length, area, young, limit = (
        p["length_m"],
        p["area_m2"],
        p["young_pa"],
        p["yield_pa"],
    )
    rows = raw["samples"]
    curve = []
    last = "无"
    for i, (step, inc, u) in enumerate(bench.plastic_steps(p)):
        if i >= len(rows):
            raise ValueError(f"缺少加载增量，最后收敛增量为 {last}。")
        line = _row(rows[i], 8)
        if (
            type(line[0]) is not int
            or type(line[1]) is not int
            or line[:2] != [step, inc]
        ):
            raise ValueError(f"加载增量错位，预期 {step}/{inc}。")
        if line[7] is not True:
            raise ValueError(f"加载步 {step}/{inc} 未收敛，最后收敛增量为 {last}。")
        value, stress, plastic, force, residual = map(_number, line[2:7])
        strain = value / length
        if (
            value != u
            or abs(stress) > limit
            or force != stress * area
            or not 0 <= residual < 0.001 * area * limit
            or residual != abs(young * (strain - plastic) - stress) * area
        ):
            raise ValueError(f"加载步 {step}/{inc} 位移、应力或残差不一致。")
        curve.append(
            {
                "step": step,
                "increment": inc,
                "displacement_m": value,
                "strain": strain,
                "stress_pa": stress,
                "plastic_strain": plastic,
                "force_n": force,
                "residual_n": residual,
                "converged": True,
            }
        )
        last = f"{step}/{inc}"
    if len(rows) != len(curve):
        raise ValueError("存在多余的加载增量。")
    top = curve[-1 - p["increments_per_step"]]
    end = curve[-1]
    turning = next(r for r in curve if r["displacement_m"] == limit / young * length)
    return {
        "curve": curve,
        "yield_displacement_m": turning["displacement_m"],
        "peak_force_n": max(r["force_n"] for r in curve),
        "permanent_extension_m": end["plastic_strain"] * length,
        "unloading_modulus_pa": (top["stress_pa"] - end["stress_pa"])
        / (top["strain"] - end["strain"]),
        "final_force_n": end["force_n"],
    }


def _modes(p: Data, raw: Data) -> Data:
    n, length, load = p["elements"], p["length_m"], p["reference_load_n"]
    if any(type(raw[k]) is not type(p[k]) or raw[k] != p[k] for k in _SOURCE):
        raise ValueError("预应力与参考载荷的版本或来源不一致。")
    positions = list(map(_number, _row(raw["positions_m"], n + 1)))
    if any(x != length * i / n for i, x in enumerate(positions)):
        raise ValueError("梁节点位置与冻结网格不符。")
    bend, geom = _assemble(n, _BEND), _assemble(n, _GEOM)
    inertia = p["side_m"] ** 4 / 12
    curve = []
    for i, row in enumerate(_row(raw["samples"], 2), 1):
        mode, multiple, displacement, rotation = _row(row, 4)
        factor = _number(multiple)
        shape = list(map(_number, _row(displacement, n + 1)))
        slopes = list(map(_number, _row(rotation, n + 1)))
        if (
            type(mode) is not int
            or mode != i
            or factor <= 0
            or shape[0] != 0
            or shape[-1] != 0
            or max(map(abs, shape)) != 1
        ):
            raise ValueError("梁屈曲阶次、倍率或铰支振型不符。")
        x = [a for pair in zip(shape, slopes, strict=True) for a in pair]
        critical = factor * load
        ratio = critical * (length / n) ** 2 / (30 * p["young_pa"] * inertia)
        elastic = _multiply(bend, x)
        geometric = _multiply(geom, x)
        if any(
            not math.isclose(a, ratio * b, rel_tol=1e-6, abs_tol=1e-11)
            for a, b in zip(elastic, geometric, strict=True)
        ):
            raise ValueError(f"第 {i} 阶梁屈曲因子与振型不平衡。")
        curve.append(
            {"mode": i, "factor": factor, "critical_load_n": critical, "shape": shape}
        )
    if curve[1]["factor"] <= curve[0]["factor"]:
        raise ValueError("梁屈曲阶次不递增。")
    return {"curve": curve, "inertia_m4": inertia, "positions_m": positions}


def extract(kind: str, p: Data, raw: Data) -> Data:
    p = prepare(kind, p)
    fields = {"adapter", "status", "input_sha256", "columns", "samples"}
    if kind == "buckling":
        fields.update(("positions_m", *_SOURCE))
    if (
        type(raw) is not dict
        or raw.keys() != fields
        or raw["adapter"] != ADAPTERS[kind]
        or raw["status"] != "completed"
        or type(raw["input_sha256"]) is not str
        or not re.fullmatch("[a-f0-9]{64}", raw["input_sha256"])
        or raw["columns"] != list(_COLUMNS[kind])
        or type(raw["samples"]) is not list
    ):
        raise ValueError("原始输出、适配器或输入摘要不符。")
    read = {"transient": _history, "plastic": _increments, "buckling": _modes}
    return {
        "kind": kind,
        "revision": 1,
        "model": bench.MODELS[kind],
        "input": p,
        "converged": True,
        **read[kind](p, raw),
    }
