"""AC-031 与 AC-046 中的间隙接触专项。合成解析对比与真实 STEP 分开。"""

import asyncio
import itertools
import json
import math
import os
from hashlib import sha256
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError
from vibe_engineering.solver import gap, gap_geometry, model_run, step_mesh
from vibe_engineering.solver.contact_geometry import _SIDES, _mesh
from vibe_engineering.solver.model_input import Deck, InvalidModel
from vibe_engineering.solver.step_mesh import MeshSummary

type Bundle = tuple[MeshSummary, bytes, bytes]


def _blocks(clearance: float = 0.022, bodies: int = 2, split: bool = False) -> Bundle:
    """两个 10×10×5 方块。沿体对角线分六个四面体，可把从面分成两个拓扑面。"""
    nodes = ["*NODE"]
    cells = ["*ELEMENT,TYPE=C3D4,ELSET=SOLID"]
    faces: list[dict[str, object]] = []
    for i in range(bodies):
        bottom = i * (5 + clearance)
        for n in range(8):
            nodes.append(
                f"{8 * i + n + 1},{10 * (n & 1)},{5 * (n & 2)},{bottom + 5 * (n >> 2)}"
            )
        sides: dict[tuple[int, int], list[list[int]]] = {}
        for a, b, c in itertools.permutations((1, 2, 4)):
            tet = [0, a, a + b, 7]
            if (a, b, c) in [(1, 4, 2), (4, 2, 1), (2, 1, 4)]:
                tet[1], tet[2] = tet[2], tet[1]
            e = len(cells)
            cells.append(f"{e}," + ",".join(str(1 + n + 8 * i) for n in tet))
            for k, tri in enumerate(_SIDES, 1):
                for bit in (1, 2, 4):
                    coords = {tet[j] & bit for j in tri}
                    if len(coords) == 1:
                        sides.setdefault((bit, coords.pop()), []).append([e, k])
        for key, region in sorted(sides.items()):
            parts = (
                [[side] for side in region]
                if i == 1 and key == (4, 0) and split
                else [region]
            )
            for part in parts:
                faces.append(
                    {
                        "id": len(faces) + 1,
                        "body": i + 1,
                        "kind": "Plane",
                        "sides": part,
                    }
                )
    mesh = ("\n".join(nodes + cells) + "\n").encode()
    digest = sha256(mesh).hexdigest()
    topology = json.dumps({"schema": 1, "mesh_sha256": digest, "faces": faces}).encode()
    summary = MeshSummary(
        mesh_id="a" * 64,
        mesh_sha256=digest,
        topology_sha256=sha256(topology).hexdigest(),
        nodes=len(nodes) - 1,
        elements=len(cells) - 1,
        solids=bodies,
        size_mm=5,
        bounds_mm=[0, 0, 0, 10, 10, 5 * bodies + (bodies - 1) * clearance],
        min_quality=0.1,
        min_det_jac=500,
        worst_element=1,
        volume_mm3=500 * bodies,
        mesh_volume_mm3=500 * bodies,
        input_sha256="b" * 64,
        source_unit="mm",
        order=1,
        fineness=5,
        requested_size_mm=5,
        element_type="C3D4",
    )
    return summary, mesh, topology


def _settings(c: gap.Candidate, **changes: Any) -> gap.Conditions:
    return gap.Conditions.model_validate(
        {
            "mesh_id": c.mesh_id,
            "candidate_sha256": c.candidate_sha256,
            "young_mpa": 210000,
            "poisson": 0.3,
            "support_face": c.support_face,
            "load_face": c.load_face,
            "vector": [0, 0, -0.05],
            "confirmed": True,
            "pairs": [
                {
                    "master_face": p.master_face,
                    "slave_face": p.slave_face,
                    "confirmed": True,
                }
                for p in c.pairs
            ],
        }
        | changes
    )


def _solve(
    bundle: Bundle, settings: gap.Conditions, work: Path
) -> tuple[gap.Frozen, Deck, gap.Results]:
    ccx = os.getenv("VE_V1_CCX")
    if not ccx:
        pytest.skip("设置 VE_V1_CCX 运行真实 CalculiX 2.24。")
    work.mkdir()
    f, d = gap.build(*bundle, settings)
    assert model_run.solve(Path(ccx), work, d, lambda pid: None) == 0
    r = gap.extract(work / "run", f, d)
    assert gap.Results.model_validate_json(r.model_dump_json()) == r
    assert len(r.history) == 10 and r.balance_error <= 0.001
    assert sum(i.iterations for i in r.history) == r.iterations
    for i, h in enumerate(r.history, 1):
        assert (h.increment, h.time) == (i, i / 10)
        assert h.contact_points == sum(p.contact_points for p in h.pairs)
        assert h.vector == pytest.approx([v * i / 10 for v in settings.vector])
    return f, d, r


