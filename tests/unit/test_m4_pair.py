"""M4 同一网格的支承工况对比。数值回归在固定参考环境执行。"""

import json
import sys
from hashlib import sha256
from importlib import import_module
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any
from unittest.mock import Mock

import pytest

type Record = dict[str, Any]
FOUR = ("H01", "H03", "H05", "H07")
EIGHT = tuple(f"H{i:02}" for i in range(1, 9))


@pytest.fixture
def script(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "scripts"))
    return import_module("m4_pair")


def review(folder: Path, fixed: tuple[str, ...]) -> Record:
    source = folder / "source"
    source.mkdir(parents=True)
    mesh = {
        "nodes": [[n, 0, 0, 0] for n in range(1, 11)],
        "supports": {k: [n] for n, k in enumerate(EIGHT, 1)},
    }
    deck = (
        "*Boundary\n"
        + "".join(f"{name},1,3\n" for name in fixed)
        + "*Node File\nU\n*End Step\n"
    )
    files = {
        "mesh.json": json.dumps(mesh).encode(),
        "R05.step": b"R05",
        "R05.inp": deck.encode(),
    }
    for name, raw in files.items():
        (source / name).write_bytes(raw)
    row: Record = {
        "revision": "R05",
        "material": "aluminum",
        "units": "mm-N-MPa",
        "loads": "none",
        "request": "six",
        "ccx": "2.24",
        "source_sha256": {
            name: sha256(data).hexdigest() for name, data in files.items()
        },
        "mesh": {
            "nodes": 10,
            "elements": 1,
            "element_type": "C3D10",
            "holes": {name: {"node_count": 1} for name in fixed},
        },
    }
    if fixed == FOUR:
        row["condition"] = "four"
    (folder / "review.json").write_bytes(json.dumps(row).encode())
    return row


@pytest.mark.parametrize(
    ("field", "bad"),
    [
        ("revision", "R04"),
        ("condition", "eight"),
        ("units", "m"),
        ("material", "other"),
        ("R05.step", "wrong"),
        ("mesh.json", "different"),
        ("R05.inp", "reused"),
        ("holes", "H02"),
    ],
)
def test_reject_mixed_inputs(
    script: ModuleType, tmp_path: Path, field: str, bad: str
) -> None:
    a, b = review(tmp_path / "eight", EIGHT), review(tmp_path / "four", FOUR)
    script.compatible(a, b)
    if field == "holes":
        b["mesh"]["holes"][bad] = b["mesh"]["holes"].pop("H01")
    elif field == "R05.inp":
        b["source_sha256"][field] = a["source_sha256"][field]
    elif field in b["source_sha256"]:
        b["source_sha256"][field] = bad
    else:
        b[field] = bad
    with pytest.raises(ValueError):
        script.compatible(a, b)


def test_reject_wrong_actual_boundary_even_with_updated_digest(
    script: ModuleType, tmp_path: Path
) -> None:
    row = review(tmp_path, FOUR)
    deck = tmp_path / "source/R05.inp"
    raw = deck.read_bytes().replace(b"H07,1,3", b"H08,1,3")
    deck.write_bytes(raw)
    row["source_sha256"]["R05.inp"] = sha256(raw).hexdigest()
    with pytest.raises(ValueError, match="固定孔"):
        script._check_deck(tmp_path, row, FOUR)


