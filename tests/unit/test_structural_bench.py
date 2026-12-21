"""AC-044～047，解析基准与合成读数。无外部求解或运行凭证。"""

import json
import math
from typing import Any

import pytest
from vibe_engineering.solver.structural_bench import (
    LABELS,
    calculate,
    example,
    example_ch12,
    verify,
)

KINDS = ("harmonic", "transient", "plastic", "buckling")


@pytest.mark.parametrize("kind", KINDS)
def test_contract_and_isolation(kind: str) -> None:
    p = example(kind)
    r = calculate(kind, p)
    assert set(p) | set(r) | set(r["curve"][0]) <= LABELS.keys()
    assert r["input"] == p == example(kind)
    synthetic = json.loads(json.dumps(r, allow_nan=False))
    result = verify(kind, p, synthetic)
    assert result["passed"] and result["differences"] and not result["reasons"]
    assert r == synthetic
    json.dumps(result, allow_nan=False)
    for key, value in p.items():
        if isinstance(value, list):
            value.clear()
        else:
            p[key] = None
    assert r["input"] == example(kind)
    assert r == calculate(kind, example(kind))


@pytest.mark.parametrize("kind", KINDS)
def test_incomplete_or_foreign_observations(kind: str) -> None:
    p = example(kind)
    r = calculate(kind, p)
    changes: tuple[dict[str, Any], ...] = (
        {"kind": "other"},
        {"revision": 2},
        {"converged": False},
        {"converged": 1},
        {"model": "错误边界"},
        {"units": "mm"},
        {"input": {}},
        {"curve": r["curve"][:-1]},
    )
    for change in changes:
        result = verify(kind, p, r | change)
        assert not result["passed"] and result["reasons"]
    del r["curve"][0][next(iter(r["curve"][0]))]
    assert not verify(kind, p, r)["passed"]


@pytest.mark.parametrize("kind", KINDS)
def test_strict_schema(kind: str) -> None:
    p = example(kind)
    with pytest.raises(ValueError, match="不支持"):
        calculate(kind, p | {"command": "extra"})
    for key in p:
        with pytest.raises(ValueError, match="缺少"):
            calculate(kind, {k: v for k, v in p.items() if k != key})
        for bad in (
            0.5 if isinstance(p[key], int) else None,
            True,
            "1",
            math.inf,
            math.nan,
            10**500,
        ):
            with pytest.raises(ValueError):
                calculate(kind, p | {key: bad})


@pytest.mark.parametrize(
    ("kind", "field", "bad"),
    [
        ("harmonic", "frequencies_hz", [1, 1]),
        ("harmonic", "frequencies_hz", [1, math.nan]),
        ("harmonic", "excitation_n", [1, 2, 3]),
        ("harmonic", "excitation_hz", [1, 0]),
        ("harmonic", "frequencies_hz", list(range(1, 514))),
        ("transient", "steps_per_period", 1001),
        ("transient", "initial_displacement_m", 0),
        ("plastic", "increments_per_step", 257),
        ("plastic", "displacements_m", [1e-310, 0.002, 0.001]),
        ("plastic", "displacements_m", [0.001, 0.002, math.nextafter(0.002, 0)]),
        ("plastic", "displacements_m", [0.001, 0.0011, 0.0]),
        ("plastic", "displacements_m", [0.001, 0.002, -0.001]),
        ("buckling", "elements", 257),
        ("buckling", "prestress_pa", 2.5e6),
        ("buckling", "side_m", 0.04),
    ],
)
def test_invalid_models(kind: str, field: str, bad: Any) -> None:
    with pytest.raises(ValueError):
        calculate(kind, example(kind) | {field: bad})


def test_ac044_endpoints_interpolation_and_coverage() -> None:
    p = example("harmonic")
    rows = calculate("harmonic", p)["curve"]
    assert [r["frequency_hz"] for r in rows] == [2.5 * i for i in range(1, 13)]
    p.update(excitation_hz=[2.5, 10, 30], excitation_n=[1, 4, 2])
    curve = calculate("harmonic", p)["curve"]
    assert [curve[i]["force_n"] for i in (0, 1, 3, 7, 11)] == pytest.approx(
        [1, 2, 4, 3, 2]
    )
    for coverage in ([3, 10, 30], [2.5, 10, 29]):
        with pytest.raises(ValueError, match="覆盖不足"):
            calculate("harmonic", p | {"excitation_hz": coverage})


def test_s03_reference_and_phase_wrap() -> None:
    p = example_ch12("harmonic")
    r = calculate("harmonic", p)
    rows = r["curve"]
    assert [x["omega_rad_s"] for x in rows] == pytest.approx([5, 10, 20])
    assert [x["amplitude_m"] * 1000 for x in rows] == pytest.approx(
        [13.216372, 50, 3.304093]
    )
    assert [x["phase_deg"] for x in rows] == pytest.approx(
        [-7.594643, -90, -172.405357]
    )
    assert rows[1]["real_m"] == pytest.approx(0)
    assert rows[1]["imag_m"] == pytest.approx(-0.05)
    rows[1]["phase_deg"] += 360
    assert verify("harmonic", p, r)["passed"]
    rows[1]["phase_deg"] += 1.01
    assert not verify("harmonic", p, r)["passed"]
    rows[1]["phase_deg"] = -90
    rows[1]["imag_m"] = 0.05
    assert not verify("harmonic", p, r)["passed"]


