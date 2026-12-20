"""M0 网格复核的离线回归。合成单元仅用于验证面、边和支承对应关系。"""

import json
import math
import subprocess
import sys
from importlib import import_module
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "m0_check_mesh.py"
type Record = dict[str, Any]
type Point = tuple[float, float, float]


@pytest.fixture
def checker(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    monkeypatch.syspath_prepend(str(SCRIPT.parent))
    return import_module("m0_check_mesh")


def faces(checker: ModuleType) -> Record:
    return {
        hole: [
            {
                "tag": i,
                "name": "Mount",
                "axis_xy_mm": center,
                "z_mm": [0, 6],
                "area_mm2": math.tau * 24,
            }
        ]
        for i, (hole, center) in enumerate(checker.HOLES.items(), 1)
    }


def test_names_do_not_replace_positions(checker: ModuleType) -> None:
    groups = faces(checker)
    report = {
        "faces": groups,
        "status": "已生成",
        "coverage": "8/8",
        "missing": [],
        "ambiguous": [],
    }
    checker.check_faces(report, "same-name")
    groups["H02"], groups["H08"] = groups["H08"], groups["H02"]
    with pytest.raises(ValueError, match="H02"):
        checker.check_faces(report, "same-name")


def test_ambiguous_requires_both_positions_and_no_mesh(checker: ModuleType) -> None:
    groups = faces(checker)
    mirror = ["H02", "H03", "H04", "H06", "H07", "H08"]
    for a, b in zip(mirror, reversed(mirror), strict=True):
        groups[a].append(groups[b][0])
    report = {
        "faces": groups,
        "status": "待确认",
        "coverage": "2/8",
        "missing": [],
        "ambiguous": mirror,
    }
    checker.check_faces(report, "symmetric")
    with pytest.raises(ValueError, match="歧义"):
        checker.check_faces(report | {"supports": {}}, "symmetric")
    groups["H04"].pop()
    with pytest.raises(ValueError, match="H04"):
        checker.check_faces(report, "symmetric")


def test_eight_faces_with_missing_h04_are_not_eight_holes(checker: ModuleType) -> None:
    groups = faces(checker)
    groups["H04"] = []
    report = {
        "faces": groups,
        "status": "缺失",
        "coverage": "7/8",
        "missing": ["H04"],
        "ambiguous": [],
    }
    checker.check_faces(report, "missing-h04")
    half = groups["H01"][0] | {"area_mm2": math.tau * 12}
    groups["H01"] = [half | {"z_mm": [0, 3]}, half | {"tag": 9, "z_mm": [3, 6]}]
    checker.check_faces(report, "split-missing-h04")
    with pytest.raises(ValueError, match="7/8.*H04"):
        checker.check_faces(report | {"coverage": "8/8"}, "split-missing-h04")
    groups["H01"][1]["z_mm"] = [2, 6]
    with pytest.raises(ValueError, match="H01"):
        checker.check_faces(report, "split-missing-h04")


def wall_fixture(checker: ModuleType) -> tuple[Record, dict[int, Point]]:
    """每孔四个竖直四边形，每个分为两个 C3D10 的 S1 面。"""
    pool: dict[Point, int] = {}
    elements: list[list[int]] = []
    supports = {}
    groups = faces(checker)
    ring = [(4, 0), (0, 4), (-4, 0), (0, -4)]
    for hole, (x, y) in checker.HOLES.items():
        selected: set[int] = set()
        sides = []
        for (u, v), (p, q) in zip(ring, ring[1:] + ring[:1], strict=True):
            a, b = (x + u, y + v, 0.0), (x + p, y + q, 0.0)
            c, d = (x + u, y + v, 6.0), (x + p, y + q, 6.0)
            tip = (x + u + p, y + v + q, 3.0)
            for corners in ((a, b, c, tip), (b, d, c, tip)):
                mids = [
                    tuple(
                        (s + t) / 2 for s, t in zip(corners[i], corners[j], strict=True)
                    )
                    for i, j in ((0, 1), (1, 2), (2, 0), (0, 3), (1, 3), (2, 3))
                ]
                ids = [
                    pool.setdefault(point, len(pool) + 1) for point in (*corners, *mids)
                ]
                selected.update(ids[:3] + ids[4:7])
                eid = len(elements) + 1
                elements.append([eid, *ids])
                sides.append([eid, "S1"])
        groups[hole][0]["sides"] = sides
        supports[hole] = sorted(selected)
    return {"elements": elements, "faces": groups, "supports": supports}, {
        n: pt for pt, n in pool.items()
    }


def test_rebuild_full_walls_and_reject_missing_midside(checker: ModuleType) -> None:
    mesh, nodes = wall_fixture(checker)
    total, mids, _ = checker.check_supports(mesh, nodes)
    assert (total, mids) == (8 * 24, 8 * 16)
    mesh["supports"]["H01"].remove(mesh["elements"][0][5])
    with pytest.raises(ValueError, match="H01.*中间节点"):
        checker.check_supports(mesh, nodes)


def test_same_number_of_faces_with_wrong_owner_is_rejected(checker: ModuleType) -> None:
    mesh, nodes = wall_fixture(checker)
    mesh["faces"]["H01"][0]["sides"][0] = [9, "S1"]
    with pytest.raises(ValueError, match="H01.*单元侧"):
        checker.check_supports(mesh, nodes)


def test_case_must_belong_to_step(
    checker: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    report = tmp_path / "R04" / "nominal" / "mesh.json"
    report.parent.mkdir(parents=True)
    report.write_text('{"case":"nominal","step_sha256":"other"}', encoding="utf-8")
    monkeypatch.setattr(
        checker,
        "check_native",
        lambda _: {"revisions": {"R04": {"step_sha256": "original"}}},
    )
    with pytest.raises(ValueError, match="R04/nominal.*摘要"):
        checker.verify(tmp_path, tmp_path)


def test_cli_invalid_native_binding_writes_nothing(tmp_path: Path) -> None:
    src = tmp_path / "端盖 副本"
    src.mkdir()
    (src / "native.json").write_bytes(b"{}")
    (src / "geometry.json").write_bytes(b'{"solidcraft_verified":false}')
    before = {p: p.read_bytes() for p in src.iterdir()}
    process = subprocess.run(
        [
            sys.executable,
            "-X",
            "utf8",
            str(SCRIPT),
            "--native",
            str(src),
            "--mesh",
            str(tmp_path / "mesh"),
        ],
        capture_output=True,
        check=False,
    )
    assert process.returncode != 0
    result = json.loads(process.stdout)
    assert result["ok"] is False and "原生" in result["error"]
    assert {p: p.read_bytes() for p in src.iterdir()} == before
    assert not (tmp_path / "mesh").exists()
