"""M3 显示面合成回归。真实端盖在隔离 Gmsh 解释器另验。"""

import math
from hashlib import sha256
from importlib import import_module
from pathlib import Path
from types import ModuleType
from unittest.mock import Mock

import pytest


@pytest.fixture
def script(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "scripts"))
    return import_module("m3_surface")


@pytest.mark.parametrize("radius", [4, 12, 60])
def test_curved_edges_keep_chord_error_below_three_microns(
    script: ModuleType, radius: int
) -> None:
    count = script.segments(radius)
    assert count <= 320
    assert radius * (1 - math.cos(math.pi / count)) <= 0.003


def test_refuse_other_versions_and_unknown_step_before_loading_gmsh(
    script: ModuleType, tmp_path: Path
) -> None:
    step, out = tmp_path / "R04.step", tmp_path / "surface.json"
    step.write_bytes(b"fake STEP")
    digest = sha256(step.read_bytes()).hexdigest()
    for revision, expected, message in (
        ("R06", digest, "端盖修订"),
        ("R04", "a" * 64, "指定 STEP 摘要"),
        ("R05", digest, "公开固定端盖 R05"),
    ):
        with pytest.raises(ValueError, match=message):
            script.preview(step, expected, revision, out)
        assert not out.exists()
    out.write_bytes(b"original")
    with pytest.raises(ValueError, match="新文件"):
        script.preview(step, digest, "R04", out)
    assert out.read_bytes() == b"original"


@pytest.fixture
def planes(script: ModuleType, monkeypatch: pytest.MonkeyPatch) -> Mock:
    """每个孔位仅用一对方形端面，检验两环连接和非连续点标签到行号的转换。"""
    gmsh = Mock()
    model, mesh = gmsh.model, gmsh.model.mesh
    centers = import_module("m0_mesh").CENTERS
    walls = [(2, tag) for tag in range(8)]
    model.getEntities.side_effect = lambda dim: walls if dim == 2 else []
    model.getType.return_value = "Cylinder"
    model.getBoundary.side_effect = lambda faces, oriented: [
        (1, faces[0][1] * 2 + i) for i in (0, 1)
    ]
    coords: list[float] = []
    tags = [10 * i + 7 for i in range(64)]
    edges = {}
    triangles = []
    records = {}
    for tag, (x, y) in enumerate(centers.values()):
        records[tag] = {
            "tag": tag,
            "axis_xy_mm": (x, y),
            "area_mm2": math.tau * 4 * 6,
            "z_mm": [0, 6],
        }
        for side in (0, 1):
            edge = tag * 2 + side
            for dx, dy in ((4, 0), (0, 4), (-4, 0), (0, -4)):
                coords.extend((x + dx, y + dy, side * 6))
            a, b, c, d = tags[edge * 4 : edge * 4 + 4]
            edges[edge] = [a, b, b, c, c, d, d, a]
            triangles.extend([a, b, c, a, c, d] if side else [a, c, b, a, d, c])
    monkeypatch.setattr(script, "cylinder", lambda model, tag: records[tag])
    mesh.getNodes.return_value = (tags, coords, [])
    mesh.getElementsByType.side_effect = lambda kind, tag: (
        [],
        triangles if kind == 2 else edges[tag],
    )
    return gmsh


def test_wall_indices_refer_to_display_rows_only(
    script: ModuleType, planes: Mock
) -> None:
    data = script.surface(planes)
    planes.model.mesh.generate.assert_called_once_with(2)
    assert set(data) == {"points", "triangles", "supports", "fields"}
    assert data["fields"] == []
    assert len(data["triangles"]) == 8 * 12
    assert data["points"][0] == [7, 4, 50, 0]
    assert data["supports"] == {
        f"H{i + 1:02}": list(range(i * 8, i * 8 + 8)) for i in range(8)
    }


def test_missing_wall_cannot_be_replaced_by_another_face(
    script: ModuleType, planes: Mock
) -> None:
    planes.model.getEntities.side_effect = lambda dim: [
        (2, i) for i in range(8) if i != 3
    ]
    with pytest.raises(ValueError, match="孔壁"):
        script.surface(planes)
    planes.model.mesh.generate.assert_not_called()


def test_misaligned_rims_refused(script: ModuleType, planes: Mock) -> None:
    planes.model.mesh.getNodes.return_value[1][0] += 1
    with pytest.raises(ValueError, match="未对齐"):
        script.surface(planes)


def test_open_or_inconsistently_oriented_shell_is_not_a_preview(
    script: ModuleType,
) -> None:
    for faces in [[(0, 1, 2)], [(0, 1, 2), (0, 1, 2)]]:
        with pytest.raises(ValueError, match="显示面"):
            script.check_shell(faces, 3)
