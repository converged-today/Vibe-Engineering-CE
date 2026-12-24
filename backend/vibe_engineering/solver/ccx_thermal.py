"""AC-049–051，SI 等截面杆。只生成数值卡片，从 CalculiX 2.24 DAT 逐步回读。

外层核对执行身份、终态和原件摘要，T03 还须核对已完成的上游热运行。
传热使用常物性，求相对右端、初温或边界的温升，避免恒温时相减损失精度。
"""

import math
import re
from bisect import bisect_left
from collections.abc import Iterator
from io import BytesIO
from itertools import pairwise
from pathlib import Path
from statistics import fmean
from typing import Any

from . import archive_files, model_frd
from . import thermal_bench as bench
from .trial_models import digest

type Data = dict[str, Any]
type Lines = Iterator[str]
KINDS = frozenset({"steady_heat", "transient_heat", "thermal_stress"})
_TEMP = "temperatures"
_FLUX = "heat flux (elem, integ.pnt.,qx,qy,qz)"
_STRESS = "stresses (elem, integ.pnt.,sxx,syy,szz,sxy,sxz,syz)"
_VALUE = re.compile(r"-?[0-9]\.[0-9]{6}E[+-][0-9]{2}")


def _initial(p: Data) -> list[float]:
    n = p["elements"]
    return [
        p["amplitude_k"] * math.sin(math.pi * i / n) if 0 < i < n else 0.0
        for i in range(n + 1)
    ]


def _heat(p: Data, times: list[float]) -> list[str]:
    n = p.get("elements", 1 if times else 4)
    if 4 * (n + 1) * len(times) > 2_000_000:
        raise ValueError("温度场超过 200 万个节点采样，请减少单元或时间步数。")
    if any(math.isclose(a, b, rel_tol=1.1e-6) for a, b in pairwise(times)):
        raise ValueError("相邻增量时刻超出 DAT 可分辨精度，请调整尾步。")
    width = math.sqrt(p["area_m2"])
    base = p.get("right_k", p.get("initial_k", p.get("boundary_k")))
    lines = [
        f"** NT = T(K) - {base:.16g} K; SI; unlisted faces insulated",
        "*NODE,NSET=ALL",
    ]
    for i in range(n + 1):
        x = p["length_m"] * (i / n)
        for j, (y, z) in enumerate(((0, 0), (width, 0), (width, width), (0, width)), 1):
            lines.append(f"{4 * i + j},{x:.14g},{y:.14g},{z:.14g}")
    lines.append("*ELEMENT,TYPE=DC3D8,ELSET=ROD")
    for i in range(n):
        nodes = ",".join(str(4 * i + j) for j in range(1, 9))
        lines.append(f"{i + 1},{nodes}")
    # 绝热均温问题只有体热源和热容，不引入未指定的导热率。
    lines.extend(
        [
            "*SOLID SECTION,ELSET=ROD,MATERIAL=MAT",
            "*MATERIAL,NAME=MAT",
            "*CONDUCTIVITY",
            f"{p.get('conductivity_w_mk', 0):.14g}",
        ]
    )
    if times:
        lines.extend(
            [
                "*DENSITY",
                f"{p['density_kg_m3']:.14g}",
                "*SPECIFIC HEAT",
                f"{p['specific_heat_j_kgk']:.14g}",
                "*INITIAL CONDITIONS,TYPE=TEMPERATURE",
            ]
        )
        if p["mode"] == "adiabatic":
            lines.append("ALL,0")
            off = p["switch_off_s"]
            for duration, source in ((off, p["source_w_m3"]), (p["end_s"] - off, 0)):
                lines.extend(
                    [
                        "*STEP,INC=4097",
                        "*HEAT TRANSFER,DIRECT",
                        f"{p['step_s']:.14g},{duration:.14g}",
                        "*DFLUX",
                        f"ROD,BF,{source:.14g}",
                        "*NODE PRINT,NSET=ALL",
                        "NT",
                        "*END STEP",
                    ]
                )
            return lines
        for i, value in enumerate(_initial(p)):
            lines.extend(f"{4 * i + j},{value:.14g}" for j in range(1, 5))
        lines.extend(
            [
                "*STEP,INC=3201",
                "*HEAT TRANSFER,DIRECT",
                f"{times[1]:.14g},{times[-1]:.14g}",
            ]
        )
        delta = 0.0
    else:
        lines.extend(["*STEP", "*HEAT TRANSFER,STEADY STATE", "1,1"])
        delta = p["left_k"] - p["right_k"]
    lines.append("*BOUNDARY")
    for j in range(1, 5):
        lines.extend([f"{j},11,11,{delta:.14g}", f"{4 * n + j},11,11,0"])
    lines.append("*NODE PRINT,NSET=ALL")
    lines.extend(["NT"] if times else ["NT,RFL", "*EL PRINT,ELSET=ROD", "HFL"])
    return [*lines, "*END STEP"]


