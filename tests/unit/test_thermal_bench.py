"""AC-048～051。仅测试解析参照和合成读数，不调用求解器。"""

import json
import math
from copy import deepcopy
from typing import Any

import pytest
from vibe_engineering.solver.thermal_bench import (
    LABELS,
    calculate,
    example,
    example_ch12,
    verify,
)

type Record = dict[str, Any]

KINDS = ("fatigue", "steady_heat", "transient_heat", "thermal_stress")


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("chapter", [10, 12])
def test_protocol(kind: str, chapter: int) -> None:
    factory = example if chapter == 10 else example_ch12
    p = factory(kind)
    assert set(p) <= LABELS.keys()
    result = calculate(kind, p)
    obs = json.loads(json.dumps(result, allow_nan=False))
    report = verify(kind, p, obs)
    assert report["passed"] and not report["reasons"]
    assert all(row["passed"] for row in report["differences"])
    json.dumps(report, allow_nan=False)
    assert p == factory(kind) == result["input"]
    assert obs == result
    obs["state"] = "partial"
    assert not verify(kind, p, obs)["passed"]
    obs = deepcopy(result)
    obs["input"].clear()
    assert not verify(kind, p, obs)["passed"]
    assert p == result["input"]
    del obs["state"]
    assert not verify(kind, p, obs)["passed"]
    with pytest.raises(ValueError, match="字段"):
        calculate(kind, dict(p, command="unsupported"))


def test_ac048_both_blocks_and_constant_amplitude() -> None:
    p = example("fatigue")
    r = calculate("fatigue", p)
    assert r["damage"] == pytest.approx(0.3)
    assert [row["damage"] for row in r["cycles"]] == [0.1, 0.2]
    assert r["life_cycles"] == pytest.approx(700000)
    p = example_ch12("fatigue")
    r = calculate("fatigue", p)
    assert r["damage"] == 0.5
    assert r["block_cycles"] == 230000
    assert r["life_blocks"] == 2 and r["life_cycles"] == 460000
    assert r["safety_factor"] == 1
    r["cycles"][0]["count"] += 1
    assert not verify("fatigue", p, r)["passed"]
    p["levels"].pop()
    r = calculate("fatigue", p)
    assert r["life_blocks"] == 5
    assert r["safety_factor"] == pytest.approx(2 ** math.log10(1e6 / 460000))
    p.update(levels=[[1e8 * math.sqrt(2), 1]], target_cycles=1)
    r = calculate("fatigue", p)
    assert r["life_cycles"] == pytest.approx(math.sqrt(1e11))
    assert "safety_factor" not in r and "超出" in r["safety_status"]


def _history(*stresses_mpa: float) -> Record:
    p = example("fatigue")
    del p["levels"]
    p["history"] = [[i, x * 1e6] for i, x in enumerate(stresses_mpa)]
    return p


def test_ac048_rainflow_closed_open_nested_and_flat() -> None:
    r = calculate("fatigue", _history(100, 0, -100, -100, 100))
    assert [point["time_s"] for point in r["turning_points"]] == [0, 2, 4]
    assert [row["count"] for row in r["cycles"]] == [0.5, 0.5]
    assert r["block_cycles"] == 1 and r["damage"] == 1e-6
    assert all(row["range_pa"] == 200e6 and row["mean_pa"] == 0 for row in r["cycles"])
    r = calculate("fatigue", _history(120, -80))
    assert r["block_cycles"] == 0.5 and r["damage"] == 5e-7
    assert r["cycles"][0]["mean_pa"] == 20e6
    r = calculate("fatigue", _history(-200, 100, -100, 200))
    assert [(row["amplitude_pa"], row["count"]) for row in r["cycles"]] == [
        (100e6, 1),
        (200e6, 0.5),
    ]
    assert r["damage"] == pytest.approx(6e-6)
    r = calculate("fatigue", _history(150, 150))
    assert r["damage"] == 0 and "life_cycles" not in r


@pytest.mark.parametrize(
    "patch",
    [
        {"sn_curve": []},
        {"sn_curve": [[100, 1000], [100, 10]]},
        {"sn_curve": [[100, 10], [200, 100]]},
        {"sn_revision": " "},
        {"levels": [[200e6, 0.1]]},
        {"levels": [[100e6, True]]},
        {"levels": [[100e6, 1]] * 129},
        {"mean_correction": "Goodman"},
        {"history": [[0, 10], [1, -10]]},
        {"target_cycles": 0},
    ],
)
def test_ac048_invalid(patch: Record) -> None:
    with pytest.raises(ValueError):
        calculate("fatigue", example("fatigue") | patch)


