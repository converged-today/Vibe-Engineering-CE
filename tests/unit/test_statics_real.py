"""真实 Gmsh + CalculiX 的 AC-035 悬臂梁、S01 杆和 AC-006 运行隔离。"""

import asyncio
import math
import os
from hashlib import sha256
from pathlib import Path
from statistics import mean
from typing import Any

import pytest
from vibe_engineering.solver import model_run, statics, step_mesh
from vibe_engineering.solver.model_input import Deck
from vibe_engineering.solver.step_mesh import MeshSummary

type Bundle = tuple[MeshSummary, bytes, bytes]
type Execution = tuple[statics.Frozen, Deck, statics.Results, statics.FieldData]
type Item = dict[str, Any]
TRANSVERSE: Item = {"kind": "force", "faces": [2], "force_n": [0.0, 0.0, -10.0]}


def _mesh(path: Path, name: str, size: float, order: int) -> Bundle:
    if not (gmsh := os.getenv("VE_STEP_GMSH")):
        pytest.skip("设置 VE_STEP_GMSH 以生成实际静力网格。")

    async def connected() -> bool:
        return False

    root = step_mesh.mesh_root(path)
    source = Path(__file__).parents[2] / f"examples/personal-v1/statics-{name}.step"
    s = asyncio.run(
        step_mesh.create_mesh(
            root, Path(gmsh), source.read_bytes(), size, order, 5, connected
        )
    )
    return (
        s,
        step_mesh.read_mesh(root, s.mesh_id)[1],
        step_mesh.read_topology(root, s.mesh_id),
    )


def _run(path: Path, b: Bundle, load: Item, nu: float = 0.3) -> Execution:
    if not (solver := os.getenv("VE_V1_CCX")):
        pytest.skip("设置 VE_V1_CCX 以验证静力原始场。")
    path.mkdir(exist_ok=True)
    c = statics.detect(*b)
    s = statics.Conditions.model_validate(
        {
            "mesh_id": c.mesh_id,
            "candidate_sha256": c.candidate_sha256,
            "young_mpa": 200000.0,
            "poisson": nu,
            "support_faces": [1],
            "loads": [load],
            "confirmed": True,
        }
    )
    model, deck = statics.build(*b, s)
    assert model_run.solve(Path(solver), path, deck, lambda _: None) == 0
    run = path / "run"
    result = statics.extract(run, model, deck)
    raw = (run / "mod.frd").read_bytes()
    f = statics.read_field(run, model, deck)
    assert result.frd_sha256 == sha256(raw).hexdigest() == f.frd_sha256
    assert statics.FieldData.model_validate_json(f.model_dump_json()) == f
    assert result.balance_error < 0.001
    assert (
        result.max_mises_mpa
        == max(f.mises_mpa)
        == f.mises_mpa[result.max_mises_node - 1]
    )
    assert result.max_displacement_mm == math.hypot(
        *f.displacement_mm[result.max_displacement_node - 1]
    )
    assert (
        f.nodes
        == model.nodes
        == len(f.displacement_mm)
        == len(f.stress_mpa)
        == len(f.mises_mpa)
    )
    assert f.points == [[n, *p] for n, p in enumerate(deck.points, 1)]
    assert f.cells == [row for _, row in deck.cells]
    assert f.elements == len(f.cells) == model.elements
    assert len(f.triangles) == sum(face.side_count for face in c.faces) * (
        4 if b[0].order == 2 else 1
    )
    assert f.triangle_sides == sorted(f.triangle_sides)
    # 固定列逐字节读取首行及峰值所在行，独立验证六分量顺序与 Mises 换算。
    tensor_rows = raw.split(b" -4  STRESS")[1].splitlines()[7:]
    for n in (1, result.max_mises_node):
        row = tensor_rows[n - 1]
        assert int(row[3:13]) == n
        values = [float(row[k : k + 12]) for k in range(13, 85, 12)]
        assert f.stress_mpa[n - 1] == values
        x, y, z, xy, yz, zx = values
        assert f.mises_mpa[n - 1] ** 2 == pytest.approx(
            x * x
            + y * y
            + z * z
            - x * y
            - y * z
            - z * x
            + 3 * (xy * xy + yz * yz + zx * zx)
        )
    # 原始几何平面应与每片三角形吻合，每个索引均来自其原单元。
    for tri, face, (e, side) in zip(
        f.triangles, f.triangle_faces, f.triangle_sides, strict=True
    ):
        axis = (face - 1) // 2
        x = b[0].bounds_mm[axis + (3 if face % 2 == 0 else 0)]
        assert len(set(tri)) == 3 and 1 <= side <= 4
        assert all(
            i + 1 in f.cells[e - 1] and abs(f.points[i][axis + 1] - x) < 1e-6
            for i in tri
        )
        # 检查绕向，保证可见面、变形与探针按同一侧号显示。
        a, b1, c1 = (f.points[i][1:] for i in tri)
        j, k = (axis + 1) % 3, (axis + 2) % 3
        norm = (b1[j] - a[j]) * (c1[k] - a[k]) - (b1[k] - a[k]) * (c1[j] - a[j])
        assert norm > 0 if face % 2 == 0 else norm < 0
    return model, deck, result, f