def _mapped(p: Data) -> tuple[list[float], list[float], list[list[int]]]:
    length, _, n, *_ = bench.stress_input(p)
    field = p["source"]["field"]
    xs, temps = field["x_m"], field["temperature_k"]
    grid = [length * (i / n) for i in range(n + 1)]
    values, indices = [], []
    for x in grid:
        j = max(1, bisect_left(xs, x))
        w = (x - xs[j - 1]) / (xs[j] - xs[j - 1])
        values.append(temps[j - 1] + w * (temps[j] - temps[j - 1]))
        indices.append([j - 1, j])
    return grid, values, indices


def _bar(p: Data) -> list[str]:
    grid, temps, _ = _mapped(p)
    if p["region"] != "bar":
        raise ValueError("仅支持同轴杆 bar 的温度场。")
    ref = p["reference_k"]
    count = len(grid)
    # 轴向杆取零泊松比，只约束横向刚体自由度，不加端部横向夹持。
    return [
        "** T3D2; SI; step 1 fixed-free; step 2 fixed-fixed",
        "*NODE,NSET=ALL",
        *(f"{i},{x:.14g},0,0" for i, x in enumerate(grid, 1)),
        "*ELEMENT,TYPE=T3D2,ELSET=ROD",
        *(f"{i},{i},{i + 1}" for i in range(1, count)),
        "*SOLID SECTION,ELSET=ROD,MATERIAL=MAT",
        f"{p['area_m2']:.14g}",
        "*MATERIAL,NAME=MAT",
        "*ELASTIC",
        f"{p['young_pa']:.14g},0",
        f"*EXPANSION,ZERO={ref:.14g}",
        f"{p['alpha_per_k']:.14g}",
        "*INITIAL CONDITIONS,TYPE=TEMPERATURE",
        f"ALL,{ref:.14g}",
        "*BOUNDARY",
        "1,1,1",
        "ALL,2,3",
        "*STEP",
        "*STATIC",
        "*TEMPERATURE",
        *(f"{i},{t:.14g}" for i, t in enumerate(temps, 1)),
        "*NODE PRINT,NSET=ALL",
        "U,RF,NT",
        "*EL PRINT,ELSET=ROD",
        "S",
        "*END STEP",
        "*STEP",
        "*STATIC",
        "*BOUNDARY",
        f"{count},1,1",
        "*END STEP",
    ]


def build(kind: str, p: Data) -> bytes:
    if type(p) is not dict:
        raise ValueError("传热参数须为对象。")
    if kind == "steady_heat":
        lines = _heat(bench.steady_input(p), [])
    elif kind == "transient_heat":
        lines = _heat(p, bench.transient_times(p))
    elif kind == "thermal_stress":
        lines = _bar(p)
    else:
        raise ValueError("不支持该热分析类型。")
    title = f"VE {bench.description(kind, p)['case']} {digest(p)[:48]}"
    return ("\n".join(["*HEADING", title, *lines]) + "\n").encode("ascii")


def _mesh(frd: bytes, deck: bytes) -> None:
    """FRD 保留网格。核对由同份输入生成的有序节点、单元和材料号。"""
    title = deck.splitlines()[1]
    header, _, mesh = frd.partition(b"    2C")
    if b"Version 2.24" not in header or b"1U" + title not in header:
        raise ValueError("FRD 版本或冻结参数摘要不符。")
    node_data, _, element_data = deck.partition(b"*NODE,NSET=ALL\n")[2].partition(
        b"*ELEMENT,"
    )
    nodes = node_data.splitlines()
    elements = element_data.partition(b"*SOLID SECTION")[0].splitlines()
    kind = 11 if b"T3D2" in elements[0] else 1
    points, _, cells = mesh.partition(b"    3C")
    rows = points.splitlines()
    if (
        len(rows) != len(nodes) + 2
        or rows[0].split() != [str(len(nodes)).encode(), b"1"]
        or rows[-1].strip() != b"-3"
    ):
        raise ValueError("FRD 节点清单不完整。")
    for i, node in enumerate(nodes, 1):
        xyz = map(float, node.split(b",")[1:])
        for x, expected in zip(model_frd.vector(rows[i], i), xyz, strict=True):
            if not math.isclose(x, expected, rel_tol=6e-6):
                raise ValueError("FRD 节点与网格坐标不符。")
    rows = cells.splitlines()
    count = len(elements) - 1
    if (
        len(rows) != 2 * count + 3
        or rows[0].split() != [str(count).encode(), b"1"]
        or rows[-2].strip() != b"-3"
        or rows[-1].strip() != b"9999"
    ):
        raise ValueError("FRD 单元清单不完整。")
    for i, element in enumerate(elements[1:], 1):
        conn = map(int, element.split(b",")[1:])
        if list(map(int, rows[2 * i - 1].split())) != [-1, i, kind, 0, 1] or list(
            map(int, rows[2 * i].split())
        ) != [-2, *conn]:
            raise ValueError("FRD 单元连接或材料不符。")


