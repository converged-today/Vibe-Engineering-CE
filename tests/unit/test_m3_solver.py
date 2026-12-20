"""只检验拒绝和错误分流。确认、提交及回读异常均以隔离的模拟进程验证。"""

import json
import subprocess
import sys
from hashlib import sha256
from importlib import import_module
from pathlib import Path
from unittest.mock import Mock

import pytest
from vibe_engineering.cad import solver
from vibe_engineering.cad.solver import SolverFailure


@pytest.mark.parametrize("name", ["mesh", "review", "audit.json"])
def test_prepare_never_reuses_an_attempt(tmp_path: Path, name: str) -> None:
    native = tmp_path / "native"
    native.mkdir()
    out = tmp_path / "attempt"
    out.mkdir()
    (out / name).write_bytes(b"original")
    with pytest.raises(ValueError, match="不能覆盖"):
        solver.Solver(tmp_path).prepare(native, out)
    assert (out / name).read_bytes() == b"original"


def test_prepare_excludes_design_default_and_historical_directories(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(solver, "ROOT", tmp_path)
    native = tmp_path / "native"
    native.mkdir()
    for name in (
        "native/review",
        "workspace/new",
        "Vibe-CAE/workspace/new",
        "frontend/dist/new",
        "M0-20261219-Rsample/new",
    ):
        with pytest.raises(ValueError, match="独立"):
            solver.Solver(tmp_path).prepare(native, tmp_path / name)
        assert not (tmp_path / name).exists()


@pytest.mark.parametrize(
    "status,holes", [("缺失", "['H04'] []"), ("待确认", "[] ['H04']")]
)
def test_incomplete_coverage_stops_before_freezing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, status: str, holes: str
) -> None:
    native = tmp_path / "native"
    native.mkdir()
    monkeypatch.setattr(solver, "inspect_pending", lambda _: {"material": "示例铝"})
    mesh = Mock(
        return_value=subprocess.CompletedProcess([], 2, f"7/8 {status} {holes}\n", "")
    )
    monkeypatch.setattr(subprocess, "run", mesh)
    with pytest.raises(SolverFailure, match=f"7/8，{status} H04") as failure:
        solver.Solver(tmp_path).prepare(native, tmp_path / "attempt")
    assert failure.value.stage == "mesh"
    mesh.assert_called_once()
    assert not (tmp_path / "attempt/review").exists()


@pytest.mark.parametrize("run", ["", " ", "R", "../R123", "R123/other"])
def test_result_requires_a_specific_run(tmp_path: Path, run: str) -> None:
    with pytest.raises(ValueError, match="运行号"):
        solver.Solver(tmp_path).result(tmp_path, "a" * 64, run)


def test_model_requires_review_digest(tmp_path: Path) -> None:
    reader = solver.Solver(tmp_path)
    with pytest.raises(ValueError, match="摘要"):
        reader.preview(tmp_path, "")
    with pytest.raises(ValueError, match="摘要"):
        reader.result(tmp_path, "g" * 64, "R123")


@pytest.mark.parametrize("extra", [[], ["--preview", "--run-id", "R123"]])
def test_cli_requires_explicit_exclusive_mode(
    monkeypatch: pytest.MonkeyPatch, extra: list[str]
) -> None:
    monkeypatch.syspath_prepend(str(solver.ROOT / "scripts"))
    monkeypatch.setattr(
        sys, "argv", ["m3_result.py", "--review", ".", "--sha256", "a" * 64, *extra]
    )
    with pytest.raises(SystemExit) as error:
        import_module("m3_result").main()
    assert error.value.code == 2


_PRIVATE = r"E:\private\local-tool.exe stderr SECRET"
_TARGET = {
    "job_id": "J20261219-001",
    "fingerprint": "1" * 64,
    "version": "work/v001/R05.inp",
}
type Fixture = tuple[solver.Solver, Path, str, Mock]


def _ok(data: object) -> subprocess.CompletedProcess[str]:
    return subprocess.CompletedProcess([], 0, json.dumps(data), "")


def _failed() -> subprocess.CompletedProcess[str]:
    return subprocess.CompletedProcess([], 1, _PRIVATE, _PRIVATE)


def _audit(sha: str) -> subprocess.CompletedProcess[str]:
    return _ok({"review_sha256": sha, "source_sha256": {}})


