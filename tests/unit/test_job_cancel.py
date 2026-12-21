"""第 05 章，AC-037。排队撤销和领取互斥，所有执行入口均为合成桩。"""

import json
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Event
from unittest.mock import Mock, patch

import pytest
from fastapi.testclient import TestClient
from vibe_engineering.api import app
from vibe_engineering.solver import jobs, r05
from vibe_engineering.solver.scheduler import LocalScheduler

JOBS = "/api/personal/jobs"
REQUEST = {"request_id": "cancel-test"}


@pytest.fixture
def paused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Iterator[tuple[TestClient, LocalScheduler, Mock]]:
    source = tmp_path / "synthetic.inp"
    source.write_bytes(b"R05 synthetic")
    monkeypatch.setattr(r05, "INPUTS", {r05.digest(source)})
    monkeypatch.setattr(r05, "check_solver", lambda solver: None)
    service = LocalScheduler(paused=True)
    monkeypatch.setattr(app, "LocalScheduler", lambda: service)
    api = app.create_app(
        tmp_path / "workspace", solver=tmp_path / "no-solver", deck=source
    )
    with (
        patch.object(r05, "solve", side_effect=OSError("stub")) as solve,
        TestClient(api, base_url="http://localhost") as http,
    ):
        http.headers["X-VE-Workspace"] = http.get(JOBS).headers["X-VE-Workspace"]
        try:
            yield http, service, solve
        finally:
            service.shutdown(wait=True)


def _queue(http: TestClient) -> tuple[str, dict[str, str]]:
    result = http.post(JOBS, json=REQUEST)
    assert result.status_code == 200
    ticket = result.json()
    assert ticket["status"] == "queued"
    return JOBS + "/" + ticket["job_id"] + "/cancel", {
        k: ticket[k] for k in ("ticket_id", "request_id", "input_sha256")
    }


def test_cancel_validates_body_and_workspace_before_withdrawal(
    paused: tuple[TestClient, LocalScheduler, Mock],
) -> None:
    http, scheduler, solve = paused
    url, body = _queue(http)
    wrong = {"X-VE-Workspace": "other"}
    assert http.post(url, headers=wrong, json=body).status_code == 409
    assert http.post(url + "?force=1", json=body).status_code == 422
    assert (
        http.post(JOBS + "/job-" + "0" * 32 + "/cancel", json=body).status_code == 404
    )
    for invalid in (
        list(body.items()),
        [body],
        body | {"request_id": [REQUEST]},
        body | {"force": True},
        body | {"request_id": False},
    ):
        assert http.post(url, json=invalid).status_code == 422
    duplicate = json.dumps(body)[:-1] + ',"request_id":"cancel-test"}'
    assert (
        http.post(
            url, content=duplicate, headers={"Content-Type": "application/json"}
        ).status_code
        == 422
    )
    for replacement in (
        {"ticket_id": "ticket-" + "0" * 32},
        {"input_sha256": "0" * 64},
        {"request_id": "other"},
    ):
        assert http.post(url, json=body | replacement).status_code == 409
    assert scheduler.state().queued == 1
    with ThreadPoolExecutor(4) as pool:
        results = list(pool.map(lambda _: http.post(url, json=body), range(4)))
    assert all(r.status_code == 200 and r.json() == results[0].json() for r in results)
    assert results[0].json()["status"] == "canceled"
    assert scheduler.configure(paused=False).queued == 0
    assert http.post(JOBS, json=REQUEST).json() == results[0].json()
    solve.assert_not_called()


def test_persistence_failure_leaves_unknown_and_never_requeues(
    paused: tuple[TestClient, LocalScheduler, Mock],
) -> None:
    http, scheduler, solve = paused
    url, body = _queue(http)
    with patch.object(jobs.Queue, "_save", side_effect=OSError("write failed")):
        assert http.post(url, json=body).status_code == 409
    assert scheduler.configure(paused=False).queued == 0
    replay = http.post(JOBS, json=REQUEST).json()
    assert replay["status"] == "unknown" and replay["ticket_id"] == body["ticket_id"]
    assert http.post(url, json=body).status_code == 409
    solve.assert_not_called()


def test_claim_before_start_refuses_cancel_while_ticket_still_queued(
    paused: tuple[TestClient, LocalScheduler, Mock],
) -> None:
    http, scheduler, solve = paused
    claimed = Event()
    release = Event()

    def hold(*args: object) -> int:
        claimed.set()
        release.wait(5)
        raise OSError("synthetic")

    solve.side_effect = hold
    url, body = _queue(http)
    scheduler.configure(paused=False)
    try:
        assert claimed.wait(3)
        assert http.get(url.removesuffix("/cancel")).json()["status"] == "queued"
        result = http.post(url, json=body)
        assert result.status_code == 409 and "已领取" in result.json()["detail"]
    finally:
        release.set()
        scheduler.shutdown(wait=True)
    assert http.post(JOBS, json=REQUEST).json()["status"] == "failed"
    solve.assert_called_once()
