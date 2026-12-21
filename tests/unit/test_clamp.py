"""第 04、05、10、12 章，AC-031/046/053。螺栓夹紧、锁长和脱开。"""

import asyncio
import json
import math
import os
import re
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError
from vibe_engineering.solver import clamp, connector, model_run, step_mesh
from vibe_engineering.solver.assembly_geometry import _geometry_map
from vibe_engineering.solver.model_input import Deck, InvalidModel
from vibe_engineering.solver.step_mesh import MeshSummary

type Bundle = tuple[MeshSummary, bytes, bytes]
type Data = dict[str, Any]
PAIR = {"master_face": 3, "slave_face": 9, "confirmed": True}


def _bolt(mesh_id: str) -> Data:
    return {
        "id": "bolt_1",
        "mesh_id": mesh_id,
        "name": "螺栓 1",
        "type": "bolt",
        "enabled": True,
        "behavior": "RBE3",
        "boltType": "nut",
        "head": 12,
        "headEdge": 11,
        "nut": 6,
        "nutEdge": 5,
        "diameter": 0.006,
        "young": 205e9,
        "poisson": 0.28,
        "density": 7870.0,
        "preload": True,
        "force": 1000.0,
        "display": {
            "diameter": {"unit": "mm", "text": "6"},
            "young": {"unit": "GPa", "text": "205"},
            "poisson": {"unit": "", "text": "0.28"},
            "density": {"unit": "kg/m³", "text": "7870"},
            "force": {"unit": "kN", "text": "1.0"},
        },
    }


def _request(mesh_id: str = "a" * 64, digest: str = "b" * 64, **changes: Any) -> Data:
    return {
        "mesh_id": mesh_id,
        "candidate_sha256": digest,
        "young_mpa": 210000.0,
        "poisson": 0.3,
        "support_face": 2,
        "load_face": 8,
        "force_n": [0.0, 0.0, 200.0],
        "confirmed": True,
        "pairs": [PAIR.copy()],
        "connectors": [_bolt(mesh_id)],
    } | changes


def test_strict_json_round_trip_preserves_units_and_inactive_fields() -> None:
    data = _request()
    data["connectors"].append(
        {
            "id": "pin",
            "mesh_id": data["mesh_id"],
            "name": "销",
            "enabled": False,
            "type": "pin",
            "behavior": "RBE2",
            "interaction": "body",
            "faces": [5, 11],
            "rotation": "free",
            "axial": "rigid",
        }
    )
    s = clamp.Conditions.model_validate_json(json.dumps(data), strict=True)
    assert (
        data
        == s.model_dump()
        == s.model_dump(mode="json")
        == json.loads(s.model_dump_json())
    )
    assert clamp.Conditions.model_validate(s.model_dump()) == s


@pytest.mark.parametrize(
    "changes",
    [
        {"confirmed": False},
        {"confirmed": 1},
        {"pairs": []},
        {"pairs": [PAIR | {"confirmed": False}]},
        {"pairs": [PAIR | {"confirmed": 1}]},
        {"pairs": [PAIR | {"friction": 0.2}]},
        {"connectors": []},
        {"young_mpa": True},
        {"force_n": [0, 1]},
        {"force_n": [0, 1, float("inf")]},
        {"support_face": None},
        {"load_face": False},
        {"contact": True},
    ],
)
def test_rejects_incomplete_or_unsupported_settings(changes: Data) -> None:
    with pytest.raises(ValidationError):
        clamp.Conditions.model_validate(_request(**changes))


@pytest.mark.parametrize(
    "changes",
    [
        {"mesh_id": "c" * 64},
        {"force": 0.0},
        {"force": True},
        {"force": 900.0},
        {"force": None},
        {"preload": False},
        {"thread": None},
        {"nutEdge": None},
        {"display": None},
        {"path": "other.inp"},
    ],
)
def test_rejects_hidden_stale_or_inconsistent_b6_fields(changes: Data) -> None:
    with pytest.raises(ValidationError):
        clamp.Conditions.model_validate(
            _request(connectors=[_bolt("a" * 64) | changes])
        )


