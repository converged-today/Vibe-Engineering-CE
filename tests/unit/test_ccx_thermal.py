"""AC-049–051。输入与损坏件检查独立于可选的本机 CalculiX 复算。"""

import os
from pathlib import Path
from typing import Any

import pytest
from vibe_engineering.solver import ccx_thermal as ccx
from vibe_engineering.solver import model_run
from vibe_engineering.solver import thermal_bench as bench

type Data = dict[str, Any]


@pytest.mark.parametrize("kind", sorted(ccx.KINDS))
@pytest.mark.parametrize("chapter", [10, 12])
def test_self_contained_input(kind: str, chapter: int) -> None:
    p = (bench.example if chapter == 10 else bench.example_ch12)(kind)
    deck = ccx.build(kind, p)
    assert b"*INCLUDE" not in deck and deck.endswith(b"*END STEP\n")
    assert ccx.build(kind, dict(reversed(p.items()))) == deck
    assert b"T3D2" in deck if kind == "thermal_stress" else b"DC3D8" in deck
    with pytest.raises(ValueError):
        ccx.build(kind, dict(p, file="other.inp"))
    with pytest.raises(ValueError):
        ccx.build(kind, dict(p, area_m2="1\n*INCLUDE,INPUT=other.inp"))


def test_stress_rejects_wrong_source_and_binds_identity() -> None:
    p = bench.example_ch12("thermal_stress")
    original = ccx.build("thermal_stress", p)
    assert b"reference-T01" not in original
    p["run_id"] = "another"
    with pytest.raises(ValueError, match="运行标识"):
        ccx.build("thermal_stress", p)
    p["source"]["run_id"] = p["run_id"]
    assert ccx.build("thermal_stress", p) != original
    p["source"]["field"]["temperature_k"].reverse()
    with pytest.raises(ValueError, match="方向"):
        ccx.build("thermal_stress", p)


@pytest.mark.parametrize("key", ["area_m2", "axis", "region", "unit"])
def test_stress_requires_compatible_source_field(key: str) -> None:
    p = bench.example("thermal_stress")
    p["source"]["field"][key] = 0.02 if key == "area_m2" else "other"
    with pytest.raises(ValueError):
        ccx.build("thermal_stress", p)


def test_decay_output_budget() -> None:
    p = bench.example_ch12("transient_heat")
    p.update(elements=512, steps_per_half=1600)
    with pytest.raises(ValueError, match="采样"):
        ccx.build("transient_heat", p)


def test_transient_rejects_ambiguous_times() -> None:
    p = dict(bench.example("transient_heat"), end_s=20.0000001)
    with pytest.raises(ValueError, match="可分辨精度"):
        ccx.build("transient_heat", p)


def _synthetic_run(run: Path) -> Data:
    p = dict(bench.example("transient_heat"), switch_off_s=1, end_s=2)
    deck = ccx.build("transient_heat", p)
    (run / "mod.inp").write_bytes(deck)
    points = deck.split(b"*NODE,NSET=ALL\n")[1].split(b"*ELEMENT,")[0].splitlines()
    frd = ["1C", "1U" + deck.splitlines()[1].decode(), "Version 2.24", "    2C 8 1"]
    for i, row in enumerate(points, 1):
        coords = "".join(f"{float(x):12.5E}" for x in row.split(b",")[1:])
        frd.append(f" -1{i:10d}{coords}")
    frd.extend(
        [" -3", "    3C 1 1", " -1 1 1 0 1", " -2 1 2 3 4 5 6 7 8", " -3", " 9999"]
    )
    (run / "mod.frd").write_bytes("\n".join(frd).encode())
    frames = []
    for i in (1, 2):
        frames.extend(
            [
                f"S T E P {i}",
                "INCREMENT 1",
                f"temperatures for set ALL and time  0.{i}000000E+01",
                *(f"{j}  2.000000E+00" for j in range(1, 9)),
            ]
        )
    (run / "mod.dat").write_bytes("\n".join(frames).encode())
    return p