def test_ac048_missing_curve_domain_and_time() -> None:
    p = example("fatigue")
    del p["sn_curve"]
    with pytest.raises(ValueError, match="sn_curve"):
        calculate("fatigue", p)
    for amp in (99e6, 201e6):
        with pytest.raises(ValueError, match="超出 S-N"):
            calculate("fatigue", dict(example("fatigue"), levels=[[amp, 1]]))
    p = _history(100, -100)
    p["history"][1][0] = 0
    with pytest.raises(ValueError, match="严格递增"):
        calculate("fatigue", p)


def test_ac049_profiles_and_balance() -> None:
    p = example("steady_heat")
    r = calculate("steady_heat", p)
    assert r["field"]["temperature_k"] == [320, 315, 310, 305, 300]
    assert r["flux_x_w_m2"] == 2000
    assert (r["left_outward_w"], r["right_outward_w"]) == (-20, 20)
    rev = calculate("steady_heat", dict(p, left_k=300, right_k=320))
    assert rev["rate_x_w"] == -20
    p = example_ch12("steady_heat")
    r = calculate("steady_heat", p)
    assert r["field"]["temperature_k"] == [400, 375, 350, 325, 300]
    assert r["flux_x_w_m2"] == 20000 and r["rate_x_w"] == 200
    assert calculate("steady_heat", dict(p, area_m2=0.005))["rate_x_w"] == 100
    r["left_outward_w"] = -199.9
    assert verify("steady_heat", p, r)["passed"]
    r["right_outward_w"] = 200.15
    report = verify("steady_heat", p, r)
    assert not report["passed"] and "两端流出" in report["reason"]
    r = calculate("steady_heat", p)
    r["field"]["temperature_k"][2] += 0.11
    assert not verify("steady_heat", p, r)["passed"]


def test_ac050_adiabatic_exact_switch_slope_and_hold() -> None:
    p = dict(example("transient_heat"), step_s=3)
    r = calculate("transient_heat", p)
    assert r["time_s"] == [0, 3, 6, 9, 10, 13, 16, 19, 20]
    assert r["source_w_m3"] == [2e6] * 4 + [0] * 5
    assert r["temperature_k"] == [300, 306, 312, 318] + [320] * 5
    assert r["energy_above_initial_j"] == [0, 6000, 12000, 18000] + [20000] * 5
    assert r["heating_slope_k_s"] == 2
    r["energy_above_initial_j"][4] += 150
    r["energy_above_initial_j"][-1] -= 150
    assert not verify("transient_heat", p, r)["passed"]
    r = calculate("transient_heat", p)
    r["temperature_k"][3] += 0.1
    assert not verify("transient_heat", p, r)["passed"]
    r["time_s"].pop()
    assert not verify("transient_heat", p, r)["passed"]


@pytest.mark.parametrize(("elements", "steps"), [(40, 400), (80, 1600)])
def test_ac050_decay(elements: int, steps: int) -> None:
    p = dict(example_ch12("transient_heat"), elements=elements, steps_per_half=steps)
    r = calculate("transient_heat", p)
    assert r["diffusivity_m2_s"] == pytest.approx(1e-5)
    assert r["tau_s"] == pytest.approx(101.321184)
    assert r["half_life_s"] == pytest.approx(70.230493)
    assert len(r["time_s"]) == 2 * steps + 1
    assert r["center_k"][::steps] == [400, 350, 325]
    assert r["quarter_k"][steps] == pytest.approx(335.355339)
    assert r["initial_field"]["temperature_k"][elements // 2] == 400
    assert r["energy_above_boundary_j"][-1] == pytest.approx(50000 / math.pi)
    assert verify("transient_heat", p, r)["passed"]
    r["time_s"][steps // 2] += 0.001
    assert not verify("transient_heat", p, r)["passed"]


def test_ac050_verify_actual_half_crossing() -> None:
    p = dict(example_ch12("transient_heat"), amplitude_k=10)
    r = calculate("transient_heat", p)
    r["center_k"] = [v + 0.2 for v in r["center_k"]]
    report = verify("transient_heat", p, r)
    assert not report["passed"]
    assert [d["field"] for d in report["differences"] if not d["passed"]] == [
        "interpolated_half_s"
    ]


def test_ac051_uniform_and_t01_transfer() -> None:
    r = calculate("thermal_stress", example("thermal_stress"))
    assert r["free"]["displacement_x_m"][-1] == pytest.approx(24e-6)
    assert r["fixed"]["stress_x_pa"] == pytest.approx(-48e6)
    p = example_ch12("thermal_stress")
    assert (
        p["source"]["field"]
        == calculate("steady_heat", example_ch12("steady_heat"))["field"]
    )
    r = calculate("thermal_stress", p)
    assert r["mean_rise_k"] == pytest.approx(50)
    assert r["temperature_k"][::2] == [400, 375, 350, 325, 300]
    assert r["free"]["displacement_x_m"][::4] == pytest.approx([0, 45e-6, 60e-6])
    assert r["fixed"]["displacement_x_m"][::4] == pytest.approx([0, 15e-6, 0])
    assert r["fixed"]["stress_x_pa"] == pytest.approx(-120e6)
    assert r["fixed"]["left_reaction_n"] == pytest.approx(1.2e6)
    assert r["fixed"]["right_reaction_n"] == pytest.approx(-1.2e6)
    r["free"]["displacement_x_m"][4] = 15e-6
    assert not verify("thermal_stress", p, r)["passed"]
    r = calculate("thermal_stress", p)
    r["free"]["stress_x_pa"] = 120000
    assert not verify("thermal_stress", p, r)["passed"]
    p["source"]["field"]["temperature_k"].reverse()
    with pytest.raises(ValueError, match="错位"):
        calculate("thermal_stress", p)


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("region", "wrong"),
        ("axis", "-x"),
        ("unit", "℃"),
        ("area_m2", 0.2),
        ("x_m", [0, 0.025, 0.05, 0.075, 0.09999]),
        ("x_m", [0, 0.05, 0.05, 0.075, 0.1]),
        ("temperature_k", [400, 350, 300]),
        ("state", "partial"),
        ("run_id", "another"),
        ("time_s", 1),
    ],
)
def test_ac051_block_mapping(key: str, value: Any) -> None:
    p = example_ch12("thermal_stress")
    source = p["source"]
    (source if key in source else source["field"])[key] = value
    with pytest.raises(ValueError):
        calculate("thermal_stress", p)


