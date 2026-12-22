"""第 05/08/09 章。临时工程、暂停队列和合成票据。绝不启动外部执行器。"""

from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from typing import Any
from uuid import uuid4

import pytest
import test_job_browser as jobs
from fastapi import FastAPI
from fastapi.testclient import TestClient
from vibe_engineering.api.personal import personal_router
from vibe_engineering.api.project_events import project_events_router
from vibe_engineering.solver import mesh_plans
from vibe_engineering.solver.model_extraction import Extraction

browser = jobs.browser
URL = "/api/personal/project-events"
SYNC = URL + "/sync"
type Row = dict[str, Any]


def client(lab: jobs._Lab, *, solver: bool = True) -> TestClient:
    app = FastAPI()
    app.include_router(
        project_events_router(lab.root, solver=lab.queue.solver if solver else None)
    )
    app.include_router(personal_router(lab.root))
    return TestClient(
        app, headers={"X-VE-Project-Id": lab.project, "X-VE-Workspace": lab.workspace}
    )


@pytest.fixture
def http(browser: jobs._Lab) -> Iterator[TestClient]:
    with client(browser) as http:
        yield http


def command(revision: int) -> Row:
    return {"command": "project.events.sync", "expected_revision": revision}


def key(name: str) -> dict[str, str]:
    return {"Idempotency-Key": name}


def register(http: TestClient, name: str, revision: int) -> Row:
    response = http.post(SYNC, headers=key(name), json=command(revision))
    assert response.status_code == 200, response.text
    result: Row = response.json()
    return result


def get(http: TestClient, **params: Any) -> Row:
    response = http.get(URL, params=params)
    assert response.status_code == 200, response.text
    result: Row = response.json()
    return result


def test_validation_and_queries_are_read_only_and_reject_wrong_scope(
    browser: jobs._Lab, http: TestClient
) -> None:
    path = browser.store.files.database
    before = path.read_bytes()
    page = get(http)
    assert page["head"] == page["session_cursor"] == 1
    assert page["events"][0]["kind"] == "session.saved"
    assert (
        http.post(URL + "/validate", headers=key("one"), json=command(1)).json()[
            "evidence_count"
        ]
        == 0
    )
    for bad in (
        {},
        command(0),
        command(True),
        command(1) | {"events": []},
        command(1) | {"command": "job.submit"},
    ):
        assert http.post(SYNC, headers=key("one"), json=bad).status_code == 422
    assert http.post(SYNC, json=command(1)).status_code == 422
    assert (
        http.post(
            SYNC,
            headers=key("x") | {"Content-Type": "application/json"},
            content=b'{"command":"project.events.sync","expected_revision":1,"expected_revision":1}',
        ).status_code
        == 422
    )
    for h in ("X-VE-Workspace", "X-VE-Project-Id"):
        wrong = {h: str(uuid4())}
        assert http.get(URL, headers=wrong).status_code == 409
        assert (
            http.post(SYNC, headers=key("one") | wrong, json=command(1)).status_code
            == 409
        )
        previous = http.headers.pop(h)
        assert http.get(URL).status_code == 422
        http.headers[h] = previous
    assert http.get(URL + "?limit=1&limit=2").status_code == 422
    assert http.get(URL + "?after=2").json()["detail"]["code"] == "RESYNC_REQUIRED"
    assert http.get(URL + "?after=1&anchor=" + "e" * 64).status_code == 409
    assert http.post(SYNC, headers=key("one"), json=command(2)).status_code == 409
    assert path.read_bytes() == before


def test_restart_idempotency_and_interleaved_session_sequences(
    browser: jobs._Lab, http: TestClient
) -> None:
    job = browser.submit()
    browser.queue.submit(browser.model.model_id, "no_project")
    page = get(http)
    assert page["cursor"] == 2
    with ThreadPoolExecutor(max_workers=3) as pool:
        results = list(pool.map(lambda _: register(http, "same", 2), range(3)))
    assert results[0] == results[1] == results[2]
    assert results[0]["added"] == 1
    assert results[0]["seq"] == 4
    browser.cancel(job)
    browser.state["index"] = "b"
    browser.save()
    assert register(http, "same", 2) == results[0]
    assert register(http, "second", 3)["added"] == 1
    assert (
        http.post(SYNC, headers=key("same"), json=command(3)).json()["detail"]["code"]
        == "REQUEST_ID_REUSED"
    )
    assert (
        http.post(SYNC, headers=key(job.request_id), json=command(3)).status_code == 409
    )
    state = {"expected_revision": 3, "state": browser.state}
    assert (
        http.put("/api/personal/session", headers=key("same"), json=state).status_code
        == 409
    )
    assert (
        http.put("/api/personal/session", headers=key("save"), json=state).status_code
        == 200
    )
    assert http.post(SYNC, headers=key("save"), json=command(4)).status_code == 409
    with client(browser, solver=False) as reopened:
        assert register(reopened, "same", 2) == results[0]
        latest = get(reopened)
        assert latest["session_cursor"] == 4 and latest["head"] == 8
        assert [e["kind"] for e in latest["events"]] == [
            "session.saved",
            "session.saved",
            "job.submitted",
            "project.synced",
            "session.saved",
            "job.canceled",
            "project.synced",
            "session.saved",
        ]
        received = []
        while page["cursor"] < latest["head"]:
            page = get(reopened, after=page["cursor"], anchor=page["anchor"], limit=2)
            received += page["events"]
        assert received == latest["events"][2:]
        skipped = get(reopened, topic="mesh", after=2, limit=2)
        assert (
            skipped["events"] == [] and skipped["cursor"] == 4 and skipped["has_more"]
        )
        assert [e["seq"] for e in get(reopened, topic="session")["events"]] == [
            1,
            2,
            5,
            8,
        ]
        events = get(reopened, topic="job")["events"]
        assert all(
            e["checkpoint"] == 2
            and e["system_id"] == "a"
            and e["ticket_id"] == job.ticket_id
            for e in events
        )
    assert browser.scheduler.state().queued == 1


