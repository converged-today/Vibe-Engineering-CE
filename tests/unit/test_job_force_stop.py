"""AC-040。真实队列路径和可控的进程桩，不启动求解器或向操作系统发信号。"""

import json
import signal
import time
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
import test_job_stop as stop
from test_model_paths import HEADER
from vibe_engineering.solver import job_stop, model_jobs

running = stop.running
config = stop.config
lab = stop.lab
pytestmark = pytest.mark.skipif(
    not hasattr(signal, "SIGKILL"), reason="只验证 POSIX 控制路径"
)


def _timeout(r: stop._Run, patch: pytest.MonkeyPatch) -> stop.Data:
    route = r.path + "/force-stop"
    now = [0.0]
    patch.setattr(
        job_stop,
        "time",
        SimpleNamespace(monotonic=lambda: now[0], sleep=time.sleep),
    )
    pending = r.http.post(r.path + "/stop", json=r.body).json()
    assert pending["stop_state"] == "waiting" and "force_token" not in pending
    cmd = {
        **r.body,
        "stop_requested_at": pending["stop_requested_at"],
        "force_token": "force-" + "0" * 32,
        "confirmed": True,
    }
    now[0] = job_stop.STOP_GRACE_SECONDS - 0.1
    assert r.http.post(route, json=cmd).status_code == 409
    assert r.read()["stop_state"] == "waiting"
    now[0] = job_stop.STOP_GRACE_SECONDS
    detail = r.read()
    assert detail["stop_state"] == "timeout"
    assert "force_token" not in json.dumps(r.http.get(r.path.rsplit("/", 1)[0]).json())
    r.process.child.kill.assert_not_called()
    # 将 MagicMock 延迟创建的成员显式存入实例，恢复时保留原夹具的零调用断言。
    r.process.child.kill = r.process.child.kill
    r.process.child.send_signal.assert_called_once_with(signal.SIGTERM)
    return cmd | {"force_token": detail["force_token"]}


def test_force_once_after_separate_confirmation_and_real_exit(
    running: stop._Run, monkeypatch: pytest.MonkeyPatch
) -> None:
    r = running
    cmd = _timeout(r, monkeypatch)
    route = r.path + "/force-stop"
    with r.client() as second:
        second.headers[HEADER] = r.http.headers[HEADER]
        assert "force_token" not in second.get(r.path).json()
        assert second.post(route, json=cmd).status_code == 409
    assert r.http.post(r.path + "/stop", json=r.body).json()["stop_state"] == "timeout"
    sent = Mock()
    with monkeypatch.context() as patch:
        patch.setattr(r.process.child, "kill", sent)
        with ThreadPoolExecutor(4) as pool:
            replies = list(pool.map(lambda _: r.http.post(route, json=cmd), range(4)))
        assert all(
            reply.status_code == 200 and reply.json() == r.read() for reply in replies
        )
        sent.assert_called_once_with()
        pending = r.read()
        assert pending["stop_state"] == "requested" and pending["force_requested_at"]
        assert "force_token" not in pending and pending["status"] == "running"
        assert r.http.get("/api/personal/scheduler").json()["running"] == 1
        final = r.finish(-signal.SIGKILL)
        assert final["status"] == "canceled" and final["exit_code"] == -signal.SIGKILL
        assert final["force_requested_at"] == pending["force_requested_at"]
        assert not {"force_token", "stop_state"} & final.keys()
        assert r.http.post(route, json=cmd).status_code == 409
        with r.client() as reopened:
            assert reopened.get(r.path).json() == final
        sent.assert_called_once_with()


