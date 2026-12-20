"""第 04、05、12 章。AC-029/031/046 的串联多对摩擦分项验证。"""

import json
import math
import os
from collections.abc import Iterator
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

import anyio
import pytest
from pydantic import ValidationError
from vibe_engineering.solver import model_run, step_mesh
from vibe_engineering.solver import multifriction as mf
from vibe_engineering.solver.model_input import Deck, InvalidModel

type Source = tuple[step_mesh.MeshSummary, bytes, bytes]
type Run = tuple[Path, mf.Frozen, Deck]


def _blocks(count: int = 3, gap: float = 0, shift: float = 0) -> Source:
    """每层 10×10×5 mm 的手工网格，坐标平移，体号自上向下，面号乱序。"""
    nodes = ["*NODE"]
    elements = ["*ELEMENT,TYPE=C3D4,ELSET=SOLID"]
    faces = []
    for b in range(count):
        for i in range(8):
            x = -2 + 10 * (i % 2) + (shift if b == count - 1 else 0)
            y = 5 + 10 * ((i // 2) % 2)
            z = -6 + 5 * (i // 4 + b) + (gap if b == count - 1 else 0)
            nodes.append(f"{8 * b + i + 1},{x},{y},{z}")
        for j, tet in enumerate(
            ((1, 2, 3, 5), (2, 4, 3, 8), (2, 5, 6, 8), (3, 7, 5, 8), (2, 3, 5, 8)), 1
        ):
            elements.append(f"{5 * b + j}," + ",".join(str(8 * b + n) for n in tet))
        for f, sides in enumerate(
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
                    "body": count - b,
                    "id": 40 + 10 * b + f,
                    "kind": "Plane",
                    "sides": [[e + 5 * b, s] for e, s in sides],
                }
            )
    mesh = ("\n".join(nodes + elements) + "\n").encode()
    digest = sha256(mesh).hexdigest()
    topology = json.dumps(
        {"schema": 1, "mesh_sha256": digest, "faces": faces[::-1]}
    ).encode()
    summary = step_mesh.MeshSummary(
        mesh_id="a" * 64,
        input_sha256="b" * 64,
        mesh_sha256=digest,
        topology_sha256=sha256(topology).hexdigest(),
        nodes=count * 8,
        elements=count * 5,
        solids=count,
        order=1,
        element_type="C3D4",
        size_mm=10,
        requested_size_mm=10,
        fineness=5,
        bounds_mm=[-2, 5, -6, 8 + shift, 15, -6 + 5 * count + gap],
        volume_mm3=500 * count,
        mesh_volume_mm3=500 * count,
        source_unit="mm",
        min_quality=0.1,
        min_det_jac=500,
        worst_element=1,
    )
    return summary, mesh, topology


def _params(c: mf.Candidate) -> dict[str, Any]:
    return {
        "mesh_id": c.mesh_id,
        "candidate_sha256": c.candidate_sha256,
        "support_face": c.support_face,
        "load_face": c.load_face,
        "confirmed": True,
        "friction": True,
        "young_mpa": 210000,
        "poisson": 0.3,
        "compression_mm": 0.001,
        "tangential_mm": 0.002,
        "pairs": [
            {
                "master_face": p.master_face,
                "slave_face": p.slave_face,
                "confirmed": True,
                "use_friction": True,
                "mu": 0.6 if i else 0.1,
                "t_penalty_n_mm3": 80000 if i else 100000,
            }
            for i, p in enumerate(c.pairs)
        ],
    }


def test_stack_and_single_deck() -> None:
    summary, mesh, topology = _blocks()
    c = mf.detect(summary, mesh, topology)
    assert mf.inspect_mesh(summary.mesh_id, mesh, topology) == c
    assert c.bodies == [3, 2, 1]
    assert (c.support_face, c.load_face, c.height_mm) == (45, 66, 5)
    assert [
        (p.master_body, p.slave_body, p.master_face, p.slave_face) for p in c.pairs
    ] == [(3, 2, 46, 55), (2, 1, 56, 65)]
    assert all((p.normal_dot, p.gap_mm, p.area_mm2) == (-1, 0, 100) for p in c.pairs)
    s = mf.Conditions.model_validate(_params(c), strict=True)
    mf.validate_settings(c.mesh_id, mesh, topology, s)
    model, deck = mf.build(summary, mesh, topology, s)
    assert mf.Frozen.model_validate_json(model.model_dump_json(), strict=True) == model
    assert mf.build(summary, mesh, topology, s) == (model, deck)
    assert c.model_dump().items() <= model.model_dump().items()
    assert (
        model.model_id.startswith("multifriction-")
        and model.input_sha256 == sha256(deck.normalized).hexdigest()
    )
    assert (model.nodes, model.elements, model.constrained_dofs) == (24, 15, 24)
    assert deck.fixed == {
        (n, d) for n in (1, 2, 3, 4, 21, 22, 23, 24) for d in (1, 2, 3)
    }
    data = deck.normalized
    assert (
        data.isascii()
        and not deck.loads
        and b"*CLOAD" not in data
        and b"*TIE" not in data
    )
    assert (
        data.count(b"*STEP") == 2
        and data.count(b"*CONTACT PAIR") == 2
        and data.count(b"*FRICTION") == 2
    )
    assert b"NAME=M1\n3,S3\n4,S3\n" in data and b"NAME=S1\n6,S1\n7,S1\n" in data
    assert b"NAME=M2\n8,S3\n9,S3\n" in data and b"NAME=S2\n11,S1\n12,S1\n" in data
    assert (
        b"4200000\n*FRICTION\n0.1,100000\n*CONTACT PAIR,INTERACTION=LAW1,TYPE=SURFACE TO SURFACE\nS1,M1"
        in data
    )
    assert (
        b"4200000\n*FRICTION\n0.6,80000\n*CONTACT PAIR,INTERACTION=LAW2,TYPE=SURFACE TO SURFACE\nS2,M2"
        in data
    )
    press, push, end = data.split(b"*END STEP")
    assert b"TOP,3,3,-0.001" in press and b"TOP,1,1,0.002" in push and not end.strip()
    assert b"CSTR,CDIS,CF" in press and b"SLAVE=S2,MASTER=M2\nCF" in press
    s.pairs[1].mu = 0.55
    changed, other = mf.build(summary, mesh, topology, s)
    assert (
        model.settings.pairs[1].mu == 0.6
        and model.model_id != changed.model_id
        and other.normalized != data
    )


@pytest.mark.parametrize("count", [4, 8])
def test_multiple_intermediate_bodies(count: int) -> None:
    data = _blocks(count)
    c = mf.detect(*data)
    frozen, deck = mf.build(*data, mf.Conditions.model_validate(_params(c)))
    assert len(frozen.pairs) == deck.normalized.count(b"*CONTACT PAIR") == count - 1
    assert frozen.constrained_dofs == 24 and frozen.nodes == 8 * count


@pytest.mark.parametrize(
    ("params", "reason"),
    [
        ({"count": 2}, "独立实体"),
        ({"count": 9}, "独立实体"),
        ({"gap": 0.04}, "孤立"),
        ({"gap": -0.03}, "穿透"),
        ({"shift": 0.01}, "贴合"),
    ],
)
def test_invalid_stack(params: dict[str, Any], reason: str) -> None:
    with pytest.raises(InvalidModel, match=reason):
        mf.detect(*_blocks(**params))


@pytest.mark.parametrize(
    "change",
    [
        "side",
        "missing",
        "id",
        "owner",
        "plane",
        "internal",
        "version",
        "digest",
        "duplicate",
        "shared",
        "command",
    ],
)
def test_reject_corrupt_geometry(change: str) -> None:
    summary, mesh, raw = _blocks()
    t = json.loads(raw)
    faces = t["faces"]
    if change == "side":
        faces[1]["sides"][0][1] = 7
    if change == "missing":
        faces.pop()
    if change == "id":
        faces[0]["id"] = faces[1]["id"]
    if change == "owner":
        faces[1]["body"] = 2
    if change == "plane":
        faces[0]["kind"] = "Cylinder"
    if change == "internal":
        faces[1]["sides"][0] = [1, 3]
    if change == "version":
        t["schema"] = 2
    if change == "digest":
        t["mesh_sha256"] = "9" * 64
    if change == "shared":
        mesh = mesh.replace(b"6,9,10,11,13", b"6,5,10,11,13")
        t["mesh_sha256"] = sha256(mesh).hexdigest()
    if change == "command":
        mesh += b"*INCLUDE,INPUT=bad\n"
        t["mesh_sha256"] = sha256(mesh).hexdigest()
    raw = json.dumps(t).encode()
    if change == "duplicate":
        raw = b'{"schema":1,' + raw[1:]
    with pytest.raises(InvalidModel):
        mf.inspect_mesh(summary.mesh_id, mesh, raw)


@pytest.mark.parametrize(
    "change",
    [
        {"solids": 4},
        {"nodes": 25},
        {"elements": 16},
        {"order": 2},
        {"element_type": "C3D10"},
        {"mesh_sha256": "a" * 64},
        {"topology_sha256": "b" * 64},
    ],
)
def test_stale_summary(change: dict[str, Any]) -> None:
    summary, mesh, topology = _blocks()
    with pytest.raises(InvalidModel):
        mf.detect(summary.model_copy(update=change), mesh, topology)


@pytest.mark.parametrize(
    ("nested", "change"),
    [
        (True, {"confirmed": 1}),
        (True, {"mu": 0}),
        (True, {"mu": 1.1}),
        (True, {"mu": "0.1"}),
        (True, {"t_penalty_n_mm3": float("inf")}),
        (True, {"path": "foo"}),
        (True, {"use_friction": None}),
        (False, {"confirmed": "true"}),
        (False, {"young_mpa": float("nan")}),
        (False, {"poisson": 0.5}),
        (False, {"command": "ccx"}),
        (False, {"pairs": []}),
    ],
)
def test_strict_settings(nested: bool, change: dict[str, Any]) -> None:
    values = _params(mf.detect(*_blocks()))
    (values["pairs"][1] if nested else values).update(change)
    with pytest.raises(ValidationError):
        mf.Conditions.model_validate(values, strict=True)


@pytest.mark.parametrize(
    ("nested", "change", "reason"),
    [
        (False, {"candidate_sha256": "9" * 64}, "变更"),
        (False, {"mesh_id": "1" * 64}, "变更"),
        (False, {"confirmed": False}, "确认"),
        (False, {"friction": False}, "全局摩擦"),
        (False, {"support_face": 46}, "支承"),
        (False, {"load_face": 65}, "加载面"),
        (False, {"compression_mm": 0.01}, "压紧量"),
        (False, {"tangential_mm": 0}, "切向位移"),
        (False, {"tangential_mm": -0.01}, "切向位移"),
        (True, {"use_friction": False}, "从面 65"),
        (True, {"confirmed": False}, "从面 65"),
        (True, {"master_face": 46, "slave_face": 55}, "重复"),
        (True, {"master_face": 65, "slave_face": 56}, "主从面"),
        (True, {"t_penalty_n_mm3": 10}, "罚系数"),
        (True, {"t_penalty_n_mm3": 1e9}, "罚系数"),
    ],
)
def test_recheck_review_offline_and_build(
    nested: bool, change: dict[str, Any], reason: str
) -> None:
    summary, mesh, topology = _blocks()
    values = _params(mf.detect(summary, mesh, topology))
    (values["pairs"][1] if nested else values).update(change)
    s = mf.Conditions.model_validate(values, strict=True)
    with pytest.raises(InvalidModel, match=reason):
        mf.build(summary, mesh, topology, s)
    with pytest.raises(InvalidModel, match=reason):
        mf.validate_settings(summary.mesh_id, mesh, topology, s)


def test_missing_pair_reorder_and_changed_topology() -> None:
    summary, mesh, topology = _blocks(4)
    c = mf.detect(summary, mesh, topology)
    s = mf.Conditions.model_validate(_params(c))
    changed = topology + b" "
    assert (
        mf.inspect_mesh(c.mesh_id, mesh, changed).candidate_sha256 != c.candidate_sha256
    )
    with pytest.raises(InvalidModel, match="变更"):
        mf.validate_settings(c.mesh_id, mesh, changed, s)
    s.pairs.reverse()
    with pytest.raises(InvalidModel, match="次序"):
        mf.build(summary, mesh, topology, s)
    s.pairs.pop()
    with pytest.raises(InvalidModel, match="对数"):
        mf.build(summary, mesh, topology, s)


@pytest.fixture(scope="module")
def native() -> Iterator[dict[str, Run]]:
    gmsh = os.environ.get("VE_V1_GMSH") or os.environ.get("VE_STEP_GMSH")
    ccx = os.environ.get("VE_V1_CCX")
    if not gmsh or not ccx:
        pytest.skip("实算需配置本机 Gmsh 4.15.2 和 CalculiX 2.24。")

    async def disconnected() -> bool:
        return False

    step = (
        Path(__file__).resolve().parents[2]
        / "examples/personal-v1/multifriction-stack.step"
    )
    with TemporaryDirectory(prefix="ve-mf-") as temp:
        root = step_mesh.mesh_root(Path(temp))
        summary = anyio.run(
            step_mesh.create_mesh,
            root,
            Path(gmsh),
            step.read_bytes(),
            2.5,
            1,
            5,
            disconnected,
        )
        _, mesh = step_mesh.read_mesh(root, summary.mesh_id)
        topology = step_mesh.read_topology(root, summary.mesh_id)
        c = mf.detect(summary, mesh, topology)
        assert mf.inspect_mesh(summary.mesh_id, mesh, topology) == c
        runs = {}
        for case in (
            "slip",
            "reverse",
            "swap",
            "stick",
            "soft",
            "axial",
            "equal",
            "strong",
        ):
            s = mf.Conditions.model_validate(_params(c), strict=True)
            if case == "reverse":
                s.tangential_mm = -0.002
            if case == "swap":
                low, high = s.pairs
                low.mu, high.mu = high.mu, low.mu
                low.t_penalty_n_mm3, high.t_penalty_n_mm3 = (
                    high.t_penalty_n_mm3,
                    low.t_penalty_n_mm3,
                )
            if case in ("stick", "soft"):
                s.tangential_mm = 0.00005
            if case == "soft":
                s.pairs[0].t_penalty_n_mm3 = 10000
            if case == "axial":
                s.poisson = 0
            if case == "equal":
                s.pairs[1].mu = 0.1
                s.pairs[1].t_penalty_n_mm3 = 100000
            if case == "strong":
                s.pairs[0].mu = 0.2
            frozen, deck = mf.build(summary, mesh, topology, s)
            folder = Path(temp) / case
            folder.mkdir()
            pids: list[int] = []
            assert model_run.solve(Path(ccx), folder, deck, pids.append) == 0
            assert len(pids) == 1
            runs[case] = (folder / "run", frozen, deck)
        yield runs


def test_ccx_joint_transfer_and_direction(native: dict[str, Run]) -> None:
    results = {name: mf.extract(*run) for name, run in native.items()}
    for name, r in results.items():
        model = native[name][1]
        assert mf.Results.model_validate_json(r.model_dump_json(), strict=True) == r
        assert r.increments == 5 and r.iterations == sum(
            h.iterations for h in r.history
        )
        assert [(h.step, h.increment) for h in r.history] == [
            (1, 1),
            (2, 1),
            (2, 2),
            (2, 3),
            (2, 4),
        ]
        assert r.max_displacement_mm == pytest.approx(
            math.hypot(r.tangential_mm, r.compression_mm)
        )
        assert r.pairs == r.history[-1].pairs
        for j, h in enumerate(r.history):
            assert h.tangential_mm == pytest.approx(
                model.settings.tangential_mm * j / 4
            )
            assert h.balance_error <= 0.001 and len(h.pairs) == 2
            for p, law in zip(h.pairs, model.settings.pairs, strict=True):
                assert (p.master_face, p.slave_face) == (
                    law.master_face,
                    law.slave_face,
                )
                assert p.contact_area_mm2 == pytest.approx(100, rel=0.005)
                assert p.contact_force_n == pytest.approx(h.reaction_z_n, rel=0.001)
                assert p.force_x_n == pytest.approx(
                    h.reaction_x_n, abs=0.001 * h.reaction_z_n
                )
                assert p.max_pressure_mpa > 0 and p.max_overclosure_mm > 0
                assert p.shear_force_n <= law.mu * p.contact_force_n * 1.001
                assert (
                    p.contact_points > 0 and 0 <= p.sliding_points <= p.contact_points
                )
                if p.state == "slip":
                    assert p.sliding_points == p.contact_points
                    assert p.shear_force_n == pytest.approx(
                        law.mu * p.contact_force_n, rel=0.001
                    )
                if p.state == "stick":
                    assert not p.sliding_points
                    assert p.max_shear_mpa == pytest.approx(
                        law.t_penalty_n_mm3 * p.max_tangential_mm, rel=3e-6
                    )
    slip = results["slip"]
    assert [h.pairs[0].state for h in slip.history] == [
        "stick",
        "mixed",
        "slip",
        "slip",
        "slip",
    ]
    assert all(h.pairs[1].state == "stick" for h in slip.history)
    assert slip.pairs[0].max_tangential_mm > 50 * slip.pairs[1].max_tangential_mm
    assert [p.state for p in results["swap"].pairs] == ["stick", "slip"]
    assert [p.state for p in results["reverse"].pairs] == ["slip", "stick"]
    assert [p.state for p in results["equal"].pairs] == ["slip", "slip"]
    assert slip.reaction_x_n < 0 < results["reverse"].reaction_x_n
    assert results["reverse"].reaction_x_n == pytest.approx(
        -slip.reaction_x_n, rel=0.001
    )
    assert results["strong"].reaction_x_n == pytest.approx(
        2 * slip.reaction_x_n, rel=0.005
    )
    assert (
        0
        < abs(results["soft"].reaction_x_n)
        < abs(results["stick"].reaction_x_n)
        < abs(slip.reaction_x_n)
    )
    # ν=0 时三层轴向柔度加两界面罚弹簧柔度，仅检查预压增量。
    axial = results["axial"].history[0]
    ref = 100 * 0.001 / (3 * 5 / 210000 + 2 / 4200000)
    assert axial.reaction_z_n == pytest.approx(ref, rel=0.001)
    assert abs(axial.reaction_x_n) < ref * 1e-5
    for p in axial.pairs:
        assert p.contact_force_n == pytest.approx(ref, rel=0.001)


def test_middle_block_follows_sticking_interface(native: dict[str, Run]) -> None:
    """独立读中间体内部节点，确认换摩擦定律改变了同一个中间块的位移。"""
    for case in ("slip", "reverse", "swap"):
        path, model, deck = native[case]
        field = (path / "mod.dat").read_bytes().rsplit(b"displacements (vx", 1)[1]
        rows = field.split(b"forces (fx", 1)[0].strip().splitlines()[2:]
        ratios = [
            float(row.split()[1]) / model.settings.tangential_mm
            for row, (_, _, z) in zip(rows, deck.points, strict=True)
            if 5 < z < 10
        ]
        assert ratios
        if case == "swap":
            assert 0 < min(ratios) <= max(ratios) < 0.25
        else:
            assert 0.75 < min(ratios) <= max(ratios) < 1


def test_reject_incomplete_or_crossed_evidence(
    native: dict[str, Run], tmp_path: Path
) -> None:
    original, frozen, deck = native["slip"]
    files = {name: (original / name).read_bytes() for name in ("mod.inp", *mf.OUTPUTS)}
    for name, raw in files.items():
        (tmp_path / name).write_bytes(raw)
    assert mf.extract(tmp_path, frozen, deck).increments == 5
    dat = files["mod.dat"]
    lines = dat.splitlines()

    def corrupt(
        title: bytes, column: int, value: bytes, occurrence: int = -1, offset: int = 0
    ) -> bytes:
        pos = (
            [i for i, line in enumerate(lines) if title in line][occurrence]
            + 2
            + offset
        )
        row = lines[pos].split()
        assert row[column] != value
        row[column] = value
        return b"\n".join([*lines[:pos], b" ".join(row), *lines[pos + 1 :]])

    # 对 2 的 CSTR / CDIS 行依据导出的从面标签独立查找。
    slave = deck.normalized.split(b"*SURFACE,TYPE=ELEMENT,NAME=S2\n")[1].split(b"*")[0]
    sides = {tuple(line.split(b",S")) for line in slave.splitlines()}
    last = dat.rsplit(b"contact stress", 1)[1].splitlines()[2:]
    second = next(i for i, line in enumerate(last) if tuple(line.split()[:2]) in sides)
    stats = dat.rsplit(b"statistics for slave set S1", 1)
    a, b = stats[1].split(b"statistics for slave set S2")
    switched = (
        stats[0]
        + b"statistics for slave set S1"
        + b.replace(b"master set M2", b"master set M1")
        + b"statistics for slave set S2"
        + a.replace(b"master set M1", b"master set M2")
    )
    for name, changed in [
        ("mod.inp", files["mod.inp"].replace(b"LAW2", b"LAW1")),
        ("ccx.log", files["ccx.log"].replace(b"Job finished", b"incomplete")),
        ("ccx.log", (native["swap"][0] / "ccx.log").read_bytes()),
        ("mod.sta", files["mod.sta"][:-70]),
        ("mod.cvg", files["mod.cvg"][:-80]),
        ("mod.frd", files["mod.frd"][:-20]),
        ("mod.frd", (native["swap"][0] / "mod.frd").read_bytes()),
        ("mod.dat", dat[: dat.index(b"INCREMENT", dat.index(b"INCREMENT") + 1)]),
        ("mod.dat", dat[: dat.rindex(b"statistics for slave set S2")]),
        ("mod.dat", dat.replace(b"master set M2", b"master set M1", 1)),
        ("mod.dat", switched),
        ("mod.dat", dat + b"\n1"),
        ("mod.dat", corrupt(b"displacements (vx", 3, b"NaN", 0)),
        ("mod.dat", corrupt(b"forces (fx", 1, b"1000")),
        ("mod.dat", corrupt(b"total surface force", 0, b"0")),
        ("mod.dat", corrupt(b"total surface force", 4, b"0", -2)),
        ("mod.dat", corrupt(b"mean normal", 5, b"1")),
        ("mod.dat", corrupt(b"shear force (size)", 2, b"0")),
        ("mod.dat", corrupt(b"contact stress", 2, b"-10", offset=second)),
        ("mod.dat", corrupt(b"contact stress", 3, b"200", offset=second)),
        ("mod.dat", corrupt(b"contact stress", 0, b"0")),
        ("mod.dat", corrupt(b"relative contact displacement", 1, b"0", offset=second)),
        ("mod.dat", corrupt(b"relative contact displacement", 2, b"0")),
        ("mod.dat", corrupt(b"relative contact displacement", 3, b"0", offset=second)),
        ("mod.dat", corrupt(b"relative contact displacement", 3, b"10")),
    ]:
        path = tmp_path / name
        path.write_bytes(changed)
        with pytest.raises(ValueError):
            mf.extract(tmp_path, frozen, deck)
        path.write_bytes(files[name])
    with pytest.raises(ValueError):
        mf.extract(tmp_path, native["swap"][1], deck)
    altered = frozen.model_copy(deep=True)
    altered.pairs[1].slave_face = 123
    with pytest.raises(ValueError):
        mf.extract(tmp_path, altered, deck)
