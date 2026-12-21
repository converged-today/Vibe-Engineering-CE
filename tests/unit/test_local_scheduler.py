"""第 05 章 AC-037、JOB-02。四条路由共用隔离工作区，禁止启动原生程序。"""

import json
import time
from collections.abc import Callable
from functools import partial
from pathlib import Path
from threading import Event
from unittest.mock import patch

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from test_contact import MID, _boxes, _params
from test_mechanics_jobs import _Lab, _Synthetic
from test_models import TET
from vibe_engineering.api.contact import contact_router
from vibe_engineering.api.mechanics import mechanics_router
from vibe_engineering.api.models import model_router
from vibe_engineering.api.tickets import ticket_router
from vibe_engineering.solver import (
    contact_geometry,
    contact_jobs,
    jobs,
    mechanics_jobs,
    model_jobs,
    model_run,
    r05,
)
from vibe_engineering.solver.contact import Conditions
from vibe_engineering.solver.scheduler import MAX_RUNNING, LocalScheduler


def _until(done: Callable[[], bool]) -> None:
    end = time.monotonic() + 5
    while not done():
        assert time.monotonic() < end
        time.sleep(0.005)


def test_workspaces_and_failed_claims_are_isolated() -> None:
    first = LocalScheduler(paused=True)
    second = LocalScheduler()
    started, finished = Event(), Event()
    dropped: list[str] = []

    def fail() -> None:
        raise RuntimeError("合成执行异常")

    try:
        first.submit(started.set, abandon=partial(dropped.append, "first"))
        second.submit(fail, abandon=partial(dropped.append, "failed"))
        second.submit(finished.set, abandon=partial(dropped.append, "second"))
        assert finished.wait(3)
        assert first.state().queued == 1 and not started.is_set()
        first.configure(paused=False)
        assert started.wait(3)
    finally:
        first.shutdown(wait=True)
        second.shutdown(wait=True)
    assert dropped == ["failed"]


def test_pause_and_lower_limit_leave_claimed_tasks_running() -> None:
    queue = LocalScheduler()
    starts = [Event() for _ in range(4)]
    release = [Event() for _ in starts]
    finished: list[int] = []
    dropped: list[int] = []

    def hold(i: int) -> None:
        starts[i].set()
        if release[i].wait(10):
            finished.append(i)

    try:
        for i in range(4):
            queue.submit(partial(hold, i), abandon=partial(dropped.append, i))
        assert starts[0].wait(3)
        assert queue.state().running == 1 and queue.state().queued == 3
        for limit in (0, -1, MAX_RUNNING + 1, True):
            with pytest.raises(ValueError):
                queue.configure(max_running=limit, paused=True)
        assert not queue.state().paused
        queue.configure(max_running=2)
        assert starts[1].wait(3)
        assert queue.configure(max_running=1).running == 2
        release[0].set()
        _until(lambda: queue.state().running == 1)
        assert not starts[2].is_set()
        queue.configure(paused=True)
        release[1].set()
        _until(lambda: queue.state().running == 0)
        assert queue.state().queued == 2
        queue.configure(paused=False)
        assert starts[2].wait(3)
        queue.shutdown()
        assert dropped == [3] and finished == [0, 1]
        assert queue.state().running == 1
        with pytest.raises(RuntimeError):
            queue.configure(paused=False)
    finally:
        for event in release:
            event.set()
        queue.shutdown(wait=True)
    assert finished == [0, 1, 2]