def _native(
    work: Path,
    name: str = "clamp-flanges",
    order: int = 1,
    *,
    size: float = 3.0,
    profile: str | None = None,
) -> Bundle:
    if not (gmsh := os.getenv("VE_STEP_GMSH")):
        pytest.skip("设置 VE_STEP_GMSH 验证原生 STEP。")

    async def disconnected() -> bool:
        return False

    src = Path(__file__).parents[2] / f"examples/personal-v1/{name}.step"
    root = step_mesh.mesh_root(work)
    s = asyncio.run(
        step_mesh.create_mesh(
            root,
            Path(gmsh),
            src.read_bytes(),
            size,
            order,
            5,
            disconnected,
            profile=profile,
        )
    )
    return (
        s,
        step_mesh.read_mesh(root, s.mesh_id)[1],
        step_mesh.read_topology(root, s.mesh_id),
    )


@pytest.fixture(scope="module")
def mesh(tmp_path_factory: pytest.TempPathFactory) -> Bundle:
    return _native(tmp_path_factory.mktemp("clamp"))


@pytest.fixture(scope="module")
def candidate(mesh: Bundle) -> clamp.Candidate:
    return clamp.detect(*mesh)


def _settings(c: clamp.Candidate, **changes: Any) -> clamp.Conditions:
    return clamp.Conditions.model_validate(
        _request(c.mesh_id, c.candidate_sha256, **changes)
    )


def test_b6_display_validate_build_freeze_and_two_step_deck(
    mesh: Bundle, candidate: clamp.Candidate
) -> None:
    c = candidate
    assert c == clamp.inspect_mesh(c.mesh_id, *mesh[1:])
    assert c.bodies == [1, 2] and (c.support_face, c.load_face) == (2, 8)
    assert [f.face for f in c.faces] == [2, 6, 8, 12]
    assert (
        len(c.pairs) == 1 and c.pairs[0].gap_mm == 0 and 660 < c.pairs[0].area_mm2 < 680
    )
    data = _request(c.mesh_id, c.candidate_sha256)
    # 另一个同孔对象停用，保留其配置，禁止生成第二套约束。
    data["connectors"].append(
        _bolt(c.mesh_id) | {"enabled": False, "id": "b2", "name": "备用"}
    )
    s = clamp.Conditions.model_validate(data)
    clamp.validate_settings(c.mesh_id, *mesh[1:], s)
    m, deck = clamp.build(*mesh, s)
    assert s.model_dump() == m.settings.model_dump() == data
    assert m == clamp.Frozen.model_validate_json(m.model_dump_json(), strict=True)
    assert m == clamp.build(*mesh, s)[0]
    assert m.active == connector.validate_mesh(
        c.mesh_id,
        *mesh[1:],
        connector.ConnectorSet(mesh_id=c.mesh_id, connectors=s.connectors),
    )
    assert re.fullmatch(r"clamp-[a-f0-9]{64}", m.model_id)
    assert (
        (m.nodes, m.elements)
        == (mesh[0].nodes, mesh[0].elements)
        == (len(deck.points), len(deck.cells))
    )
    assert (m.auxiliary_nodes, m.spring_elements, m.equations) == (7, 6, 6)
    assert len(m.active) == 1 and m.active[0].id == "bolt_1"
    assert m.input_sha256 == sha256(deck.normalized).hexdigest()
    header, one, two = deck.normalized.decode("ascii").split("*STEP\n")
    lock = m.lock_nodes["bolt_1"]
    assert header.count("*CONTACT PAIR") == 1 and "S1,M1" in header
    assert header.count("*EQUATION") == 6 and header.count("TYPE=SPRING1") == 6
    assert f"*CLOAD\n{lock},1,1000\n*NODE PRINT" in one
    assert "CSTR,CDIS,CF" in one
    assert f"*BOUNDARY,FIXED\n{lock},1,1\n*CLOAD,OP=NEW" in two
    assert sum(deck.loads.values()) == pytest.approx(200.0)
    assert "*TIE" not in header and "bolt_1" not in header


