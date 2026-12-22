"""第 05 章 AC-037/039/041/043。真实冻结和调度存储，隔离暂停的合成队列。"""

from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from pathlib import Path
from typing import Any
from unittest.mock import patch
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from test_device_restore_b12_binding import _DIGEST, _RAW_MESH, _binding, _report
from vibe_engineering.api.app import create_app
from vibe_engineering.solver import external_binding, external_mesh, model_jobs, r05
from vibe_engineering.solver.model_scope import Scope
from vibe_engineering.workspace.portable import BlobStore

type Data = dict[str, Any]
URL = "/api/personal/model-batches/"
SESSION = "/api/personal/session"
SCHED = "/api/personal/scheduler"


class Bench:
    def __init__(self, root: Path, client: TestClient):
        self.client = client
        self.root = root
        self.queue = model_jobs.ModelQueue(root, root / "absent")
        self.store = BlobStore(root)
        with self.store.staging() as stage:
            (stage / _DIGEST).write_bytes(_RAW_MESH)
            self.store.publish(stage, {_DIGEST: len(_RAW_MESH)})
        nodes: list[Data] = [{"id": "part", "type": "part", "rev": "V3", "parent": ""}]
        edges = []
        mesh = external_mesh._read(_RAW_MESH, 10)[2]
        targets = []
        for i, (kind, analysis) in enumerate(
            (("静力分析", "static"), ("模态分析", "frequency"))
        ):
            binding = _binding(analysis)
            content = external_binding._deck(binding, mesh, _DIGEST, "cm")
            model = self.queue.freeze(binding["model"]["name"], content)
            binding["model"] = model.model_dump()
            aid = "analysis" + str(i)
            nodes.append(
                {
                    "id": aid,
                    "kind": kind,
                    "type": "analysis",
                    "name": kind,
                    "input": "part",
                    "parent": "part",
                    "rev": "V3",
                    "solver": "CalculiX",
                    "externalMesh": _report(),
                    "externalBinding": binding,
                }
            )
            edges.append({"kind": "data", "a": "part", "b": aid, "label": "几何输入"})
            targets.append({"analysis_id": aid, "case_id": "default"})
        self.system: Data = {
            "nodes": nodes,
            "edges": edges,
            "runs": [],
            "jobs": [],
            "active": "flow:",
            "tabs": [{"k": "flow", "key": "flow:"}],
        }
        self.state: Data = {
            "index": "s",
            "catalog": [["p", "本机", "user"]],
            "systems": [["s", "p", "自建", "C-01", "part", 1, "user"]],
            "states": {"s": self.system},
        }
        self.revision = 0
        self.save()
        self.selection: Data = {
            "batch_id": str(uuid4()),
            "system_id": "s",
            "targets": targets,
        }
        token = client.get(SCHED).json()["token"]
        assert (
            client.patch(
                SCHED,
                headers=self.headers,
                json={"token": token, "max_running": 1, "paused": True},
            ).status_code
            == 200
        )

    def save(self) -> None:
        response = self.client.put(
            SESSION, json={"expected_revision": self.revision, "state": self.state}
        )
        assert response.status_code == 200, response.text
        self.revision += 1
        saved = self.client.get(SESSION)
        self.headers = {
            k: saved.headers[k] for k in ("x-ve-workspace", "x-ve-project-id")
        }

    def post(self, op: str, params: Data, status: int = 200) -> Data:
        res = self.client.post(URL + op, headers=self.headers, json=params)
        assert res.status_code == status, res.text[:300]
        return dict(res.json())

    def plan(self, status: int = 200) -> Data:
        return self.post("plan", {**self.selection, "revision": self.revision}, status)

    def confirm(self, plan: Data) -> Data:
        for m in plan["members"]:
            node = next(
                n for n in self.system["nodes"] if n["id"] == m["scope"]["analysis_id"]
            )
            rows = node.setdefault("externalSubmissions", [])
            record = {k: m[k] for k in ("request_id", "scope")}
            owner = node if m["scope"]["case_id"] == "default" else node["cases"][1]
            if not rows:
                record["archive"] = deepcopy(
                    {
                        "name": owner["externalMesh"]["name"],
                        "binding": owner["externalBinding"],
                        "source": owner["externalMesh"]["source"],
                    }
                )
            rows.append(record)
        self.save()
        return {
            **self.selection,
            "revision": self.revision,
            "confirmed": True,
            "plan_sha256": plan["plan_sha256"],
        }

    def count(self) -> int:
        with self.queue._db() as db:
            return int(db.execute("SELECT count(*) FROM tickets").fetchone()[0])


