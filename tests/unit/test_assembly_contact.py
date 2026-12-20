"""第 04、10、12 章，AC-029/031/046 的计算部分。合成网格与实际 OCC/CCX 分开。"""

import asyncio
import json
import math
import os
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

import pytest
from pydantic import ValidationError
from vibe_engineering.solver import assembly as asm
from vibe_engineering.solver import model_run, step_mesh
from vibe_engineering.solver.model_input import InvalidModel, parse_model
from vibe_engineering.solver.step_mesh import MeshSummary

type Box = tuple[float, float, float, float, float, float]
type Bundle = tuple[MeshSummary, bytes, bytes]
STACK: list[Box] = [
    (0, 0, 0, 10, 10, 10),
    (0, 0, 10, 10, 10, 10),
    (0, 0, 20, 10, 10, 10),
]


def _boxes(boxes: list[Box], *, rotate: bool = False) -> Bundle:
    # 每体单独编号，面序打乱。每个六面体绕一根对角线分成六个正向四面体。
    lines = ["*NODE"]
    elements = ["*ELEMENT,TYPE=C3D4,ELSET=SOLID"]
    faces = []
    for k, (x, y, z, w, d, h) in enumerate(boxes):
        for i in range(8):
            u, v, t = x + w * (i & 1), y + d * ((i >> 1) & 1), z + h * (i >> 2)
            if rotate:
                u, v, t = t + 5, u - 3, v + 2
            lines.append(f"{8 * k + i + 1},{u},{v},{t}")
        for j, (p, q) in enumerate(((2, 4), (4, 3), (3, 7), (7, 5), (5, 6), (6, 2)), 1):
            elements.append(
                f"{6 * k + j}," + ",".join(str(8 * k + r) for r in (1, p, q, 8))
            )
        for j, (a, b, s) in enumerate(
            ((3, 4, 1), (1, 6, 3), (5, 6, 1), (2, 3, 3), (1, 2, 1), (4, 5, 3)), 1
        ):
            faces.append(
                {
                    "id": 40 + 6 * k + j,
                    "body": len(boxes) - k,
                    "kind": "Plane",
                    "sides": [[6 * k + a, s], [6 * k + b, s]],
                }
            )
    mesh = ("\n".join(lines + elements) + "\n").encode()
    digest = sha256(mesh).hexdigest()
    raw = json.dumps(
        {"schema": 1, "mesh_sha256": digest, "faces": faces[::-1]}
    ).encode()
    n = len(boxes)
    summary = MeshSummary(
        nodes=8 * n,
        elements=6 * n,
        solids=n,
        size_mm=2.5,
        bounds_mm=[0.0, 0.0, 0.0, 10.0, 10.0, 30.0],
        min_quality=0.1,
        min_det_jac=100.0,
        worst_element=1,
        volume_mm3=1000.0 * n,
        mesh_volume_mm3=1000.0 * n,
        mesh_id="b" * 64,
        input_sha256="c" * 64,
        mesh_sha256=digest,
        topology_sha256=sha256(raw).hexdigest(),
        source_unit="mm",
        order=1,
        fineness=5,
        requested_size_mm=2.5,
        element_type="C3D4",
    )
    return summary, mesh, raw


def _settings(c: asm.Candidate, **kwargs: Any) -> asm.Conditions:
    data = {
        "mesh_id": c.mesh_id,
        "candidate_sha256": c.candidate_sha256,
        "confirmed": True,
        "pairs": [
            {
                "master_face": p.master_face,
                "slave_face": p.slave_face,
                "confirmed": True,
            }
            for p in c.pairs
        ],
        "support_face": c.support_face,
        "load_face": c.load_face,
        "guide": "two-point",
        "young_mpa": 210000.0,
        "poisson": 0.3,
        "force_n": 1000.0,
    }
    return asm.Conditions.model_validate(data | kwargs)


