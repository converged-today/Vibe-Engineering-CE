"""AC-044/045 · CalculiX 2.24 集中质量与接地弹簧，SI，DAT 原始复响应及同步时程。"""

import math
import re
from bisect import bisect_left
from collections.abc import Iterator
from itertools import pairwise
from pathlib import Path
from typing import Any

from . import archive_files, structural_bench
from .trial_models import digest

type Data = dict[str, Any]
KINDS = frozenset({"harmonic", "transient"})


def _fmt(value: float) -> str:
    # CCX 的数值字段宽 20。保留完整的 S03 频率，超长科学计数法才缩短尾数。
    text = str(value)
    return text if len(text) <= 20 else format(value, ".14G")


def _loads(p: Data) -> Iterator[tuple[float, float]]:
    table, force = p["excitation_hz"], p["excitation_n"]
    for hz in p["frequencies_hz"]:
        j = max(1, bisect_left(table, hz))
        weight = (hz - table[j - 1]) / (table[j] - table[j - 1])
        yield hz, (1 - weight) * force[j - 1] + weight * force[j]


def _oscillator(node: int, group: str, mass: float, stiffness: float) -> str:
    return f"""*NODE,NSET={group}
{node},{node}.,0.,0.
*ELEMENT,TYPE=MASS,ELSET=M{node}
{2 * node - 1},{node}
*MASS,ELSET=M{node}
{_fmt(mass)}
*ELEMENT,TYPE=SPRING1,ELSET=K{node}
{2 * node},{node}
*SPRING,ELSET=K{node}
1
{_fmt(stiffness)}
*BOUNDARY
{node},2,3
"""


def build(kind: str, p: Data) -> bytes:
    if type(kind) is not str or kind not in KINDS:
        raise ValueError("仅支持谐响应和无阻尼瞬态振子。")
    p = structural_bench.validated_input(kind, p)
    m, k = p["mass_kg"], p["stiffness_n_m"]
    deck = f"*HEADING\nCE SDOF SI {digest(p)[:48]}\n" + _oscillator(1, "TIP", m, k)
    if kind == "transient":
        n = p["steps_per_period"]
        period = math.tau / math.sqrt(k / m)
        deck += f"""*INITIAL CONDITIONS,TYPE=DISPLACEMENT
1,1,{_fmt(p["initial_displacement_m"])}
*INITIAL CONDITIONS,TYPE=VELOCITY
1,1,{_fmt(p["initial_velocity_m_s"])}
*STEP,INC={2 * n}
*DYNAMIC,DIRECT,ALPHA=0.
{_fmt(period / n)},{_fmt(2 * period)}
*NODE PRINT,NSET=TIP,FREQUENCY=1
U,V
*END STEP
"""
    else:
        if math.isclose(k / m, 1.0, rel_tol=1e-12):
            raise ValueError("主振子与 CCX 的模态移位 1 rad/s 重合，无法分解。")
        if any(
            math.isclose(a, b, rel_tol=2e-12)
            for a, b in pairwise(p["frequencies_hz"])
        ):
            raise ValueError("相邻频点过近，超出 CCX 的 DAT 频率输出精度。")
        # ARPACK 要求提取阶数小于自由度数。辅助振子无载、完全解耦，
        # 角频率至少 10 rad/s 且不低于主振子的十倍，远离模态移位。
        deck += "** Unloaded, uncoupled auxiliary oscillator for ARPACK\n"
        deck += _oscillator(2, "AUX", m, max(100 * k, 100 * m))
        deck += "*STEP\n*FREQUENCY,STORAGE=YES\n1\n*END STEP\n"
        # 每个频率单独一步，避免区间扫频插入额外固有频点。质量比例阻尼 αm=c。
        for hz, force in _loads(p):
            deck += f"""*STEP
*STEADY STATE DYNAMICS
{_fmt(hz)},{_fmt(hz)},2,1.
*MODAL DAMPING,RAYLEIGH
,,{_fmt(p["damping_ns_m"] / m)},0.
*CLOAD
1,1,{_fmt(force)}
*NODE PRINT,NSET=TIP
U
*END STEP
"""
    return deck.upper().encode("ascii")


def _number(value: str) -> float:
    if not re.fullmatch(r"-?[0-9]\.[0-9]+E[+-][0-9]+", value):
        raise ValueError("动力学 DAT 数值格式无效。")
    result = float(value)
    if not -1e60 <= result <= 1e60:
        raise ValueError("动力学 DAT 数值超出支持范围。")
    return result


def _row(line: str) -> list[float]:
    label, *values = line.split()
    if label != "1":
        raise ValueError("动力学 DAT 的节点或阶次与输入不符。")
    return [_number(item) for item in values]


def _tip(header: str, line: str, field: str, sample: float) -> float:
    title, _, stamp = header.rpartition(" ")
    x, y, z = _row(line)
    # 节点表的时间或频率仅保留 7 位有效数字，按增量/步序号和列值同时核对。
    if (
        title != f"{field} (vx,vy,vz) for set TIP and time"
        or not math.isclose(_number(stamp), sample, rel_tol=5.1e-7)
        or y != 0
        or z != 0
    ):
        raise ValueError("动力学 DAT 的分量、选集或采样点与冻结输入不符。")
    return x


