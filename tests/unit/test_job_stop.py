"""第 05、09 章。四类本机队列经真实派发和求解入口，使用事件桩和临时等待进程。"""

import json
import os
import signal
import subprocess
import sys
import time
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from threading import Event
from types import SimpleNamespace
from typing import Any, BinaryIO
from unittest.mock import MagicMock, Mock

import pytest
import test_contact_extraction as contact
import test_mechanics_jobs
import test_tickets
from fastapi.testclient import TestClient
from test_model_paths import HEADER, STATIC, _body, _extract
from test_models import JOBS, MODELS, TET, _rod
from vibe_engineering.api import step_mesh
from vibe_engineering.api.app import create_app
from vibe_engineering.solver import job_stop, model_jobs, model_run, r05

config = test_tickets.config
lab = test_mechanics_jobs.lab
TERMINATED = -int(signal.SIGTERM)
FIELDS = ("ticket_id", "request_id", "input_sha256", "run_id")
type Data = dict[str, Any]


@pytest.fixture
def mac_system_tmp(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(model_run, "gettempdir", lambda: "/tmp")


@pytest.mark.skipif(sys.platform != "darwin", reason="macOS 系统临时目录")
@pytest.mark.usefixtures("mac_system_tmp")
@pytest.mark.parametrize("running", ["contact", "statics"], indirect=True)
def test_mac_default_temp_preserves_managed_run(running: "_Run") -> None:
    run = running.process.input.parent
    assert run.parent.parent == Path("/private/tmp")
    assert running.read()["status"] == "running"
    assert running.finish(17)["status"] == "failed"
    assert not run.parent.exists()


@pytest.mark.skipif(os.name != "posix", reason="符号链接目录")
def test_custom_temporary_link_is_rejected(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "自定义 目录"
    root.mkdir()
    link = tmp_path / "tmp"
    link.symlink_to(root, target_is_directory=True)
    monkeypatch.setattr(model_run, "gettempdir", lambda: str(link))
    with pytest.raises(OSError, match="作业路径异常"):
        model_run.temporary_root()
    monkeypatch.setattr(model_run, "gettempdir", lambda: str(root))
    assert model_run.temporary_root() == root and not list(root.iterdir())


class _Process:
    def __init__(self) -> None:
        self.release = Event()
        self.started = Event()
        self.code = 17
        self.console = Mock()
        self.launch = Mock(side_effect=self._open)
        self.child = MagicMock(pid=2147483646, returncode=None)
        self.child.__enter__.return_value = self.child
        self.child.poll.side_effect = self._poll
        self.child.wait.side_effect = self._wait

    def _open(
        self, args: list[str], *, cwd: Path, stdout: BinaryIO, **kwargs: object
    ) -> MagicMock:
        assert args[1:] in (["-i", "mod"], ["-i", "R05"])
        self.input = cwd / (args[-1] + ".inp")
        assert self.input.is_file()
        stdout.write(b"synthetic solver log\n")
        return self.child

    def _poll(self) -> int | None:
        self.started.set()
        if not self.release.is_set():
            return None
        self.child.returncode = self.code
        return self.code

    def _wait(self, timeout: float | None = None) -> int:
        self.started.set()
        assert self.release.wait(12)
        self.child.returncode = self.code
        return self.code


@dataclass
class _Run:
    client: Callable[[], TestClient]
    http: TestClient
    process: _Process
    folder: Path
    path: str
    submit: str
    payload: Data
    body: dict[str, str]

    def read(self) -> Data:
        response = self.http.get(self.path)
        assert response.status_code == 200, response.text
        current: Data = response.json()
        return current

    def finish(self, code: int) -> Data:
        self.process.code = code
        self.process.release.set()
        deadline = time.monotonic() + 5
        while (current := self.read())["status"] in ("running", "queued"):
            assert time.monotonic() < deadline, current
            time.sleep(0.01)
        return current


@pytest.fixture(params=["r05", "model", "contact", "statics"])
def running(
    request: pytest.FixtureRequest, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Iterator[_Run]:
    kind = request.param
    process = _Process()
    if kind in {"console", "hidden", "rejected"}:
        process.console.GetConsoleCP.return_value = 0 if kind == "hidden" else 65001
        process.console.GenerateConsoleCtrlEvent.return_value = kind != "rejected"
        monkeypatch.setattr(job_stop, "sys", SimpleNamespace(platform="win32"))
        monkeypatch.setattr(
            job_stop,
            "ctypes",
            SimpleNamespace(windll=SimpleNamespace(kernel32=process.console)),
        )
        monkeypatch.setattr(job_stop, "signal", SimpleNamespace(CTRL_BREAK_EVENT=1))
        monkeypatch.setattr(
            job_stop,
            "subprocess",
            SimpleNamespace(CREATE_NEW_PROCESS_GROUP=512, CREATE_NO_WINDOW=0x08000000),
        )
        kind = "model"
    else:
        monkeypatch.setattr(job_stop, "sys", SimpleNamespace(platform="darwin"))
    work, solver = tmp_path / "work", tmp_path / "unused"
    deck = gmsh = None
    payload: Data = {"request_id": "stop-1"}
    # 合成冻结样件只提供输入，恢复真实求解入口，两类网格作业仍使用独立 TEMP。
    solve = model_run.solve
    if kind == "r05":
        work, solver, deck = request.getfixturevalue("config")
        root, url = work / "jobs", test_tickets.URL
        submit = url
    elif kind in {"model", "report"}:
        monkeypatch.setattr(r05, "check_solver", lambda _: None)
        queue = model_jobs.ModelQueue(work, solver)
        source = TET if kind == "model" else _rod(2, 10000)
        model = queue.freeze("test.inp", source)
        root, url = queue.root, JOBS
        submit = f"{MODELS}/{model.model_id}/jobs"
    elif kind == "contact":
        c = contact._Trial(work, monkeypatch)
        gmsh = tmp_path / "gmsh"
        root, url = c.queue.root, contact.URL
        submit = f"/api/personal/contact/models/{c.model.model_id}/jobs"
    else:
        fixture: test_mechanics_jobs._Lab = request.getfixturevalue("lab")
        work, solver, gmsh = fixture.root, fixture.solver, tmp_path / "gmsh"
        monkeypatch.setattr(step_mesh, "check_gmsh", lambda _: None)
        root, url = fixture.queue("statics").root, "/api/personal/statics/jobs"
        submit = f"/api/personal/statics/models/{fixture.freeze('statics')}/jobs"

    monkeypatch.setattr(model_run, "solve", solve)
    monkeypatch.setattr("subprocess.Popen", process.launch)
    monkeypatch.setattr(
        "os.kill", Mock(side_effect=AssertionError("禁止按 PID 发信号"))
    )

    def client() -> TestClient:
        app = create_app(work, solver=solver, deck=deck, gmsh=gmsh)
        return TestClient(app, base_url="http://localhost")

    with client() as http:
        http.headers[HEADER] = http.get(url).headers[HEADER]
        if kind == "report":
            body = _body(model.model_dump(), STATIC)
            submit = f"{MODELS}/{model.model_id}/report-jobs"
            plan = http.post(submit.replace("report-jobs", "report-plan"), json=body)
            assert plan.status_code == 200, plan.text
            payload.update(body, plan_sha256=plan.json()["plan_sha256"])
        response = http.post(submit, json=payload)
        assert response.status_code == 200, response.text
        job_id = response.json()["job_id"]
        path = f"{url}/{job_id}"
        try:
            assert process.started.wait(4), http.get(path).text
            current = http.get(path).json()
            assert (
                current["status"] == "running" and current["pid"] == process.child.pid
            )
            command = {key: current[key] for key in FIELDS}
            item = _Run(
                client, http, process, root / job_id, path, submit, payload, command
            )
            yield item
        finally:
            process.release.set()
            deadline = time.monotonic() + 5
            while http.get(path).json()["status"] in ("running", "queued"):
                assert time.monotonic() < deadline
                time.sleep(0.01)
            process.launch.assert_called_once()
            process.child.kill.assert_not_called()


def test_stop_is_idempotent_and_waits_for_exit_before_cancellation(
    running: _Run,
) -> None:
    r = running
    assert r.read()["can_stop"] is True
    route = r.path + "/stop"

    def stop(_: int) -> Data:
        result = r.http.post(route, json=r.body)
        assert result.status_code == 200, result.text
        ticket: Data = result.json()
        return ticket

    with ThreadPoolExecutor(4) as pool:
        replies = list(pool.map(stop, range(4)))
    current = r.read()
    assert all(ticket == current for ticket in replies)
    assert current["status"] == "running" and not current.get("can_stop")
    state = r.http.get("/api/personal/scheduler").json()
    assert state["running"] == 1 and state["used_cpu_threads"] == 1
    assert datetime.fromisoformat(current["stop_requested_at"])
    summaries = r.path.rsplit("/", 1)[0].removesuffix("jobs") + "job-summaries"
    summary = r.http.get(summaries).json()["jobs"][0]
    assert summary["stop_requested_at"] == current["stop_requested_at"]
    assert not summary.get("can_stop")
    assert all(current[key] == value for key, value in r.body.items())
    assert r.http.get(r.path + "/log/pages/latest").status_code == 409
    r.process.child.send_signal.assert_called_once_with(signal.SIGTERM)
    final = r.finish(TERMINATED)
    assert final["status"] == "canceled" and final["exit_code"] == TERMINATED
    assert final["stop_requested_at"] == current["stop_requested_at"]
    assert not final.get("can_stop") and not final.get("can_reextract")
    assert stop(0) == final == r.http.post(r.submit, json=r.payload).json()
    cancel = {k: v for k, v in r.body.items() if k != "run_id"}
    assert r.http.post(r.path + "/cancel", json=cancel).status_code == 409
    log = r.http.get(r.path + "/log/pages/latest")
    assert log.status_code == 200, log.text
    assert log.json()["lines"][0]["text"] == "synthetic solver log"
    with r.client() as reopened:
        assert reopened.get(r.path).json() == final
        reopened.headers[HEADER] = r.http.headers[HEADER]
        assert reopened.post(route, json=r.body).json() == final
    r.process.child.send_signal.assert_called_once_with(signal.SIGTERM)


def test_stop_rejects_another_service_changed_identity_or_files(running: _Run) -> None:
    r = running
    route = r.path + "/stop"
    with r.client() as second:
        assert not second.get(r.path).json().get("can_stop")
        second.headers[HEADER] = r.http.headers[HEADER]
        assert second.post(route, json=r.body).status_code == 409
    for key, value in r.body.items():
        wrong = value[:-1] + ("1" if value.endswith("0") else "0")
        assert r.http.post(route, json=r.body | {key: wrong}).status_code == 409, key
    if r.submit == test_tickets.URL:
        frozen = r.folder / "R05.inp"
    elif r.submit.startswith(MODELS + "/"):
        frozen = r.folder / "source.inp"
    else:
        frozen = r.folder.parent / r.read()["model_id"] / "input.inp"
    for path in (r.folder / "run/started.json", r.process.input, frozen):
        raw = path.read_bytes()
        try:
            path.write_bytes(b"!" + raw[1:])
            assert r.http.post(route, json=r.body).status_code == 409
        finally:
            path.write_bytes(raw)
    assert not r.read().get("stop_requested_at")
    r.process.child.send_signal.assert_not_called()
    # 进程自行返回同一退出码，不可伪造用户停止记录。
    final = r.finish(TERMINATED)
    assert final["status"] == "failed" and not final.get("stop_requested_at")
    assert r.http.post(route, json=r.body).status_code == 409


@pytest.mark.parametrize("running", ["r05"], indirect=True)
def test_failed_signal_delivery_does_not_claim_a_cancellation(running: _Run) -> None:
    r = running
    r.process.child.send_signal.side_effect = OSError("simulated signal failure")
    route = r.path + "/stop"
    response = r.http.post(route, json=r.body)
    assert response.status_code == 200, response.text
    requested = response.json()
    assert requested["status"] == "running" and requested["stop_requested_at"]
    assert "未能送达" in requested["message"]
    assert not requested.get("can_stop")
    assert r.http.post(route, json=r.body).json() == requested
    r.process.child.send_signal.assert_called_once_with(signal.SIGTERM)
    final = r.finish(TERMINATED)
    assert final["status"] == "failed" and final["exit_code"] == TERMINATED
    assert final["stop_requested_at"] == requested["stop_requested_at"]


def test_failed_persistence_does_not_signal_or_consume_stop(
    running: _Run, monkeypatch: pytest.MonkeyPatch
) -> None:
    r = running
    if r.submit == test_tickets.URL:
        save = "jobs.Queue._save"
    elif r.submit.startswith(MODELS + "/"):
        save = "model_jobs.ModelQueue._save"
    elif r.submit.startswith("/api/personal/contact/"):
        save = "contact_jobs._advance"
    else:
        save = "mechanics_jobs._advance"
    original = r.read()
    route = r.path + "/stop"
    with monkeypatch.context() as patch:
        fail = Mock(side_effect=OSError("simulated write failure"))
        patch.setattr("vibe_engineering.solver." + save, fail)
        assert r.http.post(route, json=r.body).status_code == 409
        fail.assert_called_once()
    assert r.read() == original
    r.process.child.send_signal.assert_not_called()
    assert r.http.post(route, json=r.body).status_code == 200
    r.process.child.send_signal.assert_called_once_with(signal.SIGTERM)
    assert r.finish(TERMINATED)["status"] == "canceled"


@pytest.mark.parametrize("running", ["model"], indirect=True)
def test_process_exiting_during_registration_is_not_signaled(
    running: _Run, monkeypatch: pytest.MonkeyPatch
) -> None:
    r = running
    save = model_jobs.ModelQueue._save

    def save_then_exit(
        queue: model_jobs.ModelQueue, ticket: model_jobs.ModelTicket, previous: bytes
    ) -> bytes:
        record = save(queue, ticket, previous)
        if ticket.status == "running" and ticket.stop_requested_at:
            r.process.code = TERMINATED
            r.process.release.set()
        return record

    monkeypatch.setattr(model_jobs.ModelQueue, "_save", save_then_exit)
    response = r.http.post(r.path + "/stop", json=r.body)
    assert response.status_code == 200 and response.json()["stop_requested_at"]
    assert r.process.release.is_set()
    final = r.finish(TERMINATED)
    assert final["status"] == "failed" and final["exit_code"] == TERMINATED
    r.process.child.send_signal.assert_not_called()


@pytest.mark.parametrize("running", ["model"], indirect=True)
def test_stop_requires_workspace_and_exact_json(running: _Run) -> None:
    r = running
    route = r.path + "/stop"
    token = r.http.headers.pop(HEADER)
    assert r.http.post(route, json=r.body).status_code == 422
    assert r.http.post(route, json=r.body, headers={HEADER: "wrong"}).status_code == 409
    r.http.headers[HEADER] = token
    for key in r.body:
        assert (
            r.http.post(
                route, json={k: v for k, v in r.body.items() if k != key}
            ).status_code
            == 422
        )
    for invalid in (
        r.body | {"pid": 123},
        [r.body],
        list(r.body.items()),
        r.body | {"run_id": "bad"},
    ):
        assert r.http.post(route, json=invalid).status_code == 422
    duplicate = json.dumps(r.body)[:-1] + ',"request_id":"stop-1"}'
    assert (
        r.http.post(
            route, content=duplicate, headers={"Content-Type": "application/json"}
        ).status_code
        == 422
    )
    assert r.http.post(route + "?force=1", json=r.body).status_code == 422
    r.process.child.send_signal.assert_not_called()


@pytest.mark.parametrize("running", ["report"], indirect=True)
def test_shared_report_cannot_be_stopped(running: _Run) -> None:
    assert not running.read().get("can_stop")
    assert (
        running.http.post(running.path + "/stop", json=running.body).status_code == 409
    )
    running.process.child.send_signal.assert_not_called()


@pytest.mark.parametrize("running", ["model"], indirect=True)
@pytest.mark.parametrize("code,status", [(0, "completed"), (17, "failed")])
def test_exit_race_preserves_real_outcome(
    running: _Run, monkeypatch: pytest.MonkeyPatch, code: int, status: str
) -> None:
    r = running
    response = r.http.post(r.path + "/stop", json=r.body)
    assert response.status_code == 200
    r.process.child.send_signal.assert_called_once_with(signal.SIGTERM)
    if code == 0:
        monkeypatch.setattr(model_jobs, "extract", _extract)
        for name in ("mod.dat", "mod.frd"):
            (r.process.input.parent / name).write_bytes(b"synthetic")
    final = r.finish(code)
    assert final["status"] == status and final["exit_code"] == code
    assert final["stop_requested_at"] == response.json()["stop_requested_at"]
    if code == 0:
        assert final["frequencies_hz"] == [10.0, 20.0]


@pytest.mark.parametrize("running", ["console", "hidden", "rejected"], indirect=True)
def test_windows_stop_only_targets_own_new_console_group(running: _Run) -> None:
    process = running.process
    flags = process.launch.call_args.kwargs["creationflags"]
    console = process.console
    supported = bool(console.GetConsoleCP.return_value)
    assert bool(running.read().get("can_stop")) is supported
    result = running.http.post(running.path + "/stop", json=running.body)
    process.child.send_signal.assert_not_called()
    process.child.terminate.assert_not_called()
    if not supported:
        assert flags == 0x08000000 and result.status_code == 409
        console.GenerateConsoleCtrlEvent.assert_not_called()
        return
    assert flags == 512 and result.status_code == 200
    console.GenerateConsoleCtrlEvent.assert_called_once_with(1, process.child.pid)
    assert result.json()["status"] == "running"
    expected = "canceled" if console.GenerateConsoleCtrlEvent.return_value else "failed"
    assert running.finish(0xC000013A)["status"] == expected


@pytest.mark.skipif(os.name != "posix", reason="仅在 POSIX 上验证真实子进程句柄")
def test_service_waits_for_its_own_posix_child(
    config: tuple[Path, Path, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    # 使用自行限时退出的 Python 子进程。只替换启动入口，走实际等待和信号投递。
    def start(args: list[str], **options: Any) -> subprocess.Popen[bytes]:
        assert args == [str(config[1]), "-i", "R05"]
        return subprocess.Popen(
            [
                sys.executable,
                "-I",
                "-S",
                "-c",
                "import time; print('synthetic stdout', flush=True); time.sleep(5)",
            ],
            **options,
        )

    monkeypatch.setattr(
        r05,
        "subprocess",
        SimpleNamespace(
            Popen=start, DEVNULL=subprocess.DEVNULL, STDOUT=subprocess.STDOUT
        ),
    )
    with test_tickets._client(*config) as http:
        url = test_tickets.URL
        job_id = http.post(url, json=test_tickets.POST).json()["job_id"]
        current = test_tickets._poll(http, job_id, "running")
        assert current["can_stop"] is True and current["can_read_live_log"] is True
        live = f"{url}/{job_id}/log/live/{current['run_id']}/latest"
        deadline = time.monotonic() + 4
        while not (lines := http.get(live).json()["lines"]):
            assert time.monotonic() < deadline
            time.sleep(0.01)
        assert lines[0]["text"] == "synthetic stdout"
        result = http.post(
            f"{url}/{job_id}/stop",
            headers={HEADER: "isolated"},
            json={key: current[key] for key in FIELDS},
        )
        assert result.status_code == 200, result.text
        final = test_tickets._poll(http, job_id, "canceled")
        assert final["pid"] == current["pid"]
        assert final["exit_code"] == TERMINATED
        assert final["stop_requested_at"] == result.json()["stop_requested_at"]
        assert http.get(live).status_code == 409
        assert http.get(f"{url}/{job_id}/log/pages/latest").json()["lines"] == lines
