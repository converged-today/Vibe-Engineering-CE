"""圆柱面周向加密与局部接触区域的独立检查。"""

import asyncio
import os
from pathlib import Path
from unittest.mock import Mock

import pytest
from vibe_engineering.solver import gap, gap_meshing, step_mesh
from vibe_engineering.solver.gap_precision import _region
from vibe_engineering.solver.model_input import MAX_NODES, Deck
from vibe_engineering.solver.step_source import InvalidStep


def test_reference_window_moves_with_geometry_and_excludes_crossing_triangles() -> None:
    # X 位移时比较 YZ。第二个三角形形心在框内，但有一顶点越界。
    points = [
        (5.0, 14.0, 22.0),
        (5.0, 16.0, 23.0),
        (6.0, 15.0, 21.0),
        (4.0, 18.0, 21.0),
        (4.0, 10.0, 20.0),
        (6.0, 20.0, 24.0),
    ]
    deck = Deck(b"", "static", 0, points, [], set(), {})
    faces = {(4, 3): [1, 2, 3], (6, 1): [1, 2, 4], (7, 2): [1, 5, 6]}
    label, sides = _region(deck, faces, [0.1, 0.02, 0])
    assert sides == {(4, 3)}
    assert "Y ∈ [12.5, 17.5] mm，Z ∈ [21, 23] mm" in label
    assert _region(deck, faces, [-0.1, -0.02, 0]) == (label, sides)
    deck.points = [(x, y, 21.0) for x, y, _ in points]
    with pytest.raises(ValueError, match="投影范围"):
        _region(deck, faces, [0.1, 0.0, 0.0])


def _cylinder() -> Mock:
    gmsh = Mock()
    model = gmsh.model
    model.getEntities.side_effect = lambda dim: (
        [(3, 1), (3, 2)] if dim == 3 else [(2, 1)]
    )
    model.getBoundary.return_value = [(1, i) for i in range(1, 5)]
    model.getType.side_effect = lambda dim, i: (
        "Cylinder" if dim == 2 else ("Line" if i % 2 else "Circle")
    )
    model.occ.getMass.side_effect = lambda dim, i: 4.8 if i % 2 else 3.0
    model.mesh.getMaxNodeTag.return_value = 200
    return gmsh


def test_refinement_checks_divisions_budget_and_gmsh_fallback() -> None:
    gmsh = _cylinder()
    mesh = gmsh.model.mesh
    mesh.getElements.return_value = ([2], [list(range(2 * 5 * 18 - 1))], [])
    with pytest.raises(InvalidStep, match="周向分段"):
        gap_meshing.generate(gmsh, 1.0)
    assert [c.args for c in mesh.setTransfiniteCurve.call_args_list] == [
        (2, 19),
        (4, 19),
        (1, 6),
        (3, 6),
    ]
    mesh.setTransfiniteSurface.assert_called_once_with(1)
    assert [c.args for c in mesh.generate.call_args_list] == [(1,), (2,), (3,)]
    gmsh = _cylinder()
    with pytest.raises(InvalidStep, match="节点预算"):
        gap_meshing.generate(gmsh, 0.001)
    gmsh.model.mesh.generate.assert_not_called()
    gmsh.model.mesh.getMaxNodeTag.return_value = MAX_NODES + 1
    with pytest.raises(InvalidStep, match="节点预算"):
        gap_meshing.generate(gmsh, 1.0)
    gmsh.model.mesh.generate.assert_called_once_with(1)
    gmsh.model.mesh.generate.side_effect = RuntimeError("Gmsh")
    with pytest.raises(InvalidStep, match="周向加密失败"):
        gap_meshing.generate(gmsh, 1.0)


def _step(
    tmp_path: Path, name: str, size: float, profile: str | None
) -> step_mesh.MeshSummary:
    gmsh = os.getenv("VE_STEP_GMSH")
    if not gmsh:
        pytest.skip("设置 VE_STEP_GMSH 以划分真实 STEP。")

    async def alive() -> bool:
        return False

    source = Path(__file__).parents[2] / "examples" / "personal-v1" / f"gap-{name}.step"
    return asyncio.run(
        step_mesh.create_mesh(
            step_mesh.mesh_root(tmp_path),
            Path(gmsh),
            source.read_bytes(),
            size,
            1,
            5,
            alive,
            profile=profile,
        )
    )


def test_refinement_preserves_cad_clearance_and_ordinary_archive(
    tmp_path: Path,
) -> None:
    root = step_mesh.mesh_root(tmp_path)
    regular = _step(tmp_path, "cylinder", 1.5, None)
    original = step_mesh.read_mesh(root, regular.mesh_id)
    last = 0
    for size in (1.5, 1.2, 1.0):
        s = _step(tmp_path, "cylinder", size, "gap-refined")
        assert s.strategy == "gap-refined" and s.mesh_id != regular.mesh_id
        assert (
            s.input_sha256 == regular.input_sha256
            and s.mesh_sha256 != regular.mesh_sha256
        )
        assert s.min_quality >= 0.01 and s.min_det_jac > 0 and s.elements > last
        last = s.elements
        _, mesh = step_mesh.read_mesh(root, s.mesh_id)
        topology = step_mesh.read_topology(root, s.mesh_id)
        (pair,) = gap.detect(s, mesh, topology).pairs
        assert (pair.master_face, pair.slave_face) == (3, 11)
        assert pair.curved and pair.master_facets > pair.slave_facets > 94
        assert 0.0399 < pair.gap_mm < 0.04 < pair.max_gap_mm < 0.0401
    assert regular == _step(tmp_path, "cylinder", 1.5, None)
    assert step_mesh.read_mesh(root, regular.mesh_id) == original


@pytest.mark.parametrize(
    ("name", "reason"), [("sphere", "未发现"), ("bushing", "四边圆柱面")]
)
def test_unsupported_surface_does_not_fall_back(
    tmp_path: Path, name: str, reason: str
) -> None:
    with pytest.raises(InvalidStep, match=reason):
        _step(tmp_path, name, 1.5, "gap-refined")