@pytest.mark.parametrize(
    ("changes", "reason"),
    [
        ({"pairs": [PAIR, PAIR]}, "主从面"),
        ({"pairs": [PAIR | {"slave_face": 3, "master_face": 9}]}, "主从面"),
        ({"candidate_sha256": "d" * 64}, "已变更"),
        ({"support_face": 3}, "接触面"),
        ({"load_face": 6}, "不同的实体"),
        ({"load_face": 12}, "重复使用"),
        ({"support_face": 5}, "候选平面"),
        ({"force_n": [0, 0, 0]}, "外载"),
    ],
)
def test_rejects_stale_reviews_and_overlapping_loads(
    mesh: Bundle, candidate: clamp.Candidate, changes: Data, reason: str
) -> None:
    with pytest.raises(InvalidModel, match=reason):
        clamp.validate_settings(
            candidate.mesh_id, *mesh[1:], _settings(candidate, **changes)
        )


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        ("disabled", "启用"),
        ("no-preload", "预紧"),
        ("oversize", "直径"),
        ("external", "共节点|完整通孔"),
        ("duplicate", "重复使用"),
        ("screw", "共节点"),
        ("pin", "接地销"),
        ("wrong-end", "圆边|重复使用"),
    ],
)
def test_rejects_invalid_holes_or_duplicate_couplings(
    mesh: Bundle, candidate: clamp.Candidate, change: str, reason: str
) -> None:
    c = candidate
    item = _bolt(c.mesh_id)
    del item["display"]
    items = [item]
    if change == "disabled":
        item["enabled"] = False
    elif change == "no-preload":
        item["preload"] = False
        del item["force"]
    elif change == "oversize":
        item["diameter"] = 0.007
    elif change == "external":
        item.update(headEdge=10, nutEdge=4)
    elif change == "duplicate":
        items.append(item | {"id": "b2", "name": "重复"})
    elif change == "screw":
        del item["nut"], item["nutEdge"]
        item.update(boltType="screw", thread=5)
    elif change == "pin":
        items.append(
            {
                "id": "pin",
                "mesh_id": c.mesh_id,
                "name": "接地",
                "enabled": True,
                "type": "pin",
                "behavior": "RBE2",
                "interaction": "ground",
                "faces": [1],
                "rotation": "rigid",
                "axial": "rigid",
            }
        )
    else:
        item["headEdge"] = 7
    with pytest.raises(InvalidModel, match=reason):
        clamp.build(*mesh, _settings(c, connectors=items))


def test_rejects_mesh_identity_or_side_tampering(mesh: Bundle) -> None:
    s, m, t = mesh
    with pytest.raises(InvalidModel):
        clamp.detect(s.model_copy(update={"input_sha256": "a" * 64}), m, t)
    with pytest.raises(InvalidModel):
        clamp.detect(s, m + b"\n", t)
    data = json.loads(t)
    data["faces"][0]["sides"].append(data["faces"][1]["sides"][0])
    with pytest.raises(InvalidModel):
        clamp.inspect_mesh(s.mesh_id, m, json.dumps(data).encode())


def test_rejects_initial_penetration_even_with_consistent_topology_digest(
    mesh: Bundle,
) -> None:
    summary, raw, topology = mesh
    body = _geometry_map(raw, topology).nodes[2]
    lines = raw.decode("ascii").splitlines()
    for n in body:
        xyz, z = lines[n].rsplit(",", 1)
        lines[n] = f"{xyz},{float(z) - 0.1:.14g}"
    moved = ("\n".join(lines) + "\n").encode("ascii")
    data = json.loads(topology)
    data["mesh_sha256"] = sha256(moved).hexdigest()
    with pytest.raises(InvalidModel, match="穿透"):
        clamp.inspect_mesh(summary.mesh_id, moved, json.dumps(data).encode())