@pytest.fixture
def bench(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Bench]:
    root = tmp_path / "workspace"
    monkeypatch.setattr(r05, "check_solver", lambda *_: None)
    monkeypatch.setattr(
        model_jobs, "solve", lambda *_: pytest.fail("合成队列必须保持暂停")
    )
    app = create_app(root, agent_home=tmp_path / "agent", solver=tmp_path / "fake")
    with TestClient(app, base_url="http://localhost") as client:
        yield Bench(root, client)


def test_share_and_replay(bench: Bench) -> None:
    with patch.object(external_mesh, "_read", wraps=external_mesh._read) as prepare:
        plan = bench.plan()
        assert prepare.call_count == 1
        assert len({m["mesh_key"] for m in plan["members"]}) == 1
        assert len({m["scope"]["normalized_sha256"] for m in plan["members"]}) == 2
        command = bench.confirm(plan)
        result = bench.post("submit", command)
        assert prepare.call_count == 2
    assert [j["status"] for j in result["jobs"]] == ["queued", "queued"]
    assert bench.post("submit", command) == result
    bench.post("submit", {**command, "revision": 1}, 409)
    bench.post("submit", {**command, "targets": command["targets"][::-1]}, 409)
    query = {"system_id": "s", "batch_id": command["batch_id"]}
    assert bench.post("read", query) == result
    assert bench.post("history", {"system_id": "s"}) == {"batches": [result]}
    bench.selection["batch_id"] = str(uuid4())
    bench.plan(409)
    first, second = result["jobs"]
    cancel = bench.client.post(
        "/api/personal/model-jobs/" + first["job_id"] + "/cancel",
        headers=bench.headers,
        json={k: first[k] for k in ("input_sha256", "request_id", "ticket_id")},
    )
    assert cancel.status_code == 200, cancel.text
    changed = bench.post("read", query)
    assert changed["jobs"][0]["status"] == "canceled" and changed["jobs"][1] == second
    assert bench.count() == 2
    bench.selection.update(targets=command["targets"][:1], retry_of=command["batch_id"])
    bench.plan(409)


@pytest.mark.parametrize(
    "wrong",
    [
        "digest",
        "archive",
        "project",
        "source",
        "input",
        "case",
        "stale",
        "flow",
        "part",
        "foreign",
        "edge",
        "mock",
        "readOnly",
        "snapshot",
        "wrong-unit",
        "missing",
    ],
)
def test_invalid_member_does_not_dispatch_peer(bench: Bench, wrong: str) -> None:
    command = bench.confirm(bench.plan())
    node = bench.system["nodes"][2]
    if wrong == "digest":
        command["plan_sha256"] = "f" * 64
    if wrong == "archive":
        node["externalSubmissions"][0]["archive"]["binding"]["modes"] = 1
    if wrong == "project":
        bench.headers["x-ve-project-id"] = str(uuid4())
    if wrong == "source":
        (bench.store.objects / _DIGEST).write_bytes(b"invalid")
    if wrong == "missing":
        (bench.store.objects / _DIGEST).unlink()
    if wrong == "input":
        node["externalBinding"]["density_kg_m3"] = 1
    if wrong == "case":
        node["cases"] = [{"id": "another"}]
    if wrong == "flow":
        bench.system["tabs"][0]["vtLook"] = "historic"
    if wrong == "part":
        node["rev"] = "V4"
    if wrong == "foreign":
        node["counterpart"] = "x"
    if wrong == "edge":
        bench.system["edges"][1]["a"] = "other"
    if wrong == "mock":
        bench.state["systems"][0][6] = "demo"
    if wrong == "readOnly":
        node["readOnly"] = True
    if wrong == "snapshot":
        node["vtSnap"] = "other"
    if wrong == "wrong-unit":
        node["externalMesh"]["unit"] = "mm"
    if wrong not in ("project", "source", "missing"):
        bench.save()
        if wrong != "stale":
            command["revision"] = bench.revision
    bench.post("submit", command, 409)
    assert bench.count() == 0 and bench.client.get(SCHED).json()["queued"] == 0


