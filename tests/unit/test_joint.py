"""第 04、10、12 章，AC-029/031/053。白名单输入、真实端部传力和失败边界。"""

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
from vibe_engineering.solver import connector, joint, model_run, step_mesh
from vibe_engineering.solver.model_input import Deck, InvalidModel
from vibe_engineering.solver.step_mesh import MeshSummary

type Bundle = tuple[MeshSummary, bytes, bytes]
type Item = dict[str, Any]

PIN: Item = {
    "id": "pin_1",
    "name": "销连接 1",
    "type": "pin",
    "enabled": True,
    "behavior": "RBE2",
    "interaction": "body",
    "faces": [7, 15],
    "rotation": "spring",
    "torsion": 80,
    "axial": "spring",
    "stiffness": 10000000,
    "display": {"stiffness": {"unit": "N/mm", "text": "10000.00"}},
}
BOLT: Item = {
    "id": "bolt_1",
    "name": "螺栓 1",
    "type": "bolt",
    "enabled": True,
    "behavior": "RBE2",
    "boltType": "nut",
    "head": 5,
    "headEdge": 7,
    "nut": 11,
    "nutEdge": 15,
    "diameter": 0.005,
    "young": 205e9,
    "poisson": 0.28,
    "density": 7870,
    "preload": False,
}
PLANE: Item = {k: v for k, v in BOLT.items() if not k.endswith("Edge")} | {"nut": 12}
RIGID: Item = {
    k: v for k, v in PIN.items() if k not in ("torsion", "stiffness", "display")
} | {"rotation": "rigid", "axial": "rigid"}
GROUND: Item = PIN | {"interaction": "ground", "faces": [7]}


def _request(mid: str, digest: str, *items: Item, **changes: Any) -> Item:
    return {
        "mesh_id": mid,
        "candidate_sha256": digest,
        "young_mpa": 210000.0,
        "poisson": 0.3,
        "support_face": 1,
        "load_face": 14,
        "force_n": [0.0, 0.0, 100.0],
        "confirmed": True,
        "connectors": [{"mesh_id": mid} | item for item in items],
    } | changes


def _settings(bundle: Bundle, *items: Item, **changes: Any) -> joint.Conditions:
    candidate = joint.detect(*bundle)
    return joint.Conditions.model_validate(
        _request(candidate.mesh_id, candidate.candidate_sha256, *items, **changes),
        strict=True,
    )


def test_json_omits_hidden_fields_preserves_display_and_null_ground() -> None:
    data = _request(
        "a" * 64, "b" * 64, GROUND, BOLT | {"enabled": False}, support_face=None
    )
    settings = joint.Conditions.model_validate(data, strict=True)
    assert data == settings.model_dump(mode="json") == settings.model_dump()
    assert joint.Conditions.model_validate_json(settings.model_dump_json()) == settings
    assert (
        joint.Conditions.model_validate(settings.model_dump(mode="json"), strict=True)
        == settings
    )


@pytest.mark.parametrize(
    "change",
    [
        {"confirmed": False},
        {"confirmed": 1},
        {"command": "ccx"},
        {"file": "x"},
        {"support_face": True},
        {"force_n": (0, 0, 1)},
        {"force_n": [0, 1]},
        {"force_n": [0, float("nan"), 1]},
        {"connectors": []},
        {"poisson": 0.5},
        {"young_mpa": "205000"},
    ],
)
def test_hidden_or_incorrect_inputs(change: Item) -> None:
    with pytest.raises(ValidationError):
        joint.Conditions.model_validate(
            _request("a" * 64, "b" * 64, PIN, **change), strict=True
        )


@pytest.mark.parametrize(
    "change",
    [
        {"mesh_id": "c" * 64},
        {"enabled": 1},
        {"rotation": "rigid"},
        {"torsion": None},
        {"stiffness": 10000},
        {"behavior": "rigid"},
        {"path": "bad"},
        {"display": None},
    ],
)
def test_b6_validation_is_not_bypassed(change: Item) -> None:
    with pytest.raises(ValidationError):
        joint.Conditions.model_validate(
            _request("a" * 64, "b" * 64, PIN | change), strict=True
        )


