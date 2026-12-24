"""AC-044、045。白名单和缺项测试始终执行，实算仅在配置了本机 CCX 时执行。"""

import math
import os
from pathlib import Path

import pytest
from vibe_engineering.solver import ccx_dynamics as ccx
from vibe_engineering.solver import model_run
from vibe_engineering.solver import structural_bench as bench


def test_si_cards_and_frequency_table() -> None:
    p = bench.example("harmonic")
    p.update(mass_kg=2.0, excitation_n=[2.0, 14.0])
    deck = ccx.build("harmonic", p)
    assert deck.count(b"*STEADY STATE DYNAMICS\n") == 12
    assert b"*MODAL DAMPING,RAYLEIGH\n,,1.0,0.\n" in deck
    assert b"2.5,2.5,2,1.\n" in deck and b"30.0,30.0,2,1.\n" in deck
    assert b"*CLOAD\n1,1,3.0\n" in deck and b"*CLOAD\n1,1,14.0\n" in deck
    p["excitation_hz"] = [0, 29]
    with pytest.raises(ValueError, match="覆盖不足"):
        ccx.build("harmonic", p)


def test_unresolvable_frequencies_and_ccx_field_width() -> None:
    p = bench.example("harmonic")
    with pytest.raises(ValueError, match="频点过近"):
        ccx.build("harmonic", dict(p, frequencies_hz=[1.0, 1.0 + 1e-14]))
    with pytest.raises(ValueError, match="模态移位"):
        ccx.build("harmonic", dict(p, stiffness_n_m=1))
    p["frequencies_hz"] = [1.0000000000000123e-6, 30]
    deck = ccx.build("harmonic", p)
    first = deck.split(b"*STEADY STATE DYNAMICS\n")[1].split(b",")[0]
    assert len(first) <= 20
    assert float(first) == pytest.approx(p["frequencies_hz"][0], rel=1e-13)


@pytest.mark.parametrize("kind", ["harmonic", "transient"])
def test_closed_parameter_schema(kind: str) -> None:
    p = bench.example(kind)
    for bad in (True, float("nan"), 0, "1\n*INCLUDE,INPUT=x"):
        with pytest.raises(ValueError):
            ccx.build(kind, dict(p, mass_kg=bad))
    with pytest.raises(ValueError):
        ccx.build(kind, dict(p, filename="x"))
    with pytest.raises(ValueError):
        ccx.build("other", p)


def test_incomplete_or_mismatched_dynamic_archive(tmp_path: Path) -> None:
    p = bench.example_ch12("transient")
    deck = ccx.build("transient", p)
    assert b"*INITIAL CONDITIONS,TYPE=DISPLACEMENT\n1,1,0.01" in deck
    assert b"*DYNAMIC,DIRECT,ALPHA=0." in deck
    (tmp_path / "mod.inp").write_bytes(deck)
    log = tmp_path / "ccx.log"
    ok = b"CalculiX Version 2.24,\nJob finished\n"
    log.write_bytes(ok)
    (tmp_path / "mod.dat").write_bytes(b"S T E P 1\n INCREMENT 1\n")
    with pytest.raises(ValueError, match="增量缺失"):
        ccx.read("transient", p, tmp_path)
    for error in (b"*WARNING other", b"*ERROR", b""):
        log.write_bytes(ok + error if error else ok.split(b"Job")[0])
        with pytest.raises(ValueError, match="未正常完成"):
            ccx.read("transient", p, tmp_path)
    with pytest.raises(ValueError, match="冻结参数"):
        ccx.read("transient", dict(p, mass_kg=2), tmp_path)


@pytest.mark.parametrize(
    ("kind", "chapter", "steps"),
    [
        ("harmonic", 10, None),
        ("harmonic", 12, None),
        ("transient", 10, 400),
        ("transient", 12, 100),
        ("transient", 12, 200),
        ("transient", 12, 400),
    ],
)
def test_ccx_against_reference(
    tmp_path: Path, kind: str, chapter: int, steps: int | None
) -> None:
    solver = os.getenv("VE_V1_CCX")
    if not solver:
        pytest.skip("设置 VE_V1_CCX 以验证真实振子的频响和时程。")
    p = (bench.example if chapter == 10 else bench.example_ch12)(kind)
    if steps:
        p["steps_per_period"] = steps
    deck = ccx.build(kind, p)
    assert model_run.solve_prepared(Path(solver), tmp_path, deck, lambda _: None) == 0
    run = tmp_path / "run"
    observed = ccx.read(kind, p, run)
    check = bench.verify(kind, p, observed)
    assert check["passed"], check
    rows = observed["curve"]
    dat = run / "mod.dat"
    initial = dat.read_bytes()
    if steps:
        assert len(rows) == 2 * steps + 1
        assert rows[0]["velocity_m_s"] == 0
        assert rows[steps // 4]["velocity_m_s"] < 0
        damaged = initial.replace(b"INCREMENT     2", b"INCREMENT     3", 1)
        shifted = initial.replace(b"velocities", b"displacements", 1)
    else:
        assert [v["frequency_hz"] for v in rows] == p["frequencies_hz"]
        if chapter == 12:
            assert rows[1]["imag_m"] == pytest.approx(-0.05)
            assert rows[1]["phase_deg"] == pytest.approx(-90.0)
        assert all(-math.pi < math.radians(v["phase_deg"]) < 0 for v in rows)
        damaged = initial.replace(b"REAL        IMAGINARY", b"IMAGINARY        REAL", 1)
        shifted = initial.replace(b"for set TIP", b"for set AUX", 1)
    # 仅篡改独立的临时测试副本，原运行留存供重读。
    copy = tmp_path / "damaged"
    copy.mkdir()
    (copy / "mod.inp").write_bytes(deck)
    (copy / "ccx.log").write_bytes((run / "ccx.log").read_bytes())
    (copy / "mod.frd").write_bytes((run / "mod.frd").read_bytes())
    for fault in (damaged, shifted, initial[: len(initial) // 2]):
        assert fault != initial
        (copy / "mod.dat").write_bytes(fault)
        with pytest.raises(ValueError):
            ccx.read(kind, p, copy)
    (copy / "mod.dat").write_bytes(initial)
    (copy / "mod.frd").write_bytes(b"unrelated 9999")
    with pytest.raises(ValueError, match="FRD"):
        ccx.read(kind, p, copy)
    assert ccx.read(kind, p, run) == observed