@pytest.mark.parametrize(
    ("kind", "key", "bad"),
    [
        ("thermal_stress", "young_pa", 0),
        ("thermal_stress", "elements", 1024),
        ("thermal_stress", "run_id", ""),
        ("thermal_stress", "alpha_per_k", True),
        ("steady_heat", "area_m2", 1 << 2000),
        ("steady_heat", "conductivity_w_mk", math.inf),
        ("steady_heat", "left_k", math.nan),
        ("steady_heat", "length_m", "1"),
        ("transient_heat", "step_s", 1e-6),
        ("transient_heat", "switch_off_s", 20),
        ("transient_heat", "source_w_m3", -1),
        ("transient_heat", "density_kg_m3", 0),
    ],
)
def test_invalid_parameters(kind: str, key: str, bad: Any) -> None:
    with pytest.raises(ValueError):
        calculate(kind, example(kind) | {key: bad})


def test_reject_nonfinite_and_unknown_kind() -> None:
    with pytest.raises(ValueError):
        example("other")
    p = example("steady_heat")
    r = calculate("steady_heat", p)
    for bad in [True, math.nan, math.inf, 10**2000, "20"]:
        r["rate_x_w"] = bad
        with pytest.raises(ValueError, match="有限"):
            verify("steady_heat", p, r)


def test_ac050_unresolvable_temperature_increments() -> None:
    with pytest.raises(ValueError, match="精度"):
        calculate("transient_heat", dict(example("transient_heat"), source_w_m3=1e-8))
    with pytest.raises(ValueError, match="分辨"):
        calculate(
            "transient_heat", dict(example_ch12("transient_heat"), amplitude_k=1e-12)
        )


def test_ac051_irregular_source_mesh_integral_and_direction() -> None:
    p = example_ch12("thermal_stress")
    field = p["source"]["field"]
    field.update(x_m=[0, 0.037, 0.1], temperature_k=[400, 363.06, 300])
    r = calculate("thermal_stress", p)
    assert r["source_indices"][2] == [0, 1]
    assert r["source_indices"][3] == [1, 2]
    # 网格外断点多出的 0.06 K 形成三角形，积分平均贡献 0.03 K。
    assert r["mean_rise_k"] == pytest.approx(50.03)
    assert r["free"]["displacement_x_m"][-1] == pytest.approx(12e-6 * 0.1 * 50.03)
    p.update(left_k=300.05, right_k=300)
    field.update(temperature_k=[300, 300.025, 300.05])
    with pytest.raises(ValueError, match="错位"):
        calculate("thermal_stress", p)


def test_ac048_negative_half_cycle_damage_cannot_pass_by_absolute_limit() -> None:
    p = _history(-100, 100)
    r = calculate("fatigue", p)
    r["cycles"][0]["damage"] = -1e-7
    assert not verify("fatigue", p, r)["passed"]
