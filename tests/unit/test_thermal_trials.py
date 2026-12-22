"""AC-048、050、051。只使用第 10、12 章 SI 小模型和内存中的合成原件。"""

import json
import math
from copy import deepcopy
from typing import Any
from unittest.mock import patch

import pytest
from vibe_engineering.solver import thermal_bench as bench
from vibe_engineering.solver import thermal_trials as trials

type Data = dict[str, Any]


def _simulate(kind: str, p: Data) -> Data:
    raw = trials.simulate(kind, p)
    assert not raw.keys() & {
        "input_sha256",
        "status",
        "adapter",
        "observed",
        "comparison",
    }
    raw.update(input_sha256="a" * 64, status="completed", adapter=trials.ADAPTERS[kind])
    return dict(json.loads(json.dumps(raw, allow_nan=False)))


def _checked(kind: str, p: Data) -> Data:
    result = trials.extract(kind, p, _simulate(kind, p))
    report = bench.verify(kind, p, result)
    assert report["passed"], report["reasons"]
    return result


@pytest.mark.parametrize("kind", trials.ADAPTERS)
@pytest.mark.parametrize("chapter", [10, 12])
def test_independent_simulation_and_strict_rows(kind: str, chapter: int) -> None:
    factory = bench.example_ch12 if chapter == 12 else bench.example
    p = factory(kind)
    expected = bench.calculate(kind, p)
    with patch.object(bench, "calculate", side_effect=AssertionError):
        prepared = trials.prepare(kind, p)
        assert prepared == expected["input"] and prepared is not p
        raw = _simulate(kind, prepared)
        observed = trials.extract(kind, p, raw)
    assert observed.keys() == expected.keys()
    assert bench.verify(kind, p, observed)["passed"]
    assert p == prepared == factory(kind)
    for wrong in (
        {"samples": raw["samples"][:-1]},
        {"columns": raw["columns"][::-1]},
        {"status": "running"},
        {"input_sha256": ""},
        {"adapter": "other"},
        {"extra": True},
    ):
        with pytest.raises(ValueError):
            trials.extract(kind, p, raw | wrong)
    for value in (math.nan, True, "0", math.inf):
        bad = deepcopy(raw)
        bad["samples"][0][-1] = value
        with pytest.raises(ValueError):
            trials.extract(kind, p, bad)
    with pytest.raises(ValueError):
        trials.prepare(kind, p | {"command": "unsupported"})


def test_fatigue_levels_log_interpolation_and_no_extrapolation() -> None:
    p = bench.example("fatigue")
    result = _checked("fatigue", p)
    assert result["damage"] == pytest.approx(0.3)
    assert [r["damage"] for r in result["cycles"]] == pytest.approx([0.1, 0.2])
    assert result["life_cycles"] == pytest.approx(700000)
    ch12 = bench.example_ch12("fatigue")
    assert _checked("fatigue", ch12)["life_cycles"] == 460000
    ch12["levels"].pop()
    assert _checked("fatigue", ch12)["life_blocks"] == 5
    interpolated = _checked(
        "fatigue", p | {"levels": [[math.sqrt(2) * 1e8, 1]], "target_cycles": 1}
    )
    assert interpolated["life_cycles"] == pytest.approx(math.sqrt(1e11))
    assert "safety_factor" not in interpolated
    for wrong in (
        p | {"levels": [[2.1e8, 1]]},
        p | {"mean_correction": "unknown"},
        p | {"sn_curve": []},
    ):
        with pytest.raises(ValueError):
            trials.prepare("fatigue", wrong)
    del p["sn_curve"]
    with pytest.raises(ValueError, match="sn_curve"):
        trials.prepare("fatigue", p)


def test_fatigue_signed_history_and_zero_damage() -> None:
    p = bench.example("fatigue")
    del p["levels"]
    p["history"] = [[0, 1e8], [1, 0], [2, -1e8], [3, -1e8], [4, 1e8]]
    result = _checked("fatigue", p)
    assert [r["time_s"] for r in result["turning_points"]] == [0, 2, 4]
    assert [r["count"] for r in result["cycles"]] == [0.5, 0.5]
    assert result["damage"] == pytest.approx(1e-6)
    raw = _simulate("fatigue", p)
    raw["turns"][1][0] = 3
    with pytest.raises(ValueError, match="转折点"):
        trials.extract("fatigue", p, raw)
    p["history"] = [[0, -2e8], [1, 1e8], [2, -1e8], [3, 2e8]]
    nested = _checked("fatigue", p)
    assert [r["count"] for r in nested["cycles"]] == [1, 0.5]
    raw = _simulate("fatigue", p)
    raw["samples"][1][2] = 1
    with pytest.raises(ValueError, match="循环"):
        trials.extract("fatigue", p, raw)
    p["history"] = [[0, 1.5e8], [1, 1.5e8]]
    flat = _checked("fatigue", p)
    assert flat["damage"] == 0 and not flat["cycles"]
    assert not flat.keys() & {"life_blocks", "life_cycles", "safety_factor"}