def test_initial_clearance_is_not_clamped_by_an_artificial_tie(tmp_path: Path) -> None:
    with pytest.raises(InvalidModel, match="间隙|孤立"):
        clamp.detect(*_native(tmp_path, "connector-pins"))


def test_quadratic_elements_not_silently_downgraded(tmp_path: Path) -> None:
    with pytest.raises(InvalidModel, match="C3D4"):
        clamp.detect(*_native(tmp_path, order=2))


@dataclass
class Run:
    path: Path
    model: clamp.Frozen
    deck: Deck
    result: clamp.Results


def _solve(path: Path, mesh: Bundle, s: clamp.Conditions) -> Run:
    if not (solver := os.getenv("VE_V1_CCX")):
        pytest.skip("设置 VE_V1_CCX 验证实际夹紧和传力。")
    model, deck = clamp.build(*mesh, s)
    assert model_run.solve(Path(solver), path, deck, lambda _: None) == 0
    out = path / "run"
    r = clamp.extract(out, model, deck)
    assert r == clamp.Results.model_validate_json(r.model_dump_json(), strict=True)
    assert r.reaction_n == pytest.approx([-v for v in s.force_n], abs=0.001)
    assert r.preload.reaction_n == pytest.approx([0, 0, 0], abs=0.001)
    assert max(r.balance_error, r.preload.balance_error) <= 0.001
    return Run(out, model, deck, r)


@pytest.fixture(scope="module")
def closed(
    tmp_path_factory: pytest.TempPathFactory, mesh: Bundle, candidate: clamp.Candidate
) -> Run:
    return _solve(tmp_path_factory.mktemp("clamped"), mesh, _settings(candidate))


def test_two_pads_can_open_independently(tmp_path: Path) -> None:
    mesh = _native(tmp_path, "clamp-pads")
    c = clamp.detect(*mesh)
    base = _bolt(c.mesh_id)
    del base["display"]
    base["diameter"] = 0.005
    left = base | {
        "id": "left",
        "name": "左栓",
        "head": 27,
        "headEdge": 31,
        "nut": 13,
        "nutEdge": 15,
        "force": 800.0,
    }
    right = base | {
        "id": "right",
        "name": "右栓",
        "head": 28,
        "headEdge": 32,
        "nut": 14,
        "nutEdge": 16,
        "force": 600.0,
    }
    pairs = [
        {"master_face": 11, "slave_face": 29, "confirmed": True},
        {"master_face": 12, "slave_face": 30, "confirmed": True},
    ]
    s = _settings(
        c,
        connectors=[left, right],
        support_face=5,
        load_face=19,
        force_n=[0.0, 0.0, 1300.0],
        pairs=pairs,
    )
    with pytest.raises(InvalidModel, match="主从面"):
        clamp.build(*mesh, s.model_copy(update={"pairs": s.pairs[:1]}))
    case = _solve(tmp_path, mesh, s)
    with pytest.raises(ValueError, match="单接触对"):
        clamp.precision(case.path, case.model, case.deck)
    r = case.result
    assert all(p.contact_points > 0 and p.contact_area_mm2 > 0 for p in r.preload.pairs)
    assert [(p.slave_face, p.separated) for p in r.pairs] == [(29, False), (30, True)]
    assert r.contact_points == r.pairs[0].contact_points > 0
    assert r.pairs[1].contact_force_n == r.pairs[1].contact_area_mm2 == 0.0
    assert sum(b.axial_force_n for b in r.connectors) - r.pairs[0].force_n[
        2
    ] == pytest.approx(1300.0, abs=0.002)


