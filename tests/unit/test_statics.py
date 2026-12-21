"""第 04、10、12 章。外表面、支承、压力方向及二次单元一致节点力。"""

import json
from hashlib import sha256
from typing import Any

import pytest
from pydantic import ValidationError
from vibe_engineering.solver import statics, step_mesh
from vibe_engineering.solver.model_input import InvalidModel
from vibe_engineering.solver.step_mesh import MeshSummary

type Bundle = tuple[MeshSummary, bytes, bytes]
type Item = dict[str, Any]
LOAD: Item = {"kind": "force", "faces": [2], "force_n": [1.0, -2.0, 3.0]}


def _tetra(order: int = 1) -> Bundle:
    points = [(0, 0, 0), (2, 0, 0), (0, 2, 0), (0, 0, 2)]
    if order == 2:
        points.extend(
            [(1, 0, 0), (1, 1, 0), (0, 1, 0), (0, 0, 1), (1, 0, 1), (0, 1, 1)]
        )
    kind = "C3D10" if order == 2 else "C3D4"
    lines = ["*NODE", *(f"{i},{x},{y},{z}" for i, (x, y, z) in enumerate(points, 1))]
    lines.extend(
        [
            f"*ELEMENT,TYPE={kind},ELSET=SOLID",
            "1," + ",".join(str(i) for i in range(1, len(points) + 1)),
        ]
    )
    mesh = ("\n".join(lines) + "\n").encode()
    digest = sha256(mesh).hexdigest()
    faces = [
        {"id": i, "body": 1, "kind": "Plane", "sides": [[1, i]]} for i in range(1, 5)
    ]
    raw = json.dumps({"schema": 1, "mesh_sha256": digest, "faces": faces}).encode()
    summary = MeshSummary(
        nodes=len(points),
        elements=1,
        solids=1,
        size_mm=2.0,
        bounds_mm=[0.0, 0.0, 0.0, 2.0, 2.0, 2.0],
        min_quality=0.1,
        min_det_jac=8.0,
        worst_element=1,
        volume_mm3=4 / 3,
        mesh_volume_mm3=4 / 3,
        mesh_id=step_mesh._identity("b" * 64, 2.0, order, 5),
        input_sha256="b" * 64,
        mesh_sha256=digest,
        topology_sha256=sha256(raw).hexdigest(),
        source_unit="mm",
        order=order,
        fineness=5,
        requested_size_mm=2.0,
        element_type="C3D10" if order == 2 else "C3D4",
    )
    return summary, mesh, raw


def _request(c: statics.Candidate, **changes: Any) -> statics.Conditions:
    return statics.Conditions.model_validate(
        {
            "mesh_id": c.mesh_id,
            "candidate_sha256": c.candidate_sha256,
            "young_mpa": 200000.0,
            "poisson": 0.3,
            "support_faces": [1],
            "loads": [LOAD],
            "confirmed": True,
        }
        | changes
    )


_BAD_LOADS: list[Item] = [
    {"faces": [2, 2]},
    {"faces": [0]},
    {"faces": []},
    {"force_n": [0, 0, 0]},
    {"force_n": [1, 2]},
    {"force_n": [float("inf"), 0, 0]},
    {"force_n": [1, 0, 1e10]},
    {"pressure_mpa": None},
    {"kind": "pressure", "pressure_mpa": 1.0},
    {"kind": "torque"},
]


@pytest.mark.parametrize(
    "change",
    [
        {"confirmed": False},
        {"confirmed": 1},
        {"support_faces": []},
        {"support_faces": [1, 1]},
        {"support_faces": [True]},
        {"support_faces": [2]},
        {"loads": []},
        {"loads": [LOAD] * 65},
        {"young_mpa": "200000"},
        {"poisson": 0.5},
        {"poisson": float("nan")},
        {"solver": "ccx"},
        *[{"loads": [LOAD | p]} for p in _BAD_LOADS],
        *[
            {"loads": [{"kind": "pressure", "faces": [2], "pressure_mpa": p}]}
            for p in (0, -1, 1e8)
        ],
    ],
)
def test_reject_ambiguous_or_invalid_conditions(change: Item) -> None:
    with pytest.raises(ValidationError):
        _request(statics.detect(*_tetra()), **change)