def test_require_independent_review_and_run(
    script: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    other = tmp_path / "four"
    other.mkdir()
    check = Mock()
    monkeypatch.setattr(script, "baseline", check)
    for path, run, sha in (
        (tmp_path, "R4", "b" * 64),
        (other, "R8", "b" * 64),
        (other, "R4", "a" * 64),
        (other, "R4/other", "b" * 64),
        (other, "R4", "invalid"),
    ):
        with pytest.raises(ValueError):
            script.compare(tmp_path, path, "R8", run, "a" * 64, sha)
    check.assert_not_called()


def test_full_node_cli_crossing_and_near_cluster(
    script: ModuleType,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    np = pytest.importorskip("numpy", reason="使用固定参考环境执行数值回归")
    eight, four = tmp_path / "八孔", tmp_path / "四孔"
    records = {eight: review(eight, EIGHT), four: review(four, FOUR)}
    shas = {root: script.digest(root / "review.json") for root in records}
    # 前八个节点全为零，只有最后两个中间节点有位移。切换节点存储顺序并旋转近重根。
    u = np.zeros((30, 6))
    u[-6:] = np.eye(6)
    v = -3 * u[:, [5, 1, 2, 3, 4, 0]]
    v[:, 1:3] = u[:, 1:3] @ np.array([[1, 1], [-1, 1]])
    grids, runs = {}, {}
    for folder, run, modes, order in (
        (eight, "R8", u, np.arange(10)),
        (four, "R4", v, np.arange(9, -1, -1)),
    ):
        name = "results/" + "a" * 24 + ".vtu"
        file = folder / "jobs/J-test" / name
        file.parent.mkdir(parents=True)
        file.write_bytes(run.encode())
        data = {"node_label": order + 1}
        for i in range(6):
            data[f"MODE_{i + 1}"] = modes.reshape(10, 3, 6)[order, :, i]
        grids[file] = SimpleNamespace(point_data=data)
        runs[folder] = {
            "run_id": run,
            "job_id": "J-test",
            "solver_version": "2.24",
            "review_sha256": shas[folder],
            "sha256": {name: script.digest(file)},
            "fields": [{"dat_hz": n} for n in ("10", "20", "20.01", "40", "50", "60")],
        }
    monkeypatch.setitem(sys.modules, "pyvista", SimpleNamespace(read=grids.__getitem__))
    monkeypatch.setattr(script, "baseline", Mock())
    load = Mock(side_effect=lambda root, sha: records[root])
    readback = Mock(side_effect=lambda root, record, run: runs[root])
    monkeypatch.setattr(script, "load_review", load)
    monkeypatch.setattr(script, "readback", readback)
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "m4_pair.py",
            "--eight",
            str(eight),
            "--four",
            str(four),
            "--run8",
            "R8",
            "--run4",
            "R4",
            "--sha8",
            shas[eight],
            "--sha4",
            shas[four],
        ],
    )
    script.main()
    result = json.loads(capsys.readouterr().out)
    assert (result["run8"], result["run4"], result["nodes"]) == ("R8", "R4", 10)
    assert [pair["mode8"] for pair in result["pairs"]] == [1, 2, 3, 4, 5, 6]
    assert [pair["mode4"] for pair in result["pairs"]] == [6, None, None, 4, 5, 1]
    assert result["pairs"][0]["delta_hz"] == 50
    assert result["pairs"][-1]["delta_hz"] == -50
    expected = (u.T @ v) ** 2 / np.outer(np.sum(u * u, axis=0), np.sum(v * v, axis=0))
    np.testing.assert_allclose(result["mac_matrix"], expected, atol=1e-12)
    assert result["mac_matrix"][1][1] == pytest.approx(0.5)
    assert result["groups"][1]["score"] == pytest.approx(1.0)
    for pair in result["pairs"][1:3]:
        assert pair["status"] == "subspace_only"
        assert pair["mac"] is pair["delta_hz"] is None
    for root, run in ((eight, "R8"), (four, "R4")):
        load.assert_any_call(root, shas[root])
        readback.assert_any_call(root, records[root], run)
    next(iter(grids)).write_bytes(b"modified")
    with pytest.raises(ValueError, match="VTU 摘要"):
        script.compare(eight, four, "R8", "R4", shas[eight], shas[four])


def test_missing_labels_and_ambiguous_shapes(script: ModuleType) -> None:
    np = pytest.importorskip("numpy", reason="使用固定参考环境执行数值回归")
    with pytest.raises(ValueError, match="编号"):
        script.aligned(SimpleNamespace(point_data={"node_label": [2, 2]}), [1, 2])
    u = np.eye(6)
    v = u.copy()
    v[:, 1] = v[:, 0]
    hz = [10, 20, 30, 40, 50, 60]
    report = script.pair_fields(hz, hz, u, v)
    for row in report["pairs"][:2]:
        assert row["status"] == "unpaired"
        assert row["mode4"] is row["mac"] is row["delta_hz"] is None