@pytest.mark.parametrize(
    ("file", "before", "after"),
    [
        ("mod.inp", b"ROD,BF,2000000", b"ROD,BF,3000000"),
        ("mod.frd", b"Version 2.24", b"Version 2.20"),
        ("mod.frd", b"1 2 3 4 5 6 7 8", b"2 1 3 4 5 6 7 8"),
        ("mod.frd", b" 9999", b""),
        ("mod.dat", b"S T E P 2", b"S T E P 1"),
        ("mod.dat", b"INCREMENT 1", b"INCREMENT 2"),
        ("mod.dat", b"0.2000000E+01", b"0.1000000E+01"),
        ("mod.dat", b"4  2.000000E+00", b"3  2.000000E+00"),
        ("mod.dat", b"8  2.000000E+00", b""),
        ("mod.dat", b"2.000000E+00", b"NaN"),
        ("mod.dat", b"2.000000E+00", b"3.000000E+00"),
    ],
)
def test_reject_mixed_or_incomplete_output(
    tmp_path: Path, file: str, before: bytes, after: bytes
) -> None:
    p = _synthetic_run(tmp_path)
    assert ccx.read("transient_heat", p, tmp_path)["temperature_k"] == [300, 302, 302]
    path = tmp_path / file
    data = path.read_bytes()
    assert before in data
    path.write_bytes(data.replace(before, after, 1))
    with pytest.raises(ValueError):
        ccx.read("transient_heat", p, tmp_path)


def _real(folder: Path, kind: str, p: Data) -> Data:
    solver = os.getenv("VE_V1_CCX")
    if not solver:
        pytest.skip("设置 VE_V1_CCX 以核对真实 CalculiX 2.24 热分析。")
    folder.mkdir()
    deck = ccx.build(kind, p)
    assert model_run.solve_prepared(Path(solver), folder, deck, lambda _: None) == 0
    run = folder / "run"
    assert b"Job finished" in (run / "ccx.log").read_bytes()
    observed = ccx.read(kind, p, run)
    report = bench.verify(kind, p, observed)
    assert report["passed"], report["reasons"]
    return observed


@pytest.mark.parametrize("chapter", [10, 12])
def test_steady_rate_area_and_reversed_gradient(tmp_path: Path, chapter: int) -> None:
    p = (bench.example if chapter == 10 else bench.example_ch12)("steady_heat")
    q = 20 if chapter == 10 else 200
    for name, rate in (("original", q), ("half", q / 2), ("reverse", -q / 2)):
        if name == "half":
            p["area_m2"] /= 2
        if name == "reverse":
            p["left_k"], p["right_k"] = p["right_k"], p["left_k"]
        data = _real(tmp_path / name, "steady_heat", p)
        assert data["left_outward_w"] == pytest.approx(-rate)
        assert data["right_outward_w"] == pytest.approx(rate)
        assert data["flux_x_w_m2"] == pytest.approx(rate / p["area_m2"])


@pytest.mark.parametrize("chapter", [10, 12])
def test_steady_run_to_dissimilar_axial_mesh(tmp_path: Path, chapter: int) -> None:
    example = bench.example if chapter == 10 else bench.example_ch12
    heat = example("steady_heat")
    if chapter == 10:
        heat["right_k"] = heat["left_k"]
    source = _real(tmp_path / "source", "steady_heat", heat)
    p = example("thermal_stress")
    p["source"]["field"] = source["field"]
    p["source"]["run_id"] = p["run_id"] = "source"
    for n in (4, 8):
        p["elements"] = n
        data = _real(tmp_path / f"bar-{n}", "thermal_stress", p)
        assert data["temperature_k"][:: n // 4] == source["field"]["temperature_k"]
        assert data["fixed"]["stress_x_pa"] == pytest.approx(
            -48e6 if chapter == 10 else -120e6
        )


@pytest.mark.parametrize("step", [1, 3])
def test_adiabatic_switch_and_short_last_step(tmp_path: Path, step: int) -> None:
    p = dict(bench.example("transient_heat"), step_s=step)
    obs = _real(tmp_path / "heat", "transient_heat", p)
    assert obs["temperature_k"][-1] == pytest.approx(320)
    assert obs["energy_above_initial_j"][-1] == pytest.approx(20000)


@pytest.mark.parametrize(("n", "steps"), [(40, 400), (80, 1600)])
def test_decay_two_half_lives(tmp_path: Path, n: int, steps: int) -> None:
    p = dict(bench.example_ch12("transient_heat"), elements=n, steps_per_half=steps)
    obs = _real(tmp_path / "heat", "transient_heat", p)
    assert obs["center_k"][::steps] == pytest.approx([400, 350, 325], abs=0.3)