def test_freeze_has_only_explicit_boundaries_and_original_mesh() -> None:
    s, mesh, topology = _blocks()
    c = gap.detect(s, mesh, topology)
    assert c.bodies == [1, 2] and (c.support_face, c.load_face) == (5, 12)
    assert c.pairs[0].gap_mm == pytest.approx(0.022)
    settings = _settings(c)
    raw = settings.model_dump(mode="json")
    assert gap.Conditions.model_validate_json(json.dumps(raw), strict=True) == settings
    gap.validate_settings(s.mesh_id, mesh, topology, settings)
    m, d = gap.build(s, mesh, topology, settings)
    assert m == gap.Frozen.model_validate_json(m.model_dump_json())
    assert m.model_dump(include=set(gap.Candidate.model_fields)) == c.model_dump()
    assert m.settings.model_dump(mode="json") == raw
    assert m.input_sha256 == sha256(d.normalized).hexdigest()
    assert m.nodes == s.nodes == 16 and m.elements == s.elements == 12
    assert (d.points, d.cells) == (
        list(_mesh(mesh).nodes.values()),
        list(_mesh(mesh).elements.values()),
    )
    assert d.fixed == {(n, k) for n in [1, 2, 3, 4, 13, 14, 15, 16] for k in (1, 2, 3)}
    assert not d.loads and len(d.fixed) == m.constrained_dofs
    assert d.normalized.count(b"*BOUNDARY") == 11
    for tag in (b"ADJUST", b"CLEARANCE", b"*TIE", b"*EQUATION", b"*SPRING", b"*MPC"):
        assert tag not in d.normalized
    assert gap.build(s, mesh, topology, settings) == (m, d)


@pytest.mark.parametrize(
    "bad",
    [
        {"vector": [1, 2]},
        {"vector": [1, 2, True]},
        {"vector": [0, 0, float("inf")]},
        {"vector": "0 0 -0.05"},
        {"young_mpa": "210000"},
        {"poisson": float("nan")},
        {"mode": "force"},
        {"friction": 0.3},
        {"clearance": 0},
        {"guide": "xyz"},
        {"command": "ccx"},
        {"confirmed": 1},
        {"pairs": []},
        {"support_face": True},
        {
            "pairs": [
                {"master_face": 6, "slave_face": 11, "confirmed": True, "adjust": 0}
            ]
        },
    ],
)
def test_strict_fields(bad: dict[str, object]) -> None:
    c = gap.detect(*_blocks())
    with pytest.raises(ValidationError):
        _settings(c, **bad)


@pytest.mark.parametrize(
    "bad",
    [
        {"candidate_sha256": "9" * 64},
        {"mesh_id": "8" * 64},
        {"confirmed": False},
        {"pairs": [{"master_face": 6, "slave_face": 11, "confirmed": False}]},
        {"pairs": [{"master_face": 11, "slave_face": 6, "confirmed": True}]},
        {"pairs": [{"master_face": 6, "slave_face": 11, "confirmed": True}] * 2},
        {"support_face": 6},
        {"load_face": 5},
        {"load_face": 7},
        {"vector": [0, 0, 0]},
        {"vector": [1e-100, 0, -0.04]},
        {"vector": [0, 0, 0.01]},
        {"vector": [0.02, 0, 0]},
        {"vector": [0, 0, -2]},
    ],
)
def test_validate_and_build_reject_together(bad: dict[str, object]) -> None:
    s, mesh, topology = _blocks()
    settings = _settings(gap.detect(s, mesh, topology), **bad)
    with pytest.raises(InvalidModel):
        gap.validate_settings(s.mesh_id, mesh, topology, settings)
    with pytest.raises(InvalidModel):
        gap.build(s, mesh, topology, settings)