def _boxes(gap: float = 4.0) -> Bundle:
    """两个独立 10 mm 立方体，每体六个四面体，允许改变间隙以验证拒绝分支。"""
    lines = ["*NODE"]
    elements = ["*ELEMENT,TYPE=C3D4,ELSET=SOLID"]
    faces = []
    for j in range(2):
        coords = [(10 * (i & 1), 10 * ((i >> 1) & 1), 10 * (i >> 2)) for i in range(8)]
        for n, (x, y, z) in enumerate(coords, 1):
            lines.append(f"{8 * j + n},{x},{y},{z + j * (gap + 10)}")
        sides: list[list[list[int]]] = [[] for _ in range(6)]
        for k, (p, q) in enumerate([(1, 3), (3, 2), (2, 6), (6, 4), (4, 5), (5, 1)], 1):
            e = 6 * j + k
            elements.append(
                f"{e}," + ",".join(str(8 * j + i + 1) for i in [0, p, q, 7])
            )
            for axis, (a, b) in enumerate(zip(coords[p], coords[q], strict=True)):
                if a == b:
                    sides[axis * 2 + int(a > 0)].append([e, 3 if a else 1])
        for i, group in enumerate(sides, 1):
            faces.append(
                {"id": 6 * j + i, "body": j + 1, "kind": "Plane", "sides": group}
            )
    mesh = ("\n".join(lines + elements) + "\n").encode()
    digest = sha256(mesh).hexdigest()
    raw = json.dumps({"schema": 1, "mesh_sha256": digest, "faces": faces}).encode()
    summary = MeshSummary(
        nodes=16,
        elements=12,
        solids=2,
        size_mm=10.0,
        bounds_mm=[0.0, 0.0, 0.0, 10.0, 10.0, 20.0 + gap],
        min_quality=0.1,
        min_det_jac=1.0,
        worst_element=1,
        volume_mm3=2000.0,
        mesh_volume_mm3=2000.0,
        mesh_id=step_mesh._identity("b" * 64, 0.0, 1, 5),
        input_sha256="b" * 64,
        mesh_sha256=digest,
        topology_sha256=sha256(raw).hexdigest(),
        source_unit="mm",
        order=1,
        fineness=5,
        requested_size_mm=0.0,
        element_type="C3D4",
    )
    return summary, mesh, raw


def _plane(bundle: Bundle, *items: Item, **changes: Any) -> joint.Conditions:
    return _settings(bundle, *items, **({"support_face": 6, "load_face": 11} | changes))


@pytest.mark.parametrize("behavior", ["RBE2", "RBE3"])
def test_identity_coverage_and_whitelist(behavior: str) -> None:
    bundle = _boxes()
    summary, mesh, topology = bundle
    c = joint.detect(*bundle)
    assert joint.inspect_mesh(c.mesh_id, mesh, topology) == c
    assert c.bodies == [1, 2] and len(c.faces) == 12
    assert all(
        p.area_mm2 == pytest.approx(100.0) and p.node_count == 4 for p in c.faces
    )
    item = PLANE | {"behavior": behavior, "name": "*INCLUDE,INPUT=never.inp"}
    disabled = PLANE | {"enabled": False, "id": "copy", "preload": True, "force": 200}
    s = _plane(bundle, item, disabled)
    joint.validate_settings(c.mesh_id, mesh, topology, s)
    f, deck = joint.build(*bundle, s)
    raw = deck.normalized
    assert raw.isascii() and b"INCLUDE" not in raw and b"CONTACT" not in raw
    assert raw.count(b"TYPE=SPRING1") == f.spring_elements == 6
    assert raw.count(b"*EQUATION") == f.equations == (24 if behavior == "RBE2" else 6)
    assert f.nodes == summary.nodes == len(deck.points)
    assert f.elements == summary.elements == len(deck.cells)
    assert f.constrained_dofs == len(deck.fixed)
    assert f.input_sha256 == sha256(raw).hexdigest()
    assert all(f.model_dump()[k] == v for k, v in c.model_dump().items())
    assert joint.Frozen.model_validate_json(f.model_dump_json()) == f
    assert joint.Frozen.model_validate(f.model_dump(mode="json"), strict=True) == f
    assert joint.build(*bundle, _plane(bundle, item))[1].normalized == raw
    assert (
        joint.build(*bundle, _plane(bundle, item | {"diameter": 0.004}))[1].normalized
        != raw
    )
    assert f.active == connector.validate_mesh(
        c.mesh_id,
        mesh,
        topology,
        connector.ConnectorSet(mesh_id=c.mesh_id, connectors=s.connectors),
    )
    assert f.active[0].selection_sha256.encode() in raw and len(f.active) == 1
    assert len(f.links[0].first) == len(f.links[0].second) == 4
    assert f.links[0].stiffness[2] == pytest.approx(205000 * math.pi * 25 / (4 * 24))
    assert sum(deck.loads.values()) == pytest.approx(100.0)


