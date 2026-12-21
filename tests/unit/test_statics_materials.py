"""V1 第 04、10 章，独立实体材料、插值和方向重力。"""

import asyncio
import math
import os
from pathlib import Path
from statistics import mean
from typing import Any

import pytest
from pydantic import ValidationError
from vibe_engineering.solver import model_run, statics, step_mesh
from vibe_engineering.solver.model_input import Deck, InvalidModel
from vibe_engineering.solver.step_mesh import MeshSummary

type Item = dict[str, Any]
type Bundle = tuple[MeshSummary, bytes, bytes]

STEEL: Item = {
    "body": 1,
    "name": "杆 A",
    "source": "项目",
    "young_mpa": 200000.0,
    "poisson": 0.0,
    "density_kg_m3": 7800.0,
}
LEFT: Item = {
    "temperature_c": 0.0,
    "young_mpa": 120000.0,
    "poisson": 0.0,
    "density_kg_m3": 3000.0,
}
RIGHT: Item = {
    "temperature_c": 100.0,
    "young_mpa": 80000.0,
    "poisson": 0.0,
    "density_kg_m3": 2000.0,
}
CURVE: Item = {"body": 2, "name": "杆 B", "source": "自定义", "curve": [LEFT, RIGHT]}
WEIGHT: Item = {"acceleration_m_s2": -10.0, "direction": [-2, 0, 0]}
FORCE: Item = {"kind": "force", "faces": [2, 8], "force_n": [2000, 0, 0]}
BASE: Item = {
    "mesh_id": "a" * 64,
    "candidate_sha256": "b" * 64,
    "materials": [STEEL, CURVE],
    "temperature_c": 50.0,
    "support_faces": [1, 7],
    "loads": [FORCE],
    "confirmed": True,
}


def _without_density(d: Item) -> Item:
    return {key: v for key, v in d.items() if key != "density_kg_m3"}


@pytest.mark.parametrize(
    "change",
    [
        {"materials": None},
        {"materials": []},
        {"materials": [STEEL, STEEL, CURVE]},
        {"young_mpa": 200000.0},
        {"poisson": 0.0},
        {"temperature_c": None},
        {"temperature_c": 101.0},
        {"temperature_c": -1.0},
        {"materials": [STEEL]},
        {"materials": [STEEL, CURVE | {"young_mpa": 1e5}]},
        {"materials": [CURVE | {"density_kg_m3": 1000.0}]},
        {"materials": [CURVE | {"curve": [LEFT]}]},
        {"materials": [CURVE | {"curve": [RIGHT, LEFT]}]},
        {"materials": [CURVE | {"curve": [LEFT, LEFT]}]},
        {"materials": [CURVE | {"curve": [LEFT, _without_density(RIGHT)]}]},
        {"materials": [STEEL | {"density_kg_m3": None}, CURVE]},
        {"materials": [STEEL | {"density_kg_m3": 0}, CURVE]},
        {"materials": [STEEL | {"name": " "}, CURVE]},
        {"materials": [STEEL | {"source": "foo\n*INCLUDE"}, CURVE]},
        {"gravity": None},
        {"gravity": WEIGHT | {"direction": [0.0, 0.0, 0.0]}},
        {"gravity": WEIGHT | {"acceleration_m_s2": 0}},
        {"gravity": WEIGHT | {"direction": [1.0, 2.0]}},
        {"gravity": WEIGHT, "materials": [_without_density(STEEL), CURVE]},
        {
            "gravity": WEIGHT,
            "materials": [
                STEEL,
                CURVE | {"curve": [_without_density(LEFT), _without_density(RIGHT)]},
            ],
        },
    ],
)
def test_require_unambiguous_per_body_settings(change: Item) -> None:
    with pytest.raises(ValidationError):
        statics.Conditions.model_validate(BASE | change)


