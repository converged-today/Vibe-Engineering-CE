"""双体圆柱面渐变加密。单元测试和真实 STEP 路径均不启动求解器。"""

import asyncio
import math
import os
from pathlib import Path
from unittest.mock import Mock

import pytest
from vibe_engineering.solver import gap, gap_graded, step_mesh
from vibe_engineering.solver.model_input import MAX_ELEMENTS, MAX_NODES
from vibe_engineering.solver.step_source import InvalidStep


def _pair() -> Mock:
    gmsh = Mock()
    model = gmsh.model
    model.getEntities.return_value = [(3, 1), (3, 2)]

    def boundary(items: list[tuple[int, int]], **kwargs: bool) -> list[tuple[int, int]]:
        ((dim, tag),) = items
        if dim == 3:
            return [(2, tag)]
        if dim == 2:
            return [(1, 4 * tag + i) for i in range(4)]
        return [(0, tag), (0, tag + 1)]

    model.getBoundary.side_effect = boundary
    model.getType.side_effect = lambda dim, tag: (
        "Cylinder" if dim == 2 else ("Circle" if tag % 2 == 0 else "Line")
    )
    model.occ.getMass.side_effect = lambda dim, tag: (
        2.5 if tag % 2 else (6.02 if tag < 8 else 4.01)
    )
    model.getValue.side_effect = lambda dim, tag, uv: (
        0.0,
        1.0,
        (tag % 2) * (6.0 if tag < 8 else 4.0),
    )
    model.mesh.getMaxNodeTag.return_value = 500
    model.mesh.getElements.side_effect = [
        ([2], [range(2 * 36 * 3)], []),
        ([2], [range(2 * 24 * 3)], []),
        ([4], [range(1200)], []),
    ]
    return gmsh


def test_seeds_independent_curves_and_grades_both_sides() -> None:
    gmsh = _pair()
    mesh = gmsh.model.mesh
    gap_graded.generate(gmsh, 1.0)
    assert dict(c.args for c in mesh.setTransfiniteCurve.call_args_list) == {
        4: 37,
        5: 4,
        6: 37,
        7: 4,
        8: 25,
        9: 4,
        10: 25,
        11: 4,
    }
    assert [c.args for c in mesh.generate.call_args_list] == [(1,), (2,), (3,)]
    assert mesh.field.setNumbers.call_args.args[1:] == ("FacesList", [1, 2])
    field = dict(c.args[1:] for c in mesh.field.setNumber.call_args_list)
    assert (field["SizeMin"], field["SizeMax"]) == (0.5, 1.0)
    assert (field["DistMin"], field["DistMax"]) == (0.0, 2.0)
    mesh.field.setAsBackgroundMesh.assert_called_once()
    mesh.setNode.assert_not_called()
    mesh.removeDuplicateNodes.assert_not_called()


@pytest.mark.parametrize("scale", [0.02, 1.0, 35.0])
def test_pitch_uses_geometry_independent_of_units_and_body_order(scale: float) -> None:
    def patch(width: float) -> gap_graded._Patch:
        return gap_graded._Patch(
            1, [1, 2], [3, 4], width * 1.01 * scale, width * scale, 4 * scale
        )

    a, b = patch(7.5), patch(5)
    # 各自取最近偶数将得到 46 和 30，协调弦向节距应选择 48 和 32。
    assert gap_graded._divisions(a, b, scale) == (48, 32)
    assert gap_graded._divisions(b, a, scale) == (32, 48)
    assert gap_graded._divisions(a, b, 100 * scale) == (2, 2)


def test_rejects_invalid_arc_before_seeding() -> None:
    gmsh = _pair()
    gmsh.model.getValue.side_effect = None
    gmsh.model.getValue.return_value = (1.0, 2.0, 3.0)
    with pytest.raises(InvalidStep, match="弦长"):
        gap_graded.generate(gmsh, 1.0)
    gmsh = _pair()
    gmsh.model.occ.getMass.side_effect = [3.0, 4.0]
    with pytest.raises(InvalidStep, match="对边"):
        gap_graded.generate(gmsh, 1.0)
    gmsh.model.mesh.setTransfiniteCurve.assert_not_called()