@pytest.mark.parametrize("running", ["model"], indirect=True)
def test_recheck_input_identity_grant_and_control_before_kill(
    running: stop._Run, monkeypatch: pytest.MonkeyPatch
) -> None:
    r = running
    route = r.path + "/force-stop"
    cmd = _timeout(r, monkeypatch)
    for field in cmd:
        assert (
            r.http.post(
                route, json={k: v for k, v in cmd.items() if k != field}
            ).status_code
            == 422
        )
    for bad in (
        {"confirmed": False},
        {"confirmed": 1},
        {"confirmed": "yes"},
        {"pid": r.process.child.pid},
        {"force_token": "unknown"},
    ):
        assert r.http.post(route, json=cmd | bad).status_code == 422
    for key in (*stop.FIELDS, "stop_requested_at", "force_token"):
        value = cmd[key]
        wrong = value[:-1] + ("1" if value.endswith("0") else "0")
        assert r.http.post(route, json=cmd | {key: wrong}).status_code == 409
    assert r.http.post(route + "?force=true", json=cmd).status_code == 422
    header = r.http.headers.pop(HEADER)
    assert r.http.post(route, json=cmd).status_code == 422
    assert r.http.post(route, json=cmd, headers={HEADER: "other"}).status_code == 409
    r.http.headers[HEADER] = header
    for path in (
        r.folder / "run/started.json",
        r.folder / "source.inp",
        r.process.input,
    ):
        original = path.read_bytes()
        path.write_bytes(b"changed")
        try:
            assert r.http.post(route, json=cmd).status_code == 409
        finally:
            path.write_bytes(original)
    with monkeypatch.context() as patch:
        patch.setattr(model_jobs.ModelQueue, "_save", Mock(side_effect=OSError))
        assert r.http.post(route, json=cmd).status_code == 409
    with monkeypatch.context() as patch:
        patch.setattr(signal, "getsignal", lambda _: signal.SIG_IGN)
        assert r.read()["stop_state"] == "unsupported"
        assert r.http.post(route, json=cmd).status_code == 409
    assert not r.read().get("force_requested_at")
    r.process.child.kill.assert_not_called()
    assert r.finish(-signal.SIGKILL)["status"] == "failed"


@pytest.mark.parametrize("running", ["model"], indirect=True)
@pytest.mark.parametrize("failure", ["delivery", "exit", "late-term"])
def test_timeout_races_preserve_actual_exit_and_diagnostics(
    running: stop._Run, monkeypatch: pytest.MonkeyPatch, failure: str
) -> None:
    r = running
    cmd = _timeout(r, monkeypatch)
    code = (
        -signal.SIGKILL
        if failure == "delivery"
        else 17
        if failure == "exit"
        else -signal.SIGTERM
    )
    original = model_jobs.ModelQueue._save

    def save_then_exit(
        queue: model_jobs.ModelQueue, ticket: model_jobs.ModelTicket, previous: bytes
    ) -> bytes:
        result = original(queue, ticket, previous)
        if ticket.force_requested_at and failure == "exit":
            r.process.code = code
            r.process.release.set()
        return result

    sent = Mock(side_effect=OSError if failure == "delivery" else None)
    with monkeypatch.context() as patch:
        patch.setattr(r.process.child, "kill", sent)
        patch.setattr(model_jobs.ModelQueue, "_save", save_then_exit)
        result = r.http.post(r.path + "/force-stop", json=cmd)
        assert result.status_code == 200, result.text
        if failure == "delivery":
            assert "未能送达" in result.json()["message"]
        final = r.finish(code)
        assert final["status"] == ("canceled" if failure == "late-term" else "failed")
        assert sent.call_count == int(failure != "exit")


@pytest.mark.parametrize("running", ["console", "rejected"], indirect=True)
def test_unverified_platform_or_delivery_never_issues_force_grant(
    running: stop._Run,
) -> None:
    r = running
    pending = r.http.post(r.path + "/stop", json=r.body).json()
    assert pending["stop_state"] == "unsupported" and "force_token" not in pending
    assert (
        r.http.post(
            r.path + "/force-stop",
            json=r.body
            | {
                "stop_requested_at": pending["stop_requested_at"],
                "force_token": "force-" + "a" * 32,
                "confirmed": True,
            },
        ).status_code
        == 409
    )
    r.process.child.kill.assert_not_called()