def test_missing_confirmation_and_invalid_payload(bench: Bench) -> None:
    plan = bench.plan()
    command = {
        **bench.selection,
        "revision": 1,
        "confirmed": True,
        "plan_sha256": plan["plan_sha256"],
    }
    bench.post("submit", command, 409)
    for key, value, status in (
        ("confirmed", False, 409),
        ("confirmed", 1, 422),
        ("targets", command["targets"] * 2, 422),
        ("path", "x", 422),
        ("batch_id", "bad", 422),
    ):
        bench.post("submit", {**command, key: value}, status)
    assert bench.client.post(URL + "submit", json=command).status_code == 422
    assert bench.count() == 0


def test_atomic_rollback(bench: Bench, monkeypatch: pytest.MonkeyPatch) -> None:
    command = bench.confirm(bench.plan())
    real = model_jobs.ModelQueue._insert

    def fail_second(queue: model_jobs.ModelQueue, *args: Any) -> model_jobs.ModelTicket:
        if list(queue.root.glob("job-*")):
            raise OSError
        return real(queue, *args)

    monkeypatch.setattr(model_jobs.ModelQueue, "_insert", fail_second)
    bench.post("submit", command, 503)
    assert not list(bench.queue.root.glob("job-*")) and bench.count() == 0
    assert bench.post("history", {"system_id": "s"}) == {"batches": []}


def test_competing_windows_and_restart(bench: Bench) -> None:
    command = bench.confirm(bench.plan())
    with ThreadPoolExecutor(max_workers=2) as pool:
        a, b = pool.map(lambda _: bench.post("submit", command), range(2))
    assert a == b and bench.count() == 2
    assert bench.client.get(SCHED).json()["queued"] == 2
    with patch.object(model_jobs, "_active", set()):
        result = bench.post("submit", command)
        assert all(j["status"] == "unknown" for j in result["jobs"])
        assert bench.count() == 2 and bench.client.get(SCHED).json()["queued"] == 2


def test_isolated_failure_and_retry(bench: Bench) -> None:
    command = bench.confirm(bench.plan())
    with patch.object(
        model_jobs.ModelQueue, "schedule_registered", side_effect=OSError
    ):
        failed = bench.post("submit", command)
    assert [j["status"] for j in failed["jobs"]] == ["unknown", "unknown"]
    with bench.queue._db() as db:
        row = db.execute("SELECT * FROM tickets ORDER BY rowid LIMIT 1").fetchone()
        ticket = model_jobs._load(row)
    ticket.status = "failed"
    bench.queue._save(ticket, row["record"])
    bench.selection.update(
        batch_id=str(uuid4()),
        retry_of=command["batch_id"],
        targets=command["targets"][:1],
    )
    retry = bench.post("submit", bench.confirm(bench.plan()))
    assert (
        len(retry["jobs"]) == 1 and retry["jobs"][0]["request_id"] != ticket.request_id
    )
    assert bench.count() == 3 and bench.client.get(SCHED).json()["queued"] == 1
    bench.selection.update(batch_id=str(uuid4()))
    bench.plan(409)


