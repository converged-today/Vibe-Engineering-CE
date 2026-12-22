"""第 08、09 章。合成工作台状态与真实事件事务，不启动求解或 CAD。"""

import json
import sqlite3
from contextlib import closing
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from vibe_engineering.api.app import create_app
from vibe_engineering.workspace.project import ProjectStore
from vibe_engineering.workspace.project_events import EventLog
from vibe_engineering.workspace.project_state import _canonical, encode_state

type Data = dict[str, Any]


def _state() -> Data:
    return {
        "nodes": [
            {"id": "engine", "type": "assembly", "rev": "V3"},
            {
                "id": "block",
                "parent": "engine",
                "type": "part",
                "name": "未公开零件",
                "rev": "V8",
            },
            {"id": "modal", "type": "analysis", "parent": "block"},
            {"id": "doc", "type": "doc"},
        ],
        "runs": [
            {"id": "private-run", "node": "modal", "accepted": False, "demo": True}
        ],
        "vt": {
            "parts": {
                "block": {
                    "adopted": "V8",
                    "active": "V8",
                    "entries": {
                        "V8": {"records": [{"id": "old", "rev": "V8"}]},
                        "V8-T3": {
                            "trial": "T3",
                            "records": [{"id": "private-snapshot", "rev": "V8-T3"}],
                        },
                    },
                }
            }
        },
    }


def _body(state: Data) -> Data:
    return {
        "index": "a",
        "catalog": [["p", "未公开"]],
        "systems": [["a", "p", "系统", "A", "blank"]],
        "states": {"a": state},
    }


def _promote(state: Data) -> None:
    p = state["vt"]["parts"]["block"]
    p["active"] = "V9"
    p["entries"]["V9"] = {
        "source": "private-snapshot",
        "records": [
            {"rev": "V9", "id": "new", "source": "private-snapshot", "origin": "V8-T3"}
        ],
    }
    state["runs"].append(
        {
            "id": "reference",
            "sourceRun": "private-run",
            "node": "modal",
            "accepted": True,
            "demo": True,
        }
    )


def _lock(state: Data) -> None:
    state["nodes"].append({"id": "locked", "type": "doc", "name": "未公开报告"})
    state["lib"] = {
        "docs": {
            "locked": {
                "kind": "md",
                "locked": True,
                "at": "2026-12-22T00:00:00Z",
                "body": "private-body",
                "evidence": {
                    "system": "a",
                    "document": {"id": "doc"},
                    "lockedAt": "2026-12-22T00:00:00Z",
                    "runs": [{"id": "private-run", "reason": "private-reason"}],
                },
            }
        }
    }


def test_http_query_promotion_instance_acceptance_and_report(tmp_path: Path) -> None:
    state = _state()
    path = "/api/personal/session"
    with TestClient(create_app(tmp_path), base_url="http://localhost") as client:
        start = client.put(
            path,
            headers={"Idempotency-Key": "baseline"},
            json={"expected_revision": 0, "state": _body(state)},
        )
        assert start.status_code == 200, start.text
        project = start.headers["X-VE-Project-Id"]

        def save(rev: int) -> None:
            headers = {
                "X-VE-Project-Id": project,
                "Idempotency-Key": "change-" + str(rev),
            }
            data = {"expected_revision": rev, "states": {"a": state}}
            for _ in range(2):
                response = client.patch(path, json=data, headers=headers)
                assert response.json() == {"revision": rev + 1}

        part = state["nodes"][1]
        part["assemblyPositions"] = [
            {"parent": "engine", "number": key, "snap": "old", "rev": "V8"}
            for key in ("01", "02")
        ]
        state["nodes"][0]["rev"] = "V4"
        state["vt"]["parts"]["block"]["active"] = "V8-T3"
        save(1)
        _promote(state)
        save(2)
        part["assemblyPositions"][1].update(rev="V9", snap="new")
        state["nodes"][0]["rev"] = "V5"
        save(3)
        state["runs"][0]["accepted"] = True
        _lock(state)
        save(4)
        state["jobs"] = [{"status": "done", "command": "private-command"}]
        state["log"] = ["private 升版、装配采用、锁定报告、采信"]
        save(5)
    with TestClient(create_app(tmp_path), base_url="http://localhost") as client:
        page = client.get("/api/personal/events?after=0&limit=5").json()
        assert (
            page["cursor"] == 5 and page["has_more"] and page["project_id"] == project
        )
        assert "private" not in str(page) and "未公开" not in str(page)
        changes = [event["domain_changes"] for event in page["events"]]
        assert changes[:2] == [[], []]
        assert all(event["kind"] == "session.saved" for event in page["events"])
        for items in changes:
            for item in items:
                assert item.pop("system_id") == "a"
                assert len(bytes.fromhex(item.pop("reference_sha256"))) == 32
        assert changes[2] == [
            {
                "kind": "design.promoted",
                "object_id": "block",
                "from_revision": "V8-T3",
                "to_revision": "V9",
            }
        ]
        assert changes[3] == [
            {
                "kind": "assembly.adopted",
                "object_id": "block",
                "from_revision": "V8",
                "to_revision": "V9",
                "position": "02",
            }
        ]
        assert changes[4] == [
            {"kind": "report.locked", "object_id": "locked", "source_id": "doc"},
            {"kind": "result.accepted", "object_id": "modal", "origin": "demo"},
        ]
        last = client.get("/api/personal/events?after=5").json()
        assert last["events"][0]["domain_changes"] == [] and last["cursor"] == 6
    with closing(sqlite3.connect(ProjectStore(tmp_path).files.database)) as db:
        for (raw,) in db.execute("SELECT changes FROM session_event"):
            assert "private" not in raw and "未公开" not in raw