@pytest.mark.parametrize("order", [1, 2])
def test_consistent_force_and_frozen_identity(order: int) -> None:
    summary, mesh, topology = b = _tetra(order)
    c = statics.detect(*b)
    assert c == statics.inspect_mesh(summary.mesh_id, mesh, topology)
    assert c.faces[1].center_mm == pytest.approx([2 / 3, 0.0, 2 / 3])
    assert c.faces[1].area_mm2 == pytest.approx(2.0)
    s = _request(c)
    statics.validate_settings(c.mesh_id, mesh, topology, s)
    m, deck = statics.build(*b, s)
    assert m.settings == s
    assert statics.Frozen.model_validate_json(m.model_dump_json()) == m
    # B8 既有归档按规范 JSON 和输入字节核验，不能补写新字段、默认值或 null。
    assert "materials" not in m.settings.model_dump()
    assert "resolved_materials" not in m.model_dump()
    assert (
        sha256(m.model_dump_json().encode()).hexdigest()
        == {
            1: "c317ef987c35bc708d6f30424f84a0ed1a66835e89c53e7e55cbbf55ec2aaa3d",
            2: "d824723a0d9c533fa2b90b57da91902117f3080e951b609362602799d0198287",
        }[order]
    )
    assert m.input_sha256 == sha256(deck.normalized).hexdigest()
    assert m.applied_n == pytest.approx(LOAD["force_n"])
    fixed = [1, 2, 3] if order == 1 else [1, 2, 3, 5, 6, 7]
    loaded = [1, 2, 4] if order == 1 else [5, 8, 9]
    assert m.constrained_dofs == 3 * len(fixed) == 3 * m.support_nodes
    assert m.loaded_nodes == len(loaded)
    assert deck.fixed == {(n, d) for n in fixed for d in (1, 2, 3)}
    assert deck.loads == pytest.approx(
        {(n, i): v / 3 for n in loaded for i, v in enumerate(LOAD["force_n"], 1)}
    )
    assert b"*NODE FILE\nU\n*EL FILE\nS\n" in deck.normalized
    changed, _ = statics.build(*b, _request(c, poisson=0.2))
    assert changed.model_id != m.model_id and changed.input_sha256 != m.input_sha256
    for key, value in [
        ("solids", 2),
        ("mesh_id", "a" * 64),
        ("mesh_sha256", "c" * 64),
        ("nodes", 5),
    ]:
        with pytest.raises(InvalidModel):
            statics.detect(summary.model_copy(update={key: value}), mesh, topology)
    for bad in [topology[:-1], topology.replace(b"[1, 2]", b"[1, 3]")]:
        with pytest.raises(InvalidModel):
            statics.inspect_mesh(c.mesh_id, mesh, bad)
    changes: list[Item] = [
        {"support_faces": [5]},
        {"candidate_sha256": "a" * 64},
        {"mesh_id": "c" * 64},
        {"loads": [LOAD, LOAD | {"force_n": [-1, 2, -3]}]},
    ]
    for bad_settings in changes:
        with pytest.raises(InvalidModel):
            statics.build(*b, _request(c, **bad_settings))


@pytest.mark.parametrize("order", [1, 2])
@pytest.mark.parametrize(
    ("face", "result"),
    [(1, [0, 0, 4]), (2, [0, 4, 0]), (3, [-4, -4, -4]), (4, [4, 0, 0])],
)
def test_inward_pressure_on_each_side(order: int, face: int, result: list[int]) -> None:
    b = _tetra(order)
    c = statics.detect(*b)
    pressure = {"kind": "pressure", "faces": [face], "pressure_mpa": 2.0}
    model, _ = statics.build(
        *b, _request(c, support_faces=[1 if face != 1 else 2], loads=[pressure])
    )
    assert model.applied_n == pytest.approx(result)


def test_groups_superpose_and_force_is_total_over_area() -> None:
    b = _tetra(2)
    c = statics.detect(*b)
    pressure = {"kind": "pressure", "faces": [4], "pressure_mpa": 1.0}
    m, deck = statics.build(*b, _request(c, loads=[LOAD | {"faces": [2, 3]}, pressure]))
    assert m.applied_n == pytest.approx([3, -2, 3])
    # S2 与 S3 面积比 1:√3，5 和 6 是两边各自独占的中间节点。
    assert deck.loads[6, 3] / deck.loads[5, 3] == pytest.approx(3**0.5)
    m, deck = statics.build(*b, _request(c, support_faces=[1, 4]))
    assert m.support_nodes == 9 and len(deck.fixed) == 27
    with pytest.raises(InvalidModel):
        statics.build(*b, _request(c, support_faces=[1, 3, 4]))


@pytest.mark.parametrize("order", [1, 2])
def test_tetra_weight_including_corner_signs(order: int) -> None:
    b = _tetra(order)
    c = statics.detect(*b)
    material = {
        "body": 1,
        "name": "自定义材料",
        "source": "项目",
        "young_mpa": 200000.0,
        "poisson": 0.25,
        "density_kg_m3": 7500.0,
    }
    s = statics.Conditions.model_validate(
        {
            "mesh_id": c.mesh_id,
            "candidate_sha256": c.candidate_sha256,
            "support_faces": [1],
            "loads": [],
            "materials": [material],
            "gravity": {"acceleration_m_s2": -10.0, "direction": [3.0, 4.0, 0.0]},
            "confirmed": True,
        }
    )
    m, deck = statics.build(*b, s)
    assert m.resolved_materials and m.resolved_materials[0].volume_mm3 == pytest.approx(
        4 / 3
    )
    assert m.applied_n == pytest.approx([-6e-5, -8e-5, 0.0])
    assert deck.normalized.count(b"*DENSITY\n7.5E-09") == 1
    assert b"*DLOAD" not in deck.normalized
    for n in range(1, b[0].nodes + 1):
        fraction = 0.25 if order == 1 else (-0.05 if n <= 4 else 0.2)
        assert deck.loads[n, 1] == pytest.approx(-6e-5 * fraction)
        assert deck.loads[n, 2] == pytest.approx(-8e-5 * fraction)
        assert (n, 3) not in deck.loads


@pytest.mark.parametrize("shift", [0, 1, 2])
def test_touching_and_nested_solids_rejected_before_loading(shift: int) -> None:
    mesh, topology = _tetra()[1:]
    # 复制实体后平移，分别为重合、相交及仅一点接触；节点编号始终独立。
    header, cells = mesh.split(b"*ELEMENT")
    dup = f"5,{shift},0,0\n6,{shift + 2},0,0\n7,{shift},2,0\n8,{shift},0,2\n"
    mesh = header + dup.encode() + b"*ELEMENT" + cells + b"2,5,6,7,8\n"
    data = json.loads(topology)
    data["mesh_sha256"] = sha256(mesh).hexdigest()
    data["faces"].extend(
        {"body": 2, "id": i + 4, "kind": "Plane", "sides": [[2, i]]}
        for i in range(1, 5)
    )
    with pytest.raises(InvalidModel, match="贴合或穿透"):
        statics.inspect_mesh("a" * 64, mesh, json.dumps(data).encode())