def test_four_routes_queue_once_and_reopen_without_dispatch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    lab = _Lab(tmp_path / "合成工作区")
    deck = tmp_path / "example.inp"
    deck.write_bytes(b"synthetic R05")
    monkeypatch.setattr(r05, "INPUTS", {r05.digest(deck)})
    monkeypatch.setattr(r05, "check_solver", lambda solver: None)
    monkeypatch.setattr(mechanics_jobs, "_adapter", _Synthetic)
    assembly = lab.freeze()
    mesh, topology = _boxes()
    raw = json.dumps(topology).encode()
    stack = contact_geometry.inspect(MID, mesh, raw)
    monkeypatch.setattr(contact_jobs, "read_stack", lambda *_: (stack, mesh, raw))
    contact = contact_jobs.ContactQueue(lab.root, lab.solver).freeze(
        Conditions.model_validate(_params(stack.candidate.model_dump()))
    )
    model = model_jobs.ModelQueue(lab.root, lab.solver).freeze("四面体.inp", TET)
    routes = [
        "/jobs",
        f"/models/{model.model_id}/jobs",
        f"/contact/models/{contact.model_id}/jobs",
        f"/assembly/models/{assembly}/jobs",
    ]
    detail_paths = ["/jobs", "/model-jobs", "/contact/jobs", "/assembly/jobs"]
    workspace_header = {"X-VE-Workspace": "isolated"}

    def cancel_path(path: str, item: dict[str, str]) -> str:
        return "/api/personal" + path + "/" + item["job_id"] + "/cancel"

    def identity(item: dict[str, str]) -> dict[str, str]:
        return {key: item[key] for key in ("ticket_id", "request_id", "input_sha256")}

    def client(service: LocalScheduler) -> TestClient:
        app = FastAPI()
        app.include_router(ticket_router(lab.root, lab.solver, deck, scheduler=service))
        app.include_router(model_router(lab.root, lab.solver, scheduler=service))
        app.include_router(contact_router(lab.root, lab.solver, scheduler=service))
        app.include_router(
            mechanics_router(lab.root, lab.solver, "assembly", scheduler=service)
        )
        return TestClient(app)

    service = LocalScheduler(paused=True)
    calls: list[str] = []

    def fake(tag: str) -> Callable[..., int]:
        def execute(*args: object) -> int:
            calls.append(tag)
            raise OSError("合成派发失败")

        return execute

    monkeypatch.setattr(r05, "solve", fake("deck"))
    monkeypatch.setattr(model_jobs, "solve", fake("model"))
    monkeypatch.setattr(model_run, "solve", fake("mesh"))
    with (
        client(service) as http,
        patch.object(jobs._worker, "submit", side_effect=AssertionError),
    ):

        def send(path: str, request: str) -> dict[str, str]:
            result = http.post("/api/personal" + path, json={"request_id": request})
            assert result.status_code == 200, result.text
            data: dict[str, str] = result.json()
            return data

        try:
            first = [send(path, "one") for path in routes]
            assert all(t["status"] == "queued" for t in first)
            assert [send(path, "one") for path in routes] == first
            assert service.state().queued == 4 and not calls
            service.configure(paused=False)
            _until(lambda: not service.state().queued and not service.state().running)
            assert calls == ["deck", "model", "mesh", "mesh"]
            service.configure(paused=True)
            second = [send(path, "two") for path in routes]
            assert all(
                t["previous_job_id"] == prior["job_id"]
                for t, prior in zip(second, first, strict=True)
            )
            third = [send(path, "stop") for path in routes]
            assert service.state().queued == 8
            for path, item in zip(detail_paths, third, strict=True):
                url = cancel_path(path, item)
                body = identity(item)
                assert http.post(url, json=body).status_code == 422
                mismatch = body | {"request_id": "other"}
                assert (
                    http.post(url, headers=workspace_header, json=mismatch).status_code
                    == 409
                )
                canceled = http.post(url, headers=workspace_header, json=body)
                assert canceled.status_code == 200, canceled.text
                result = canceled.json()
                assert result["status"] == "canceled" and result["run_id"] is None
                assert (
                    result["ticket_id"] == item["ticket_id"] and result["finished_at"]
                )
                assert http.get(url.removesuffix("/cancel")).json() == result
                assert (
                    http.post(url, headers=workspace_header, json=body).json() == result
                )
            assert service.state().queued == 4 and len(calls) == 4
        finally:
            service.shutdown(wait=True)
        reopened = LocalScheduler()
        try:
            with client(reopened) as other:
                for path, original in zip(routes, second, strict=True):
                    result = other.post(
                        "/api/personal" + path, json={"request_id": "two"}
                    )
                    assert result.status_code == 200
                    replay = result.json()
                    assert (
                        replay["status"] == "unknown"
                        and replay["ticket_id"] == original["ticket_id"]
                    )
                for path, original in zip(detail_paths, second, strict=True):
                    response = other.post(
                        cancel_path(path, original),
                        headers=workspace_header,
                        json=identity(original),
                    )
                    assert (
                        response.status_code == 409
                        and "待核实" in response.json()["detail"]
                    )
                for path, detail, original in zip(
                    routes, detail_paths, third, strict=True
                ):
                    replay = other.post(
                        "/api/personal" + path, json={"request_id": "stop"}
                    ).json()
                    assert (
                        replay["status"] == "canceled"
                        and replay["ticket_id"] == original["ticket_id"]
                    )
                    assert (
                        other.post(
                            cancel_path(detail, original),
                            headers=workspace_header,
                            json=identity(original),
                        ).json()
                        == replay
                    )
                assert reopened.state().running == reopened.state().queued == 0
        finally:
            reopened.shutdown(wait=True)
        assert len(calls) == 4