def test_independent_cases(bench: Bench) -> None:
    node = bench.system["nodes"][1]
    case = {k: deepcopy(node[k]) for k in ("externalMesh", "externalBinding")}
    case.update(externalCase=True, id="second", name="第二工况", rev="V3")
    node["cases"] = [{"id": "default"}, case]
    bench.save()
    targets = [{"analysis_id": node["id"], "case_id": c["id"]} for c in node["cases"]]
    for t in targets:
        bench.selection.update(batch_id=str(uuid4()), targets=[t])
        result = bench.post("submit", bench.confirm(bench.plan()))
        assert result["members"][0]["scope"]["case_id"] == t["case_id"]
    assert bench.count() == 2


def test_withdraw_matches_preview_and_preserves_other_batches(bench: Bench) -> None:
    command = bench.confirm(bench.plan())
    result = bench.post("submit", command)
    ids = [j["ticket_id"] for j in result["jobs"]]
    payload = {
        "batch_id": command["batch_id"],
        "system_id": "s",
        "plan_sha256": result["plan_sha256"],
        "confirmed": True,
        "revision": bench.revision,
        "ticket_ids": ids,
    }
    peer = bench.queue
    extra = peer.freeze(
        "other.inp",
        external_binding._deck(
            _binding("static"), external_mesh._read(_RAW_MESH, 10)[2], _DIGEST, "cm"
        ),
    )
    submit = bench.client.post(
        "/api/personal/models/" + extra.model_id + "/jobs",
        json={"request_id": "unrelated"},
        headers=bench.headers,
    )
    assert submit.status_code == 200, submit.text
    for key, value in (
        ("ticket_ids", ids[:1]),
        ("ticket_ids", ids[::-1]),
        ("confirmed", False),
        ("plan_sha256", "b" * 64),
    ):
        bench.post("cancel", {**payload, key: value}, 409)
        assert bench.client.get(SCHED).json()["queued"] == 3
    canceled = bench.post("cancel", payload)
    assert [j["status"] for j in canceled["jobs"]] == ["canceled", "canceled"]
    assert bench.client.get(SCHED).json()["queued"] == 1
    assert bench.post("submit", command) == canceled


def test_scheduler_claim_race_does_not_withdraw_peer(bench: Bench) -> None:
    command = bench.confirm(bench.plan())
    result = bench.post("submit", command)
    from vibe_engineering.solver.scheduler import LocalScheduler

    with patch.object(LocalScheduler, "withdraw_batch", return_value=False):
        bench.post(
            "cancel",
            {
                "batch_id": command["batch_id"],
                "system_id": "s",
                "plan_sha256": result["plan_sha256"],
                "confirmed": True,
                "revision": bench.revision,
                "ticket_ids": [j["ticket_id"] for j in result["jobs"]],
            },
            409,
        )
    assert bench.client.get(SCHED).json()["queued"] == 2


@pytest.mark.parametrize("corrupt", [False, True])
def test_new_host_pauses_without_launch_or_claim(bench: Bench, corrupt: bool) -> None:
    command = bench.confirm(bench.plan())
    with patch.object(
        model_jobs.ModelQueue, "schedule_registered", side_effect=OSError
    ):
        bench.post("submit", command)
    if corrupt:
        with bench.queue._db(write=True) as db:
            db.execute("UPDATE tickets SET checksum=zeroblob(32)")
    app = create_app(
        bench.root,
        agent_home=bench.root.parent / "agent",
        solver=bench.root.parent / "fake",
    )
    with TestClient(app, base_url="http://localhost") as restarted:
        status = restarted.get(SCHED).json()
        assert status["startup_hold"] == ("unreadable" if corrupt else "unverified")
        assert status["paused"] and status["queued"] == status["running"] == 0
        resumed = restarted.patch(
            SCHED,
            headers=bench.headers,
            json={"max_running": 1, "paused": False, "token": status["token"]},
        ).json()
        assert not resumed["paused"] and "startup_hold" not in resumed
        assert resumed["queued"] == resumed["running"] == 0
        before = bench.count()
        replay = restarted.post(URL + "submit", headers=bench.headers, json=command)
        if corrupt:
            assert replay.status_code == 503
        else:
            assert all(j["status"] == "unknown" for j in replay.json()["jobs"])
        assert bench.count() == before