@pytest.mark.parametrize("n", [100, 200, 400])
def test_s04_full_time_history(n: int) -> None:
    p = example_ch12("transient") | {"steps_per_period": n}
    r = calculate("transient", p)
    rows = r["curve"]
    assert len(rows) == 2 * n + 1
    assert rows[-1]["time_s"] == pytest.approx(2 * math.pi / 5)
    assert rows[n // 4]["displacement_m"] == pytest.approx(0)
    assert rows[n // 4]["velocity_m_s"] == pytest.approx(-0.1)
    assert rows[n // 2]["displacement_m"] == pytest.approx(-0.01)
    assert rows[n]["displacement_m"] == pytest.approx(0.01)
    assert all(row["energy_j"] == pytest.approx(0.005) for row in rows)
    rows.pop(n // 4)
    original = json.dumps(r)
    report = verify("transient", p, r)
    assert not report["passed"] and "缺失" in report["reason"]
    assert f"[{n // 4}]" in report["reason"]
    assert json.dumps(r) == original


def test_independent_s04_synthetic_readings() -> None:
    p = example_ch12("transient") | {"steps_per_period": 100}
    observed = {
        "model": "接地单自由度 X · 无阻尼自由振动 · 两周期同步采样",
        "input": p,
        "kind": "transient",
        "revision": 1,
        "converged": True,
        "omega_rad_s": 10,
        "period_s": math.pi / 5,
        "dt_s": math.pi / 500,
        "initial_energy_j": 0.005,
        "peak_m": 0.01,
        "curve": [
            {
                "time_s": i * math.pi / 500,
                "displacement_m": round(0.01 * math.cos(i * math.pi / 50), 10),
                "velocity_m_s": round(-0.1 * math.sin(i * math.pi / 50), 10),
                "energy_j": 0.005,
            }
            for i in range(201)
        ],
    }
    assert verify("transient", p, observed)["passed"]


def test_ac045_shift_duplicate_and_energy() -> None:
    p = example("transient") | {"steps_per_period": 100}
    r = calculate("transient", p)
    assert r["omega_rad_s"] == 20
    rows = r["curve"]
    rows[25]["velocity_m_s"] *= 1.006
    result = verify("transient", p, r)
    assert not result["passed"]
    assert any(d["index"] == 25 and not d["passed"] for d in result["differences"])
    rows[25] = rows[24]
    assert not verify("transient", p, r)["passed"]
    rows[25]["energy_j"] = float("nan")
    with pytest.raises(ValueError, match="有限"):
        verify("transient", p, r)


def test_s05_stateful_unload_and_yield_split() -> None:
    p = example("plastic") | {"increments_per_step": 7}
    r = calculate("plastic", p)
    rows = r["curve"]
    assert len(rows) == 22
    assert rows[6]["force_n"] == pytest.approx(20000)
    assert any(row["displacement_m"] == 0.00125 for row in rows)
    assert rows[-8]["force_n"] == pytest.approx(25000)
    assert rows[-1]["force_n"] == pytest.approx(0)
    assert all(row["plastic_strain"] == pytest.approx(0.00075) for row in rows[-8:])
    assert rows[-2]["stress_pa"] / (rows[-2]["strain"] - 0.00075) == pytest.approx(
        200e9
    )
    assert verify("plastic", p, r)["passed"]
    rows[-1]["force_n"] = 25.0
    assert not verify("plastic", p, r)["passed"]


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("converged", False),
        ("residual_n", 25),
        ("strain", 0.002),
        ("increment", 1),
        ("stress_pa", 250e6),
        ("plastic_strain", 0),
    ],
)
def test_ac046_failed_or_corrupt_final_increment(field: str, value: Any) -> None:
    p = example("plastic")
    r = calculate("plastic", p)
    r["curve"][-1][field] = value
    assert not verify("plastic", p, r)["passed"]
    r["converged"] = False
    r["curve"].pop()
    assert "未收敛" in verify("plastic", p, r)["reasons"][0]


@pytest.mark.parametrize("elements", [8, 16, 32])
def test_s06_modal_pairing_and_proportional_load(elements: int) -> None:
    p = example("buckling") | {"elements": elements}
    r = calculate("buckling", p)
    first, second = r["curve"]
    assert len(first["shape"]) == elements + 1
    assert first["critical_load_n"] == pytest.approx(6579.736)
    assert second["factor"] == pytest.approx(26.318945)
    doubled = calculate(
        "buckling", p | {"reference_load_n": 2000, "prestress_pa": -5e6}
    )
    assert doubled["curve"][0]["critical_load_n"] == first["critical_load_n"]
    assert doubled["curve"][0]["factor"] == first["factor"] / 2
    first["shape"] = [-7 * v for v in first["shape"]]
    assert verify("buckling", p, r)["passed"]
    first["shape"] = second["shape"]
    assert not verify("buckling", p, r)["passed"]
    first["shape"] = [0] * (elements + 1)
    assert not verify("buckling", p, r)["passed"]


def test_ac047_invalidated_field_and_factor() -> None:
    p = example("buckling")
    old = calculate("buckling", p)
    with pytest.raises(ValueError, match="版本"):
        calculate("buckling", p | {"load_version": 2})
    with pytest.raises(ValueError, match="平衡"):
        calculate("buckling", p | {"reference_load_n": 2000})
    new = p | {"load_version": 2, "prestress_version": 2}
    assert not verify("buckling", new, old)["passed"]
    old["curve"][0]["factor"] *= 1.005
    assert not verify("buckling", p, old)["passed"]


def test_ac046_preserve_partial_diagnostics() -> None:
    p = example("plastic")
    observed = calculate("plastic", p)
    observed["curve"][36]["converged"] = False
    observed["curve"] = observed["curve"][:37]
    observed["converged"] = False
    result = verify("plastic", p, observed)
    assert not result["passed"]
    assert result["last_converged"] == {"step": 2, "increment": 16}
    assert len(observed["curve"]) == 37