def test_stepped_threaded_end_and_reversed_contact_normal(tmp_path: Path) -> None:
    mesh = _native(tmp_path, "clamp-screw")
    c = clamp.detect(*mesh)
    screw = _bolt(c.mesh_id)
    del screw["nut"], screw["nutEdge"]
    screw.update(boltType="screw", thread=8, head=14, headEdge=13)
    s = _settings(
        c,
        connectors=[screw],
        load_face=10,
        pairs=[PAIR | {"master_face": 11, "slave_face": 3}],
    )
    r = _solve(tmp_path, mesh, s).result
    assert c.pairs[0].slave_body == 1 and r.pairs[0].force_n[2] < 0
    assert r.connectors[0].axial_force_n + r.pairs[0].force_n[2] == pytest.approx(
        200.0, abs=0.002
    )
    assert r.connectors[0].axial_stiffness_n_mm == pytest.approx(
        205000 * math.pi * 3**2 / 14.5
    )


def test_multiple_preloads_and_spring_pin_share_contact(tmp_path: Path) -> None:
    mesh = _native(tmp_path, "clamp-bridge")
    c = clamp.detect(*mesh)
    base = _bolt(c.mesh_id)
    del base["display"]
    base["diameter"] = 0.005
    left = base | {
        "head": 30,
        "headEdge": 27,
        "nut": 13,
        "nutEdge": 7,
        "id": "left",
        "name": "左螺栓",
        "force": 800.0,
    }
    right = base | {
        "head": 32,
        "headEdge": 29,
        "nut": 15,
        "nutEdge": 9,
        "id": "right",
        "name": "右螺栓",
        "force": 600.0,
    }
    pin = {
        "mesh_id": c.mesh_id,
        "id": "pin",
        "name": "中间销",
        "type": "pin",
        "interaction": "body",
        "enabled": True,
        "behavior": "RBE2",
        "faces": [17, 34],
        "axial": "spring",
        "stiffness": 1.0e7,
        "rotation": "free",
    }
    s = _settings(
        c,
        connectors=[left, right, pin],
        support_face=5,
        load_face=20,
        force_n=[10.0, -5.0, 200.0],
        pairs=[PAIR | {"slave_face": 22}],
    )
    case = _solve(tmp_path, mesh, s)
    assert len(set(case.model.lock_nodes.values())) == 2
    r = case.result
    assert [x.axial_force_n for x in r.preload.connectors[:2]] == pytest.approx(
        [800.0, 600.0]
    )
    for stage, applied in ((r.preload, 0.0), (r, 200.0)):
        assert [item.id for item in stage.connectors] == ["left", "right", "pin"]
        a, b, p = stage.connectors
        assert a.axial_force_n + b.axial_force_n + p.axial_force_n - stage.pairs[
            0
        ].force_n[2] == pytest.approx(applied, abs=0.002)
        assert p.axial_force_n == pytest.approx(
            10000 * p.axial_displacement_mm, abs=1e-5
        )
    assert r.connectors[2].shear_force_n > 9.0
    assert r.connectors[2].adjustment_mm is None


def test_force_control_then_locked_length(closed: Run) -> None:
    r = closed.result
    first = r.preload
    bolt = r.connectors[0]
    assert first.applied_n == [0.0, 0.0, 0.0]
    assert first.connectors[0].axial_force_n == pytest.approx(1000.0)
    assert first.pairs[0].contact_force_n == pytest.approx(1000.0, abs=0.01)
    assert 0 < r.pairs[0].contact_area_mm2 < first.pairs[0].contact_area_mm2
    assert r.contact_points > 0 and not r.pairs[0].separated
    assert 1000 < bolt.axial_force_n < 1200
    assert bolt.axial_force_n - r.pairs[0].force_n[2] == pytest.approx(200.0, abs=0.001)
    assert bolt.adjustment_mm == first.connectors[0].adjustment_mm
    k = 205000 * math.pi * 3**2 / 18
    for stage in (first, r):
        b = stage.connectors[0]
        assert b.adjustment_mm and b.elastic_extension_mm
        assert b.elastic_extension_mm == pytest.approx(b.axial_force_n / k, rel=2e-6)
        assert b.adjustment_mm + b.axial_displacement_mm == pytest.approx(
            b.elastic_extension_mm, abs=1e-8
        )


