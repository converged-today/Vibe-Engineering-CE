"""指定提案的只读 MAC 接口。使用合成记录，不加载求解或绘图环境。"""

import json
import subprocess
from hashlib import sha256
from importlib import import_module
from pathlib import Path
from types import ModuleType
from typing import Any
from unittest.mock import Mock

import pytest
from vibe_engineering.cad.matching import compare
from vibe_engineering.core.errors import Refused

RUN04 = "Rztnykz9i"
RUN05 = "Rsample05"
SHA04 = sha256(b"base").hexdigest()
SHA05 = sha256(b"proposal").hexdigest()


@pytest.fixture
def review(tmp_path: Path) -> Path:
    folder = tmp_path / "提案 A" / "review"
    baseline = tmp_path / f"outputs/Vibe-Engineering-CE/M0-20261219-{RUN04}/review"
    for path, raw in (
        (baseline / "review.json", b"base"),
        (folder / "review.json", b"proposal"),
        (tmp_path / "Vibe-Engineering-CE/scripts/m3_matching.py", b"fake script"),
        (tmp_path / "Vibe-CAE/.venv/Scripts/python.exe", b"fake executable"),
    ):
        path.parent.mkdir(parents=True)
        path.write_bytes(raw)
    (tmp_path / "tmp/m0next01/ref/backend").mkdir(parents=True)
    return folder


@pytest.fixture
def report() -> dict[str, Any]:
    pairs = []
    for mode in range(1, 7):
        status = (
            "matched" if mode == 1 else "unpaired" if mode == 6 else "subspace_only"
        )
        pairs.append(
            {
                "mode04": mode,
                "mode05": 1 if mode == 1 else None,
                "status": status,
                "delta_hz": -2.0 if mode == 1 else None,
            }
        )
    return {
        "scope": "旧样件的模拟签署说明",
        "r04": {"revision": "R04", "run_id": RUN04, "review_sha256": SHA04},
        "r05": {"revision": "R05", "run_id": RUN05, "review_sha256": SHA05},
        "groups": [{"modes04": [2, 3], "modes05": [2, 3], "status": "subspace_only"}],
        "pairs": pairs,
        "mac_matrix": [
            [1.0 if i == j and i != 5 else 0.0 for j in range(6)] for i in range(6)
        ],
        "sampling": {"z_mm": 0, "spacing_mm": 2, "points": 2264},
        "matching": {"min_score": 0.90, "min_margin": 0.05, "near_gap": 0.005},
    }


@pytest.fixture
def run(monkeypatch: pytest.MonkeyPatch, report: dict[str, Any]) -> Mock:
    process = Mock(
        return_value=subprocess.CompletedProcess([], 0, stdout=json.dumps(report))
    )
    monkeypatch.setattr(subprocess, "run", process)
    return process


def test_explicit_review_and_run_only(
    tmp_path: Path,
    review: Path,
    run: Mock,
    report: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("PYTHONPATH", "ignored")
    monkeypatch.setenv("CCX_EXECUTABLE", "ignored")
    assert compare(tmp_path, review, SHA05.upper(), RUN05) == report
    run.assert_called_once()
    assert run.call_args.args[0] == [
        tmp_path / "Vibe-CAE/.venv/Scripts/python.exe",
        "-B",
        tmp_path / "Vibe-Engineering-CE/scripts/m3_matching.py",
        "--review",
        review,
        "--sha256",
        SHA05,
        "--run-id",
        RUN05,
    ]
    opts = run.call_args.kwargs
    assert opts["shell"] is False and opts["stdin"] == subprocess.DEVNULL
    assert opts["cwd"] == tmp_path / "Vibe-Engineering-CE"
    assert opts["env"]["PYTHONPATH"] == str(tmp_path / "tmp/m0next01/ref/backend")
    assert opts["env"]["PYTHONDONTWRITEBYTECODE"] == "1"
    assert "CCX_EXECUTABLE" not in opts["env"]
    assert [p.name for p in review.iterdir()] == ["review.json"]


def test_invalid_arguments_do_not_start_process(
    tmp_path: Path, review: Path, run: Mock
) -> None:
    for folder, sha, target in (
        (review, SHA05, RUN04),
        (review, SHA05, "--latest"),
        (review, SHA05, "R05/other"),
        (review, SHA04, RUN05),
        (review, "not-a-digest", RUN05),
        (tmp_path.parent, SHA05, RUN05),
        (tmp_path / "Vibe-Engineering-CE/workspace", SHA05, RUN05),
        (tmp_path / "absent", SHA05, RUN05),
    ):
        with pytest.raises(Refused):
            compare(tmp_path, folder, sha, target)
    run.assert_not_called()


@pytest.mark.parametrize(
    "change", ["r04", "r05", "revision", "digest", "missing", "matrix", "order"]
)
def test_reject_mixed_or_partial_results(
    tmp_path: Path, review: Path, run: Mock, report: dict[str, Any], change: str
) -> None:
    if change in ("r04", "r05"):
        report[change]["run_id"] = "Ranother"
    elif change == "revision":
        report["r05"]["revision"] = "R04"
    elif change == "digest":
        report["r04"]["review_sha256"] = SHA05
    elif change == "missing":
        del report["groups"]
    elif change == "matrix":
        report["mac_matrix"][0].pop()
    else:
        report["pairs"].reverse()
    run.return_value.stdout = json.dumps(report)
    with pytest.raises(Refused):
        compare(tmp_path, review, SHA05, RUN05)


def test_no_fallback_or_stderr_in_browser(
    tmp_path: Path, review: Path, run: Mock
) -> None:
    run.return_value = subprocess.CompletedProcess([], 1, stderr="private path")
    with pytest.raises(Refused) as failure:
        compare(tmp_path, review, SHA05, RUN05)
    assert "private" not in str(failure.value)
    run.assert_called_once()
    run.side_effect = subprocess.TimeoutExpired([], 240)
    with pytest.raises(Refused, match="超时"):
        compare(tmp_path, review, SHA05, RUN05)


@pytest.fixture
def script(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "scripts"))
    module = import_module("m3_matching")
    monkeypatch.setattr(module, "BASE", tmp_path)
    monkeypatch.setattr(module, "SHA04", SHA04)
    return module


def test_delegate_to_m0_without_forcing_pairs(
    script: ModuleType,
    tmp_path: Path,
    review: Path,
    report: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    original = json.loads(json.dumps(report))
    process = Mock(return_value=report)
    monkeypatch.setattr(script, "compare_runs", process)
    result = script.comparison(review, SHA05, RUN05)
    process.assert_called_once_with(
        tmp_path / f"outputs/Vibe-Engineering-CE/M0-20261219-{RUN04}/review",
        SHA04,
        RUN04,
        review,
        SHA05,
        RUN05,
    )
    assert result["scope"] != original["scope"]
    assert result == original | {"scope": result["scope"]}
    for pair in result["pairs"][1:]:
        assert pair["mode05"] is None and pair["delta_hz"] is None


def test_review_change_during_comparison(
    script: ModuleType,
    review: Path,
    report: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def change(*args: object) -> dict[str, Any]:
        (review / "review.json").write_bytes(b"changed")
        return report

    monkeypatch.setattr(script, "compare_runs", change)
    with pytest.raises(ValueError, match="R05"):
        script.comparison(review, SHA05, RUN05)
