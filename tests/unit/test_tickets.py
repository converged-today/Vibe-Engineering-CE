"""V1 第 05、09 章和 AC-037。合成进程回归与显式启用的本机实算分开。"""

import json
import math
import os
import sqlite3
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from hashlib import sha256
from pathlib import Path
from threading import Event
from typing import Any, Self
from unittest.mock import patch

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from vibe_engineering.api.tickets import ticket_router
from vibe_engineering.solver import r05

URL = "/api/personal/jobs"
POST = {"request_id": "AC-037"}
JSON = {"Content-Type": "application/json"}


def _client(workspace: Path, solver: Path, deck: Path) -> TestClient:
    app = FastAPI()
    app.include_router(ticket_router(workspace, solver, deck))
    return TestClient(app)


def _poll(client: TestClient, job_id: str, status: str) -> dict[str, Any]:
    deadline = time.monotonic() + 60
    while True:
        response = client.get(URL + "/" + job_id)
        assert response.status_code == 200, response.text
        job: dict[str, Any] = response.json()
        if job["status"] == status:
            return job
        assert job["status"] in {"queued", "running"} and time.monotonic() < deadline, (
            f"{job['message']} pid={job['pid']} exit_code={job['exit_code']} job={job_id}"
        )
        time.sleep(0.025)


def _concurrent(client: TestClient) -> dict[str, Any]:
    with ThreadPoolExecutor(8) as pool:
        replies = list(pool.map(lambda _: client.post(URL, json=POST), range(8)))
    assert all(r.status_code == 200 for r in replies)
    assert len({(r.json()["job_id"], r.json()["ticket_id"]) for r in replies}) == 1
    queued: dict[str, Any] = next(
        r.json() for r in replies if r.json()["status"] == "queued"
    )
    assert queued["run_id"] is None and queued["pid"] is None
    assert queued["frequencies_hz"] == []
    return queued


@pytest.fixture
def config(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, Path, Path]:
    solver = tmp_path / "ccx.exe"
    deck = tmp_path / "R05.inp"
    solver.write_bytes(b"not executable")
    deck.write_bytes(b"synthetic input")
    monkeypatch.setattr(r05, "SOLVER_SHA256", r05.digest(solver))
    monkeypatch.setattr(r05, "INPUTS", {r05.digest(deck)})
    return tmp_path / "work", solver, deck


def test_only_request_id(config: tuple[Path, Path, Path]) -> None:
    with _client(*config) as client:
        for invalid in [
            {},
            [],
            {"request_id": 1},
            {"request_id": True},
            {"request_id": None},
            {"request_id": "..\\..\\ccx.exe"},
            {"request_id": "a" * 129},
            {"request_id": ""},
            {"request_id": " "},
            POST | {"cmd": "ccx"},
            POST | {"solver": "other.exe"},
            POST | {"deck": "another.inp"},
            POST | {"condition": "four"},
        ]:
            assert client.post(URL, json=invalid).status_code == 422
        for raw in (b'{"request_id":"x","request_id":"y"}', b"\xff", b"{" * 1500):
            assert client.post(URL, content=raw, headers=JSON).status_code == 422
        assert client.post(URL, content="x" * 4097, headers=JSON).status_code == 413
        assert client.post(URL, content=json.dumps(POST)).status_code == 422
        assert client.post(URL + "?solver=x", json=POST).status_code == 422
        assert client.get(URL + "/missing").status_code == 404
        assert client.get(URL + "/missing/log").status_code == 404
        assert client.get(URL + "/missing/log?path=ccx.log").status_code == 422
        assert client.get(URL).json() == {"jobs": []}
    assert not config[0].exists()


@pytest.mark.parametrize("target", [1, 2])
def test_preflight_rejects_changed_files(
    config: tuple[Path, Path, Path], target: int
) -> None:
    with _client(*config) as client, patch.object(subprocess, "Popen") as launch:
        config[target].write_bytes(b"changed")
        assert client.post(URL, json=POST).status_code == 409
        assert client.get(URL).json() == {"jobs": []}
        launch.assert_not_called()


