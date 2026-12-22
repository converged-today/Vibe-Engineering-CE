"""第 07、09 章 AC-064。断线后只查看原请求，查询路径不需要启用助手。"""

import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from hashlib import sha256
from pathlib import Path
from threading import Event
from typing import Any

import pytest
from test_agent_api import SESSION, Workbench
from vibe_engineering.agent.journal import Journal

type Data = dict[str, Any]
URL = "/api/personal/agent/receipt"
REQUEST = "apply.modes:8"
QUERY = {"catalog": "A", "system": "ice", "request_id": REQUEST}


@pytest.fixture
def bench(tmp_path: Path) -> Workbench:
    return Workbench(tmp_path)


def _headers(bench: Workbench) -> dict[str, str]:
    response = bench.client.get(SESSION)
    assert response.headers["x-ve-assistant-receipts"] == "1"
    return {k: response.headers[k] for k in ("x-ve-workspace", "x-ve-project-id")}


def _inventory(root: Path) -> dict[Path, tuple[int, str]]:
    return {
        p: (p.stat().st_mtime_ns, sha256(p.read_bytes()).hexdigest())
        for p in root.rglob("*")
        if p.is_file()
    }


def _lookup(
    bench: Workbench,
    status: str,
    *,
    query: dict[str, str] = QUERY,
    result: Data | None = None,
) -> None:
    headers = _headers(bench)
    before = _inventory(bench.root)
    response = bench.client.get(URL, headers=headers, params=query)
    assert response.status_code == 200, response.text
    assert response.json() == {
        "project_id": headers["x-ve-project-id"],
        **query,
        "status": status,
        "receipt": result,
    }
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["x-ve-workspace"] == headers["x-ve-workspace"]
    assert _inventory(bench.root) == before


def test_receipt_after_lost_response_restart_disable_and_later_edit(
    bench: Workbench,
) -> None:
    cli = bench.connect("cli")
    grant = bench.grant(cli)
    _lookup(bench, "not_found")
    body = {**grant, "request_id": REQUEST}
    receipt = bench.post("apply", body)
    assert receipt["after"] == 8 and receipt["revision"] == 2
    assert receipt["version"] == 1 and receipt["applied_version"] == 2
    _lookup(bench, "applied", result=receipt)
    _lookup(bench, "not_found", query={**QUERY, "catalog": "B", "system": "edu"})
    bench.post("disable", cli)
    state = bench.snapshot()["state"]
    state["states"]["ice"]["nodes"][1]["rev"] = "V9"
    bench.save(state, 2)
    bench.start()
    _lookup(bench, "applied", result=receipt)
    assert bench.snapshot()["revision"] == 3


def test_old_receipt_survives_without_migration(bench: Workbench) -> None:
    grant = bench.grant(bench.connect("cli"))
    result = bench.post("apply", {**grant, "request_id": REQUEST})
    del result["applied_version"]
    with closing(sqlite3.connect(bench.home / "assistant.sqlite3")) as db, db:
        db.execute(
            "UPDATE calls SET result=? WHERE request=?", (json.dumps(result), REQUEST)
        )
    bench.start()
    _lookup(bench, "applied", result=result)


def test_lookup_and_retry_during_reservation(
    bench: Workbench, monkeypatch: pytest.MonkeyPatch
) -> None:
    grant = bench.grant(bench.connect("cli"))
    body = {**grant, "request_id": REQUEST}
    reserved, proceed = Event(), Event()
    reserve = Journal.reserve

    def hold(
        self: Journal, scope: str, request: str, fingerprint: str
    ) -> tuple[bool, Data | None]:
        result = reserve(self, scope, request, fingerprint)
        if request == REQUEST and result[0]:
            reserved.set()
            assert proceed.wait(10)
        return result

    monkeypatch.setattr(Journal, "reserve", hold)
    _lookup(bench, "not_found")
    with ThreadPoolExecutor(max_workers=2) as workers:
        first = workers.submit(bench.post, "apply", body)
        try:
            assert reserved.wait(5)
            _lookup(bench, "unknown")
            retry = workers.submit(bench.post, "apply", body)
        finally:
            proceed.set()
        result = first.result(timeout=5)
        assert result == retry.result(timeout=5)
    _lookup(bench, "applied", result=result)
    assert bench.snapshot()["revision"] == 2


