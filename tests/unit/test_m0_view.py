"""合成 C3D10 外表面与只读导出。无需参考工作区、求解器或图形环境。"""

import json
from copy import deepcopy
from hashlib import sha256
from importlib import import_module
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any
from unittest.mock import Mock

import pytest

type Record = dict[str, Any]
TET = [101, *range(1, 11)]
NEIGHBOR = [102, 1, 3, 2, 11, 7, 6, 5, 12, 13, 14]
WALL = [1, 2, 3, 5, 6, 7]


@pytest.fixture
def view(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "scripts"))
    module = import_module("m0_view")
    monkeypatch.setattr(module, "baseline", Mock())
    return module


@pytest.fixture
def mesh() -> Record:
    # 11 至 14 是相邻四面体的节点。单个单元时必须滤掉，重排后仍能定位 H04。
    xyz = [
        (0, 0, 0),
        (2, 0, 0),
        (0, 2, 0),
        (0, 0, 2),
        (1, 0, 0),
        (1, 1, 0),
        (0, 1, 0),
        (0, 0, 1),
        (1, 0, 1),
        (0, 1, 1),
        (0, 0, -2),
        (0, 0, -1),
        (0, 1, -1),
        (1, 0, -1),
    ]
    return {
        "elements": [TET.copy()],
        "nodes": [[i, *p] for i, p in enumerate(xyz, 1)][::-1],
        "supports": {"H04": WALL.copy()},
    }


def wall_triangles(model: Record) -> set[tuple[int, ...]]:
    labels = [row[0] for row in model["points"]]
    triangles = [tuple(labels[i] for i in tri) for tri in model["triangles"]]
    return {tri for tri in triangles if set(tri).issubset(WALL)}


def test_six_node_wall_uses_actual_midpoints_and_preserves_label(
    view: ModuleType, mesh: Record
) -> None:
    original = deepcopy(mesh)
    model = view.surface(mesh)
    assert mesh == original
    assert model["points"] == mesh["nodes"][4:]
    assert len(model["triangles"]) == 16
    assert wall_triangles(model) == {(1, 5, 7), (5, 2, 6), (7, 6, 3), (5, 6, 7)}
    supports = {
        key: [model["points"][i][0] for i in indices]
        for key, indices in model["supports"].items()
    }
    assert supports == {"H04": WALL}


def test_shared_face_is_removed_in_both_orientations(
    view: ModuleType, mesh: Record
) -> None:
    mesh["elements"].append(NEIGHBOR)
    mesh["supports"] = {}
    model = view.surface(mesh)
    assert len(model["points"]) == 14
    assert len(model["triangles"]) == 24
    assert not wall_triangles(model)


@pytest.mark.parametrize(
    ("extra", "reason"),
    [
        ([TET], "重复"),
        ([[102, 1, 3, 2, 11, 8, 6, 5, 12, 13, 14]], "二次节点不一致"),
        ([NEIGHBOR, [103, 1, 2, 3, 15, 5, 6, 7, 16, 17, 18]], "三个或更多"),
    ],
)
def test_ambiguous_surface_is_rejected(
    view: ModuleType, mesh: Record, extra: list[list[int]], reason: str
) -> None:
    mesh["elements"].extend(extra)
    with pytest.raises(ValueError, match=reason):
        view.surface(mesh)


def test_mesh_export_is_read_only_and_detects_change_after_review(
    view: ModuleType, mesh: Record, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "合成 复核包"
    path = root / "source/mesh.json"
    path.parent.mkdir(parents=True)
    raw = json.dumps(mesh).encode()
    path.write_bytes(raw)
    expected = sha256(raw).hexdigest()
    record = {
        "source_sha256": {"mesh.json": expected},
        "target": {"job_id": "test"},
        "mesh": {},
        "source": "合成 </script> 标签",
        "design_mass_kg": 0.18,
    }
    review_hash = "a" * 64
    review = Mock(return_value=record)
    monkeypatch.setattr(view, "load_review", review)
    out = tmp_path / "查看页.html"
    view.export(root, review_hash, None, out)
    review.assert_called_once_with(root, review_hash)
    page = out.read_text(encoding="utf-8")
    assert expected in page and review_hash in page and "H04" in page
    assert "合成 </script>" not in page
    assert path.read_bytes() == raw
    with pytest.raises(FileExistsError):
        view.export(root, review_hash, None, out)
    with pytest.raises(ValueError, match="复核包之外"):
        view.export(root, review_hash, None, root / out.name)
    path.write_bytes(raw + b" ")
    rejected = tmp_path / "changed.html"
    with pytest.raises(ValueError, match="网格摘要变化"):
        view.export(root, review_hash, None, rejected)
    assert not rejected.exists()


@pytest.mark.parametrize(
    ("fields", "reason"),
    [
        ([], "振型文件引用缺失"),
        (["modes.vtu", "other.vtu"], "不唯一"),
        (["modes.vtu"], "场文件发生变化"),
    ],
)
def test_reject_missing_ambiguous_or_changed_run_field(
    view: ModuleType,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    fields: list[str],
    reason: str,
) -> None:
    results = tmp_path / "jobs/test/results"
    results.mkdir(parents=True)
    vtu = results / "modes.vtu"
    vtu.write_bytes(b"original")
    # 即使最新指标指向另一轮的结果，也只能读本次运行明确绑定的场。
    (results / "metrics.json").write_text('{"vtu":"other.vtu"}', encoding="utf-8")
    evidence = {
        "job_id": "test",
        "sha256": {f"results/{f}": sha256(b"original").hexdigest() for f in fields},
    }
    readback = Mock(return_value=evidence)
    monkeypatch.setattr(view, "readback", readback)
    reader = Mock()
    reader.read.side_effect = lambda path: path.write_bytes(b"changed")
    loader = SimpleNamespace(import_module=Mock(return_value=reader))
    monkeypatch.setattr(view, "importlib", loader)
    with pytest.raises(ValueError, match=reason):
        view.mode_fields(tmp_path, {}, "run-A", [[1, 0, 0, 0]])
    readback.assert_called_once_with(tmp_path, {}, "run-A")
    if len(fields) == 1:
        reader.read.assert_called_once_with(vtu)
    else:
        reader.read.assert_not_called()