def test_penetration_unstable_and_corrupt_topology() -> None:
    for delta, diagnostic in [(-0.01, "初始穿透"), (0, "初始贴合"), (1, "孤立")]:
        with pytest.raises(InvalidModel, match=diagnostic):
            gap.detect(*_blocks(delta))
    with pytest.raises(InvalidModel, match="刚体运动"):
        gap.detect(*_blocks(bodies=3))
    s, mesh, topology = _blocks()
    with pytest.raises(InvalidModel):
        gap.detect(s.model_copy(update={"nodes": 17}), mesh, topology)
    with pytest.raises(InvalidModel):
        gap.detect(s, mesh + b"\n", topology)
    t = json.loads(topology)
    t["faces"][0]["sides"] = t["faces"][1]["sides"]
    raw = json.dumps(t).encode()
    with pytest.raises(InvalidModel):
        gap.detect(
            s.model_copy(update={"topology_sha256": sha256(raw).hexdigest()}), mesh, raw
        )


@pytest.mark.parametrize("split", [False, True])
def test_analytic_clearance_and_parallel_areas(tmp_path: Path, split: bool) -> None:
    bundle = _blocks(split=split)
    c = gap.detect(*bundle)
    assert len(c.pairs) == (2 if split else 1)
    s = _settings(c, poisson=0, vector=[0, 0, -0.04])
    m, d, r = _solve(bundle, s, tmp_path / "analytic")
    with pytest.raises(ValueError, match="单个接触对" if split else "没有完整三角形"):
        gap.precision(tmp_path / "analytic" / "run", m, d)
    # 两柱同截面，零泊松比。闭合后才压缩两实体及罚接触。
    for i in r.history:
        stress = max(0.04 * i.time - 0.022, 0) / (
            10 / s.young_mpa + 1 / m.penalty_n_mm3
        )
        assert i.reaction_n[2] == pytest.approx(100 * stress, rel=0.0005, abs=1e-7)
        for p in i.pairs:
            area = 100 / len(c.pairs)
            assert p.closed == (stress > 0)
            assert p.contact_force_n == pytest.approx(area * stress, rel=0.0005)
            assert p.contact_area_mm2 == pytest.approx(
                area if stress else 0, rel=0.0005
            )
            assert p.min_gap_mm == pytest.approx(
                max(0.022 - 0.04 * i.time, 0) - stress / m.penalty_n_mm3, abs=1e-8
            )