def test_complete_separation_requires_zero_cf_and_tension_in_bolt(
    tmp_path: Path, mesh: Bundle, candidate: clamp.Candidate
) -> None:
    case = _solve(tmp_path, mesh, _settings(candidate, force_n=[0.0, 0.0, 1800.0]))
    r = case.result
    assert r.preload.contact_points > 0 and r.contact_points == 0
    assert (
        r.pairs[0].separated
        and r.pairs[0].contact_area_mm2 == r.pairs[0].contact_force_n == 0.0
    )
    assert r.connectors[0].axial_force_n == pytest.approx(1800.0, abs=0.01)
    dat = case.path / "mod.dat"
    raw = dat.read_bytes()
    index = raw.rindex(b"0.000000E+00")
    dat.write_bytes(raw[:index] + b"1.000000E+00" + raw[index + 12 :])
    with pytest.raises(ValueError):
        clamp.extract(case.path, case.model, case.deck)


@pytest.mark.parametrize(
    "kind", ["preload", "diameter", "transverse", "compress", "rigid-face"]
)
def test_native_parameter_changes(
    tmp_path: Path, mesh: Bundle, candidate: clamp.Candidate, closed: Run, kind: str
) -> None:
    item = _bolt(candidate.mesh_id)
    del item["display"]
    force = [0.0, 0.0, 200.0]
    if kind == "preload":
        item["force"] = 500.0
    elif kind == "diameter":
        item["diameter"] = 0.004
    elif kind == "transverse":
        force = [10.0, -15.0, 200.0]
    elif kind == "compress":
        force[2] = -200.0
    else:
        del item["headEdge"], item["nutEdge"]
        item["behavior"] = "RBE2"
    case = _solve(
        tmp_path, mesh, _settings(candidate, force_n=force, connectors=[item])
    )
    assert case.model.model_id != closed.model.model_id
    r = case.result
    bolt = r.connectors[0]
    assert r.preload.connectors[0].axial_force_n == pytest.approx(item["force"])
    assert bolt.axial_force_n - r.pairs[0].force_n[2] == pytest.approx(
        force[2], abs=0.002
    )
    if kind == "preload":
        assert 300.0 < r.pairs[0].contact_force_n < 310.0
    elif kind == "diameter":
        assert bolt.axial_stiffness_n_mm == pytest.approx(205000 * math.pi * 2**2 / 18)
        assert 1000.0 < bolt.axial_force_n < closed.result.connectors[0].axial_force_n
    elif kind == "transverse":
        assert bolt.shear_force_n == pytest.approx(math.hypot(*force[:2]), abs=0.01)
    elif kind == "compress":
        assert r.pairs[0].contact_force_n > 1000 > bolt.axial_force_n
    else:
        assert bolt.behavior == "RBE2" and case.model.equations > 6
        with pytest.raises(ValueError, match="圆边"):
            clamp.precision(case.path, case.model, case.deck)