@pytest.mark.parametrize(
    ("item", "patch", "reason"),
    [
        (PLANE, {"force_n": [0, 0, 0]}, "合力"),
        (PLANE, {"candidate_sha256": "c" * 64}, "重新复核"),
        (PLANE, {"support_face": None}, "支承"),
        (PLANE, {"support_face": 5}, "固定支承"),
        (PLANE, {"load_face": 12}, "共用节点"),
        (PLANE, {"load_face": 6}, "不同实体"),
        (PLANE, {"load_face": 96}, "平面"),
        (PLANE | {"enabled": False}, {}, "启用"),
        (PLANE | {"preload": True, "force": 500}, {}, "预紧"),
        (PLANE | {"nut": 11}, {}, "外端面"),
        (PLANE | {"head": 6}, {"support_face": 5}, "外端面"),
        (PLANE | {"diameter": 1e-10}, {}, "直径"),
        (PIN | {"faces": [1, 7]}, {}, "圆柱面"),
    ],
)
def test_refuse_in_preflight_and_offline(item: Item, patch: Item, reason: str) -> None:
    bundle = _boxes()
    s = _plane(bundle, item, **patch)
    with pytest.raises(InvalidModel, match=reason):
        joint.build(*bundle, s)
    with pytest.raises(InvalidModel, match=reason):
        joint.validate_settings(s.mesh_id, bundle[1], bundle[2], s)


@pytest.mark.parametrize("gap", [0.0, -2.0])
def test_no_contact_or_penetration_substitution(gap: float) -> None:
    bundle = _boxes(gap)
    with pytest.raises(InvalidModel, match="贴合或穿透"):
        joint.build(*bundle, _plane(bundle, PLANE))


def test_mesh_topology_and_sides_are_verified() -> None:
    summary, mesh, t = _boxes()
    with pytest.raises(InvalidModel, match="摘要"):
        joint.detect(summary, mesh + b" ", t)
    with pytest.raises(InvalidModel, match="摘要"):
        joint.detect(summary, mesh, t + b" ")
    with pytest.raises(InvalidModel, match="数量"):
        joint.detect(summary.model_copy(update={"nodes": 17}), mesh, t)
    top = json.loads(t)
    top["faces"][0]["sides"] = top["faces"][1]["sides"]
    with pytest.raises(InvalidModel, match="单元侧"):
        joint.inspect_mesh(summary.mesh_id, mesh, json.dumps(top).encode())


def _native(work: Path, name: str, order: int = 1) -> Bundle:
    if not (gmsh := os.getenv("VE_STEP_GMSH")):
        pytest.skip("设置 VE_STEP_GMSH 以验证真实网格。")

    async def connected() -> bool:
        return False

    src = Path(__file__).parents[2] / f"examples/personal-v1/connector-{name}.step"
    root = step_mesh.mesh_root(
        work / ("连接器 长路径 " * 16 + "甲") / ("独立网格 " * 14 + "乙")
    )
    summary = asyncio.run(
        step_mesh.create_mesh(
            root, Path(gmsh), src.read_bytes(), 0.0, order, 5, connected
        )
    )
    return (
        summary,
        step_mesh.read_mesh(root, summary.mesh_id)[1],
        step_mesh.read_topology(root, summary.mesh_id),
    )