class _Blocked:
    """阻塞在 wait，以便独立核对 API 返回、冻结时点及进程计数。"""

    pid = 123

    def __init__(self) -> None:
        self.release = Event()

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *args: object) -> None:
        pass

    def wait(self) -> int:
        assert self.release.wait(20)
        return 7


def test_resend_queue_and_failure(config: tuple[Path, Path, Path]) -> None:
    root, solver, deck = config
    process = _Blocked()
    with patch.object(subprocess, "Popen", return_value=process) as launch:
        try:
            with _client(*config) as first:
                job = _concurrent(first)
                running = _poll(first, job["job_id"], "running")
                assert running["pid"] == 123 and running["run_id"]
                assert running["frequencies_hz"] == []
                assert first.get(f"{URL}/{job['job_id']}/log").status_code == 409
            with _client(*config) as second:
                assert second.post(URL, json=POST).json() == running
                retry = second.post(URL, json={"request_id": "explicit"}).json()
                assert retry["previous_job_id"] == job["job_id"]
                assert retry["status"] == "queued" and retry["run_id"] is None
                assert launch.call_count == 1
                deck.write_bytes(b"edited after freeze")
        finally:
            process.release.set()
        with _client(root, solver, deck) as reopened:
            for item in (job, retry):
                failed = _poll(reopened, item["job_id"], "failed")
                assert failed["exit_code"] == 7 and failed["run_id"]
                assert failed["frequencies_hz"] == []
                folder = root / "jobs" / item["job_id"]
                assert (folder / "run" / "R05.inp").read_bytes() == b"synthetic input"
                assert (folder / "R05.inp").read_bytes() == b"synthetic input"
            assert launch.call_count == 2
            assert all(
                call.args == ([str(solver), "-i", "R05"],)
                for call in launch.call_args_list
            )
            assert all("shell" not in call.kwargs for call in launch.call_args_list)
            assert reopened.post(URL, json=POST).status_code == 409


@pytest.mark.parametrize("started", [False, True])
def test_failed_start_or_missing_output(
    config: tuple[Path, Path, Path], started: bool
) -> None:
    with _client(*config) as client, patch.object(subprocess, "Popen") as launch:
        if started:
            process = launch.return_value.__enter__.return_value
            process.pid = 123
            process.wait.return_value = 0
        else:
            launch.side_effect = OSError("sensitive data")
        receipt = client.post(URL, json=POST).json()
        job = _poll(client, receipt["job_id"], "incomplete" if started else "failed")
        assert bool(job["run_id"]) == started
        assert client.get(f"{URL}/{job['job_id']}/log").status_code == 409
        assert not job["frequencies_hz"] and "sensitive" not in job["message"]
        assert client.post(URL, json=POST).json() == job
        launch.assert_called_once()


@pytest.mark.parametrize("target", ["solver", "input", "run"])
def test_recheck_at_dispatch(config: tuple[Path, Path, Path], target: str) -> None:
    root, solver, _ = config
    process = _Blocked()
    with (
        _client(*config) as client,
        patch.object(subprocess, "Popen", return_value=process) as launch,
    ):
        try:
            first = client.post(URL, json=POST).json()
            _poll(client, first["job_id"], "running")
            second = client.post(URL, json={"request_id": "next"}).json()
            assert second["status"] == "queued"
            folder = root / "jobs" / second["job_id"]
            if target == "solver":
                solver.write_bytes(b"swapped")
            elif target == "input":
                (folder / "R05.inp").write_bytes(b"swapped")
            else:
                (folder / "run").mkdir()
                (folder / "run" / "R05.dat").write_bytes(b"leftover")
        finally:
            process.release.set()
        failed = _poll(client, second["job_id"], "failed")
        assert failed["run_id"] is None and failed["frequencies_hz"] == []
        launch.assert_called_once()


