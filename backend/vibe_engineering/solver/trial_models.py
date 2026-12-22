"""AC-044–051 本机小模型模拟。只产生独立的合成原始数据，永不登记工程结果。"""

import json
import math
from bisect import bisect_right
from hashlib import sha256
from typing import Any

from vibe_engineering.core.trial_kinds import NAMES
from vibe_engineering.solver import (
    structural_bench,
    structural_trials,
    thermal_bench,
    thermal_trials,
)

__all__ = ["ADAPTERS", "NAMES", "checked", "digest", "extract", "prepare", "simulate"]

type Data = dict[str, Any]
ADAPTERS = {
    **structural_trials.ADAPTERS,
    **thermal_trials.ADAPTERS,
    "harmonic": "sdof-real-pair-v1",
    "steady_heat": "bar-four-elements-v1",
}


def digest(value: object) -> str:
    payload = json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    )
    return sha256(payload.encode()).hexdigest()


def prepare(scope: Data, params: Data, binding: str) -> Data:
    """按分析白名单核对参数。只保留输入，解析参考仅在回读时用于比对。"""
    kind = scope["analysis"]
    if kind == "harmonic":
        values = structural_bench.harmonic_input(params)
    elif kind == "steady_heat":
        values = thermal_bench.steady_input(params)
    elif kind in structural_trials.ADAPTERS:
        values = structural_trials.prepare(kind, params)
    elif kind in thermal_trials.ADAPTERS:
        values = thermal_trials.prepare(kind, params)
    else:
        raise ValueError("不支持该分析类型。")
    deck = {
        "adapter": ADAPTERS[kind],
        "units": "SI",
        "binding_sha256": binding,
        "values": values,
    }
    return {"scope": scope, "params": deck, "input_sha256": digest([scope, deck])}


def checked(record: Data) -> Data:
    deck = record["params"]
    frozen = prepare(record["scope"], deck["values"], deck["binding_sha256"])
    if deck != frozen["params"] or record["input_sha256"] != frozen["input_sha256"]:
        raise ValueError("冻结输入与原工况不一致。")
    return dict(deck["values"])


def _sweep(p: Data) -> Data:
    # 以两个实自由度求同相、正交分量，保留原频率，不从参照表复制响应。
    freq, loads = p["excitation_hz"], p["excitation_n"]
    samples = []
    for hz in p["frequencies_hz"]:
        j = min(bisect_right(freq, hz), len(freq) - 1)
        weight = (hz - freq[j - 1]) / (freq[j] - freq[j - 1])
        force = math.fsum(((1 - weight) * loads[j - 1], weight * loads[j]))
        omega = math.tau * hz
        a = p["stiffness_n_m"] - p["mass_kg"] * omega**2
        b = p["damping_ns_m"] * omega
        scale = force / (a * a + b * b)
        samples.append([hz, force, a * scale, -b * scale])
    return {"columns": ["Hz", "N", "Re_m", "Im_m"], "samples": samples}


def _conduction(p: Data) -> Data:
    # 四个等长线单元。以左端为基准，消元求三个内部温升及两端反力热流。
    length, area = p["length_m"], p["area_m2"]
    conductance = p["conductivity_w_mk"] * area * 4 / length
    delta = p["right_k"] - p["left_k"]
    diag = [2.0] * 3
    for i in (1, 2):
        diag[i] -= 1 / diag[i - 1]
    rise = [0.0, 0.0, 0.0, 0.0, delta]
    for i in (3, 2, 1):
        rise[i] = rise[i + 1] / diag[i - 1]
    left = conductance * rise[1]
    right = conductance * (rise[3] - rise[4])
    return {
        "columns": ["m", "K"],
        "samples": [[length * i / 4, p["left_k"] + t] for i, t in enumerate(rise)],
        "outward_w": [left, right],
        "flux_x_w_m2": conductance * (rise[1] - rise[2]) / area,
    }


def simulate(frozen: Data) -> Data:
    p = checked(frozen)
    kind = frozen["scope"]["analysis"]
    if kind in structural_trials.ADAPTERS:
        raw = structural_trials.simulate(kind, p)
    elif kind in thermal_trials.ADAPTERS:
        raw = thermal_trials.simulate(kind, p)
    else:
        raw = _sweep(p) if kind == "harmonic" else _conduction(p)
    return {
        "adapter": frozen["params"]["adapter"],
        "status": "completed",
        "input_sha256": frozen["input_sha256"],
        **raw,
    }