def test_revoked_failed_or_unfinished_requests_are_never_reissued(
    bench: Workbench,
) -> None:
    grant = bench.grant(bench.connect("cli"))
    bench.post("revoke", grant)
    _lookup(bench, "not_found")
    bench.post("apply", {**grant, "request_id": REQUEST}, error=409)
    _lookup(bench, "unknown")
    bench.start()
    _lookup(bench, "unknown")
    assert bench.snapshot()["revision"] == 1


@pytest.mark.parametrize(
    "fault",
    [
        "no-journal",
        "reserved",
        "changed",
        "revision",
        "applied_version",
        "extra",
        "no-ask",
        "no-call",
        "corrupt",
    ],
)
def test_unverifiable_or_incomplete_results_remain_unknown(
    bench: Workbench, fault: str
) -> None:
    grant = bench.grant(bench.connect("cli"))
    receipt = bench.post("apply", {**grant, "request_id": REQUEST})
    path = bench.home / "assistant.sqlite3"
    if fault == "no-journal":
        path.rename(bench.home / "offline")
    elif fault == "corrupt":
        path.write_bytes(b"not sqlite")
    else:
        with closing(sqlite3.connect(path)) as db, db:
            if fault in ("no-ask", "no-call"):
                key = receipt["message_id"] if fault == "no-ask" else REQUEST
                db.execute("DELETE FROM calls WHERE request=?", (key,))
            else:
                if fault == "extra":
                    receipt["grant"] = "private"
                elif fault == "changed":
                    receipt["after"] = 9
                elif fault == "revision":
                    receipt["revision"] = 3
                elif fault == "applied_version":
                    receipt["applied_version"] = 5
                value = None if fault == "reserved" else json.dumps(receipt)
                db.execute(
                    "UPDATE calls SET result=? WHERE request=?", (value, REQUEST)
                )
    bench.start()
    _lookup(bench, "unknown")


def test_never_initializes_assistant_and_enforces_scope(bench: Workbench) -> None:
    bench.home.rename(bench.root / "away")
    bench.start()
    _lookup(bench, "unknown")
    headers = _headers(bench)
    for name in headers:
        for bad in ({name: headers[name]}, {**headers, name: "elsewhere"}):
            assert bench.client.get(URL, params=QUERY, headers=bad).status_code == 409
    for query in ({**QUERY, "system": "edu"}, {**QUERY, "catalog": "B"}):
        assert bench.client.get(URL, params=query, headers=headers).status_code == 409
    for invalid in (
        {"grant": "forbidden"},
        {"request_id": "a/b"},
        {"request_id": "x" * 129},
        {"catalog": ""},
    ):
        assert (
            bench.client.get(
                URL, params={**QUERY, **invalid}, headers=headers
            ).status_code
            == 422
        )
    assert (
        bench.client.get(
            URL + "?system=ice&system=edu&catalog=A&request_id=test", headers=headers
        ).status_code
        == 422
    )
    assert not bench.home.exists()


@pytest.mark.parametrize("assistant", [True, False])
def test_does_not_recover_interrupted_database(
    bench: Workbench, assistant: bool
) -> None:
    bench.post("list")
    headers = _headers(bench)
    journal = (
        bench.home / "assistant.sqlite3-journal"
        if assistant
        else bench.root / "engineering/data/project.sqlite-journal"
    )
    journal.write_bytes(b"interrupted")
    before = _inventory(bench.root)
    response = bench.client.get(URL, params=QUERY, headers=headers)
    assert response.status_code == (200 if assistant else 503)
    if assistant:
        assert response.json()["status"] == "unknown"
    assert before == _inventory(bench.root)