@pytest.fixture(scope="module", params=[1, 2])
def twins(
    request: pytest.FixtureRequest, tmp_path_factory: pytest.TempPathFactory
) -> Bundle:
    if not (gmsh := os.getenv("VE_STEP_GMSH")):
        pytest.skip("设置 VE_STEP_GMSH 以验证双杆网格。")

    async def connected() -> bool:
        return False

    source = Path(__file__).parents[2] / "examples/personal-v1/statics-twins.step"
    root = step_mesh.mesh_root(tmp_path_factory.mktemp("statics-twins"))
    s = asyncio.run(
        step_mesh.create_mesh(
            root, Path(gmsh), source.read_bytes(), 5.0, request.param, 5, connected
        )
    )
    return (
        s,
        step_mesh.read_mesh(root, s.mesh_id)[1],
        step_mesh.read_topology(root, s.mesh_id),
    )


def _build(b: Bundle, **change: Any) -> tuple[statics.Frozen, Deck]:
    c = statics.detect(*b)
    assert c.bodies == [1, 2]
    data = (
        BASE | {"mesh_id": c.mesh_id, "candidate_sha256": c.candidate_sha256} | change
    )
    s = statics.Conditions.model_validate(data)
    assert s.model_dump(mode="json") == data
    m, d = statics.build(*b, s)
    assert statics.Frozen.model_validate_json(m.model_dump_json()) == m
    return m, d


def _solve(
    b: Bundle, path: Path, **change: Any
) -> tuple[statics.Results, statics.FieldData]:
    if not (solver := os.getenv("VE_V1_CCX")):
        pytest.skip("设置 VE_V1_CCX 以验证真实分体静力。")
    m, d = _build(b, **change)
    assert model_run.solve(Path(solver), path, d, lambda _: None) == 0
    run = path / "run"
    return statics.extract(run, m, d), statics.read_field(run, m, d)


def _ux(f: statics.FieldData, body: int) -> float:
    return mean(
        v[0]
        for (_, x, y, _), v in zip(f.points, f.displacement_mm, strict=True)
        if x == 200 and (y < 0) == (body == 1)
    )


def test_assignment_and_interpolation(twins: Bundle) -> None:
    c = statics.detect(*twins)
    assert c == statics.inspect_mesh(c.mesh_id, twins[1], twins[2])
    changed = twins[0].model_copy(update={"strategy": "gap-refined"})
    with pytest.raises(InvalidModel):
        statics.detect(changed, twins[1], twins[2])
    for missing in ([1], [7]):
        with pytest.raises(InvalidModel, match="固定面"):
            _build(twins, support_faces=missing)
    with pytest.raises(InvalidModel, match="分配"):
        _build(twins, materials=[CURVE])
    with pytest.raises(InvalidModel, match="分配"):
        _build(twins, materials=[STEEL, CURVE | {"body": 3}])
    old = statics.Conditions.model_validate(
        {
            "mesh_id": c.mesh_id,
            "candidate_sha256": c.candidate_sha256,
            "young_mpa": 200000.0,
            "poisson": 0.3,
            "support_faces": [1, 7],
            "loads": [FORCE],
            "confirmed": True,
        }
    )
    with pytest.raises(InvalidModel, match="逐体"):
        statics.validate_settings(c.mesh_id, twins[1], twins[2], old)
    # 颠倒材料输入顺序，且增加一个非共线温度点，验证实际所在区间。
    middle = LEFT | {"temperature_c": 40.0, "young_mpa": 90000.0, "poisson": 0.3}
    curve = CURVE | {"curve": [_without_density(p) for p in (LEFT, middle, RIGHT)]}
    m, d = _build(twins, temperature_c=70.0, materials=[curve, _without_density(STEEL)])
    assert m.resolved_materials
    a, b = m.resolved_materials
    assert a.body == 1 and a.young_mpa == 200000.0
    assert b.body == 2 and b.young_mpa == 85000.0 and b.poisson == pytest.approx(0.15)
    assert "density_kg_m3" not in b.model_dump()
    assert b"*DENSITY" not in d.normalized and b"*ELASTIC\n85000,0.15" in d.normalized
    for body, sign in ((1, -1), (2, 1)):
        cards = (
            d.normalized.decode().split(f"*ELSET,ELSET=BODY{body}\n")[1].split("\n*")[0]
        )
        ids = [int(i) for line in cards.splitlines() for i in line.split(",")]
        assert ids == [
            e
            for e, (_, row) in enumerate(d.cells, 1)
            if sign * d.points[row[0] - 1][1] > 0
        ]