def _harmonic(p: Data, rows: list[str]) -> Data:
    m, k = p["mass_kg"], p["stiffness_n_m"]
    if (
        len(rows) != 19 + 9 * len(p["frequencies_hz"])
        or rows[1].replace(" ", "") != "EIGENVALUEOUTPUT"
        or rows[6].replace(" ", "") != "PARTICIPATIONFACTORS"
    ):
        raise ValueError("模态基或谐响应扫频输出不完整。")
    eigenvalue, omega, natural, imag = _row(rows[5])
    participation, *others = _row(rows[8])
    if (
        not math.isclose(eigenvalue, k / m, rel_tol=1e-6)
        or not math.isclose(omega, math.sqrt(k / m), rel_tol=1e-6)
        or not math.isclose(natural, omega / math.tau, rel_tol=2e-6)
        or imag != 0
        or not math.isclose(participation**2, m, rel_tol=2e-6)
        or len(others) != 5
        or any(others)
    ):
        raise ValueError("主振子固有频率或参与质量与冻结输入不符。")
    curve = []
    for i, (hz, force) in enumerate(_loads(p)):
        start = 19 + 9 * i
        step, freq, title, columns, factor, ur, xr, ui, xi = rows[start : start + 9]
        prefix, stamp, unit = freq.rsplit(" ", 2)
        mode_hz, qr, qi = _row(factor)
        real = _tip(ur, xr, "displacements", hz)
        imaginary = _tip(ui, xi, "displacements", hz)
        if (
            step != f"S T E P {i + 2}"
            or prefix.replace(" ", "") != "PARTICIPATIONFACTORSFORFREQUENCY"
            or unit != "(CYCLES/TIME)"
            or not math.isclose(_number(stamp), hz, rel_tol=1e-12)
            or title != "MODE NO FREQUENCY FACTOR"
            or columns != "(CYCLES/TIME) REAL IMAGINARY"
            or mode_hz != natural
            or not math.isclose(real, qr * participation / m, rel_tol=2e-6)
            or not math.isclose(imaginary, qi * participation / m, rel_tol=2e-6)
        ):
            raise ValueError(f"第 {i + 1} 个频点或实虚部与模态投影不符。")
        curve.append(
            {
                "frequency_hz": hz,
                "omega_rad_s": math.tau * hz,
                "force_n": force,
                "real_m": real,
                "imag_m": imaginary,
                "amplitude_m": math.hypot(real, imaginary),
                "phase_deg": math.degrees(math.atan2(imaginary, real)),
            }
        )
    peak = max(curve, key=lambda row: row["amplitude_m"])
    return {
        "curve": curve,
        "peak_m": peak["amplitude_m"],
        "peak_frequency_hz": peak["frequency_hz"],
    }


def _transient(p: Data, rows: list[str]) -> Data:
    m, k, n = p["mass_kg"], p["stiffness_n_m"], p["steps_per_period"]
    if len(rows) != 1 + 10 * n:
        raise ValueError("瞬态时程增量缺失或多余，不能补点。")
    omega = math.sqrt(k / m)
    period = math.tau / omega
    # CCX 从增量 1 开始打印。零时刻只来自核验过的 INP 初始条件。
    x = float(_fmt(p["initial_displacement_m"]))
    v = float(_fmt(p["initial_velocity_m_s"]))
    curve = []
    for i in range(2 * n + 1):
        time = period * i / n
        if i:
            start = 1 + 5 * (i - 1)
            increment, u_title, u, v_title, velocity = rows[start : start + 5]
            if increment != f"INCREMENT {i}":
                raise ValueError(f"第 {i} 个瞬态增量错位。")
            x = _tip(u_title, u, "displacements", time)
            v = _tip(v_title, velocity, "velocities", time)
        curve.append(
            {
                "time_s": time,
                "displacement_m": x,
                "velocity_m_s": v,
                "energy_j": (m * v * v + k * x * x) / 2,
            }
        )
    return {
        "curve": curve,
        "omega_rad_s": omega,
        "period_s": period,
        "dt_s": period / n,
        "peak_m": max(abs(row["displacement_m"]) for row in curve),
        "initial_energy_j": curve[0]["energy_j"],
    }


def read(kind: str, p: Data, run: Path) -> Data:
    deck = build(kind, p)
    if archive_files.read(run / "mod.inp", 128 * 1024) != deck:
        raise ValueError("动力学输入与冻结参数不符。")
    log = archive_files.read(run / "ccx.log", 8 * 1024 * 1024)
    # MASS 只提供惯性，弹性由 SPRING1 提供。保留原始日志，仅容许此固定提示。
    log = b" ".join(log.split()).replace(
        b"*WARNING in calinput: no elastic constants were assigned to material MASS "
        b"in a (thermo)mechanical calculation",
        b"",
    )
    if (
        b"CalculiX Version 2.24," not in log
        or b"Job finished" not in log
        or b"*ERROR" in log.upper()
        or b"*WARNING" in log.upper()
    ):
        raise ValueError("动力学求解未正常完成或有未处理的提示。")
    dat = archive_files.read(run / "mod.dat", 1024 * 1024).decode("ascii")
    rows = [" ".join(line.split()) for line in dat.splitlines() if line.strip()]
    if not rows or rows[0] != "S T E P 1":
        raise ValueError("缺少动力学求解的首个分析步。")
    p = structural_bench.validated_input(kind, p)
    values = _harmonic(p, rows) if kind == "harmonic" else _transient(p, rows)
    # MASS/SPRING1 的节点场由 DAT 打印，FRD 只核对本次输入标识与写入终态。
    frd = archive_files.read(run / "mod.frd", 64 * 1024)
    if (
        b"1U" + deck.splitlines()[1] not in frd
        or b"Version 2.24" not in frd
        or not frd.rstrip().endswith(b" 9999")
    ):
        raise ValueError("动力学 FRD 与本次输入或求解器版本不符。")
    return {
        "kind": kind,
        "revision": 1,
        "model": structural_bench.MODELS[kind],
        "input": p,
        "converged": True,
        **values,
    }