@pytest.mark.parametrize("rotate", [False, True])
def test_clipped_triangles_and_independent_dofs(rotate: bool) -> None:
    bundle = _boxes(
        [STACK[0], (1, 0, 10, 10, 10, 5), (2, 1, 15, 7, 8, 3)], rotate=rotate
    )
    summary, mesh, raw = bundle
    c = asm.detect(*bundle)
    assert c == asm.inspect_mesh(summary.mesh_id, mesh, raw)
    assert sorted(p.area_mm2 for p in c.pairs) == pytest.approx([56, 90])
    assert all(p.partial and p.normal_dot == -1 and p.gap_mm == 0 for p in c.pairs)
    assert c.axis == ([1, 0, 0] if rotate else [0, 0, 1])
    assert len(c.guides) == 3
    f, deck = asm.build(*bundle, _settings(c))
    assert (f.nodes, f.elements, f.constrained_dofs) == (24, 18, 13)
    assert f.settings == _settings(c)
    assert (
        f.model_id.startswith("assembly-")
        and sha256(deck.normalized).hexdigest() == f.input_sha256
    )
    assert {n for n, d in deck.fixed if d == 3} == {1, 2, 3, 4}
    assert not set(deck.loads) & deck.fixed and math.fsum(
        deck.loads.values()
    ) == pytest.approx(-1000.0)
    assert (
        deck.normalized.count(b"*CONTACT PAIR,INTERACTION=LAW,TYPE=SURFACE TO SURFACE")
        == 2
    )
    assert deck.normalized.count(b"*CONTACT PRINT") == 2
    assert b"*TIE" not in deck.normalized and b"*EQUATION" not in deck.normalized
    with pytest.raises(InvalidModel):
        parse_model(deck.normalized.decode())
    assert asm.build(*bundle, _settings(c, force_n=500))[0].model_id != f.model_id


@pytest.mark.parametrize(
    ("boxes", "reason"),
    [
        ([STACK[0], (0, 0, 9.98, 10, 10, 10)], "穿透"),
        ([STACK[0], (1, 1, 1, 2, 2, 2)], "穿透"),
        ([STACK[0], (0, 0, 10.02, 10, 10, 10)], "间隙"),
        ([STACK[0], (10, 0, 10, 10, 10, 10)], "孤立"),
        (STACK + [(60, 60, 60, 2, 3, 5)], "孤立"),
        ([STACK[0], (6, 0, 10, 10, 10, 10)], "稳定"),
        ([STACK[0], (8, 0, 10, 10, 10, 10), STACK[2]], "倾覆"),
        (STACK + [(10, 0, 10, 10, 10, 10)], "线点"),
        (STACK + [(10, 0, 12, 10, 10, 6)], "不平行"),
        ([STACK[0], STACK[1], (0, 0, 35, 10, 10, 10), (0, 0, 45, 10, 10, 10)], "孤立"),
    ],
)
def test_interference_gap_and_unstable(boxes: list[Box], reason: str) -> None:
    with pytest.raises(InvalidModel, match=reason):
        asm.detect(*_boxes(boxes))


def test_gap_is_measured_only_for_overlapping_projections() -> None:
    for rotate in (False, True):
        with pytest.raises(InvalidModel, match=r"间隙 0\.02 mm"):
            asm.detect(*_boxes([STACK[0], (1, 0, 10.02, 10, 10, 10)], rotate=rotate))
        with pytest.raises(InvalidModel, match="孤立") as err:
            asm.detect(*_boxes([STACK[0], (15, 0, 10.02, 10, 10, 10)], rotate=rotate))
        assert "0.02 mm" not in str(err.value)