@pytest.fixture(scope="module")
def pins(tmp_path_factory: pytest.TempPathFactory) -> Bundle:
    return _native(tmp_path_factory.mktemp("joint"), "pins")


def _run(
    path: Path, bundle: Bundle, s: joint.Conditions
) -> tuple[joint.Frozen, Deck, joint.Results]:
    if not (solver := os.getenv("VE_V1_CCX")):
        pytest.skip("设置 VE_V1_CCX 以验证原生传力。")
    f, deck = joint.build(*bundle, s)
    assert model_run.solve(Path(solver), path, deck, lambda _: None) == 0
    result = joint.extract(path / "run", f, deck)
    assert result.balance_error <= 0.001
    assert result.reaction_n == pytest.approx(
        [-v for v in s.force_n], abs=0.001 * math.hypot(*s.force_n)
    )
    assert joint.Results.model_validate_json(result.model_dump_json()) == result
    return f, deck, result


def _solve(bundle: Bundle, *items: Item, **changes: Any) -> joint.Results:
    with TemporaryDirectory(prefix="ve-mc-") as work:
        return _run(Path(work), bundle, _settings(bundle, *items, **changes))[2]


@pytest.mark.parametrize(
    ("items", "reason"),
    [
        ([RIGID | {"rotation": "free"}], "刚体自由度"),
        ([RIGID | {"axial": "free"}], "刚体自由度"),
        ([PIN | {"faces": [7, 16]}], "不同轴"),
        ([PIN, BOLT], "重复使用"),
        ([BOLT | {"diameter": 0.007}], "直径"),
    ],
)
def test_disallowed_native_combinations(
    pins: Bundle, items: list[Item], reason: str
) -> None:
    with pytest.raises(InvalidModel, match=reason):
        joint.build(*pins, _settings(pins, *items))


@pytest.mark.parametrize("behavior", ["RBE2", "RBE3"])
def test_real_pin_axial_and_torsion_sensitivity(pins: Bundle, behavior: str) -> None:
    pin = PIN | {"behavior": behavior}
    base = _solve(pins, pin)
    assert base.connectors[0].axial_force_n == pytest.approx(100.0)
    assert base.connectors[0].axial_displacement_mm == pytest.approx(0.01)
    stiffer = _solve(pins, pin | {"stiffness": 20000000, "display": {}})
    assert stiffer.connectors[0].axial_displacement_mm == pytest.approx(0.005)
    assert stiffer.max_displacement_mm < base.max_displacement_mm
    twist = _solve(pins, pin, force_n=[0, 10, 0]).connectors[0]
    assert twist.shear_force_n == pytest.approx(10.0, abs=0.0001)
    assert twist.torque_nmm == pytest.approx(10 * 24)
    assert twist.rotation_rad == pytest.approx(10 * 24 / 80000)


@pytest.mark.parametrize("behavior", ["RBE2", "RBE3"])
def test_real_bolt_section(pins: Bundle, behavior: str) -> None:
    for d in (4.0, 5.0):
        result = _solve(pins, BOLT | {"diameter": d * 0.001, "behavior": behavior})
        transfer = result.connectors[0]
        assert transfer.axial_force_n == pytest.approx(100.0)
        assert transfer.axial_displacement_mm == pytest.approx(
            100 * 14 * 4 / (205000 * math.pi * d**2), rel=2e-6
        )


def test_parallel_and_released_modes(pins: Bundle) -> None:
    second = BOLT | {"headEdge": 8, "nutEdge": 16, "behavior": "RBE3"}
    p, b = _solve(pins, PIN, second).connectors
    assert p.axial_force_n + b.axial_force_n == pytest.approx(100.0, rel=1e-5)
    assert 0 < p.axial_force_n < b.axial_force_n
    released = _solve(pins, RIGID | {"axial": "free", "rotation": "free"}, second)
    assert abs(released.connectors[0].axial_force_n) < 0.001
    assert released.connectors[1].axial_force_n == pytest.approx(100.0)