@pytest.fixture
def isolated(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Fixture:
    # 没有解释器或真实提交物。所有子进程都在测试边界替换。
    (tmp_path / "tmp/m0next01/ref/backend").mkdir(parents=True)
    review = tmp_path / "review"
    review.mkdir()
    data = json.dumps(
        {
            "target": _TARGET,
            "revision": "R05",
            "source_sha256": {},
            "required_checklist": ["units"],
        }
    ).encode()
    (review / "review.json").write_bytes(data)
    process = Mock()
    monkeypatch.setattr(subprocess, "run", process)
    return solver.Solver(tmp_path), review, sha256(data).hexdigest(), process


@pytest.mark.parametrize(
    "stage",
    [
        "mesh",
        "prepare",
        "audit",
        "confirm",
        "submit",
        "readback",
        "result",
        "preview",
    ],
)
def test_public_failures_do_not_echo_process_output(
    isolated: Fixture, stage: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    adapter, review, sha, process = isolated
    monkeypatch.setattr(solver, "inspect_pending", lambda _: {"material": "示例铝"})
    before = {
        "prepare": [_ok(None)],
        "confirm": [_audit(sha)],
        "submit": [_audit(sha)],
        "readback": [_audit(sha), _ok({"run_id": "Rexample"})],
    }.get(stage, [])
    process.side_effect = [*before, _failed()]
    with pytest.raises(SolverFailure) as error:
        if stage in {"mesh", "prepare"}:
            adapter.prepare(review, review.parent / "out")
        elif stage == "confirm":
            adapter.confirm(review, sha, "test-only", ["units"])
        elif stage == "result":
            adapter.result(review, sha, "Rexample")
        elif stage == "preview":
            adapter.preview(review, sha)
        else:
            adapter.run(review, sha)
    exc = error.value
    assert exc.stage == stage and str(exc) == exc.message
    assert not any(s in str(exc) for s in ("private", "SECRET", "stderr", str(review)))
    assert process.call_count == len(before) + 1
    if stage == "readback":
        assert [c.args[0][3] for c in process.call_args_list[1:]] == ["run", "readback"]


@pytest.mark.parametrize(
    "child",
    [
        FileNotFoundError(_PRIVATE),
        subprocess.TimeoutExpired(_PRIVATE, 240),
        subprocess.CompletedProcess([], 0, _PRIVATE, _PRIVATE),
    ],
)
def test_public_failures_suppress_local_details(
    isolated: Fixture, child: object
) -> None:
    adapter, review, sha, process = isolated
    process.side_effect = [child]
    with pytest.raises(SolverFailure) as error:
        adapter.preview(review, sha)
    assert error.value.stage == "preview"
    assert "SECRET" not in repr(error.value) and error.value.__suppress_context__


@pytest.mark.parametrize("kind", ["bad_output", "wrong_run", "missing_modes"])
def test_invalid_returned_data_never_repeats_submit(
    isolated: Fixture, kind: str
) -> None:
    adapter, review, sha, process = isolated
    data = {
        "run_id": "Rexample",
        "review_sha256": sha,
        "input": json.loads((review / "review.json").read_bytes()),
        "metrics": {"frequencies": []},
    }
    if kind == "bad_output":
        replies = [subprocess.CompletedProcess([], 0, _PRIVATE, _PRIVATE)]
    else:
        checked = data | {"run_id": "Rother"} if kind == "wrong_run" else data
        replies = [_ok(data), _ok(checked)]
    process.side_effect = [_audit(sha), *replies]
    with pytest.raises(SolverFailure, match="勿重复提交") as error:
        adapter.run(review, sha)
    assert error.value.stage == "readback" and "SECRET" not in str(error.value)
    actions = [call.args[0][3] for call in process.call_args_list[1:]]
    assert actions == (["run"] if kind == "bad_output" else ["run", "readback"])


@pytest.mark.parametrize(
    "artifact",
    [
        "ticket.json",
        "raw.json",
        "result.json",
        "extraction-error.json",
        "jobs/queue/tickets/Q123.json",
        "jobs/J20261219-001/run/Rexample",
    ],
)
def test_no_resubmission_even_without_terminal_receipt(
    isolated: Fixture, artifact: str
) -> None:
    adapter, review, sha, process = isolated
    path = review / artifact
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(_PRIVATE, encoding="utf-8")
    process.side_effect = [_audit(sha)]
    with pytest.raises(SolverFailure, match="勿重复提交") as error:
        adapter.run(review, sha)
    assert error.value.stage == "submit"
    process.assert_called_once()
    assert process.call_args.args[0][2].name == "m0_audit.py"
    assert path.read_text(encoding="utf-8") == _PRIVATE


@pytest.mark.parametrize(
    "kind,stage",
    [
        ("completed", "readback"),
        ("extract_error", "readback"),
        ("failed", "submit"),
        ("wrong_sha", "submit"),
        ("wrong_run", "submit"),
        ("corrupt", "submit"),
        ("error_only", "submit"),
    ],
)
def test_failed_combined_process_uses_only_this_receipt(
    isolated: Fixture, kind: str, stage: str
) -> None:
    adapter, review, sha, process = isolated
    run = {"solver": "calculix", "job_id": _TARGET["job_id"], "run_id": "Rexample"}
    ticket = {
        **_TARGET,
        **run,
        "state": "completed",
        "idempotency_key": sha,
    }
    if kind == "wrong_sha":
        ticket["idempotency_key"] = "0" * 64
    if kind == "wrong_run":
        ticket["run_id"] = "Rother"
    data = {
        "job_status": "failed" if kind == "failed" else "succeeded",
        "ticket": ticket,
        "run": run,
    }

    def response(
        command: list[str | Path], **kwargs: object
    ) -> subprocess.CompletedProcess[str]:
        if Path(command[2]).name == "m0_audit.py":
            return _audit(sha)
        assert command[3] == "run"
        if kind != "error_only":
            (review / "ticket.json").write_text(
                _PRIVATE if kind == "corrupt" else json.dumps(data), encoding="utf-8"
            )
        if kind in {"extract_error", "error_only"}:
            (review / "extraction-error.json").write_text(_PRIVATE, encoding="utf-8")
        return _failed()

    process.side_effect = response
    with pytest.raises(SolverFailure, match="勿重复提交") as error:
        adapter.run(review, sha)
    assert error.value.stage == stage and "SECRET" not in str(error.value)
    assert process.call_count == 2