def _numbers(row: Any, size: int) -> list[float]:
    if (
        not isinstance(row, list)
        or len(row) != size
        or not all(type(x) in (float, int) and -1e100 <= x <= 1e100 for x in row)
    ):
        raise ValueError("原始输出缺项或含无效数值。")
    return [float(x) for x in row]


def _response(p: Data, raw: Data) -> Data:
    samples = raw["samples"]
    if raw["columns"] != ["Hz", "N", "Re_m", "Im_m"] or len(samples) != len(
        p["frequencies_hz"]
    ):
        raise ValueError("扫频输出列或频点数量不完整。")
    curve = []
    for index, row in enumerate(samples):
        hz, load, real, imag = _numbers(row, 4)
        if hz != p["frequencies_hz"][index]:
            raise ValueError(f"第 {index + 1} 个扫频点与冻结输入不符。")
        curve.append(
            {
                "frequency_hz": hz,
                "omega_rad_s": math.tau * hz,
                "force_n": load,
                "real_m": real,
                "imag_m": imag,
                "amplitude_m": math.hypot(real, imag),
                "phase_deg": math.degrees(math.atan2(imag, real)),
            }
        )
    peak = max(curve, key=lambda r: r["amplitude_m"])
    return {
        "curve": curve,
        "peak_m": peak["amplitude_m"],
        "peak_frequency_hz": peak["frequency_hz"],
    }


def _field(p: Data, raw: Data) -> Data:
    if raw["columns"] != ["m", "K"] or len(raw["samples"]) != 5:
        raise ValueError("温度场须有两端和内部三个测点。")
    rows = [_numbers(row, 2) for row in raw["samples"]]
    x, temp = zip(*rows, strict=True)
    if any(pos != p["length_m"] * i / 4 for i, pos in enumerate(x)):
        raise ValueError("温度测点与冻结位置不一致。")
    left, right = _numbers(raw["outward_w"], 2)
    flux = _numbers([raw["flux_x_w_m2"]], 1)[0]
    return {
        "field": {
            "region": "bar",
            "axis": "+x",
            "unit": "K",
            "area_m2": p["area_m2"],
            "x_m": list(x),
            "temperature_k": list(temp),
        },
        "gradient_k_m": (temp[-1] - temp[0]) / p["length_m"],
        "flux_x_w_m2": flux,
        "rate_x_w": right,
        "left_outward_w": left,
        "right_outward_w": right,
    }


def extract(record: Data) -> Data:
    """对本次输出重新提取。禁止从参考值补读数，错点或损坏不返回曲线。"""
    p, raw = checked(record), record["raw"]
    kind = record["scope"]["analysis"]
    fields = {"adapter", "status", "input_sha256", "columns", "samples"}
    if kind == "steady_heat":
        fields.update(("outward_w", "flux_x_w_m2"))
    if (
        digest(raw) != record["output_sha256"]
        or not isinstance(raw, dict)
        or not fields.issubset(raw)
        or raw["status"] != "completed"
        or raw["input_sha256"] != record["input_sha256"]
        or raw["adapter"] != record["params"]["adapter"]
        or not isinstance(raw["samples"], list)
    ):
        raise ValueError("原始输出、适配器或输入摘要不符。")
    if kind in structural_trials.ADAPTERS:
        observed = structural_trials.extract(kind, p, raw)
        return {
            "observed": observed,
            "comparison": structural_bench.verify(kind, p, observed),
        }
    if kind in thermal_trials.ADAPTERS:
        observed = thermal_trials.extract(kind, p, raw)
        return {
            "observed": observed,
            "comparison": thermal_bench.verify(kind, p, observed),
        }
    if raw.keys() != fields:
        raise ValueError("原始输出含未知字段。")
    if kind == "harmonic":
        observed = _response(p, raw)
        observed["converged"] = True
        description, verify = structural_bench.MODELS[kind], structural_bench.verify
    else:
        observed = _field(p, raw)
        observed.update(case="T01", state=raw["status"])
        description, verify = thermal_bench.STEADY_MODEL, thermal_bench.verify
    observed.update(kind=kind, revision=1, model=description, input=p)
    return {"observed": observed, "comparison": verify(kind, p, observed)}