def _tip(f: statics.FieldData, axis: int) -> float:
    xmax = max(p[1] for p in f.points)
    return mean(
        v[axis]
        for p, v in zip(f.points, f.displacement_mm, strict=True)
        if p[1] == xmax
    )


def test_cantilever_deflection_reaction_and_stress_probe(tmp_path: Path) -> None:
    # Euler–Bernoulli 对照。实体剪切及端部效应存在，二次单元三档与理论解的限差 1%。
    exact = -10 * 200**3 / (3 * 200000 * (10**4 / 12))
    displacements = []
    for h in (10.0, 5.0, 3.0):
        b = _mesh(tmp_path, "beam", h, 2)
        model, _, r, f = _run(tmp_path / str(h), b, TRANSVERSE)
        tip = _tip(f, 2)
        assert tip == pytest.approx(exact, rel=0.01)
        assert r.reaction_n == pytest.approx([0, 0, 10], abs=0.01)
        assert model.loaded_nodes < model.faces[1].node_count
        # 中跨顶面距 (100,0,5) 最近的真实节点，读 FRD 平均 SXX。避免把根部峰值当梁应力。
        i = min(range(f.nodes), key=lambda i: math.dist(f.points[i][1:], (100, 0, 5)))
        assert f.points[i][1] == pytest.approx(100.0)
        assert f.points[i][3] == pytest.approx(5.0)
        assert f.stress_mpa[i][0] == pytest.approx(
            10 * 100 * 5 / (10**4 / 12), rel=0.02
        )
        displacements.append(tip)
    coarse, medium, fine = displacements
    assert abs(fine - medium) < abs(medium - coarse)
    assert abs(fine - medium) < 0.002 * abs(fine)


@pytest.mark.parametrize("order", [1, 2])
def test_s01_axial_bar_and_half_load(tmp_path: Path, order: int) -> None:
    b = _mesh(tmp_path, "bar", 10.0, order)
    for ratio in (1.0, 0.5):
        load = {"kind": "force", "faces": [2], "force_n": [10000 * ratio, 0.0, 0.0]}
        _, _, r, f = _run(tmp_path / str(ratio), b, load, 0.0)
        assert _tip(f, 0) == pytest.approx(0.5 * ratio, rel=0.005)
        assert r.reaction_n == pytest.approx(
            [-10000 * ratio, 0.0, 0.0], abs=0.001 * 10000 * ratio
        )
        assert r.strain_energy_j == pytest.approx(2.5 * ratio**2, rel=0.01)
        section = [i for i, p in enumerate(f.points) if abs(p[1] - 500) < 1.0]
        assert section
        for i in section:
            assert f.stress_mpa[i][0] == pytest.approx(100 * ratio, rel=0.005)
            assert f.mises_mpa[i] == pytest.approx(100 * ratio, rel=0.005)


def test_shared_edge_pressure_and_no_cross_run_fields(tmp_path: Path) -> None:
    b = _mesh(tmp_path, "beam", 5.0, 2)
    m, d, r, _ = _run(tmp_path / "a", b, TRANSVERSE)
    pressure = {"kind": "pressure", "faces": [6], "pressure_mpa": 0.01}
    p, _, second, _ = _run(tmp_path / "b", b, pressure)
    assert p.input_sha256 != m.input_sha256 and r.frd_sha256 != second.frd_sha256
    assert second.applied_n == pytest.approx([0.0, 0.0, -20.0])
    assert second.reaction_n == pytest.approx([0.0, 0.0, 20.0], abs=0.02)
    run = tmp_path / "a/run"
    assert statics.read_field(run, m, d).frd_sha256 == r.frd_sha256
    for name in ("mod.frd", "mod.dat", "mod.inp"):
        dest = run / name
        original = dest.read_bytes()
        dest.write_bytes((tmp_path / "b/run" / name).read_bytes())
        with pytest.raises(ValueError):
            statics.read_field(run, m, d)
        dest.write_bytes(original)
    path = run / "mod.frd"
    raw = path.read_bytes()
    for broken in [
        raw[:-10],
        raw.replace(b" SXY ", b" SZX ", 1),
        raw.replace(b" D1 ", b" D3 ", 1),
    ]:
        path.write_bytes(broken)
        with pytest.raises(ValueError):
            statics.extract(run, m, d)
    path.write_bytes(raw)
    dat = run / "mod.dat"
    original = dat.read_bytes()
    lines = original.splitlines(keepends=True)
    # 最后一行是自由节点，在合力平衡并未改变的前提下篡改它的内力。
    n = next(i for i, line in enumerate(lines) if b"forces (fx,fy,fz)" in line)
    free = next(i for i in range(1, m.nodes + 1) if (i, 1) not in d.fixed)
    lines[n + 1 + free] = f"{free} 1e6 0 0\n".encode()
    dat.write_bytes(b"".join(lines))
    with pytest.raises(ValueError, match="自由节点力"):
        statics.read_field(run, m, d)
    dat.write_bytes(original)
    assert statics.extract(run, m, d) == r
