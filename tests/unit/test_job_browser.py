"""AC-037/040/041/042。隔离的真实工程与暂停队列，不派发外部程序。"""

import json
import os
import re
import sqlite3
from collections.abc import Iterator
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from pathlib import Path
from typing import Any
from unittest.mock import patch
from uuid import uuid4

import pytest
import test_job_logs as logs
import test_mechanics_jobs as mechanical
import test_model_batches as batches
from fastapi import FastAPI
from fastapi.testclient import TestClient
from test_models import _rod
from vibe_engineering.api.job_browser import job_browser_router
from vibe_engineering.solver import jobs, mechanics_jobs, model_jobs, r05
from vibe_engineering.solver.job_catalog import Registration
from vibe_engineering.solver.scheduler import LocalScheduler
from vibe_engineering.workspace.job_origins import origin
from vibe_engineering.workspace.project import ProjectStore
from vibe_engineering.workspace.project_state import encode_state

type Row = dict[str, Any]
URL = "/api/personal/job-browser"


def _state() -> Row:
    return {
        "index": "a",
        "systems": [
            ["a", "A", "原系统", "1", "box"],
            ["b", "B", "同名分析", "2", "box"],
        ],
        "catalog": [["A", "项目甲"], ["B", "项目乙"]],
        "states": {
            s: {
                "nodes": [
                    {"id": "part", "type": "part", "rev": "V3-T1", "vtSnap": "snap"},
                    {
                        "id": "sim",
                        "type": "analysis",
                        "kind": "静力分析",
                        "rev": "V3-T1",
                        "vtSnap": "snap",
                        "parent": "part",
                        "input": "part",
                        "cases": [{"id": "x"}, {"id": "y", "externalCase": True}],
                        "externalSubmissions": [],
                    },
                ]
            }
            for s in ("a", "b")
        },
    }


class _Lab:
    def __init__(self, root: Path, scheduler: LocalScheduler):
        self.root = root
        self.scheduler = scheduler
        self.queue = model_jobs.ModelQueue(root, root / "missing", scheduler=scheduler)
        self.model = self.queue.freeze("rod.inp", _rod(2, 10000))
        self.state = _state()
        self.store = ProjectStore(root)
        self.revision = self.store.save(0, encode_state(self.state))
        project = self.store.snapshot()[2]
        assert project
        self.project = project
        self.workspace = sha256(
            os.fsencode(os.path.normcase(root.resolve()))
        ).hexdigest()
        self.http = self.client()

    def client(self) -> TestClient:
        app = FastAPI()
        app.include_router(job_browser_router(self.root, self.queue.solver))
        return TestClient(
            app,
            headers={"X-VE-Project-Id": self.project, "X-VE-Workspace": self.workspace},
        )

    def save(self) -> None:
        self.revision = self.store.save(
            self.revision, encode_state(self.state), project_id=self.project
        )

    def submit(
        self, system: str = "a", case: str = "x", *, wrong: bool = False
    ) -> model_jobs.ModelTicket:
        scope = {
            "project_id": self.project,
            "system_id": system,
            "object_id": "part",
            "analysis_id": "sim",
            "case_id": case,
            "revision": "V3-T1",
            "snapshot_id": "snap",
            "analysis": "static",
            "source_sha256": "3" * 64,
            "unit": "mm",
            "model_id": self.model.model_id,
            "input_sha256": self.model.input_sha256,
            "normalized_sha256": self.model.normalized_sha256,
        }
        nonce = str(uuid4())
        digest = sha256(
            json.dumps([nonce, scope], separators=(",", ":")).encode()
        ).hexdigest()
        req = "inp." + nonce + "." + digest
        row: Row = {"scope": scope, "request_id": req}
        if wrong:
            row["ticket_id"] = "ticket-" + "4" * 32
        self.state["states"][system]["nodes"][1]["externalSubmissions"].append(row)
        self.save()
        return self.queue.submit(self.model.model_id, req)

    def cancel(self, t: model_jobs.ModelTicket) -> None:
        self.queue.cancel(
            t.job_id,
            jobs.CancelRequest(
                ticket_id=t.ticket_id,
                request_id=t.request_id,
                input_sha256=t.input_sha256,
            ),
        )

    def get(self, **params: Any) -> Row:
        response = self.http.get(URL, params=params)
        assert response.status_code == 200, response.text
        page: Row = response.json()
        return page


