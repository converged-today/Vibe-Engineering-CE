"""第 04、12 章。AC-029/031/046 的双体库仑工况。合成几何与实算分开。"""

import json
import math
import os
from collections.abc import Iterator
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

import anyio
import pytest
from pydantic import ValidationError
from vibe_engineering.solver import contact_geometry, friction, model_run, step_mesh
from vibe_engineering.solver.model_input import Deck, InvalidModel

type Mesh = tuple[step_mesh.MeshSummary, bytes, bytes]
type Run = tuple[Path, friction.Frozen, Deck]


def _blocks(gap: float = 0, shift: float = 0) -> Mesh:
    """两块 12 × 8 × 6 mm，每块五个四面体。上块为体 1，乱序 CAD 面。"""
    nodes = ["*NODE"]
    cells = ["*ELEMENT,TYPE=C3D4,ELSET=SOLID"]
    faces = []
    for b in (0, 1):
        for i in range(8):
            x = -2 + (i % 2) * 12 + shift * b
            y = 3 + ((i // 2) % 2) * 8
            z = -4 + (i // 4) * 6 + (6 + gap) * b
            nodes.append(f"{8 * b + i + 1},{x},{y},{z}")
        for j, tet in enumerate(
            ((1, 2, 3, 5), (2, 4, 3, 8), (2, 5, 6, 8), (3, 7, 5, 8), (2, 3, 5, 8)), 1
        ):
            cells.append(f"{5 * b + j}," + ",".join(str(n + 8 * b) for n in tet))
        for j, pair in enumerate(
            (
                ((1, 4), (4, 1)),
                ((2, 2), (3, 4)),
                ((1, 2), (3, 1)),
                ((2, 3), (4, 2)),
                ((1, 1), (2, 1)),
                ((3, 3), (4, 3)),
            ),
            1,
        ):
            faces.append(
                {
                    "body": 2 - b,
                    "id": 40 + 10 * b + j,
                    "kind": "Plane",
                    "sides": [[5 * b + e, s] for e, s in pair],
                }
            )
    mesh = ("\n".join(nodes + cells) + "\n").encode()
    digest = sha256(mesh).hexdigest()
    topology = json.dumps(
        {"schema": 1, "mesh_sha256": digest, "faces": faces[::-1]}
    ).encode()
    summary = step_mesh.MeshSummary(
        mesh_id="a" * 64,
        input_sha256="c" * 64,
        mesh_sha256=digest,
        topology_sha256=sha256(topology).hexdigest(),
        nodes=16,
        elements=10,
        solids=2,
        order=1,
        element_type="C3D4",
        size_mm=12,
        requested_size_mm=12,
        fineness=5,
        bounds_mm=[-2, 3, -4, 10, 11, 8],
        volume_mm3=1152,
        mesh_volume_mm3=1152,
        source_unit="mm",
        min_quality=0.1,
        min_det_jac=576,
        worst_element=1,
    )
    return summary, mesh, topology


def _params(c: friction.Candidate) -> dict[str, object]:
    return c.model_dump(include=set(contact_geometry.Pair.model_fields)) | {
        "confirmed": True,
        "young_mpa": 210000,
        "poisson": 0.3,
        "friction": True,
        "use_friction": True,
        "mu": 0.1,
        "t_penalty_n_mm3": 100000,
        "compression_mm": 0.001,
        "tangential_mm": 0.002,
    }


def test_geometry_sides_and_displacement_path() -> None:
    s, mesh, topology = _blocks()
    c = friction.detect(s, mesh, topology)
    assert friction.inspect_mesh(s.mesh_id, mesh, topology) == c
    assert (
        c.candidate_sha256
        != contact_geometry.inspect(
            s.mesh_id, mesh, topology
        ).candidate.candidate_sha256
    )
    assert (c.master_body, c.slave_body, c.master_face, c.slave_face) == (2, 1, 46, 55)
    assert (c.support_face, c.load_face, c.height_mm, c.area_mm2) == (45, 56, 6, 96)
    settings = friction.Conditions.model_validate(_params(c))
    frozen, deck = friction.build(s, mesh, topology, settings)
    assert (frozen.nodes, frozen.elements, frozen.constrained_dofs) == (16, 10, 24)
    assert deck.fixed == {
        (n, d) for n in (1, 2, 3, 4, 13, 14, 15, 16) for d in (1, 2, 3)
    }
    assert not deck.loads and deck.normalized.isascii()
    assert b"NAME=BASE\n3,S3\n4,S3\n" in deck.normalized
    assert b"NAME=SLAB\n6,S1\n7,S1\n" in deck.normalized
    assert b"\n3500000\n*FRICTION\n0.1,100000\n" in deck.normalized
    assert b"TYPE=SURFACE TO SURFACE\nSLAB,BASE" in deck.normalized
    assert b"*TIE" not in deck.normalized and b"*CLOAD" not in deck.normalized
    first, second, end = deck.normalized.split(b"*END STEP")
    assert not end.strip() and b"TOP,3,3,-0.001" in first and b"TOP,1,1,0.002" in second
    assert b"CSTR,CDIS,CF" in first and b"U,RF" in first
    assert sha256(deck.normalized).hexdigest() == frozen.input_sha256
    assert friction.build(s, mesh, topology, settings) == (frozen, deck)
    assert friction.Frozen.model_validate_json(frozen.model_dump_json()) == frozen
    settings.mu = 0.2
    new, changed = friction.build(s, mesh, topology, settings)
    assert frozen.settings.mu == 0.1 and frozen.model_id != new.model_id
    assert b"*FRICTION\n0.2,100000" in changed.normalized


@pytest.mark.parametrize(
    ("gap", "shift", "reason"),
    [
        (-0.01, 0, "穿透"),
        (0.01, 0, "间隙"),
        (0, 12, "孤立"),
        (0, 0.5, "重合"),
    ],
)
def test_bad_pair(gap: float, shift: float, reason: str) -> None:
    with pytest.raises(InvalidModel, match=reason):
        friction.detect(*_blocks(gap, shift))


def test_recheck_topology_and_mesh() -> None:
    s, mesh, raw = _blocks()
    for changes in (
        {"solids": 3},
        {"order": 2},
        {"element_type": "C3D10"},
        {"nodes": 15},
        {"elements": 11},
        {"topology_sha256": None},
        {"mesh_sha256": "d" * 64},
    ):
        with pytest.raises(InvalidModel):
            friction.detect(s.model_copy(update=changes), mesh, raw)
    with pytest.raises(InvalidModel):
        friction.inspect_mesh(s.mesh_id, mesh + b"\n", raw)
    with pytest.raises(InvalidModel):
        friction.inspect_mesh("invalid", mesh, raw)
    topo = json.loads(raw)
    topo["faces"][1]["sides"][0] = [1, 3]
    with pytest.raises(InvalidModel, match="内部单元面"):
        friction.inspect_mesh(s.mesh_id, mesh, json.dumps(topo).encode())
    injected = mesh + b"*INCLUDE,INPUT=x\n"
    bad = json.loads(raw)
    bad["mesh_sha256"] = sha256(injected).hexdigest()
    with pytest.raises(InvalidModel):
        friction.inspect_mesh(s.mesh_id, injected, json.dumps(bad).encode())


@pytest.mark.parametrize(
    "bad",
    [
        {"confirmed": 1},
        {"friction": 1},
        {"use_friction": "true"},
        {"mu": True},
        {"mu": "0.1"},
        {"mu": 0},
        {"mu": 0.009},
        {"mu": 1.01},
        {"mu": math.nan},
        {"t_penalty_n_mm3": 0},
        {"t_penalty_n_mm3": math.inf},
        {"compression_mm": 0},
        {"poisson": 0.5},
        {"young_mpa": 1},
        {"tangential_mm": math.inf},
        {"filename": "other.inp"},
        {"command": "ccx"},
        {"guide": "xmin-ymin"},
        {"connector": "tie"},
        {"force_n": 1000},
    ],
)
def test_strict_settings(bad: dict[str, object]) -> None:
    params = _params(friction.detect(*_blocks()))
    with pytest.raises(ValidationError):
        friction.Conditions.model_validate(params | bad)


@pytest.mark.parametrize(
    ("bad", "reason"),
    [
        ({"confirmed": False}, "确认"),
        ({"friction": False}, "全局摩擦"),
        ({"use_friction": False}, "此对使用摩擦"),
        ({"use_friction": False, "friction": False}, "此对使用摩擦"),
        ({"master_face": 55}, "主从面"),
        ({"slave_face": 99}, "主从面"),
        ({"support_face": 46}, "冲突"),
        ({"load_face": 55}, "冲突"),
        ({"candidate_sha256": "e" * 64}, "候选"),
        ({"mesh_id": "f" * 64}, "网格"),
        ({"compression_mm": 1e-9}, "压紧量"),
        ({"compression_mm": 0.01}, "压紧量"),
        ({"tangential_mm": 0}, "切向位移"),
        ({"tangential_mm": -0.00601}, "切向位移"),
        ({"t_penalty_n_mm3": 349}, "切向罚系数"),
        ({"t_penalty_n_mm3": 3500001}, "切向罚系数"),
    ],
)
def test_freeze_blockers(bad: dict[str, object], reason: str) -> None:
    source = _blocks()
    settings = friction.Conditions.model_validate(
        _params(friction.detect(*source)) | bad
    )
    with pytest.raises(InvalidModel, match=reason):
        friction.build(*source, settings)


@pytest.fixture(scope="module")
def native() -> Iterator[dict[str, Run]]:
    gmsh = os.environ.get("VE_V1_GMSH") or os.environ.get("VE_STEP_GMSH")
    ccx = os.environ.get("VE_V1_CCX")
    if not (gmsh and ccx):
        pytest.skip("实算需配置已核验的 Gmsh 4.15.2 和 CalculiX 2.24。")

    async def connected() -> bool:
        return False

    source = (
        Path(__file__).resolve().parents[2] / "examples/personal-v1/contact-stack.step"
    )
    with TemporaryDirectory(prefix="ve-friction-") as temp:
        root = step_mesh.mesh_root(Path(temp))
        summary = anyio.run(
            step_mesh.create_mesh,
            root,
            Path(gmsh),
            source.read_bytes(),
            0.0,
            1,
            5,
            connected,
        )
        _, mesh = step_mesh.read_mesh(root, summary.mesh_id)
        topo = step_mesh.read_topology(root, summary.mesh_id)
        params = _params(friction.detect(summary, mesh, topo))
        cases = {
            "slip": {},
            "mu2": {"mu": 0.2},
            "reverse": {"tangential_mm": -0.002},
            "stick": {"tangential_mm": 0.00005},
            "soft": {"tangential_mm": 0.00005, "t_penalty_n_mm3": 10000},
            "uniaxial": {"poisson": 0.0},
        }
        runs = {}
        for name, changes in cases.items():
            settings = friction.Conditions.model_validate(params | changes)
            frozen, deck = friction.build(summary, mesh, topo, settings)
            folder = Path(temp) / name
            folder.mkdir()
            assert model_run.solve(Path(ccx), folder, deck, lambda pid: None) == 0
            runs[name] = (folder / "run", frozen, deck)
        yield runs


def test_real_ccx_coulomb_and_independent_references(native: dict[str, Run]) -> None:
    results = {name: friction.extract(*run) for name, run in native.items()}
    for r in results.values():
        assert r.increments == 5 and r.iterations == sum(
            x.iterations for x in r.history
        )
        assert all(h.balance_error < 0.001 and h.contact_points > 0 for h in r.history)
        assert r.contact_area_mm2 == pytest.approx(100, rel=0.005)
        assert r.max_pressure_mpa > 0 and r.max_shear_mpa > 0
        assert r.reaction_z_n == pytest.approx(r.contact_force_n, rel=0.001)
        assert friction.Results.model_validate_json(r.model_dump_json()) == r
    slip = results["slip"]
    assert [x.state for x in slip.history] == ["stick", "mixed", "slip", "slip", "slip"]
    assert slip.max_displacement_mm == pytest.approx(math.hypot(0.002, 0.001))
    assert 0 < slip.history[1].sliding_points < slip.history[1].contact_points
    assert slip.reaction_x_n < 0 < results["reverse"].reaction_x_n
    for name in ("slip", "mu2", "reverse", "uniaxial"):
        r = results[name]
        assert r.sliding_points == r.contact_points
        assert r.shear_force_n == pytest.approx(
            native[name][1].settings.mu * r.contact_force_n, rel=0.001
        )
        assert abs(r.reaction_x_n) == pytest.approx(r.shear_force_n, rel=0.001)
    assert results["mu2"].shear_force_n == pytest.approx(
        2 * slip.shear_force_n, rel=0.005
    )
    stick, soft = results["stick"], results["soft"]
    assert stick.state == soft.state == "stick"
    assert 0 < soft.shear_force_n < stick.shear_force_n < slip.shear_force_n
    assert stick.max_shear_mpa == pytest.approx(
        100000 * stick.max_tangential_mm, rel=3e-6
    )
    # 泊松比为零、单向压缩时，两层材料和界面法向罚弹簧串联。
    ref = 100 * 0.001 / (2 * 10 / 210000 + 1 / 2100000)
    preload = results["uniaxial"].history[0]
    assert preload.contact_force_n == pytest.approx(ref, rel=0.001)
    assert preload.reaction_z_n == pytest.approx(ref, rel=0.001)
    assert abs(preload.reaction_x_n) < ref * 1e-5


def test_bad_or_partial_results(native: dict[str, Run], tmp_path: Path) -> None:
    original, model, deck = native["slip"]
    files = {n: (original / n).read_bytes() for n in ("mod.inp", *friction.OUTPUTS)}
    for name, content in files.items():
        (tmp_path / name).write_bytes(content)
    assert friction.extract(tmp_path, model, deck).state == "slip"
    dat = files["mod.dat"]
    lines = dat.splitlines()

    def corrupt(title: bytes, column: int, value: bytes, occurrence: int = -1) -> bytes:
        index = [i for i, line in enumerate(lines) if title in line][occurrence] + 2
        fields = lines[index].split()
        assert fields[column] != value
        fields[column] = value
        return b"\n".join([*lines[:index], b" ".join(fields), *lines[index + 1 :]])

    for name, damaged in [
        ("ccx.log", files["ccx.log"].replace(b"Job finished", b"stopped")),
        ("ccx.log", (native["mu2"][0] / "ccx.log").read_bytes()),
        ("mod.inp", files["mod.inp"].replace(b"*FRICTION", b"*INVALID!")),
        ("mod.sta", files["mod.sta"][:-50]),
        ("mod.cvg", files["mod.cvg"][:-52]),
        ("mod.frd", files["mod.frd"][:-10]),
        ("mod.frd", (native["mu2"][0] / "mod.frd").read_bytes()),
        ("mod.dat", dat[: dat.rfind(b"INCREMENT")]),
        ("mod.dat", corrupt(b"contact stress", 2, b"-1")),
        ("mod.dat", corrupt(b"contact stress", 3, b"1000")),
        ("mod.dat", corrupt(b"contact stress", 4, b"0", 0)),
        ("mod.dat", corrupt(b"contact stress", 1, b"0")),
        ("mod.dat", corrupt(b"relative contact displacement", 2, b"1")),
        ("mod.dat", corrupt(b"relative contact displacement", 3, b"-1")),
        ("mod.dat", corrupt(b"relative contact displacement", 3, b"1")),
        ("mod.dat", corrupt(b"total surface force", 0, b"0")),
        ("mod.dat", corrupt(b"shear force (size)", 2, b"0")),
        ("mod.dat", corrupt(b"forces (fx", 1, b"10000")),
        ("mod.dat", corrupt(b"displacements (vx", 2, b"NaN")),
    ]:
        path = tmp_path / name
        path.write_bytes(damaged)
        with pytest.raises(ValueError):
            friction.extract(tmp_path, model, deck)
        path.write_bytes(files[name])
    with pytest.raises(ValueError):
        friction.extract(tmp_path, native["mu2"][1], deck)
    with pytest.raises(ValueError):
        friction.extract(tmp_path, model.model_copy(update={"slave_face": 99}), deck)