def test_screw_thread(pins: Bundle) -> None:
    screw = {k: v for k, v in BOLT.items() if k not in ("nut", "nutEdge")} | {
        "boltType": "screw",
        "thread": 15,
    }
    result = _solve(pins, screw)
    assert result.connectors[0].axial_displacement_mm == pytest.approx(
        100 * 11 * 4 / (205000 * math.pi * 25), rel=2e-6
    )


@pytest.mark.parametrize("order", [1, 2])
def test_ground_without_fixed_solid_nodes(tmp_path: Path, order: int) -> None:
    bundle = _native(tmp_path, "ground", order)
    params = _settings(bundle, GROUND, support_face=None, load_face=6)
    with TemporaryDirectory(prefix="ve-mc-") as work:
        f, deck, result = _run(Path(work), bundle, params)
    assert all(n > f.nodes for n, _ in deck.fixed)
    assert f.equations == f.active[0].node_count * 3
    assert result.connectors[0].axial_displacement_mm == pytest.approx(0.01)
    if order == 2:
        assert f.active[0].node_count > f.active[0].side_count


def test_tilted_load_projection(tmp_path: Path) -> None:
    bundle = _native(tmp_path, "tilted")
    result = _solve(bundle, PIN | {"faces": [9, 19], "behavior": "RBE3"}, load_face=17)
    # 自造件转动矩阵第三列在全局 Z 上的投影，与连接器检索无关。
    assert result.connectors[0].axial_force_n == pytest.approx(
        100 * 0.9271727852, rel=2e-6
    )


def test_reject_unlinked_ground_and_support_overlap(pins: Bundle) -> None:
    with pytest.raises(InvalidModel, match="孤立"):
        joint.build(*pins, _settings(pins, GROUND, support_face=None))
    with pytest.raises(InvalidModel, match="共用节点"):
        joint.build(*pins, _settings(pins, PIN, support_face=5))


def test_swapped_frd_and_dat_rejected(pins: Bundle) -> None:
    with (
        TemporaryDirectory(prefix="ve-mc-") as first,
        TemporaryDirectory(prefix="ve-mc-") as second,
    ):
        ref = Path(first) / "run"
        alt = Path(second) / "run"
        f, deck, _ = _run(Path(first), pins, _settings(pins, PIN))
        _run(Path(second), pins, _settings(pins, PIN | {"torsion": 160}))
        # 轴向工况名义扭矩为零。即便同网格、物理响应相近，也要核验 FRD 标题中的输入指纹。
        for name in ("mod.dat", "mod.frd"):
            path = ref / name
            original = path.read_bytes()
            path.write_bytes((alt / name).read_bytes())
            with pytest.raises(ValueError):
                joint.extract(ref, f, deck)
            path.write_bytes(original)


def test_incomplete_and_modified_results(pins: Bundle) -> None:
    with TemporaryDirectory(prefix="ve-mc-") as folder:
        root = Path(folder)
        f, deck, _ = _run(root, pins, _settings(pins, PIN))
        run = root / "run"
        for name in ["mod.inp", *joint.OUTPUTS]:
            path = run / name
            original = path.read_bytes()
            path.write_bytes(original[: len(original) // 2])
            with pytest.raises(ValueError):
                joint.extract(run, f, deck)
            path.write_bytes(original)
        dat = run / "mod.dat"
        before, tail = dat.read_bytes().rsplit(b"forces (fx,fy,fz) for set SPRINGS", 1)
        assert b"1.000000E+02" in tail
        dat.write_bytes(
            before
            + b"forces (fx,fy,fz) for set SPRINGS"
            + tail.replace(b"1.000000E+02", b"1.100000E+02")
        )
        with pytest.raises(ValueError, match="弹簧力"):
            joint.extract(run, f, deck)