def test_only_complete_real_dat_modes() -> None:
    header = b"E I G E N V A L U E   O U T P U T\n(CYCLES/TIME\n"
    footer = b"P A R T I C I P A T I O N\n"
    lines = [
        f"{i} {(math.tau * i) ** 2} {math.tau * i} {i} 0\n".encode()
        for i in range(1, 7)
    ]
    table = header + b"".join(lines) + footer
    assert r05._frequencies(table) == [1, 2, 3, 4, 5, 6]
    for invalid in (
        table + table,
        table.replace(lines[4], b""),
        table.replace(lines[3], lines[2]),
        table.replace(b" 5 0\n", b" nan 0\n"),
        table.replace(b" 3 0\n", b" 3 1\n"),
        table.replace(b" 2 0\n", b" 2.5 0\n"),
    ):
        with pytest.raises(ValueError):
            r05._frequencies(invalid)


def test_do_not_dispatch_uncertain_or_corrupt_job(
    config: tuple[Path, Path, Path],
) -> None:
    root, _, _ = config
    with (
        _client(*config) as client,
        patch.object(subprocess, "Popen", side_effect=OSError) as launch,
    ):
        receipt = client.post(URL, json=POST).json()
        _poll(client, receipt["job_id"], "failed")
        with closing(sqlite3.connect(root / "jobs" / "tickets.sqlite3")) as db:
            # 模拟进程在派发后、启动回执持久化前退出，磁盘只留下排队票据。
            raw = json.dumps(receipt).encode()
            db.execute(
                "UPDATE tickets SET record=?, checksum=?", (raw, sha256(raw).digest())
            )
            db.commit()
            assert client.post(URL, json=POST).json()["status"] == "unknown"
            db.execute("UPDATE tickets SET record=x'00'")
            db.commit()
            assert client.get(URL).status_code == 503
            assert client.post(URL, json=POST).status_code == 503
        launch.assert_called_once()


def test_log_bound_and_full_digest(tmp_path: Path) -> None:
    run = tmp_path / "run"
    run.mkdir()
    log = run / "ccx.log"
    data = b"prefix" + b"X" * 4096
    log.write_bytes(data)
    expected = sha256(data).hexdigest()
    assert r05.log_tail(tmp_path, expected) == "X" * 4096
    log.write_bytes(b"changed" + data[6:])
    with pytest.raises(ValueError):
        r05.log_tail(tmp_path, expected)


def test_ccx_working_directory_limit() -> None:
    assert r05._fits_ccx(Path("x" * 228))
    assert not r05._fits_ccx(Path("x" * 229))
    assert not r05._fits_ccx(Path("x" * 227 + "\U00020000"))


@pytest.mark.skipif(os.name != "nt", reason="Windows 短名称")
@pytest.mark.parametrize("alias", ["disabled", "unrelated"])
def test_unusable_windows_alias_stops_before_launch(
    config: tuple[Path, Path, Path], alias: str
) -> None:
    root, solver, deck = config
    # 令实际 run 路径超过 228 字符，验证短名称不可用、指向其他目录两种情况。
    workspace = root / ("x" * max(1, 185 - len(str(root))))
    with (
        _client(workspace, solver, deck) as client,
        patch.object(
            r05,
            "_short_name",
            side_effect=lambda run: run if alias == "disabled" else solver.parent,
        ),
        patch.object(subprocess, "Popen") as launch,
    ):
        receipt = client.post(URL, json=POST).json()
        failed = _poll(client, receipt["job_id"], "failed")
        assert "工作目录过长" in failed["message"]
        assert failed["run_id"] is None and failed["pid"] is None
        launch.assert_not_called()