def test_reject_truncated_misassigned_unbalanced_and_incomplete(tmp_path: Path) -> None:
    bundle = _blocks()
    settings = _settings(gap.detect(*bundle), poisson=0, vector=[0, 0, -0.04])
    f, d, r = _solve(bundle, settings, tmp_path / "check")
    run = tmp_path / "check" / "run"
    for name in ("mod.inp", *gap.OUTPUTS):
        file = run / name
        original = file.read_bytes()
        file.write_bytes(original[: len(original) // 2])
        with pytest.raises(ValueError):
            gap.extract(run, f, d)
        file.write_bytes(original)
    for name, old, new in [
        ("mod.dat", b"INCREMENT     1", b"INCREMENT     2"),
        ("mod.dat", b"slave set S1", b"slave set S2"),
        ("mod.dat", b"0.000000E+00           NaN", b"1.000000E+00           NaN"),
        ("mod.dat", b"NaN", b"0.0"),
        (
            "mod.dat",
            f"{r.history[5].pairs[0].max_pressure_mpa:.6E}".encode(),
            b"1.000000E+20",
        ),
        ("mod.dat", b"1.000000E+02", b"1.000000E+03"),
        ("mod.frd", b"solid gap", b"solid xyz"),
        ("mod.frd", b"-5  D2", b"-5  D1"),
        ("mod.cvg", b"0.0000E+00", b"-1.0000E+00"),
        ("ccx.log", b"no convergence", b"convergence"),
        ("ccx.log", b"actual total time=1", b"actual total time=0"),
        ("ccx.log", b"Job finished", b"*ERROR"),
    ]:
        file = run / name
        original = file.read_bytes()
        assert old in original
        file.write_bytes(original.replace(old, new, 1))
        with pytest.raises(ValueError):
            gap.extract(run, f, d)
        file.write_bytes(original)
    # 两份位移表同步篡改一个自由节点，仍须通过未闭合时的刚体运动核对。
    dat = run / "mod.dat"
    frd = run / "mod.frd"
    raw_dat, raw_frd = dat.read_bytes(), frd.read_bytes()
    assert b"-4.000000E-03" in raw_dat and b"-4.00000E-03" in raw_frd
    dat.write_bytes(raw_dat.replace(b"-4.000000E-03", b"-3.000000E-03", 1))
    frd.write_bytes(raw_frd.replace(b"-4.00000E-03", b"-3.00000E-03", 1))
    with pytest.raises(ValueError, match="刚体运动"):
        gap.extract(run, f, d)
    dat.write_bytes(raw_dat)
    frd.write_bytes(raw_frd)
    # 仅改中间一帧的支反力，保持最后一步、接触点表和 FRD 不变。
    file = run / "mod.dat"
    original = file.read_bytes()
    blocks = original.split(b"forces (fx,fy,fz) for set ALL and time")
    rows = blocks[7].splitlines(keepends=True)
    rows[2] = b" 1 0 0 1.0E+06\n"
    blocks[7] = b"".join(rows)
    file.write_bytes(b"forces (fx,fy,fz) for set ALL and time".join(blocks))
    with pytest.raises(ValueError, match="不平衡"):
        gap.extract(run, f, d)
    file.write_bytes(original)
    for change in (
        {"model_id": "gap-" + "d" * 64},
        {"penalty_n_mm3": 1.0},
        {"nodes": 1},
        {"candidate_sha256": "b" * 64},
    ):
        with pytest.raises(ValueError):
            gap.extract(run, f.model_copy(update=change), d)
    assert gap.extract(run, f, d) == r


def _step(
    tmp_path: Path, name: str, size: float = 1.5, *, profile: str | None = None
) -> Bundle:
    gmsh = os.getenv("VE_STEP_GMSH")
    if not gmsh:
        pytest.skip("设置 VE_STEP_GMSH 以划分真实 STEP。")

    async def connected() -> bool:
        return False

    root = step_mesh.mesh_root(tmp_path)
    src = Path(__file__).parents[2] / "examples" / "personal-v1" / f"gap-{name}.step"
    s = asyncio.run(
        step_mesh.create_mesh(
            root, Path(gmsh), src.read_bytes(), size, 1, 5, connected, profile=profile
        )
    )
    _, mesh = step_mesh.read_mesh(root, s.mesh_id)
    return s, mesh, step_mesh.read_topology(root, s.mesh_id)


@pytest.mark.parametrize(
    ("name", "faces", "vector", "first"),
    [
        ("cylinder", (3, 11, 5, 9), [0, 0, -0.05], 7),
        ("sphere", (3, 11, 5, 9), [0, 0, -0.05], 6),
        ("freeform", (5, 11, 6, 12), [0, 0, -0.05], 7),
        ("bushing", (4, 5, 1, 8), [0.138, 0, 0], 7),
    ],
)
def test_step_nonmatching_curved_contact(
    tmp_path: Path,
    name: str,
    faces: tuple[int, int, int, int],
    vector: list[float],
    first: int,
) -> None:
    bundle = _step(tmp_path, name)
    s, mesh, topology = bundle
    c = gap.detect(*bundle)
    (p,) = c.pairs
    assert (p.master_face, p.slave_face, c.support_face, c.load_face) == faces
    assert p.curved and p.master_facets != p.slave_facets and p.facets > 50
    assert 0 < p.gap_mm < (0.12 if name == "bushing" else 0.04) < p.max_gap_mm
    settings = _settings(c, vector=vector)
    gap.validate_settings(s.mesh_id, mesh, topology, settings)
    f, d, r = _solve(bundle, settings, tmp_path / "closed")
    assert f.nodes == s.nodes and f.elements == s.elements
    assert d.points == list(_mesh(mesh).nodes.values())
    assert r.max_displacement_mm == pytest.approx(math.hypot(*vector))
    assert r.pairs[0].force_n == pytest.approx(r.reaction_n, abs=0.01)
    assert 0 < r.pairs[0].contact_area_mm2 < p.area_mm2
    assert r.pairs[0].max_pressure_mpa == pytest.approx(
        r.max_overclosure_mm * f.penalty_n_mm3, rel=3e-6
    )
    for h in r.history:
        interface = h.pairs[0]
        assert interface.closed == (h.increment >= first)
        assert interface.closed == (interface.min_gap_mm < 0)
        assert interface.closed == (interface.contact_force_n > 0)
        assert interface.closed == (h.contact_points > 0)
    if name == "cylinder":
        assert (p.master_facets, p.slave_facets) == (146, 94)
        other, other_deck, opened = _solve(
            bundle, _settings(c, vector=[0, 0, -0.02]), tmp_path / "open"
        )
        assert other.model_id != f.model_id and other.mesh_id == f.mesh_id
        for h in opened.history:
            assert not h.pairs[0].closed and h.pairs[0].min_gap_mm > 0
            assert (
                h.pairs[0].contact_force_n
                == h.pairs[0].contact_area_mm2
                == h.contact_points
                == 0
            )
            assert math.hypot(*h.reaction_n) < 1e-7
        assert opened.pairs[0].min_gap_mm == pytest.approx(
            r.history[3].pairs[0].min_gap_mm
        )
        with pytest.raises(ValueError):
            gap.extract(tmp_path / "open" / "run", f, d)
        with pytest.raises(ValueError, match="末步未闭合"):
            gap.precision(tmp_path / "open" / "run", other, other_deck)


def test_precision_raw_terminal_cstr_and_earlier_increment_integrity(
    tmp_path: Path,
) -> None:
    bundle = _step(tmp_path, "cylinder")
    model, deck, result = _solve(
        bundle, _settings(gap.detect(*bundle)), tmp_path / "raw"
    )
    run = tmp_path / "raw" / "run"
    report = gap.precision(run, model, deck)
    assert json.loads(json.dumps(report, allow_nan=False)) == report
    assert (
        report["region"]
        == "未变形从面中央区域（完整三角形），X ∈ [-2.5, 2.5] mm，Y ∈ [-2, 2] mm"
    )
    dat = run / "mod.dat"
    data = dat.read_bytes()
    last = data.rsplit(b"contact stress (", 1)[1].split(b"relative contact", 1)[0]
    pressures, central = [], []
    for row in last.splitlines()[1:]:
        if not row.strip():
            continue
        e, k, p, _, _ = row.split()
        pressures.append(float(p))
        # C3D4 四个侧面的对顶点依次是 4、3、1、2。
        opposite = (4, 3, 1, 2)[int(k) - 1]
        nodes = deck.cells[int(e) - 1][1]
        if all(
            abs(deck.points[n - 1][0]) <= 2.5 and abs(deck.points[n - 1][1]) <= 2
            for j, n in enumerate(nodes, 1)
            if j != opposite
        ):
            central.append(float(p))
    assert len(pressures) == result.contact_points
    assert max(central) < max(pressures)
    pair = result.pairs[0]
    metrics = report["metrics"]
    assert isinstance(metrics, list)
    assert [(row["key"], row["value"], row["unit"]) for row in metrics] == [
        ("local_pressure_mpa", max(central), "MPa"),
        ("max_pressure_mpa", max(pressures), "MPa"),
        ("contact_area_mm2", pair.contact_area_mm2, "mm²"),
        ("contact_force_n", math.hypot(*pair.force_n), "N"),
        ("first_closed_step", 7, "步"),
    ]
    assert gap.extract(run, model, deck) == result
    with pytest.raises(ValueError):
        gap.precision(run, model.model_copy(update={"input_sha256": "a" * 64}), deck)
    first = f"{result.history[6].pairs[0].max_pressure_mpa:.6E}".encode()
    for pressure in (first, f"{max(central):.6E}".encode()):
        assert pressure in data
        dat.write_bytes(data.replace(pressure, b"-1.000000E+00", 1))
        with pytest.raises(ValueError, match="罚接触定律"):
            gap.precision(run, model, deck)
    dat.write_bytes(data)
    for name in ("ccx.log", "mod.sta", "mod.cvg", "mod.frd", "mod.inp", "mod.dat"):
        path = run / name
        original = path.read_bytes()
        path.write_bytes(original[: len(original) // 2])
        with pytest.raises(ValueError):
            gap.precision(run, model, deck)
        path.write_bytes(original)
    assert gap.precision(run, model, deck) == report


@pytest.mark.parametrize(("name", "size"), [("bushing", 3.5), ("cylinder", 4.5)])
def test_positive_cad_gap_can_have_intersecting_chords(
    tmp_path: Path, name: str, size: float
) -> None:
    bundle = _step(tmp_path, name, size)
    with pytest.raises(InvalidModel, match="单元.*初始穿透"):
        gap.detect(*bundle)


def test_skew_vector_and_reverse_boundary(tmp_path: Path) -> None:
    bundle = _step(tmp_path, "cylinder")
    c = gap.detect(*bundle)
    v = [0.001, -0.002, -0.05]
    f, _, r = _solve(bundle, _settings(c, vector=v), tmp_path / "skew")
    swapped = _settings(
        c, vector=[-x for x in v], support_face=c.load_face, load_face=c.support_face
    )
    g, _, other = _solve(bundle, swapped, tmp_path / "reverse")
    assert f.model_id != g.model_id
    assert other.reaction_n == pytest.approx(r.applied_n, abs=0.01)
    for h, k in zip(r.history, other.history, strict=True):
        assert h.pairs[0].force_n == pytest.approx(k.pairs[0].force_n, abs=0.01)


def test_motion_guard_for_unpaired_interference() -> None:
    bundle = _blocks()
    _, deck = gap.build(*bundle, _settings(gap.detect(*bundle)))
    # 不把任何单元标为罚接触邻域，检查刚体移动越过初始间隙后确实报干涉。
    motion = gap_geometry.motion(deck, {13, 14, 15, 16}, 0, 17.4)
    assert motion.driven == set(range(9, 17))
    motion.check(deck, deck.points)
    moved = [
        (x, y, z - 0.025 if n in motion.driven else z)
        for n, (x, y, z) in enumerate(deck.points, 1)
    ]
    with pytest.raises(ValueError, match="接触区之外穿透"):
        motion.check(deck, moved)


def test_single_pair_search_excludes_only_shared_zone_and_keeps_one_budget(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # 每体两单元，1、3 的 S1 面为接触对，另两单元只与背面顶点相邻。
    points = [
        (x, y, z + offset)
        for offset in (0.0, 3.0)
        for x, y, z in (
            (0.0, 0.0, 0.0),
            (1.0, 0.0, 0.0),
            (0.0, 1.0, 0.0),
            (0.0, 0.0, 1.0),
            (0.0, 0.0, 2.0),
            (1.0, 0.0, 1.0),
            (0.0, 1.0, 1.0),
        )
    ]
    cells = [("C3D4", [i + 1, i + 2, i + 3, i + 4]) for i in (0, 3, 7, 10)]
    raw = b"*SURFACE,TYPE=ELEMENT,NAME=M1\n1,S1\n*SURFACE,TYPE=ELEMENT,NAME=S1\n3,S1\n"
    deck = Deck(raw, "static", 0, points, cells, set(), {})
    monkeypatch.setattr(gap_geometry, "_MAX_MATCHES", 3)
    movement = gap_geometry.motion(deck, {8}, 1, 200.0)
    assert sorted(movement.outside) == [(0, 3), (1, 2), (1, 3)]
    monkeypatch.setattr(gap_geometry, "_MAX_MATCHES", 2)
    with pytest.raises(InvalidModel, match="匹配超过预算"):
        gap_geometry.motion(deck, {8}, 1, 200.0)


def test_refined_step_real_pressure_and_terminal_area(tmp_path: Path) -> None:
    bundle = _step(tmp_path, "cylinder", 1.21, profile="gap-refined")
    candidate = gap.detect(*bundle)
    (pair,) = candidate.pairs
    # 每 mm 投影宽度 5 段。两侧曲面各自离散，轴向段数不同。
    assert (pair.master_facets, pair.slave_facets) == (2 * 60 * 9, 2 * 50 * 7)
    assert 0.03999 < pair.gap_mm < 0.04 < pair.max_gap_mm < 0.04001
    model, deck, result = _solve(bundle, _settings(candidate), tmp_path / "refined")
    report = gap.precision(tmp_path / "refined" / "run", model, deck)
    metrics = report["metrics"]
    assert isinstance(metrics, list)
    measured = {entry["key"]: entry["value"] for entry in metrics}
    assert measured["first_closed_step"] == 8
    assert measured["contact_force_n"] == result.pairs[0].contact_force_n
    assert measured["max_pressure_mpa"] == result.pairs[0].max_pressure_mpa
    assert 0 < measured["local_pressure_mpa"] < measured["max_pressure_mpa"]
    assert measured["contact_area_mm2"] == pytest.approx(pair.area_mm2, rel=0.005)
