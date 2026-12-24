"""S05/S06 独立输入与原件校验。设置 VE_V1_CCX 才执行真实求解。"""

import os
from pathlib import Path
from typing import Any

import pytest
from vibe_engineering.solver import ccx_structural as adapter
from vibe_engineering.solver import model_run
from vibe_engineering.solver import structural_bench as bench

type Data = dict[str, Any]


def test_three_steps_share_material_history_and_sample_yield() -> None:
    p = bench.example("plastic") | {"increments_per_step": 7}
    deck = adapter.build("plastic", p)
    assert deck.count(b"*PLASTIC") == deck.count(b"*AMPLITUDE,") == 1
    assert deck.count(b"*STATIC,DIRECT") == deck.count(b"S,PEEQ") == 3
    assert b"*ELEMENT,TYPE=C3D8,ELSET=BAR" in deck
    assert b"9,0.00125\n" in deck
    assert deck.count(b"*STATIC,DIRECT\n1,7\n") == 2
    assert deck.count(b"*STATIC,DIRECT\n1,8\n") == 1


def test_reference_load_must_match_version_and_pressure() -> None:
    p = bench.example("buckling")
    deck = adapter.build("buckling", p)
    assert b"*CLOAD\n65,1,-1000\n" in deck
    assert b"*BUCKLE\n2," in deck
    assert b"*BOUNDARY\n1,1,2\n1,4,4\n65,2,2\nALL,3,3" in deck
    with pytest.raises(ValueError, match="失效"):
        adapter.build("buckling", p | {"load_version": 2})
    with pytest.raises(ValueError, match="不平衡"):
        adapter.build("buckling", p | {"reference_load_n": 2000})
    new = adapter.build("buckling", p | {"load_version": 2, "prestress_version": 2})
    assert new != deck


@pytest.mark.parametrize("kind", ["plastic", "buckling"])
def test_decks_accept_only_whitelisted_numeric_parameters(kind: str) -> None:
    p = bench.example(kind)
    for values in (
        {"length_m": float("nan")},
        {"length_m": True},
        {"length_m": "1\n*INCLUDE,INPUT=other.inp"},
        {"unexpected": 123},
    ):
        with pytest.raises(ValueError):
            adapter.build(kind, p | values)
    with pytest.raises(ValueError):
        adapter.build("other", p)


def _solve(tmp_path: Path, kind: str, p: Data) -> Path:
    if not (solver := os.getenv("VE_V1_CCX")):
        pytest.skip("设置 VE_V1_CCX 以复验 S05/S06 真实算例。")
    tmp_path.mkdir(exist_ok=True)
    deck = adapter.build(kind, p)
    assert model_run.solve_prepared(Path(solver), tmp_path, deck, lambda _: None) == 0
    return tmp_path / "run"


@pytest.mark.parametrize("increments", [7, 20])
def test_real_plastic_increments_and_incomplete_results(
    tmp_path: Path, increments: int
) -> None:
    p = bench.example_ch12("plastic") | {"increments_per_step": increments}
    run = _solve(tmp_path, "plastic", p)
    actual = adapter.read("plastic", p, run)
    assert bench.verify("plastic", p, actual)["passed"]
    assert len(actual["curve"]) == (22 if increments == 7 else 60)
    assert actual["permanent_extension_m"] == pytest.approx(0.00075)
    assert actual["yield_displacement_m"] == pytest.approx(0.00125)
    assert actual["peak_force_n"] == pytest.approx(25000)
    assert abs(actual["final_force_n"]) < 25
    assert actual["unloading_modulus_pa"] == pytest.approx(200e9)
    for name, before, after in (
        ("mod.dat", b"INCREMENT     2", b"INCREMENT     3"),
        ("mod.dat", b"1   8  0.000000E+00", b"1   7  0.000000E+00"),
        ("mod.dat", b"7.500000E-04", b"NaN"),
        ("mod.frd", b" 9999", b""),
        ("ccx.log", b"Job finished", b"Job interrupted"),
    ):
        path = run / name
        raw = path.read_bytes()
        assert before in raw
        path.write_bytes(raw.replace(before, after, 1))
        with pytest.raises(ValueError):
            adapter.read("plastic", p, run)
        path.write_bytes(raw)
    status = run / "mod.sta"
    status.write_bytes(b"\n".join(status.read_bytes().splitlines()[:-1]))
    with pytest.raises(ValueError, match=f"3/{increments}.*未收敛"):
        adapter.read("plastic", p, run)
    frozen = adapter.build("plastic", p)
    last = adapter.last_converged(run, p, frozen)
    assert last and last["step"] == 3 and last["increment"] == increments - 1
    assert len(last["sta_sha256"]) == 64
    assert adapter.last_converged(run, p, b"wrong input") is None
    rows = status.read_bytes().splitlines()
    rows[3] = b"1 2 1U 0 2 2 1"
    status.write_bytes(b"\n".join(rows))
    last = adapter.last_converged(run, p, frozen)
    assert last and last["step"] == last["increment"] == 1


@pytest.mark.parametrize("n", [8, 16, 32])
def test_real_buckle_scaling_and_mode_checks(tmp_path: Path, n: int) -> None:
    p = bench.example_ch12("buckling") | {"elements": n}
    run = _solve(tmp_path / "original", "buckling", p)
    actual = adapter.read("buckling", p, run)
    assert bench.verify("buckling", p, actual)["passed"]
    assert len(actual["curve"][0]["shape"]) == n + 1
    assert all(max(map(abs, row["shape"])) == 1 for row in actual["curve"])
    changed = p | {
        "reference_load_n": 2000,
        "prestress_pa": -5e6,
        "load_version": 2,
        "prestress_version": 2,
    }
    other = _solve(tmp_path / "double", "buckling", changed)
    revised = adapter.read("buckling", changed, other)
    assert bench.verify("buckling", changed, revised)["passed"]
    for a, b in zip(actual["curve"], revised["curve"], strict=True):
        assert b["factor"] == pytest.approx(a["factor"] / 2, rel=1e-4)
        assert b["critical_load_n"] == pytest.approx(a["critical_load_n"], rel=1e-4)
    with pytest.raises(ValueError):
        adapter.read("buckling", changed, run)
    dat = run / "mod.dat"
    raw = dat.read_bytes()
    for before, after in (
        (b"1.000000E+03", b"2.000000E+03"),
        (b"N U M B E R     2", b"N U M B E R     1"),
    ):
        assert before in raw
        dat.write_bytes(raw.replace(before, after, 1))
        with pytest.raises(ValueError):
            adapter.read("buckling", p, run)
    dat.write_bytes(raw)
    (run / "mod.frd").write_bytes((other / "mod.frd").read_bytes())
    with pytest.raises(ValueError, match="冻结参数"):
        adapter.read("buckling", p, run)