def test_bad_topology_and_conflicting_boundary() -> None:
    m, mesh, raw = _boxes(STACK)
    for changes in (
        {"order": 2},
        {"solids": 2},
        {"nodes": 8},
        {"elements": 1},
        {"mesh_sha256": "0" * 64},
        {"topology_sha256": None},
    ):
        with pytest.raises(InvalidModel):
            asm.detect(m.model_copy(update=changes), mesh, raw)
    for bad in (
        {"body": 2},
        {"sides": [[1, 1], [1, 1]]},
        {"sides": [[1, 2]]},
        {"sides": [[1, True]]},
        {"id": 41},
        {"sides": [[300, 1]]},
        {"path": "mod.inp"},
    ):
        topo = json.loads(raw)
        topo["faces"][0].update(bad)
        with pytest.raises(InvalidModel):
            asm.inspect_mesh(m.mesh_id, mesh, json.dumps(topo).encode())
    with pytest.raises(InvalidModel):
        asm.inspect_mesh(
            m.mesh_id, mesh, raw.replace(b'"schema":', b'"schema":1,"schema":')
        )
    c = asm.detect(m, mesh, raw)
    s = _settings(c)
    p, q = s.pairs
    for changed in (
        {"confirmed": False},
        {"mesh_id": "9" * 64},
        {"candidate_sha256": "0" * 64},
        {"load_face": c.support_face},
        {"support_face": c.pairs[0].master_face},
        {"force_n": 1e9},
        {"pairs": [p]},
        {"pairs": [p, p]},
        {"pairs": [p, q.model_copy(update={"confirmed": False})]},
        {"pairs": [p, q.model_copy(update={"master_face": q.slave_face})]},
    ):
        with pytest.raises(InvalidModel):
            asm.build(m, mesh, raw, _settings(c, **changed))
    for change in (
        {"confirmed": 1},
        {"guide": "free"},
        {"force_n": float("nan")},
        {"poisson": 0.5},
        {"young_mpa": "1000"},
        {"command": "ccx"},
        {"pairs": [p.model_dump() | {"extra": "xyz"}]},
    ):
        with pytest.raises(ValidationError):
            _settings(c, **change)


def _run(
    bundle: Bundle, settings: asm.Conditions, path: Path
) -> tuple[asm.Frozen, asm.Results]:
    solver = os.getenv("VE_V1_CCX")
    if not solver:
        pytest.skip("设置 VE_V1_CCX 以运行 CCX 2.24。")
    f, deck = asm.build(*bundle, settings)
    assert model_run.solve(Path(solver), path, deck, lambda pid: None) == 0
    return f, asm.extract(path / "run", f, deck)