@pytest.mark.parametrize("size", [0.0, -1.0, math.nan, math.inf, 0.001, 0.05])
def test_invalid_or_excessive_seed_rejected_before_generation(size: float) -> None:
    gmsh = _pair()
    with pytest.raises(InvalidStep, match="尺寸无效|节点预算"):
        gap_graded.generate(gmsh, size)
    gmsh.model.mesh.generate.assert_not_called()
    gmsh.model.mesh.setTransfiniteCurve.assert_not_called()


def test_checks_topology_and_each_mesh_budget() -> None:
    gmsh = _pair()
    gmsh.model.getEntities.return_value = [(3, 1)]
    with pytest.raises(InvalidStep, match="双实体"):
        gap_graded.generate(gmsh, 1.0)
    gmsh = _pair()
    gmsh.model.mesh.getMaxNodeTag.side_effect = [10, MAX_NODES + 1]
    with pytest.raises(InvalidStep, match="节点预算"):
        gap_graded.generate(gmsh, 1.0)
    assert gmsh.model.mesh.generate.call_count == 2
    gmsh = _pair()
    gmsh.model.mesh.getElements.side_effect = [([2], [range(215)], [])]
    with pytest.raises(InvalidStep, match="未按指定分段"):
        gap_graded.generate(gmsh, 1.0)
    gmsh = _pair()
    gmsh.model.mesh.getElements.side_effect = [
        ([2], [range(216)], []),
        ([2], [range(144)], []),
        ([4], [range(MAX_ELEMENTS + 1)], []),
    ]
    with pytest.raises(InvalidStep, match="单元预算"):
        gap_graded.generate(gmsh, 1.0)


def _mesh(
    root: Path, name: str, size: float, profile: str = "gap-graded"
) -> step_mesh.MeshSummary:
    env = os.getenv("VE_STEP_GMSH")
    if not env:
        pytest.skip("设置 VE_STEP_GMSH 以划分真实 STEP。")

    async def cancelled() -> bool:
        return False

    source = Path(__file__).parents[2] / "examples" / "personal-v1" / f"gap-{name}.step"
    return asyncio.run(
        step_mesh.create_mesh(
            root, Path(env), source.read_bytes(), size, 1, 5, cancelled, profile=profile
        )
    )


def test_fixed_steps_retain_nonmatching_faces_clearance_and_mesh_identity(
    tmp_path: Path,
) -> None:
    root = step_mesh.mesh_root(tmp_path)
    old = _mesh(root, "cylinder", 1.2, "gap-refined")
    nodes = elements = 0
    for size, master, slave in ((1.2, 60, 50), (1.0, 72, 60), (0.8, 96, 80)):
        summary = _mesh(root, "cylinder", size)
        assert summary.input_sha256 == old.input_sha256
        assert summary.strategy == "gap-graded" and summary.mesh_id != old.mesh_id
        assert summary.mesh_sha256 != old.mesh_sha256
        assert nodes < summary.nodes <= MAX_NODES
        assert elements < summary.elements <= MAX_ELEMENTS
        assert summary.min_quality >= 0.01 and summary.min_det_jac > 0
        nodes, elements = summary.nodes, summary.elements
        _, mesh = step_mesh.read_mesh(root, summary.mesh_id)
        topology = step_mesh.read_topology(root, summary.mesh_id)
        (pair,) = gap.detect(summary, mesh, topology).pairs
        assert (pair.master_face, pair.slave_face) == (3, 11)
        assert pair.master_facets == 2 * master * math.ceil(10 / size)
        assert pair.slave_facets == 2 * slave * math.ceil(8 / size)
        assert pair.curved and 0.03999 < pair.gap_mm < 0.04 < pair.max_gap_mm < 0.04001
    assert step_mesh.read_mesh(root, old.mesh_id)[0] == old


@pytest.mark.parametrize("name", ["sphere", "freeform", "bushing"])
def test_unsupported_real_patches_do_not_fall_back(tmp_path: Path, name: str) -> None:
    with pytest.raises(InvalidStep, match="四边圆柱面"):
        _mesh(step_mesh.mesh_root(tmp_path), name, 1.2)