def test_reextract_does_not_duplicate_or_rewrite_original_terminal(
    browser: jobs._Lab, http: TestClient
) -> None:
    job = browser.submit()
    base = datetime.fromisoformat(job.submitted_at)

    def at(seconds: int) -> str:
        return (base + timedelta(seconds=seconds)).isoformat()

    first = Extraction(
        extraction_id="extract-" + uuid4().hex,
        previous_extraction_id=None,
        started_at=at(4),
        finished_at=at(5),
        status="incomplete",
        message="PRIVATE",
    )
    partial = job.model_copy(
        update={
            "status": "incomplete",
            "run_id": "run-" + uuid4().hex,
            "started_at": at(1),
            "stop_requested_at": at(2),
            "finished_at": at(6),
            "extractions": [first],
            "extraction_id": first.extraction_id,
        }
    )
    old = browser.queue._save(partial, job.model_dump_json().encode())
    assert register(http, "partial", 2)["added"] == 5
    second = Extraction(
        extraction_id="extract-" + uuid4().hex,
        previous_extraction_id=first.extraction_id,
        started_at=at(7),
        finished_at=at(8),
        status="completed",
        message="PRIVATE",
    )
    browser.queue._save(
        partial.model_copy(
            update={
                "status": "completed",
                "extractions": [first, second],
                "extraction_id": second.extraction_id,
            }
        ),
        old,
    )
    assert register(http, "complete", 2)["added"] == 1
    assert register(http, "again", 2)["added"] == 0
    events = get(http, topic="job")["events"]
    assert [e["kind"] for e in events] == [
        "job.submitted",
        "job.started",
        "job.stop_requested",
        "job.incomplete",
    ]
    assert events[0]["run_id"] is None
    assert [e["at"] for e in events] == [at(i) for i in (0, 1, 2, 6)]
    attempts = get(http, topic="result")["events"]
    assert [e["extraction_id"] for e in attempts] == [
        first.extraction_id,
        second.extraction_id,
    ]
    assert all(e["run_id"] == partial.run_id for e in attempts)
    assert "PRIVATE" not in http.get(URL).text


def test_mesh_plans_only_project_actual_phases_and_multi_target_identity(
    browser: jobs._Lab, http: TestClient
) -> None:
    spec = mesh_plans.Spec(
        project_id=browser.project,
        catalog="A",
        revision=1,
        system_id="a",
        node_id="part",
        source_revision="V3-T1",
        source_sha256="f" * 64,
        source_mesh_id="b" * 64,
        scope_sha256="a" * 64,
        plan_id=str(uuid4()),
        targets=[
            mesh_plans.Requirement(
                target="frequency", size_mm=1.0, order=1, fineness=1
            ),
            mesh_plans.Requirement(target="static", size_mm=2.0, order=1, fineness=1),
        ],
    )
    rows = [
        mesh_plans.Attempt(mesh_id=k, request_id=spec.plan_id, checkpoint=1)
        for k in spec.groups
    ]
    plan = mesh_plans.Plan(spec=spec, attempts=rows)
    with mesh_plans.store(browser.root, write=True) as db:
        mesh_plans.save(db, plan)
        other = spec.model_copy(
            update={"project_id": str(uuid4()), "plan_id": str(uuid4())}
        )
        mesh_plans.save(db, plan.model_copy(update={"spec": other}))
    assert register(http, "mesh", 1)["added"] == 2
    rows[0].status = "completed"
    rows[0].started_at = rows[0].finished_at = rows[0].submitted_at
    with mesh_plans.store(browser.root, write=True) as db:
        mesh_plans.save(db, plan)
    assert register(http, "done", 1)["added"] == 2
    events = get(http, topic="mesh")["events"]
    assert [e["kind"] for e in events] == [
        "mesh.queued",
        "mesh.queued",
        "mesh.started",
        "mesh.prepared",
    ]
    assert events[-1]["mesh_id"] == rows[0].mesh_id
    assert {e["plan_id"] for e in events} == {spec.plan_id}
    assert not get(http, topic="job")["events"]


def test_rollback_and_damaged_evidence_do_not_advance_cursor(
    browser: jobs._Lab, http: TestClient
) -> None:
    job = browser.submit()
    register(http, "first", 2)
    before = get(http)
    browser.cancel(job)
    with browser.store._open(write=True) as p:
        p.db.execute(
            "CREATE TRIGGER reject AFTER INSERT ON activity WHEN NEW.request_id='interrupt' BEGIN SELECT RAISE(FAIL,'interrupt'); END"
        )
    assert http.post(SYNC, headers=key("interrupt"), json=command(2)).status_code == 503
    assert get(http) == before
    with browser.store._open(write=True) as p:
        p.db.execute("UPDATE activity SET content='{}' WHERE seq=3")
    assert http.get(URL).status_code == 503
    assert browser.store.snapshot()[0] == 2
    assert not browser.store.recovery()["damaged"]