@pytest.mark.parametrize(("temperature", "ux"), [(50.0, 0.02), (100.0, 0.025)])
def test_actual_elasticity(
    twins: Bundle, tmp_path: Path, temperature: float, ux: float
) -> None:
    r, f = _solve(twins, tmp_path, temperature_c=temperature)
    assert _ux(f, 1) == pytest.approx(0.01, rel=0.0001)
    assert _ux(f, 2) == pytest.approx(ux, rel=0.0001)
    assert r.reaction_n == pytest.approx([-2000, 0, 0], abs=0.001)
    assert r.strain_energy_j == pytest.approx((0.01 + ux) / 2, rel=0.0001)
    assert r.max_mises_mpa == pytest.approx(10.0, rel=0.0001)


def test_consistent_axial_gravity_energy_and_reaction(
    twins: Bundle, tmp_path: Path
) -> None:
    m, d = _build(twins, gravity=WEIGHT, loads=[])
    assert m.resolved_materials and len(m.resolved_materials) == 2
    assert b"*DENSITY\n7.8E-09" in d.normalized and b"*DENSITY\n2.5E-09" in d.normalized
    r, f = _solve(twins, tmp_path, gravity=WEIGHT, loads=[])
    assert r.reaction_n == pytest.approx([-2.06, 0, 0], abs=1e-6)
    expected = 0.0
    for item, weight, e in zip(
        m.resolved_materials, (1.56, 0.5), (200000.0, 100000.0), strict=True
    ):
        assert item.volume_mm3 == pytest.approx(20000.0)
        assert item.gravity_n == pytest.approx([weight, 0, 0])
        # 均匀轴向体力，轴力由固定端的 W 线性降至 0。积分求得端位移及应变能。
        assert _ux(f, item.body) == pytest.approx(
            weight * 200 / (2 * e * 100), rel=0.001
        )
        expected += weight**2 * 200 / (6 * e * 100) / 1000
    assert math.isclose(r.strain_energy_j, expected, rel_tol=0.001)


def test_mixed_load_and_individual_reaction_guard(
    twins: Bundle, tmp_path: Path
) -> None:
    options: Item = {
        "gravity": WEIGHT | {"direction": [0, 3, 4]},
        "loads": [FORCE, {"kind": "pressure", "faces": [8], "pressure_mpa": 2.0}],
    }
    m, d = _build(twins, **options)
    r, _ = _solve(twins, tmp_path, **options)
    assert r.applied_n == pytest.approx([1800, -1.236, -1.648])
    assert r.reaction_n == pytest.approx([-1800, 1.236, 1.648], abs=0.001)
    # 在两体固定端分别增加大小相同、方向相反的反力。全局合力不变，逐体核对应拦截。
    run = tmp_path / "run"
    file = run / "mod.dat"
    lines = file.read_bytes().splitlines(keepends=True)
    header = next(i for i, line in enumerate(lines) if b"forces (fx,fy,fz)" in line)
    for sign in (-1, 1):
        node = min(n for n, _ in d.fixed if d.points[n - 1][1] * sign > 0)
        row = header + 1 + node
        label, x, y, z = lines[row].split()
        lines[row] = (
            b" ".join([label, str(float(x) + 10 * sign).encode(), y, z]) + b"\n"
        )
    file.write_bytes(b"".join(lines))
    with pytest.raises(ValueError, match="实体 .*不平衡"):
        statics.read_field(run, m, d)