@pytest.mark.parametrize("key", ["VE_TICKETS_COMPARE", "VE_TICKETS_R05"])
def test_real_ccx(tmp_path: Path, key: str) -> None:
    """显式配置后运行固定 ccx.exe，归档只读。所有求解与故障注入均在临时副本中。"""
    if not (os.getenv("VE_TICKETS_CCX") and os.getenv(key)):
        pytest.skip(f"本机实算请设置 VE_TICKETS_CCX 和 {key}")
    solver, deck = Path(os.environ["VE_TICKETS_CCX"]), Path(os.environ[key])
    before = r05.digest(deck)
    assert before in r05.INPUTS
    root = tmp_path / "独立 workspace"
    with patch.object(subprocess, "Popen", wraps=subprocess.Popen) as launch:
        with _client(root, solver, deck) as first:
            receipt = _concurrent(first)
        with _client(root, solver, deck) as client:
            assert (
                client.post(URL, json=POST).json()["ticket_id"] == receipt["ticket_id"]
            )
            original = _poll(client, receipt["job_id"], "completed")
            assert client.post(URL, json=POST).json() == original
            assert launch.call_count == 1
            rerun = client.post(URL, json={"request_id": "AC-037-rerun"}).json()
            repeat = _poll(client, rerun["job_id"], "completed")
            assert launch.call_count == 2
            assert repeat["previous_job_id"] == original["job_id"]
            for field in ("request_id", "job_id", "ticket_id", "run_id"):
                assert (
                    original[field]
                    and repeat[field]
                    and original[field] != repeat[field]
                )
            assert client.get(URL).json() == {"jobs": [repeat, original]}
            for job, call in zip(
                (original, repeat), launch.call_args_list, strict=True
            ):
                assert job["pid"] and job["exit_code"] == 0
                assert job["input_sha256"] == before
                assert job["frequencies_hz"] == [
                    5723.87,
                    10373.79,
                    10383.07,
                    16827.91,
                    16834.2,
                    19483.16,
                ]
                run = root / "jobs" / job["job_id"] / "run"
                cwd = Path(call.kwargs["cwd"])
                assert cwd.samefile(run)
                if os.name == "nt":
                    assert r05._fits_ccx(cwd)
                    assert (
                        call.kwargs["env"]["TEMP"]
                        == call.kwargs["env"]["TMP"]
                        == str(cwd)
                    )
                assert r05.digest(run / "R05.inp") == before
                assert {name: r05.digest(run / name) for name in r05.OUTPUTS} == job[
                    "outputs_sha256"
                ]
                log_url = f"{URL}/{job['job_id']}/log"
                assert client.get(log_url).json() == {
                    "run_id": job["run_id"],
                    "job_id": job["job_id"],
                    "text": (run / "ccx.log").read_bytes()[-4096:].decode(),
                }
                assert client.get(log_url + "?path=R05.dat").status_code == 422
            # 整个运行标识互换，即使输入和频率完全一样也不能读日志。
            identity = run / "started.json"
            saved = identity.read_bytes()
            first_run = root / "jobs" / original["job_id"] / "run"
            identity.write_bytes((first_run / "started.json").read_bytes())
            assert client.get(log_url).status_code == 409
            identity.write_bytes(saved)
            # 解析时的语义校验独立于发布后的摘要检查。
            frd = run / "R05.frd"
            fields = frd.read_bytes()
            for invalid in (
                fields.replace(b"1PMODE", b"1PMISS", 1),
                fields.replace(b"1MODAL", b"2MODAL", 1),
                fields[:-10],
            ):
                frd.write_bytes(invalid)
                with pytest.raises(ValueError):
                    r05.extract(run.parent, before)
            frd.write_bytes(fields)
            # 破坏新运行不影响原票据，查询、列表及幂等重发均不得沿用旧的成功读数。
            for path in [
                run / name for name in (*r05.OUTPUTS, "started.json", "R05.inp")
            ] + [run.parent / "R05.inp"]:
                content = path.read_bytes()
                path.write_bytes(content[:-1])
                broken = client.get(URL + "/" + repeat["job_id"]).json()
                assert (
                    broken["status"] == "incomplete" and broken["frequencies_hz"] == []
                )
                assert client.get(URL).json() == {"jobs": [broken, original]}
                assert client.get(log_url).status_code == 409
                assert (
                    client.post(URL, json={"request_id": repeat["request_id"]}).json()
                    == broken
                )
                path.write_bytes(content)
            assert launch.call_count == 2
    assert r05.digest(deck) == before