def test_piecewise_heat_exact_switch_and_measured_drift() -> None:
    p = bench.example("transient_heat") | {"step_s": 3}
    result = _checked("transient_heat", p)
    assert result["time_s"] == [0, 3, 6, 9, 10, 13, 16, 19, 20]
    assert result["source_w_m3"] == [2e6] * 4 + [0] * 5
    assert result["temperature_k"] == pytest.approx([300, 306, 312, 318] + [320] * 5)
    assert result["energy_above_initial_j"] == pytest.approx(
        [0, 6000, 12000, 18000] + [20000] * 5
    )
    raw = _simulate("transient_heat", p)
    raw["samples"][-1][3] += 300
    # 注入读数偏差时，保留实际原值给独立比对；不得从参考结果补齐。
    observed = trials.extract("transient_heat", p, raw)
    assert observed["energy_above_initial_j"][-1] == raw["samples"][-1][3]
    assert not bench.verify("transient_heat", p, observed)["passed"]
    raw["samples"][4][1] = 2e6
    with pytest.raises(ValueError, match="热源"):
        trials.extract("transient_heat", p, raw)


def test_sine_decay_two_meshes_and_sampling() -> None:
    p = bench.example_ch12("transient_heat")
    errors = []
    for n, steps in ((40, 400), (80, 1600)):
        p.update(elements=n, steps_per_half=steps)
        result = _checked("transient_heat", p)
        assert result["center_k"][::steps] == pytest.approx([400, 350, 325], abs=0.3)
        assert result["quarter_k"][steps] == pytest.approx(335.355339, abs=0.3)
        assert result["half_life_s"] == pytest.approx(70.230493, rel=0.01)
        assert result["energy_above_boundary_j"][-1] == pytest.approx(
            50000 / math.pi, rel=0.01
        )
        errors.append(abs(result["center_k"][steps] - 350))
    assert 0 < errors[1] < errors[0]
    raw = _simulate("transient_heat", p)
    assert len(json.dumps(raw).encode()) < 1024 * 1024
    with pytest.raises(ValueError):
        trials.extract("transient_heat", p, raw | {"initial": raw["initial"][:-1]})
    raw["samples"][123][0] = raw["samples"][122][0]
    with pytest.raises(ValueError, match="时刻"):
        trials.extract("transient_heat", p, raw)


def test_axial_compatibility_and_temperature_mapping() -> None:
    uniform = _checked("thermal_stress", bench.example("thermal_stress"))
    assert uniform["free"]["displacement_x_m"][-1] == pytest.approx(24e-6)
    assert uniform["fixed"]["stress_x_pa"] == pytest.approx(-48e6)
    p = bench.example_ch12("thermal_stress") | {"elements": 12}
    field = p["source"]["field"]
    r = _checked("thermal_stress", p)
    assert r["temperature_k"][::3] == pytest.approx([400, 375, 350, 325, 300])
    assert r["fixed"]["displacement_x_m"][6] == pytest.approx(15e-6)
    assert r["fixed"]["stress_x_pa"] == pytest.approx(-120e6)
    assert r["fixed"]["left_reaction_n"] == pytest.approx(1.2e6)
    assert r["fixed"]["right_reaction_n"] == pytest.approx(-1.2e6)
    # 热节点并非结构节点，额外断点的温度扰动也必须参与积分。
    field["x_m"].insert(1, 0.012)
    field["temperature_k"].insert(1, 388.05)
    r = _checked("thermal_stress", p)
    assert r["mean_rise_k"] == pytest.approx(50 + 0.05 * 0.025 / (2 * 0.1))
    raw = _simulate("thermal_stress", p)
    raw["samples"][1][2] = 1
    with pytest.raises(ValueError, match="插值"):
        trials.extract("thermal_stress", p, raw)
    for wrong in (
        {"run_id": "foreign"},
        {"time_s": 2},
        {"state": "partial"},
        {"field": field | {"region": "other"}},
        {"field": field | {"unit": "degC"}},
    ):
        with pytest.raises(ValueError):
            trials.prepare("thermal_stress", p | {"source": p["source"] | wrong})