def _increment(lines: Lines, step: int, inc: int) -> None:
    if inc == 1 and next(lines).split() != [*"STEP", str(step)]:
        raise ValueError("DAT 分析步缺失或次序错误。")
    if next(lines).split() != ["INCREMENT", str(inc)]:
        raise ValueError("DAT 热分析增量缺失或重复。")


def _table(
    lines: Lines, key: str, time: float, count: int, cols: int = 1
) -> list[float]:
    """核对每个分量和编号，返回该表的第一分量。DC3D8 和 T3D2 均有八个积分点。"""
    cell = key in (_FLUX, _STRESS)
    name = "ROD" if cell else "ALL"
    header, _, stamp = next(lines).rpartition(" and time ")
    # CCX DAT 时间以七位有效数字输出。核对后由冻结的定步长网格恢复 SI 时标。
    if (
        header != f"{key} for set {name}"
        or not re.fullmatch(r"0\.[0-9]{7}E[+-][0-9]{2}", stamp.strip())
        or not math.isclose(float(stamp), time, rel_tol=5.1e-7)
    ):
        raise ValueError(f"DAT {key} 输出位置或时刻不符。")
    values = []
    for i in range(count * (8 if cell else 1)):
        row = next(lines).split()
        ids = [str(i // 8 + 1), str(i % 8 + 1)] if cell else [str(i + 1)]
        if row[:-cols] != ids or any(not _VALUE.fullmatch(x) for x in row[-cols:]):
            raise ValueError(f"DAT {key} 缺少节点或积分点，或列数错误。")
        values.append(float(row[-cols]))
    return values


def _temperatures(lines: Lines, n: int, time: float) -> list[float]:
    values = _table(lines, _TEMP, time, 4 * (n + 1))
    result = []
    for i in range(0, len(values), 4):
        face = values[i : i + 4]
        if max(face) - min(face) > 0.001:
            raise ValueError("同一截面温度不均，超出一维导热范围。")
        result.append(fmean(face))
    return result


def _steady(lines: Lines, p: Data) -> Data:
    _increment(lines, 1, 1)
    temp = [p["right_k"] + v for v in _temperatures(lines, 4, 1)]
    generation = _table(lines, "heat generation", 1, 20)
    flux = _table(lines, _FLUX, 1, 4, 3)
    # RFL 向内为正。两端独立积分，另用各单元积分点 HFL 核对截面传热率。
    left, right = -math.fsum(generation[:4]), -math.fsum(generation[-4:])
    if any(
        not math.isclose(q * p["area_m2"], right, rel_tol=5e-5, abs_tol=1e-8)
        for q in flux
    ):
        raise ValueError("积分点热流与端面总热流不一致。")
    return {
        "field": {
            "region": "bar",
            "axis": "+x",
            "unit": "K",
            "area_m2": p["area_m2"],
            "x_m": [p["length_m"] * (i / 4) for i in range(5)],
            "temperature_k": temp,
        },
        "gradient_k_m": (temp[-1] - temp[0]) / p["length_m"],
        "flux_x_w_m2": fmean(flux),
        "rate_x_w": right,
        "left_outward_w": left,
        "right_outward_w": right,
    }


def _transient(lines: Lines, p: Data) -> Data:
    times = bench.transient_times(p)
    capacity = p["density_kg_m3"] * p["specific_heat_j_kgk"]
    heat_capacity = capacity * p["area_m2"] * p["length_m"]
    if p["mode"] == "adiabatic":
        off = times.index(p["switch_off_s"])
        rises = [0.0]  # 输入中的均匀初温，DAT 从首个完成增量开始。
        for i, t in enumerate(times[1:], 1):
            _increment(lines, 1 if i <= off else 2, i if i <= off else i - off)
            rises.append(fmean(_temperatures(lines, 1, t)))
        return {
            "time_s": times,
            "temperature_k": [p["initial_k"] + v for v in rises],
            "energy_above_initial_j": [v * heat_capacity for v in rises],
            "source_w_m3": [p["source_w_m3"] if t < times[off] else 0 for t in times],
            "heating_slope_k_s": rises[off] / times[off],
        }
    n = p["elements"]
    base = p["boundary_k"]
    initial = _initial(p)
    samples, energy = [], []
    for i, t in enumerate(times):
        if i == 0:
            field = initial
        else:
            _increment(lines, 1, i)
            field = _temperatures(lines, n, t)
            if field[0] != 0 or field[-1] != 0:
                raise ValueError("两端恒温约束与冻结输入不符。")
        samples.append([base + field[j * n // 4] for j in (1, 2, 3)])
        # 两端温升为零，DC3D8 线性插值沿轴向精确积分。
        energy.append(heat_capacity * math.fsum(field) / n)
    quarter, center, three = zip(*samples, strict=True)
    threshold = base + p["amplitude_k"] / 2
    for i, (a, b) in enumerate(pairwise(center)):
        if a > threshold >= b:
            half = times[i] + (times[i + 1] - times[i]) * (a - threshold) / (a - b)
            break
    else:
        raise ValueError("中心温度未经过半衰点。")
    return {
        "time_s": times,
        "quarter_k": list(quarter),
        "center_k": list(center),
        "three_quarter_k": list(three),
        "energy_above_boundary_j": energy,
        "initial_field": {
            "x_m": [p["length_m"] * (i / n) for i in range(n + 1)],
            "temperature_k": [base + t for t in initial],
        },
        "half_life_s": half,
        "step_s": times[1],
        "diffusivity_m2_s": p["conductivity_w_mk"] / capacity,
        "tau_s": times[-1] / (2 * math.log(2)),
    }


def _stress(lines: Lines, p: Data) -> Data:
    grid, mapped, indices = _mapped(p)
    result: Data = {"x_m": grid, "source_indices": indices}
    for step, name in enumerate(("free", "fixed"), 1):
        _increment(lines, step, 1)
        u = _table(lines, "displacements (vx,vy,vz)", step, len(grid), 3)
        forces = _table(lines, "forces (fx,fy,fz)", step, len(grid), 3)
        temperatures = _table(lines, _TEMP, step, len(grid))
        stress = _table(lines, _STRESS, step, len(grid) - 1, 6)
        if any(
            not math.isclose(t, target, rel_tol=5.1e-7)
            for t, target in zip(temperatures, mapped, strict=True)
        ) or (step == 2 and temperatures != result["temperature_k"]):
            raise ValueError("结构节点温度与热场映射不一致。")
        result["temperature_k"] = temperatures
        if any(
            not math.isclose(s * p["area_m2"], forces[-1], rel_tol=1e-5, abs_tol=1e-6)
            for s in stress
        ):
            raise ValueError("积分点轴向应力与端部反力不一致。")
        result[name] = {
            "displacement_x_m": u,
            "stress_x_pa": fmean(stress),
            "left_reaction_n": forces[0],
            "right_reaction_n": forces[-1],
        }
    result["mean_rise_k"] = (
        fmean((a + b) / 2 for a, b in pairwise(result["temperature_k"]))
        - p["reference_k"]
    )
    return result


def read(kind: str, p: Data, run: Path) -> Data:
    expected = build(kind, p)
    if archive_files.read(run / "mod.inp", len(expected)) != expected:
        raise ValueError("温度场或求解输入与冻结原件不一致。")
    _mesh(archive_files.read(run / "mod.frd", 1024 * 1024), expected)
    reader = {
        "steady_heat": _steady,
        "transient_heat": _transient,
        "thermal_stress": _stress,
    }[kind]
    try:
        with BytesIO(archive_files.read(run / "mod.dat", 64 * 1024 * 1024)) as stream:
            lines = (line.strip().decode("ascii") for line in stream if line.strip())
            values = reader(lines, p)
            if next(lines, None) is not None:
                raise ValueError("DAT 含多余增量或未识别的输出。")
    except StopIteration as exc:
        raise ValueError("DAT 截断，未取得完整热分析结果。") from exc
    return {**bench.description(kind, p), **values}
