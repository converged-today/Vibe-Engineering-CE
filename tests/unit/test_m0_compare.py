"""公开端盖对比的合成反例。数值用例在带 NumPy 的参考环境执行。"""

import sys
from copy import deepcopy
from importlib import import_module
from pathlib import Path
from types import ModuleType

import pytest


@pytest.fixture
def comparison(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "scripts"))
    return import_module("m0_compare")


def test_check_both_revision_sources(comparison: ModuleType) -> None:
    refs = {
        "R04": {"native_sha256": "a" * 64, "step_sha256": "b" * 64},
        "R05": {"native_sha256": "c" * 64, "step_sha256": "d" * 64},
    }
    native = deepcopy(refs)
    geo = {
        "solidcraft_verified": True,
        "native_design": {"revisions": native},
        "revisions": refs,
    }
    a = {
        "native_pair": comparison.native_pair(geo),
        "revision": "R04",
        "condition": {"units": "mm-N-MPa"},
    }
    b = {**a, "revision": "R05"}
    comparison.compatible(a, b)
    with pytest.raises(ValueError, match="工况"):
        comparison.compatible(a, dict(b, condition={"units": "m-N-Pa"}))
    with pytest.raises(ValueError, match="修订"):
        comparison.compatible(b, a)
    refs["R05"]["native_sha256"] = "e" * 64
    with pytest.raises(ValueError, match="原生回读"):
        comparison.native_pair(geo)
    native["R05"]["native_sha256"] = "e" * 64
    with pytest.raises(ValueError, match="同一对原生件"):
        comparison.compatible(a, dict(b, native_pair=comparison.native_pair(geo)))


def test_never_overwrite_or_write_to_review(
    comparison: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    first, second = tmp_path / "复核 04", tmp_path / "复核 05"
    first.mkdir()
    second.mkdir()
    previous = tmp_path / "report.json"
    previous.write_bytes(b"old")
    argv = [
        "m0_compare.py",
        "--r04",
        str(first),
        "--r05",
        str(second),
        "--sha04",
        "a",
        "--sha05",
        "b",
        "--run04",
        "RA",
        "--run05",
        "RB",
        "--out",
    ]
    for target in (previous, first / "report.json", second / "report.json"):
        monkeypatch.setattr(sys, "argv", [*argv, str(target)])
        with pytest.raises(SystemExit) as error:
            comparison.main()
        assert error.value.code == 1
    assert previous.read_bytes() == b"old"
    assert not list(first.iterdir()) and not list(second.iterdir())


@pytest.fixture
def alg(comparison: ModuleType) -> ModuleType:
    pytest.importorskip("numpy", reason="请使用 M0 固定参考环境执行数值回归")
    return import_module("m0_pairing")


def test_quadratic_sampling_ignores_node_order(alg: ModuleType) -> None:
    np = alg.np
    samples = {tuple(p) for p in alg.sample_points().tolist()}
    assert samples == {(y, -x) for x, y in samples} == {(-x, y) for x, y in samples}
    assert (50, 6) in samples and (50, 4) not in samples
    corners = np.array([[0, 0, 0], [2, 0, 0], [0, 0, 2], [0, 2, 0]], dtype=float)
    points = np.vstack((corners, [(corners[i] + corners[j]) / 2 for i, j in alg.EDGES]))
    xy = np.array([[0, 0], [0.5, 0.5], [1.5, 0.1], [1, 1]])
    x, y = points[:, 0], points[:, 1]
    modes = np.zeros((10, 3, 6))
    modes[:, 1, 4] = x * x - 3 * x * y + 4 * y
    order = np.array([9, 3, 0, 2, 6, 1, 8, 4, 5, 7])
    cells = np.argsort(order)[None, :]
    actual = alg.interpolate(xy, points[order], cells, modes[order])
    x, y = xy.T
    np.testing.assert_allclose(actual[:, 1, 4], x * x - 3 * x * y + 4 * y)
    with pytest.raises(ValueError, match="缺少"):
        alg.interpolate(np.array([[2, 2]]), points[order], cells, modes[order])


def test_mode_crossing_and_rotated_doublet(alg: ModuleType) -> None:
    np = alg.np
    a = np.eye(6)
    b = -3 * a[:, [5, 1, 2, 3, 4, 0]]
    b[:, 1:3] = a[:, 1:3] @ np.array([[1, 1], [-1, 1]])
    hz = [10, 20, 20.01, 40, 50, 60]
    report = alg.pairing(hz, hz, a, b)
    pairs = report["pairs"]
    assert [p["mode05"] for p in pairs] == [6, None, None, 4, 5, 1]
    assert pairs[0]["delta_hz"] == 50 and pairs[0]["delta_percent"] == 500
    assert pairs[-1]["delta_hz"] == -50
    assert report["mac_matrix"][1][1] == pytest.approx(0.5)
    assert report["groups"][1]["score"] == pytest.approx(1)
    for row in pairs[1:3]:
        assert row["status"] == "subspace_only"
        assert row["mac"] is row["delta_hz"] is row["delta_percent"] is None


def test_low_confidence_and_missing_dimensions(alg: ModuleType) -> None:
    np = alg.np
    hz = [10, 20, 30, 40, 50, 60]
    a = np.eye(6)
    b = a.copy()
    b[:, 1] = b[:, 0]
    b[:, 2] = 0
    b[:, 3:5] = a[:, 3:5] @ np.array([[1, 1], [-1, 1]])
    for left, right in [(a, b), (b, a)]:
        pairs = alg.pairing(hz, hz, left, right)["pairs"]
        assert all(p["status"] == "unpaired" and p["mode05"] is None for p in pairs[:5])
        assert pairs[-1]["mode05"] == 6
    doublet = [10, 10.01, 30, 40, 50, 60]
    for group in (alg.pairing(doublet, doublet, a, b), alg.pairing(doublet, hz, a, a)):
        assert group["groups"][0]["status"] == "unpaired"
    assert alg.clusters([10, 10.05, 20, 30, 40, 50])[0] == [0]
    with pytest.raises(ValueError, match="六阶"):
        alg.pairing(hz, hz[:-1], a, b)
