"""AC-045～047。小模型数值模拟与独立解析参考，不调用外部程序。"""

import json
import math
from typing import Any
from unittest.mock import patch

import pytest
from vibe_engineering.solver import structural_bench as bench
from vibe_engineering.solver import structural_trials as trials

type Data = dict[str, Any]


def _output(kind: str, p: Data) -> Data:
    data = trials.simulate(kind, p)
    assert not {"adapter", "status", "input_sha256"}.intersection(data)
    return {
        **json.loads(json.dumps(data, allow_nan=False)),
        "adapter": trials.ADAPTERS[kind],
        "status": "completed",
        "input_sha256": "a" * 64,
    }


@pytest.mark.parametrize("kind", trials.ADAPTERS)
def test_independent_numerical_result(kind: str) -> None:
    params = bench.example(kind)
    reference = bench.calculate(kind, params)
    with patch.object(bench, "calculate", side_effect=AssertionError):
        p = trials.prepare(kind, params)
        assert p == reference["input"]
        raw = _output(kind, p)
        before = json.dumps(raw)
        observed = trials.extract(kind, p, raw)
        assert json.dumps(raw) == before
    assert set(observed) == set(reference)
    assert observed["curve"] != reference["curve"]
    assert bench.verify(kind, params, observed)["passed"]


@pytest.mark.parametrize("kind", trials.ADAPTERS)
def test_bad_evidence(kind: str) -> None:
    p = bench.example(kind)
    raw = _output(kind, p)
    changes: list[Data] = [
        {"adapter": "other"},
        {"input_sha256": "x" * 64},
        {"status": "failed"},
        {"columns": list(reversed(raw["columns"]))},
        {"unknown": 1},
        {"samples": raw["samples"][:-1]},
        {"samples": raw["samples"] * 2},
        {"samples": None},
        {"samples": list(reversed(raw["samples"]))},
    ]
    for change in changes:
        with pytest.raises(ValueError):
            trials.extract(kind, p, raw | change)
    for value in (None, math.nan, math.inf, True, "0"):
        raw["samples"][0][1] = value
        with pytest.raises(ValueError):
            trials.extract(kind, p, raw)


def test_transient_period_energy_and_refinement() -> None:
    errors = []
    for n in (100, 200, 400):
        p = bench.example_ch12("transient") | {"steps_per_period": n}
        actual = trials.extract("transient", p, _output("transient", p))
        rows = actual["curve"]
        assert len(rows) == 2 * n + 1
        assert actual["period_s"] == pytest.approx(math.pi / 5)
        assert rows[n // 4]["velocity_m_s"] == pytest.approx(-0.1)
        assert max(abs(r["energy_j"] - 0.005) for r in rows) < 0.005 * 0.01
        errors.append(
            max(
                abs(r["displacement_m"] - 0.01 * math.cos(10 * r["time_s"]))
                for r in rows
            )
        )
    assert errors[0] > 10 * errors[1] > 100 * errors[2] > 0


@pytest.mark.parametrize("column", range(4))
def test_transient_bad_time_sign_or_energy(column: int) -> None:
    p = bench.example("transient")
    raw = _output("transient", p)
    raw["samples"][38][column] *= -1
    with pytest.raises(ValueError):
        trials.extract("transient", p, raw)


def test_yield_insertion_and_unloading() -> None:
    p = bench.example("plastic") | {"increments_per_step": 7}
    raw = _output("plastic", p)
    observed = trials.extract("plastic", p, raw)
    assert len(observed["curve"]) == 22
    assert observed["yield_displacement_m"] == 0.00125
    assert observed["peak_force_n"] == 25000
    assert observed["permanent_extension_m"] == pytest.approx(0.00075)
    assert observed["unloading_modulus_pa"] == pytest.approx(200e9)
    assert abs(observed["final_force_n"]) < 25
    raw["samples"][-1][-1] = False
    with pytest.raises(ValueError, match="3/7 未收敛，最后收敛增量为 3/6"):
        trials.extract("plastic", p, raw)
    raw["samples"].pop()
    with pytest.raises(ValueError, match="最后收敛增量为 3/6"):
        trials.extract("plastic", p, raw)


@pytest.mark.parametrize("column", range(8))
def test_inconsistent_increment(column: int) -> None:
    p = bench.example("plastic")
    raw = _output("plastic", p)
    raw["samples"][12][column] += 1
    with pytest.raises(ValueError):
        trials.extract("plastic", p, raw)


def test_buckling_refinement_and_reference_load() -> None:
    errors = []
    for n in (8, 15, 32):
        p = bench.example("buckling") | {"elements": n}
        curve = trials.extract("buckling", p, _output("buckling", p))["curve"]
        assert curve[1]["critical_load_n"] == pytest.approx(26318.94, rel=0.001)
        errors.append(
            abs(curve[0]["critical_load_n"] - math.pi**2 * 200e9 * 0.02**4 / 48)
        )
        double = p | {"reference_load_n": 2000.0, "prestress_pa": -5e6}
        higher = trials.extract("buckling", double, _output("buckling", double))
        for a, b in zip(curve, higher["curve"], strict=True):
            assert a["critical_load_n"] == b["critical_load_n"]
            assert a["factor"] == 2 * b["factor"]
    assert errors[0] > errors[1] > errors[2] > 0


def test_buckling_bad_source_grid_or_mode() -> None:
    p = bench.example("buckling")
    raw = _output("buckling", p)
    for key in ("load_version", "prestress_version", "prestress_pa"):
        with pytest.raises(ValueError):
            trials.extract("buckling", p, raw | {key: raw[key] * 2})
    with pytest.raises(ValueError):
        trials.extract(
            "buckling", p, raw | {"positions_m": list(reversed(raw["positions_m"]))}
        )
    for values, index in (
        (raw["samples"][0], 1),
        (raw["samples"][0][2], 0),
        (raw["samples"][1][2], 3),
        (raw["samples"][1][3], 2),
    ):
        values[index] += 0.1
        with pytest.raises(ValueError):
            trials.extract("buckling", p, raw)
        values[index] -= 0.1