@pytest.mark.parametrize(
    "damage",
    [
        "log",
        "sta",
        "cvg",
        "frd",
        "dat",
        "inp",
        "pressure",
        "face",
        "spring",
        "support",
        "force",
        "lock",
        "time",
        "frozen",
        "tag",
        "warning",
        "nonconvergence",
        "partial",
        "residual",
        "tension",
    ],
)
def test_raw_evidence_must_agree(tmp_path: Path, closed: Run, damage: str) -> None:
    m = closed.model.model_copy(deep=True)
    files = {
        name: (closed.path / name).read_bytes() for name in ["mod.inp", *clamp.OUTPUTS]
    }
    raw = files["mod.dat"]
    if damage in ("log", "sta", "cvg", "frd", "dat", "inp"):
        name = "ccx.log" if damage == "log" else "mod." + damage
        files[name] = files[name][: len(files[name]) // 2]
    elif damage == "frozen":
        m.links[0].stiffness[2] = 1.0
    elif damage == "tag":
        files["mod.frd"] = files["mod.frd"].replace(b"solid clamp", b"solid other", 1)
    elif damage == "warning":
        files["ccx.log"] += b"\n*WARNING\n"
    elif damage == "nonconvergence":
        before, word, after = files["ccx.log"].rpartition(b"convergence")
        files["ccx.log"] = before + b"no " + word + after
    elif damage == "partial":
        files["mod.sta"] = files["mod.sta"].replace(b"0.200000E+01", b"0.150000E+01")
    elif damage == "residual":
        rows = files["mod.cvg"].splitlines()
        cols = rows[-1].split()
        cols[5] = b"0.6000E+00"
        rows[-1] = b" ".join(cols)
        files["mod.cvg"] = b"\n".join(rows)
    elif damage == "tension":
        pos = raw.index(b"\n", raw.index(b"contact stress"))
        line = next(row for row in raw[pos:].splitlines() if row.strip())
        files["mod.dat"] = raw[:pos] + raw[pos:].replace(
            line, line.replace(line.split()[2], b"-1.E-6", 1), 1
        )
    elif damage == "time":
        files["mod.dat"] = raw.replace(b"0.2000000E+01", b"0.1000000E+01", 1)
    elif damage == "face":
        files["mod.dat"] = raw.replace(b"slave set S1", b"slave set S2", 1)
    else:
        label, pattern = {
            "pressure": (b"contact stress", rb"\s+\d+\s+\d+\s+"),
            "spring": (
                b"forces (fx,fy,fz) for set SPRINGS",
                rb"\s+%d\s+" % m.links[0].spring_nodes[2],
            ),
            "lock": (
                b"displacements (vx,vy,vz) for set SPRINGS",
                rb"\s+%d\s+" % m.lock_nodes["bolt_1"],
            ),
            "support": (
                b"forces (fx,fy,fz) for set SOLID",
                rb"\s+%d\s+" % min(n for n, _ in closed.deck.fixed),
            ),
            "force": (b"total surface force", rb"\s+"),
        }[damage]
        start = raw.index(b"\n", raw.rindex(label)) + 1
        match = re.search(pattern + rb"([-+0-9.E]+)", raw[start:])
        assert match
        files["mod.dat"] = (
            raw[: start + match.start(1)]
            + b"9.999999E+07"
            + raw[start + match.end(1) :]
        )
    for name, content in files.items():
        (tmp_path / name).write_bytes(content)
    with pytest.raises(ValueError, match="夹紧"):
        clamp.extract(tmp_path, m, closed.deck)
    with pytest.raises(ValueError, match="夹紧"):
        clamp.precision(tmp_path, m, closed.deck)


def test_precision_preserves_b8_and_checks_unfiltered_dat(closed: Run) -> None:
    result, model, deck = closed.result, closed.model, closed.deck
    before = result.model_dump_json(), model.model_dump_json(), deck.normalized
    report = clamp.precision(closed.path, model, deck)
    assert json.loads(json.dumps(report, allow_nan=False)) == report
    assert before == (
        clamp.extract(closed.path, model, deck).model_dump_json(),
        model.model_dump_json(),
        deck.normalized,
    )
    records = report["metrics"]
    assert isinstance(records, list)
    assert [(r["key"], r["unit"]) for r in records] == [
        ("peak", "mm"),
        ("head_peak", "mm"),
        ("probe", "mm"),
        ("probe_x", "mm"),
        ("probe_y", "mm"),
        ("probe_z", "mm"),
        ("axial", "N"),
        ("contact", "N"),
        ("area", "mm²"),
        ("balance", "%"),
    ]
    assert all(r["label"] and math.isfinite(r["value"]) for r in records)
    values = {r["key"]: r["value"] for r in records}
    # 直接对照 DAT 的末步实体段，不把调节节点和弹簧的自由度当成结构峰值。
    dat = (closed.path / "mod.dat").read_text(encoding="ascii")
    block = dat.rsplit("displacements (vx,vy,vz) for set SOLID", 1)[1]
    lines = block.split("\n\n")[1].strip().splitlines()
    field = {
        int(node): [float(x) for x in xyz]
        for node, *xyz in (line.split() for line in lines)
    }
    assert len(field) == model.nodes
    peak = max(field, key=lambda n: math.hypot(*field[n]))
    assert values["peak"] == math.hypot(*field[peak]) == result.max_displacement_mm
    head = model.links[0].first
    assert values["head_peak"] == max(math.hypot(*field[n]) for n in head)
    (probe,) = [n for n in head if math.dist(deck.points[n - 1], (3.2, 0, 9)) < 1e-8]
    assert values["probe"] == math.hypot(*field[probe]) < values["head_peak"]
    assert [values["probe_" + axis] for axis in "xyz"] == field[probe]
    assert values["axial"] == result.connectors[0].axial_force_n
    assert values["contact"] == result.pairs[0].contact_force_n
    assert values["area"] == result.pairs[0].contact_area_mm2
    assert values["balance"] == 100 * result.balance_error
    assert f"全域峰值节点 {peak}" in str(report["details"])
    assert f"节点 {probe} 原值" in str(report["details"])


def test_refined_bore_mesh_is_opt_in_and_persistent(tmp_path: Path) -> None:
    coarse = _native(tmp_path, size=2.2, profile="clamp-refined")
    fine = _native(tmp_path, size=1.8, profile="clamp-refined")
    plain = _native(tmp_path, size=1.8)
    assert len({bundle[0].mesh_id for bundle in (plain, coarse, fine)}) == 3
    assert len({bundle[0].mesh_sha256 for bundle in (plain, coarse, fine)}) == 3
    assert plain[0].strategy != "clamp-refined"
    assert _native(tmp_path, size=1.8, profile="clamp-refined") == fine
    assert _native(tmp_path, size=1.8) == plain
    for data in (coarse, fine):
        summary = data[0]
        assert summary.strategy == "clamp-refined"
        assert summary.min_quality > 0.01 and summary.min_det_jac > 0
        c = clamp.detect(*data)
        model, deck = clamp.build(*data, _settings(c))
        head, nut = model.links[0].first, model.links[0].second
        expected = 2 * math.ceil(math.pi * 3.2 / (summary.size_mm / 3))
        assert len(head) == len(nut) == expected
        for end, height in ((head, 9), (nut, -9)):
            for n in end:
                x, y, z = deck.points[n - 1]
                assert math.hypot(x, y) == pytest.approx(3.2)
                assert z == pytest.approx(height)
        assert sum(deck.loads.values()) == pytest.approx(200)
        assert model.settings.connectors[0].behavior == "RBE3"


def test_refinement_rejects_model_without_a_complete_hole(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="内圆柱"):
        _native(tmp_path, "gap-cylinder", profile="clamp-refined")


def test_refinement_reports_over_budget_instead_of_using_default(
    tmp_path: Path,
) -> None:
    with pytest.raises(ValueError, match="预算"):
        _native(tmp_path, size=1.3, profile="clamp-refined")


def test_refined_three_grade_changes_at_the_same_location(tmp_path: Path) -> None:
    # B9 固定间隔回归。仅针对这组三档离散变化，不验证解析精度。
    previous: dict[str, float] = {}
    for size in (1.8, 1.7, 1.6):
        data = _native(tmp_path, size=size, profile="clamp-refined")
        work = tmp_path / data[0].mesh_id
        work.mkdir()
        case = _solve(work, data, _settings(clamp.detect(*data)))
        report = clamp.precision(case.path, case.model, case.deck)
        records = report["metrics"]
        assert isinstance(records, list)
        current = {r["key"]: r["value"] for r in records}
        assert current["peak"] == case.result.max_displacement_mm
        assert current["balance"] <= 0.1
        if previous:
            assert tuple(current) == tuple(previous)
            for key in ("peak", "head_peak", "probe", "area", "axial", "contact"):
                limit = 0.01 if key in ("axial", "contact") else 0.05
                assert abs(current[key] - previous[key]) <= limit * current[key]
            change = [current["probe_" + a] - previous["probe_" + a] for a in "xyz"]
            assert math.hypot(*change) <= 0.05 * current["probe"]
        previous = current
