"""网格脚本的纯逻辑回归。实际 Gmsh 只在独立命令行进程运行。"""

import math
import subprocess
import sys
from pathlib import Path
from runpy import run_path
from typing import Any

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "m0_mesh.py"
module = run_path(str(SCRIPT))
CENTERS = module["CENTERS"]
coverage = module["coverage"]
c3d10 = module["c3d10"]
boundary_sides = module["boundary_sides"]
map_supports = module["map_supports"]


def walls() -> list[dict[str, Any]]:
    return [
        {
            "tag": 100 - i,
            "name": "Mount",
            "axis_xy_mm": center,
            "z_mm": (0, 6),
            "area_mm2": math.tau * 4 * 6,
        }
        for i, center in enumerate(CENTERS.values())
    ]


def test_same_names_and_mirror_ambiguity() -> None:
    faces = walls()[::-1]
    result = coverage(faces)
    assert result["coverage"] == "8/8"
    assert result["faces"]["H04"][0]["axis_xy_mm"] == pytest.approx(
        (35.355339059327, -35.355339059327)
    )
    mirrored = coverage(faces, symmetric=True)
    assert mirrored["ambiguous"] == ["H02", "H03", "H04", "H06", "H07", "H08"]
    assert mirrored["coverage"] == "2/8"
    assert len(mirrored["faces"]["H04"]) == 2


def test_split_h01_and_missing_h04_still_eight_faces() -> None:
    faces = walls()
    area = math.tau * 4 * 3
    faces[0].update(z_mm=(0, 3), area_mm2=area)
    assert coverage(faces)["ambiguous"] == ["H01"]
    faces.append(dict(faces[0], tag=201, z_mm=(3, 6)))
    assert coverage(faces)["coverage"] == "8/8"
    del faces[3]
    result = coverage(faces)
    assert len(faces) == 8 and result["coverage"] == "7/8"
    assert result["missing"] == ["H04"]
    assert len(result["faces"]["H01"]) == 2
    faces[-1]["tag"] = faces[0]["tag"]
    assert coverage(faces)["ambiguous"] == ["H01"]


def test_c3d10_uses_actual_edge_midpoints() -> None:
    points = {
        1: (0.0, 0.0, 0.0),
        2: (2.0, 0.0, 0.0),
        3: (0.0, 2.0, 0.0),
        4: (0.0, 0.0, 2.0),
        5: (1.0, 0.0, 0.0),
        6: (1.0, 1.0, 0.0),
        7: (0.0, 1.0, 0.0),
        8: (0.0, 0.0, 1.0),
        9: (1.0, 0.0, 1.0),
        10: (0.0, 1.0, 1.0),
    }
    raw = (1, 2, 3, 4, 5, 6, 7, 8, 10, 9)
    assert c3d10(raw, points) == tuple(range(1, 11))
    points[10] = points[9]
    with pytest.raises(ValueError, match="中点"):
        c3d10(raw, points)


TET = (101, *range(1, 11))
NEIGHBOR = (102, 1, 3, 2, 11, 7, 6, 5, 12, 13, 14)


class SurfaceMesh:
    def __init__(self) -> None:
        self.triangles = {40: [1, 2, 3, 5, 6, 7], 41: [1, 2, 4, 5, 9, 8]}

    def getElements(
        self, dim: int, tag: int
    ) -> tuple[list[int], list[list[int]], list[list[int]]]:
        assert dim == 2
        return [9], [[tag]], [self.triangles[tag]]

    def getNodes(
        self, dim: int, tag: int, includeBoundary: bool
    ) -> tuple[list[int], None, None]:
        assert dim == 2 and includeBoundary
        return self.triangles[tag], None, None


def test_split_region_shares_nodes_but_never_sides() -> None:
    mesh = SurfaceMesh()
    groups: dict[str, list[dict[str, Any]]] = {"H01": [{"tag": 40}, {"tag": 41}]}
    assert map_supports(mesh, groups, [TET]) == {"H01": list(range(1, 10))}
    assert [f["sides"] for f in groups["H01"]] == [[(101, "S1")], [(101, "S2")]]
    with pytest.raises(ValueError, match="重复"):
        map_supports(mesh, {"H01": [{"tag": 40}] * 2}, [TET])
    with pytest.raises(ValueError, match="其他孔"):
        map_supports(mesh, {"H01": [{"tag": 40}], "H02": [{"tag": 41}]}, [TET])


def test_refuse_interior_side_wrong_midpoint_and_repeated_tet() -> None:
    mesh = SurfaceMesh()
    assert len(boundary_sides([TET, NEIGHBOR])) == 6
    with pytest.raises(ValueError, match="外边界"):
        map_supports(mesh, {"H01": [{"tag": 40}]}, [TET, NEIGHBOR])
    mesh.triangles[40][-1] = 10
    with pytest.raises(ValueError, match="单元侧"):
        map_supports(mesh, {"H01": [{"tag": 40}]}, [TET])
    with pytest.raises(ValueError, match="重复"):
        boundary_sides([TET, TET])


def test_refuse_wrong_units_and_existing_directory(tmp_path: Path) -> None:
    step, out = tmp_path / "输入 零件.step", tmp_path / "已有结果"
    command = [sys.executable, str(SCRIPT), "--step", str(step), "--out", str(out)]
    step.write_bytes(b"LENGTH_UNIT()NAMED_UNIT(*)SI_UNIT($,.METRE.));")
    assert subprocess.run(command, check=False, capture_output=True).returncode != 0
    assert not out.exists()
    step.write_bytes(b"LENGTH_UNIT()NAMED_UNIT(*)SI_UNIT(.MILLI.,.METRE.));")
    out.mkdir()
    old = out / "mesh.json"
    old.write_bytes(b"original")
    assert subprocess.run(command, check=False, capture_output=True).returncode != 0
    assert old.read_bytes() == b"original"