def test_three_solids_series_solution_and_corrupt_evidence() -> None:
    bundle = _boxes(STACK, rotate=True)
    s = _settings(asm.detect(*bundle), poisson=0.0)
    with TemporaryDirectory(prefix="ve-b6-") as tmp:
        path = Path(tmp)
        f, r = _run(bundle, s, path)
        # 泊松比为零，三体等截面杆与两个罚弹簧串联。无侧向载荷。
        expected = s.force_n / 100 * (30 / s.young_mpa + 2 / f.penalty_n_mm3)
        assert r.max_displacement_mm == pytest.approx(expected, rel=5e-4)
        assert [p.contact_force_n for p in r.pairs] == pytest.approx(
            [1000, 1000], rel=1e-4
        )
        assert r.reaction_n == pytest.approx(1000, rel=1e-4)
        assert f == asm.Frozen.model_validate_json(f.model_dump_json())
        _, deck = asm.build(*bundle, s)
        run = path / "run"
        for name in ("mod.inp", *asm.OUTPUTS):
            file = run / name
            raw = file.read_bytes()
            file.write_bytes(raw[: len(raw) // 2])
            with pytest.raises(ValueError):
                asm.extract(run, f, deck)
            file.write_bytes(raw)
        file = run / "mod.dat"
        raw = file.read_bytes()
        for old, new in (
            (b"INCREMENT     1", b"INCREMENT     2"),
            (b"slave set S2", b"slave set S1"),
            (b"-1.000000E+03", b"-2.000000E+03"),
            (b"contact stress", b"contact xxxxxx"),
        ):
            assert old in raw
            file.write_bytes(raw.replace(old, new))
            with pytest.raises(ValueError):
                asm.extract(run, f, deck)
        file.write_bytes(raw)
        assert asm.extract(run, f, deck) == r


@pytest.mark.parametrize(
    ("name", "size"),
    [
        ("rings", 2.5),
        ("tilted", 2.5),
        ("bridge", 2.5),
        ("wedges", 2.5),
        ("wedges", 0.0),
    ],
)
def test_step_assembly_real_contact(name: str, size: float, tmp_path: Path) -> None:
    gmsh = os.getenv("VE_STEP_GMSH")
    if not gmsh:
        pytest.skip("设置 VE_STEP_GMSH 和 VE_V1_CCX 以运行原生链路。")

    async def connected() -> bool:
        return False

    src = (
        Path(__file__).parents[2] / "examples" / "personal-v1" / f"assembly-{name}.step"
    )
    root = step_mesh.mesh_root(
        tmp_path / ("装配接触 长目录 " * 18 + "甲") / ("原始网格 " * 15 + "乙")
    )
    m = asyncio.run(
        step_mesh.create_mesh(root, Path(gmsh), src.read_bytes(), size, 1, 5, connected)
    )
    _, mesh = step_mesh.read_mesh(root, m.mesh_id)
    raw = step_mesh.read_topology(root, m.mesh_id)
    c = asm.detect(m, mesh, raw)
    assert c == asm.inspect_mesh(m.mesh_id, mesh, raw)
    assert len(c.pairs) == (4 if name == "bridge" else 2)
    assert all(
        p.partial == (name != "wedges") and p.normal_dot == pytest.approx(-1)
        for p in c.pairs
    )
    if name == "tilted":
        assert c.axis[2] == pytest.approx(math.cos(math.radians(38)))
    with TemporaryDirectory(prefix="ve-b6-") as tmp:
        f, r = _run((m, mesh, raw), _settings(c), Path(tmp))
        if name == "wedges":
            _, deck = asm.build(m, mesh, raw, f.settings)
            run = Path(tmp) / "run"
            for filename in ("mod.sta", "mod.cvg", "mod.frd"):
                file = run / filename
                original = file.read_bytes()
                if filename == "mod.frd":
                    head, tail = original.split(b"    1PSTEP")
                    altered = (
                        head
                        + b"    1PSTEP"
                        + tail.replace(
                            b"           2           1", b"           1           1", 1
                        )
                    )
                    assert altered != original
                else:
                    altered = b"\n".join(original.splitlines()[:-1])
                file.write_bytes(altered)
                with pytest.raises(ValueError):
                    asm.extract(run, f, deck)
                file.write_bytes(original)
    assert f.nodes == m.nodes and r.contact_points == sum(
        p.contact_points for p in r.pairs
    )
    assert r.iterations >= 2 and r.max_overclosure_mm > 0 and r.max_displacement_mm > 0
    assert r.reaction_n == pytest.approx(1000, rel=0.001)
    assert r.balance_error < 0.001
    assert all(
        p.max_pressure_mpa > 0 and 0 < p.contact_area_mm2 <= q.area_mm2 * 1.005
        for p, q in zip(r.pairs, c.pairs, strict=True)
    )
    if name == "bridge":
        for master in {p.master_face for p in c.pairs}:
            assert sum(
                p.contact_force_n for p in r.pairs if p.master_face == master
            ) == pytest.approx(1000, rel=0.001)
        assert all(450 < p.contact_force_n < 550 for p in r.pairs)
    elif name == "wedges":
        # 两个界面斜率分别为 8% 和 -6%。力的轴向投影为施加合力。
        assert sorted(p.contact_force_n for p in r.pairs) == pytest.approx(
            [1000 * math.hypot(1, slope) for slope in (0.06, 0.08)], rel=1e-5
        )
    else:
        assert [p.contact_force_n for p in r.pairs] == pytest.approx(
            [1000, 1000], rel=0.001
        )