def test_explicit_edge_matches_actual_case(bench: Bench) -> None:
    node = bench.system["nodes"][1]
    case = {k: deepcopy(node[k]) for k in ("externalMesh", "externalBinding")}
    case.update(externalCase=True, id="alternate", rev="V3")
    node["cases"] = [{"id": "default"}, case]
    edge = bench.system["edges"][0]
    edge.update(
        input="geometry",
        output="geometry",
        dataType="geometry",
        unit="mm",
        port="参与几何",
        sourceRev="V3",
        sourceVersion=0,
        targetCaseId="default",
    )
    bench.selection.update(
        targets=[{"analysis_id": node["id"], "case_id": "alternate"}]
    )
    bench.save()
    bench.plan(409)
    edge["targetCaseId"] = "alternate"
    bench.save()
    assert bench.plan()["members"][0]["scope"]["case_id"] == "alternate"
    assert bench.count() == 0


@pytest.mark.parametrize("key", ["vtLook", "readOnly", "historic"])
def test_historical_view_does_not_allow_batch_cancel(bench: Bench, key: str) -> None:
    command = bench.confirm(bench.plan())
    result = bench.post("submit", command)
    payload = {
        "batch_id": command["batch_id"],
        "system_id": "s",
        "revision": bench.revision,
        "plan_sha256": result["plan_sha256"],
        "confirmed": True,
        "ticket_ids": [j["ticket_id"] for j in result["jobs"]],
    }
    bench.system["tabs"][0][key] = True
    bench.save()
    bench.post("cancel", payload, 409)
    bench.post("cancel", {**payload, "revision": bench.revision}, 409)
    assert bench.client.get(SCHED).json()["queued"] == 2
    assert bench.post("history", {"system_id": "s"})["batches"] == [result]


def test_disabled_solver_blocks_new_plan_and_confirm_but_preserves_original(
    bench: Bench,
) -> None:
    command = bench.confirm(bench.plan())
    bench.system["enabled"] = {"CalculiX": False}
    bench.save()
    bench.plan(409)
    bench.post("submit", {**command, "revision": bench.revision}, 409)
    assert bench.count() == 0
    bench.system["enabled"]["CalculiX"] = True
    bench.save()
    command["revision"] = bench.revision
    result = bench.post("submit", command)
    bench.system["enabled"]["CalculiX"] = False
    bench.save()
    assert bench.post("submit", command) == result
    assert bench.post("history", {"system_id": "s"}) == {"batches": [result]}
    assert bench.count() == 2


def test_refreeze_same_bytes_cannot_duplicate_active_case(bench: Bench) -> None:
    bench.selection["targets"] = bench.selection["targets"][:1]
    result = bench.post("submit", bench.confirm(bench.plan()))
    binding = bench.system["nodes"][1]["externalBinding"]
    content = external_binding._deck(
        binding, external_mesh._read(_RAW_MESH, 10)[2], _DIGEST, "cm"
    )
    model = bench.queue.freeze(binding["model"]["name"], content)
    assert model.model_id != result["jobs"][0]["model_id"]
    binding["model"] = model.model_dump()
    bench.selection["batch_id"] = str(uuid4())
    bench.save()
    bench.plan(409)
    original = Scope.model_validate(result["members"][0]["scope"])
    second = original.model_copy(update={"model_id": model.model_id})
    req = _single_confirmation(bench, second)
    assert "活动" in _single(bench, second, req, 409)["detail"]
    with patch.object(model_jobs, "_active", set()):
        assert "待核实" in _single(bench, second, req, 409)["detail"]
    assert bench.count() == 1


