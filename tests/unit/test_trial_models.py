"""第 10、12 章 AC-044、049。独立合成模型与回读失败边界。"""

import math
from typing import Any

import pytest
from vibe_engineering.solver import structural_bench, thermal_bench
from vibe_engineering.solver import trial_models as models

type Data = dict[str, Any]


def _record(kind: str, params: Data) -> Data:
    frozen = models.prepare({"analysis": kind}, params, "0" * 64)
    raw = models.simulate(frozen)
    return {**frozen, "raw": raw, "output_sha256": models.digest(raw)}


def _repack(record: Data) -> Data:
    # 即使外层收到可校验的完整原件，提取器也必须逐项核对内容。
    return {**record, "output_sha256": models.digest(record["raw"])}


def test_simulation_does_not_read_benchmark_values(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fail(*args: Any) -> None:
        pytest.fail("模拟和预检不得读取参考曲线")

    for kind, module in (
        ("harmonic", structural_bench),
        ("steady_heat", thermal_bench),
    ):
        monkeypatch.setattr(module, "calculate", fail)
        assert _record(kind, module.example(kind))["raw"]["samples"]


def test_ac044_sweep_including_endpoints_and_interpolation() -> None:
    p = structural_bench.example("harmonic")
    p.update(excitation_hz=[2.5, 7.5, 30], excitation_n=[1, 2, 3])
    result = models.extract(_record("harmonic", p))
    rows = result["observed"]["curve"]
    assert result["comparison"]["passed"]
    assert [r["frequency_hz"] for r in rows] == [i * 2.5 for i in range(1, 13)]
    assert [r["force_n"] for r in rows[:3]] == [1, 1.5, 2]
    assert rows[-1]["force_n"] == 3
    with pytest.raises(ValueError, match="覆盖不足"):
        _record("harmonic", dict(p, excitation_hz=[2.5, 7.5, 29]))


def test_s03_complex_phase_at_resonance() -> None:
    p = structural_bench.example_ch12("harmonic")
    result = models.extract(_record("harmonic", p))
    rows = result["observed"]["curve"]
    assert result["comparison"]["passed"]
    assert [row["amplitude_m"] * 1000 for row in rows] == pytest.approx(
        [13.216372, 50, 3.304093], abs=1e-6
    )
    assert rows[1]["real_m"] == pytest.approx(0, abs=1e-12)
    assert rows[1]["imag_m"] == pytest.approx(-0.05)
    assert rows[1]["phase_deg"] == pytest.approx(-90)


def test_missing_or_changed_frequencies_never_get_filled() -> None:
    r = _record("harmonic", structural_bench.example("harmonic"))
    rows = r["raw"]["samples"]
    rows[1][0] = rows[0][0]
    with pytest.raises(ValueError, match="摘要"):
        models.extract(r)
    with pytest.raises(ValueError, match="第 2 个"):
        models.extract(_repack(r))
    rows.pop(1)
    with pytest.raises(ValueError, match="数量"):
        models.extract(_repack(r))


@pytest.mark.parametrize(
    ("patch", "rate"),
    [
        ({}, 20),
        ({"left_k": 300, "right_k": 320}, -20),
        ({"area_m2": 0.005}, 10),
        ({"right_k": 320}, 0),
    ],
)
def test_ac049_signed_flow_and_area(patch: Data, rate: float) -> None:
    p = thermal_bench.example("steady_heat") | patch
    result = models.extract(_record("steady_heat", p))
    assert result["comparison"]["passed"]
    obs = result["observed"]
    assert obs["left_outward_w"] == pytest.approx(-rate)
    assert obs["right_outward_w"] == pytest.approx(rate)
    assert obs["flux_x_w_m2"] == pytest.approx(rate / p["area_m2"])
    assert obs["field"]["temperature_k"][2] == pytest.approx(
        (p["left_k"] + p["right_k"]) / 2
    )


def test_t01_integration_and_reversed_flow_are_not_accepted() -> None:
    p = thermal_bench.example_ch12("steady_heat")
    r = _record("steady_heat", p)
    obs = models.extract(r)["observed"]
    assert obs["field"]["temperature_k"] == pytest.approx([400, 375, 350, 325, 300])
    assert obs["flux_x_w_m2"] == pytest.approx(20000)
    assert obs["rate_x_w"] == pytest.approx(200)
    r["raw"]["outward_w"] = [200, -200]
    comparison = models.extract(_repack(r))["comparison"]
    assert not comparison["passed"] and any(
        "outward_w" in m for m in comparison["reasons"]
    )
    r["raw"]["outward_w"] = [-199.8, 200.2]
    assert not models.extract(_repack(r))["comparison"]["passed"]


def test_thermal_units_raw_and_input_identity() -> None:
    r = _record("steady_heat", thermal_bench.example("steady_heat"))
    for key, value in (
        ("columns", ["m", "C"]),
        ("adapter", "other"),
        ("status", "incomplete"),
        ("samples", []),
        ("input_sha256", "x"),
        ("outward_w", [True, 0]),
        ("outward_w", [math.inf, 0]),
    ):
        with pytest.raises(ValueError):
            models.extract(_repack(dict(r, raw={**r["raw"], key: value})))
    r["params"]["values"]["area_m2"] *= 2
    with pytest.raises(ValueError, match="冻结输入"):
        models.extract(r)