@pytest.mark.parametrize(
    "mutation", ["valid", "other-project", "bad-run", "no-reason", "replaced-history"]
)
def test_external_decision_is_not_a_solver_completion(
    tmp_path: Path, mutation: str
) -> None:
    store = ProjectStore(tmp_path)
    state = _state()
    store.save(0, encode_state(_body(state)))
    project = store.snapshot()[2]
    scope = {
        "system_id": "a",
        "analysis_id": "modal",
        "project_id": project,
        "case_id": "case1",
    }
    if mutation == "other-project":
        scope["project_id"] = "foreign"
    ref = {
        "scope": scope,
        "request_id": "private-request",
        "job_id": "private-job",
        "ticket_id": "private-ticket",
        "run_id": "private-run",
    }
    anchor: Data = {
        "scope": scope,
        "request_id": "private-first",
        "decisions": [{"at": "previous"}],
    }
    state["nodes"][2]["externalSubmissions"] = [anchor, ref]
    store.save(1, encode_state(_body(state)))
    decision = {
        "proof": {**ref, "extraction_id": "private-extract"},
        "reviewed": ["private-run"],
        "reason": "private-reason",
    }
    if mutation == "bad-run":
        ref["run_id"] = "another"
    if mutation == "replaced-history":
        anchor["decisions"][0]["at"] = "changed"
    if mutation == "no-reason":
        decision["reason"] = ""
    anchor["decisions"].append(decision)
    store.save(2, encode_state(_body(state)))
    page = store.events(2, 1)
    events = page["events"]
    assert isinstance(events, list) and "private" not in str(events)
    changes = events[0]["domain_changes"]
    if mutation == "valid":
        assert [(c["kind"], c["origin"], c["object_id"]) for c in changes] == [
            ("result.accepted", "external", "modal")
        ]
    else:
        assert not changes


def test_legacy_events_no_backfill_and_failed_write_no_event(tmp_path: Path) -> None:
    state = _state()
    store = ProjectStore(tmp_path)
    store.save(0, encode_state(_body(state)))
    with store._open(write=True) as p:
        seq, revision, request, stamp, raw = p.db.execute(
            "SELECT seq,e.revision,request_id,created_at,changes FROM session_event e JOIN checkpoint c ON c.revision=e.revision"
        ).fetchone()
        old = json.loads(raw)
        del old["domain_changes"]
        changes = _canonical(old).decode()
        digest = EventLog(p.db, p.project_id)._digest(
            seq, revision, request, stamp, changes
        )
        p.db.execute("UPDATE session_event SET changes=?,digest=?", (changes, digest))
        p.db.execute(
            "CREATE TRIGGER broken AFTER INSERT ON session_event BEGIN SELECT RAISE(FAIL,'interrupt'); END"
        )
    _promote(state)
    with pytest.raises(sqlite3.Error):
        store.save(1, encode_state(_body(state)), "failed")
    events = store.events(0, 10)["events"]
    assert (
        isinstance(events, list)
        and len(events) == 1
        and not events[0]["domain_changes"]
    )
    assert store.receipt("failed") is None and store.snapshot()[0] == 1


def test_incomplete_or_unrelated_records_never_invent_actions(tmp_path: Path) -> None:
    store = ProjectStore(tmp_path)
    state = _state()
    store.save(0, encode_state(_body(state)))
    _promote(state)
    _lock(state)
    state["vt"]["parts"]["block"]["entries"]["V9"]["source"] = "unknown"
    state["lib"]["docs"]["locked"]["evidence"]["system"] = "other"
    state["runs"] = [
        None,
        {"id": "invalid", "accepted": True, "source": "demo", "node": []},
    ]
    state["nodes"][2]["externalSubmissions"] = [False, {"request_id": {}}]
    state["nodes"][1]["assemblyPositions"] = [
        {"number": "01", "rev": "V9", "snap": "wrong"}
    ]
    state["nodes"][0]["rev"] = "V4"
    store.save(1, encode_state(_body(state)))
    events = store.events(0, 2)["events"]
    assert isinstance(events, list) and all(
        not item["domain_changes"] for item in events
    )