def _single_confirmation(bench: Bench, scope: Scope) -> str:
    request_id = scope.request(str(uuid4()))
    bench.system["nodes"][1].setdefault("externalSubmissions", []).append(
        {"request_id": request_id, "scope": scope.model_dump()}
    )
    bench.save()
    return request_id


def _single(bench: Bench, scope: Scope, request_id: str, status: int = 200) -> Data:
    response = bench.client.post(
        f"/api/personal/models/{scope.model_id}/jobs",
        headers={**bench.headers, "x-ve-system-id": "s"},
        json={"request_id": request_id},
    )
    assert response.status_code == status, response.text
    return dict(response.json())


def test_single_and_batch_serialize_registration(bench: Bench) -> None:
    bench.selection["targets"] = bench.selection["targets"][:1]
    plan = bench.plan()
    scope = Scope.model_validate(plan["members"][0]["scope"])
    command = bench.confirm(plan)
    req = _single_confirmation(bench, scope)
    command["revision"] = bench.revision
    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(
            bench.client.post, URL + "submit", headers=bench.headers, json=command
        )
        second = pool.submit(
            bench.client.post,
            f"/api/personal/models/{scope.model_id}/jobs",
            headers=bench.headers,
            json={"request_id": req},
        )
    assert sorted([first.result().status_code, second.result().status_code]) == [
        200,
        409,
    ]
    assert bench.count() == 1 and bench.client.get(SCHED).json()["queued"] == 1


def test_single_replay_other_case_and_explicit_rerun(bench: Bench) -> None:
    node = bench.system["nodes"][1]
    case = {k: deepcopy(node[k]) for k in ("externalMesh", "externalBinding")}
    case.update(externalCase=True, id="second", name="第二工况", rev="V3")
    node["cases"] = [{"id": "default"}, case]
    bench.save()
    bench.selection["targets"] = bench.selection["targets"][:1]
    result = bench.post("submit", bench.confirm(bench.plan()))
    original = Scope.model_validate(result["members"][0]["scope"])
    job = result["jobs"][0]
    assert _single(bench, original, job["request_id"])["ticket_id"] == job["ticket_id"]
    other = original.model_copy(update={"case_id": "second"})
    req = _single_confirmation(bench, other)
    distinct = _single(bench, other, req)
    assert _single(bench, other, req) == distinct
    _single(bench, other, _single_confirmation(bench, other), 409)
    assert bench.count() == 2
    cancel = bench.client.post(
        "/api/personal/model-jobs/" + job["job_id"] + "/cancel",
        headers=bench.headers,
        json={k: job[k] for k in ("input_sha256", "request_id", "ticket_id")},
    )
    assert cancel.status_code == 200
    fresh = _single(bench, original, _single_confirmation(bench, original))
    assert fresh["ticket_id"] not in (job["ticket_id"], distinct["ticket_id"])
    assert bench.count() == 3


@pytest.mark.parametrize(
    "wrong", ["project_id", "system_id", "normalized_sha256", "case_id"]
)
def test_single_confirmation_must_match_saved_scope(bench: Bench, wrong: str) -> None:
    scope = Scope.model_validate(bench.plan()["members"][0]["scope"])
    if wrong == "case_id":
        req = _single_confirmation(bench, scope)
        record = bench.system["nodes"][1]["externalSubmissions"][0]
        record["scope"]["case_id"] = "different"
        bench.save()
    else:
        req = _single_confirmation(bench, scope.model_copy(update={wrong: "e" * 64}))
    _single(bench, scope, req, 409)
    assert bench.count() == 0 and bench.client.get(SCHED).json()["queued"] == 0