@pytest.fixture
def browser(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[_Lab]:
    monkeypatch.setattr(r05, "check_solver", lambda _: None)
    scheduler = LocalScheduler(paused=True)
    with patch("subprocess.Popen", side_effect=AssertionError("禁止派发")) as launch:
        try:
            value = _Lab(tmp_path, scheduler)
            with value.http:
                yield value
        finally:
            scheduler.shutdown()
            launch.assert_not_called()


def test_paging_is_frozen_across_late_changes_and_replays(browser: _Lab) -> None:
    one = browser.submit()
    assert browser.queue.submit(one.model_id, one.request_id).job_id == one.job_id
    two = browser.submit()
    first = browser.get(system="a", limit=1)
    assert [i["ticket"]["job_id"] for i in first["items"]] == [two.job_id]
    assert first["cursor"]
    three = browser.submit()
    browser.cancel(one)
    params = {"system": "a", "limit": 1, "cursor": first["cursor"]}
    second = browser.get(**params)
    assert second == browser.get(**params)
    assert first == browser.get(system="a", limit=1, cursor=second["previous_cursor"])
    assert second["cursor"] is None and second["revision"] == first["revision"]
    assert second["items"][0]["ticket"]["job_id"] == one.job_id
    assert second["items"][0]["ticket"]["status"] == "queued"
    assert [r["ticket"]["job_id"] for r in browser.get(status="queued")["items"]] == [
        three.job_id,
        two.job_id,
    ]
    changes: list[Row] = [
        {"system": "b"},
        {"limit": 2},
        {"mode": "events"},
        {"status": "queued"},
    ]
    for change in changes:
        assert browser.http.get(URL, params=params | change).status_code == 409
    with browser.client() as reopened:
        assert reopened.get(URL, params=params).status_code == 409
        assert reopened.get(URL, params={"mode": "events"}).json() == browser.get(
            mode="events"
        )
    assert browser.scheduler.state().queued == 2


def test_timeline_keeps_only_proven_events_for_withdrawn_job(browser: _Lab) -> None:
    job = browser.submit()
    assert browser.queue.submit(job.model_id, job.request_id).job_id == job.job_id
    (submitted,) = browser.get(mode="timeline")["items"]
    assert submitted["event"]["kind"] == "job.submitted"
    assert submitted["event"]["at"] == job.submitted_at
    assert submitted["ticket"]["status"] == "queued"
    assert (
        submitted["ticket"]["started_at"] is submitted["ticket"]["finished_at"] is None
    )
    assert (
        not {"started_at", "finished_at"} & browser.get()["items"][0]["ticket"].keys()
    )
    assert not browser.get(mode="timeline", stage="terminal")["items"]
    browser.cancel(job)
    browser.cancel(job)
    canceled, original = browser.get(mode="timeline")["items"]
    assert original["event"] == submitted["event"]
    assert original["origin"] == canceled["origin"] == submitted["origin"]
    assert original["ticket"] == canceled["ticket"]
    ticket = canceled["ticket"]
    assert ticket["run_id"] is None and ticket["started_at"] is None
    assert ticket["finished_at"] == canceled["event"]["at"]
    assert canceled["event"]["kind"] == "job.canceled"
    (legacy,) = browser.get(mode="events")["items"]
    assert legacy["event"] == canceled["event"]
    assert not {"started_at", "finished_at"} & legacy["ticket"].keys()
    assert browser.scheduler.state().queued == 0


@pytest.mark.parametrize("status", ["completed", "failed", "incomplete", "canceled"])
def test_timeline_records_stop_request_and_actual_outcome_separately(
    browser: _Lab, status: str
) -> None:
    job = browser.submit()
    (initial,) = browser.get(mode="timeline")["items"]
    # 用票据原保存方法写入合成时间，覆盖同一时刻收到停止请求与正常完成。
    at = job.submitted_at
    running = job.model_copy(
        update={
            "status": "running",
            "run_id": "run-" + uuid4().hex,
            "started_at": at,
            "stop_requested_at": at,
        }
    )
    previous = browser.queue._save(running, job.model_dump_json().encode())
    pending = browser.get(mode="timeline")["items"]
    assert pending[-1]["event"] == initial["event"]
    assert not browser.get(mode="events")["items"]
    finished = running.model_copy(update={"status": status, "finished_at": at})
    browser.queue._save(finished, previous)
    rows = browser.get(mode="timeline", status=status)["items"]
    assert [row["event"]["kind"] for row in rows] == [
        "job." + status,
        "job.stop_requested",
        "job.started",
        "job.submitted",
    ]
    assert [r["event"] for r in rows[1:]] == [r["event"] for r in pending]
    assert len({r["event"]["id"] for r in rows}) == 4
    first = browser.get(mode="timeline", limit=2)
    second = browser.get(mode="timeline", limit=2, cursor=first["cursor"])
    assert first["items"] + second["items"] == rows
    assert second["cursor"] is None
    (legacy,) = browser.get(mode="events")["items"]
    assert rows[0]["event"] == legacy["event"]
    for row, stage in zip(
        rows, ("terminal", "stop_requested", "started", "submitted"), strict=True
    ):
        assert set(row) == {"source", "ticket", "origin", "event"}
        assert row["source"] == "inp" and row["origin"] == initial["origin"]
        assert row["ticket"] == legacy["ticket"] | {"started_at": at, "finished_at": at}
        assert set(row["event"]) == {"id", "kind", "at"}
        assert re.fullmatch("[0-9a-f]{64}", row["event"]["id"])
        assert row["event"]["at"] == at
        assert browser.get(mode="timeline", stage=stage)["items"] == [row]
    with browser.client() as reopened:
        assert reopened.get(URL + "?mode=timeline").json()["items"] == rows


def test_timeline_uses_original_times_and_never_infers_missing_evidence(
    browser: _Lab,
) -> None:
    job = browser.submit()
    stamp = datetime.fromisoformat(job.submitted_at)
    started = (
        (stamp + timedelta(seconds=1))
        .astimezone(timezone(timedelta(hours=8)))
        .isoformat()
    )
    legacy = job.model_copy(
        update={
            "status": "completed",
            "run_id": "run-" + uuid4().hex,
            "started_at": started,
        }
    )
    previous = browser.queue._save(legacy, job.model_dump_json().encode())
    rows = browser.get(mode="timeline")["items"]
    assert [row["event"]["kind"] for row in rows] == ["job.started", "job.submitted"]
    assert not browser.get(mode="timeline", stage="terminal")["items"]
    stopped = (stamp + timedelta(seconds=2)).isoformat()
    end = (stamp + timedelta(seconds=3)).isoformat()
    browser.queue._save(
        legacy.model_copy(update={"finished_at": end, "stop_requested_at": stopped}),
        previous,
    )
    assert [r["event"]["at"] for r in browser.get(mode="timeline")["items"]] == [
        end,
        stopped,
        started,
        legacy.submitted_at,
    ]


def test_unknown_with_host_error_time_does_not_imply_process_exit(
    browser: _Lab,
) -> None:
    job = browser.submit()
    unknown = job.model_copy(
        update={
            "status": "unknown",
            "run_id": "run-" + uuid4().hex,
            "finished_at": job.submitted_at,
        }
    )
    browser.queue._save(unknown, job.model_dump_json().encode())
    (only,) = browser.get(mode="timeline")["items"]
    assert only["event"]["kind"] == "job.submitted"
    assert only["ticket"]["finished_at"] is None
    assert only["ticket"]["status"] == "unknown"
    assert not browser.get(mode="events")["items"]


def test_missing_submission_time_never_borrows_query_time(browser: _Lab) -> None:
    job = browser.submit()
    # 保持摘要有效，确保读取时不会把模型创建用的默认时间当作历史证据。
    raw = job.model_dump_json(exclude={"submitted_at"}).encode()
    with sqlite3.connect(browser.queue.root / "models.sqlite3") as db:
        db.execute(
            "UPDATE tickets SET record=?,checksum=? WHERE job_id=?",
            (raw, sha256(raw).digest(), job.job_id),
        )
    for mode in ("timeline", "jobs"):
        assert browser.http.get(URL, params={"mode": mode}).status_code == 409


@pytest.mark.parametrize("stop", ["2020-01-01T00:00:00", "2000-01-01T00:00:00Z"])
def test_timeline_refuses_undated_or_reversed_stop(browser: _Lab, stop: str) -> None:
    job = browser.submit()
    broken = job.model_copy(
        update={
            "status": "running",
            "run_id": "run-" + uuid4().hex,
            "started_at": job.submitted_at,
            "stop_requested_at": stop,
        }
    )
    browser.queue._save(broken, job.model_dump_json().encode())
    assert browser.http.get(URL + "?mode=timeline").status_code == 409


def test_timeline_cursor_is_bound_to_phase_project_and_original_scope(
    browser: _Lab,
) -> None:
    first = browser.submit()
    second = browser.submit()
    browser.submit("a", "y")
    browser.submit("b")
    browser.queue.submit(browser.model.model_id, "unassigned")
    browser.state["index"] = "b"
    browser.save()
    query: Row = {
        "mode": "timeline",
        "stage": "submitted",
        "catalog": "A",
        "system": "a",
        "case_id": "x",
        "node": "sim",
        "limit": 1,
    }
    page = browser.get(**query)
    assert page["mode"] == "timeline" and page["project_id"] == browser.project
    assert page["items"][0]["ticket"]["job_id"] == second.job_id
    assert len(browser.get(mode="timeline")["items"]) == 4
    assert not browser.get(mode="timeline", catalog="B", system="a")["items"]
    browser.cancel(first)
    browser.submit()
    assert page["cursor"]
    params = query | {"cursor": page["cursor"]}
    frozen = browser.get(**params)
    assert frozen["revision"] == page["revision"] < browser.revision
    (item,) = frozen["items"]
    assert item["ticket"]["job_id"] == first.job_id
    assert item["ticket"]["status"] == "queued" and frozen["cursor"] is None
    assert browser.get(**query, cursor=frozen["previous_cursor"]) == page
    assert browser.get(**params) == frozen
    for change in ({"stage": "terminal"}, {"system": "b"}, {"limit": 2}):
        assert browser.http.get(URL, params=params | change).status_code == 409
    for key in ("X-VE-Project-Id", "X-VE-Workspace"):
        other = {key: str(uuid4())}
        assert browser.http.get(URL, headers=other, params=params).status_code == 409
    with browser.client() as reopened:
        assert reopened.get(URL, params=params).status_code == 409
    (terminal,) = browser.get(mode="timeline", stage="terminal")["items"]
    assert terminal["ticket"]["job_id"] == first.job_id
    assert terminal["origin"] == item["origin"]


def test_stage_filter_requires_timeline_and_one_known_stage(browser: _Lab) -> None:
    for query in (
        "stage=submitted",
        "mode=jobs&stage=started",
        "mode=events&stage=terminal",
        "mode=unassigned&stage=stop_requested",
        "mode=timeline&stage=completed",
        "mode=timeline&stage=started&stage=submitted",
    ):
        assert browser.http.get(URL + "?" + query).status_code == 422


def test_original_checkpoint_does_not_follow_active_system_or_design(
    browser: _Lab,
) -> None:
    t = browser.submit("a", "x")
    browser.submit("b", "x")
    browser.submit("a", "y")
    browser.cancel(t)
    browser.state["index"] = "b"
    browser.state["states"]["a"]["nodes"] = [
        {"id": "other", "type": "part", "rev": "V3-T2"}
    ]
    browser.save()
    before = browser.store.snapshot()
    assert browser.get(system="a", catalog="B")["items"] == []
    assert browser.get(catalog="A", case_id="y", mode="events")["items"] == []
    assert len(browser.get(catalog="B", system="b", case_id="x")["items"]) == 1
    (only,) = browser.get(
        catalog="A", system="a", node="sim", case_id="x", mode="events"
    )["items"]
    assert only["event"]["kind"] == "job.canceled"
    assert only["origin"] == {
        "catalog": "A",
        "system": "a",
        "node": "sim",
        "object_id": "part",
        "case_id": "x",
        "revision": "V3-T1",
        "snapshot_id": "snap",
        "checkpoint": 2,
    }
    assert only["ticket"]["ticket_id"] == t.ticket_id
    assert (
        not {"archive", "frequencies_hz", "max_displacement", "message"}
        & only["ticket"].keys()
    )
    assert browser.store.snapshot() == before


def test_missing_or_mismatched_identity_never_binds_an_unassigned_job(
    browser: _Lab,
) -> None:
    t = browser.submit(wrong=True)
    old = browser.queue.submit(browser.model.model_id, "legacy")
    browser.state["states"]["a"]["nodes"][1]["externalSubmissions"][0]["ticket_id"] = (
        t.ticket_id
    )
    browser.save()
    assert browser.get()["items"] == []
    items = browser.get(mode="unassigned")["items"]
    assert {r["ticket"]["job_id"] for r in items} == {t.job_id, old.job_id}
    assert all(r["origin"] is None for r in items)
    for query in (
        "?mode=unassigned&system=a",
        "?system=a&system=b",
        "?wrong=1",
        "?cursor=bad",
        "?limit=0",
    ):
        assert browser.http.get(URL + query).status_code == 422
    for header in ("X-VE-Workspace", "X-VE-Project-Id"):
        assert browser.http.get(URL, headers={header: str(uuid4())}).status_code == 409
        original = browser.http.headers.pop(header)
        assert browser.http.get(URL).status_code == 422
        browser.http.headers[header] = original
    with sqlite3.connect(browser.queue.root / "models.sqlite3") as db:
        db.execute("UPDATE tickets SET checksum=x'00'")
    assert browser.http.get(URL).status_code == 409


@pytest.mark.parametrize("kind", ["frequency", "contact", "statics", "joint"])
def test_step_reconstructs_original_request_with_canonical_units_and_case(
    kind: str,
) -> None:
    state = _state()
    mesh = "1" * 64
    settings = {"z": 3.0, "a": [0.000001, 1e-7]}
    node: Row = {
        "id": "piece",
        "type": "part",
        "rev": "V1",
        "meshCaseId": "c",
        "meshStrategyId": "s",
        "stepMesh": {
            "source": {"blob_sha256": "a" * 64},
            "selected": 0,
            "versions": [
                {
                    "mesh_id": mesh,
                    "mesh": {"blob_sha256": "b" * 64},
                    "topology": {"blob_sha256": "c" * 64},
                    "support": settings,
                    "preview": False,
                }
            ],
        },
    }
    for system in state["states"].values():
        system["nodes"].append(deepcopy(node))
    scope = {
        "workspace": "ws",
        "project": "p",
        "system": "a",
        "node": "piece",
        "rev": "V1",
        "caseId": "c",
        "strategyId": "s",
        "index": 0,
        "step": "a" * 64,
        "meshId": mesh,
        "mesh": "b" * 64,
        "topology": "c" * 64,
    }
    nonce = str(uuid4())
    model = "model-" + "a" * 32 if kind == "frequency" else kind + "-" + "a" * 64
    payload = [
        scope,
        kind,
        '{"support":{"a":[0.000001,1e-7],"z":3}}',
        model,
        "f" * 64,
        "d" * 64,
        nonce,
    ]
    digest = sha256(json.dumps(payload, separators=(",", ":")).encode()).hexdigest()
    t: Row = {
        "model_id": model,
        "input_sha256": "f" * 64,
        "request_id": "step." + nonce + "." + digest,
    }
    if kind == "frequency":
        t.update(analysis=kind, normalized_sha256="d" * 64)
    else:
        t.update(mesh_id=mesh, candidate_sha256="d" * 64)
    job = Registration("inp" if kind == "frequency" else kind, t, None)
    match = origin(state, "ws", "p", job)
    assert (
        match
        and match["catalog"] == "A"
        and match["strategy_id"] == "s"
        and match["case_id"] == "c"
    )
    assert origin(state, "not-ws", "p", job) is None
    assert origin(state, "ws", "not-p", job) is None
    state["states"]["a"]["nodes"][-1]["stepMesh"]["versions"][0]["support"][
        "a"
    ].reverse()
    assert origin(state, "ws", "p", job) is None


# 复用四套禁止外部进程的样件，确保首屏不取数值、重开不执行。
case = logs.case
config = logs.config


@pytest.fixture
def lab(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> mechanical._Lab:
    # 原力学样件针对超长路径；工程 SQLite 使用本机可打开的隔离目录。
    fixture = mechanical._Lab(tmp_path)
    monkeypatch.setattr(mechanics_jobs, "_adapter", mechanical._Synthetic)
    monkeypatch.setattr(r05, "check_solver", lambda solver: None)
    return fixture


def test_four_real_queues_only_project_original_ticket(case: logs._Case) -> None:
    t = case.submit()
    root = case.root.parent
    store = ProjectStore(root)
    store.save(0, encode_state(_state()))
    project = store.snapshot()[2]
    assert project
    with case.client() as client:
        workspace = client.get("/api/personal/session").headers["X-VE-Workspace"]
        headers = {"X-VE-Workspace": workspace, "X-VE-Project-Id": project}
        assert client.get(URL, headers=headers).json()["items"] == []
        response = client.get(URL + "?mode=unassigned", headers=headers)
        assert response.status_code == 200, response.text
        (item,) = response.json()["items"]
        assert item["origin"] is None
        assert item["ticket"]["job_id"] == t.job_id
        assert item["ticket"]["ticket_id"] == t.ticket_id
        assert item["ticket"]["run_id"] == t.run_id
        assert "results" not in item["ticket"]
        assert item["ticket"]["status"] == "completed"
        case.solve.assert_called_once()


bench = batches.bench


def test_batch_member_query_preserves_inactive_case_and_shared_plan(
    bench: batches.Bench,
) -> None:
    node = bench.system["nodes"][1]
    other = {k: deepcopy(node[k]) for k in ("externalMesh", "externalBinding")}
    other.update(externalCase=True, id="other", name="副工况", rev="V3")
    node["cases"] = [{"id": "default"}, other]
    bench.selection["targets"][0]["case_id"] = "other"
    bench.save()
    command = bench.confirm(bench.plan())
    result = bench.post("submit", command)

    def page(**filters: str) -> list[Row]:
        response = bench.client.get(
            URL,
            headers=bench.headers,
            params={"catalog": "p", "system": "s", **filters},
        )
        assert response.status_code == 200, response.text
        return list(response.json()["items"])

    assert {item["ticket"]["job_id"] for item in page()} == {
        j["job_id"] for j in result["jobs"]
    }
    (one,) = page(case_id="other")
    assert one["origin"]["node"] == node["id"]
    assert one["ticket"]["request_id"] == result["members"][0]["request_id"]
    assert page(case_id="default", node=node["id"]) == []
    assert bench.count() == 2
