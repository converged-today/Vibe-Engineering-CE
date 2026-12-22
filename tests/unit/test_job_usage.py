"""AC-037/038 持续超量时只暂停新任务，实测与申请量分开。"""

import subprocess
import sys
import threading
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient
from vibe_engineering.api.app import create_app
from vibe_engineering.solver import job_usage, r05
from vibe_engineering.solver.scheduler import Resources


@pytest.mark.skipif(sys.platform != "darwin", reason="Darwin 受管句柄实测")
def test_sample_owned_process():
    values = []
    with subprocess.Popen(
        [
            sys.executable,
            "-I",
            "-c",
            "import sys;print('OK',flush=True);sys.stdin.read()",
        ],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
    ) as child:
        assert child.stdout.readline() == b"OK\n"
        with job_usage.observe(values.append):
            monitor = job_usage.Monitor()
            monitor.check(child)
            monitor.check(child)
            monitor.clear()
        child.stdin.close()
        child.wait(5)
    assert len(values) == 2 and values[1] is None
    assert values[0][0] > 0 and values[0][1] > 0


def test_pressure_expiry_and_partial_sum(monkeypatch):
    now = 0
    monkeypatch.setattr(job_usage, "monotonic", lambda: now)
    tracker = job_usage.Tracker()
    assert tracker.state() is None
    sample = (2**20, 2)
    assert not tracker.record("a", sample, 1)
    assert not tracker.record("b", sample, 1)
    assert not tracker.record("a", sample, 1)
    assert tracker.state().rss_mib == 2
    now = 2
    assert tracker.state().rss_mib is None
    assert not tracker.record("a", sample, 1)
    assert not tracker.record("b", sample, 1)
    now = 3
    assert not tracker.record("a", None, 1)
    assert tracker.state().peak_rss_mib == 2


def test_pressure_invalidates_old_window_and_only_holds_future_tasks(
    tmp_path, monkeypatch
):
    with patch.object(r05, "check_solver"):
        app = create_app(tmp_path / "work", solver=tmp_path / "unused")
    scheduler = app.state.scheduler
    scheduler.configure(memory_mib=1)
    sampled, release, next_job = (threading.Event() for _ in range(3))
    now = 0
    monkeypatch.setattr(job_usage, "monotonic", lambda: now)

    def sample():
        nonlocal now
        callback = job_usage._receiver.get()
        for timestamp in (0, 1, 2):
            now = timestamp
            callback((2**20 + 1, 3))
        sampled.set()
        release.wait(8)
        callback(None)

    url = "/api/personal/scheduler"
    with TestClient(app, base_url="http://localhost") as client:
        initial = client.get(url)
        headers = {"X-VE-Workspace": initial.headers["X-VE-Workspace"]}
        settings = {"max_running": 1, "paused": False, "token": initial.json()["token"]}
        try:
            for op in (sample, next_job.set):
                scheduler.submit(
                    op, abandon=lambda: None, resources=Resources(memory_mib=1)
                )
            assert sampled.wait(3)
            status = client.get(url).json()
            assert status["paused"] and status["running"] == 1 and status["queued"] == 1
            assert status["used_memory_mib"] == 1 and status["measurements"] == {
                "sampled": 1,
                "rss_mib": 2,
                "peak_rss_mib": 2,
                "threads": 3,
                "pressure": True,
            }
            release.set()
            assert client.patch(url, headers=headers, json=settings).status_code == 409
            assert not next_job.is_set()
            resumed = client.patch(
                url, headers=headers, json={**settings, "token": status["token"]}
            )
            assert (
                resumed.status_code == 200
                and not resumed.json()["measurements"]["pressure"]
            )
            assert next_job.wait(3)
        finally:
            release.set()
            scheduler.shutdown(wait=True)
