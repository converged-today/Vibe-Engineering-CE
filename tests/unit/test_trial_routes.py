"""第 04、05、10 章 AC-044、049。仅在隔离工作区调用合成试验 HTTP 接口。"""

import sqlite3
from collections.abc import Iterator
from contextlib import ExitStack, closing
from copy import deepcopy
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from vibe_engineering.api.app import create_app
from vibe_engineering.solver import structural_bench, thermal_bench, trial_models

type Data = dict[str, Any]
SESSION = "/api/personal/session"
URL = "/api/personal/analysis-trials/"
IDENTITY = {
    "request_id",
    "freeze_id",
    "ticket_id",
    "run_id",
    "input_sha256",
    "output_sha256",
}


class Workbench:
    def __init__(self, root: Path, kind: str, stack: ExitStack):
        self.stack = stack
        self.root = root
        self.kind = kind
        self.params = (
            structural_bench if kind in structural_bench.MODELS else thermal_bench
        ).example(kind)
        self.system: Data = {
            "nodes": [
                {"id": "engine", "type": "assembly", "parent": "", "rev": ""},
                {
                    "id": "ana",
                    "type": "analysis",
                    "kind": trial_models.NAMES[kind],
                    "input": "engine",
                    "parent": "engine",
                    "rev": "",
                    "status": "待配置",
                    "value": "",
                },
            ],
            "edges": [{"a": "engine", "b": "ana", "kind": "data", "label": "几何输入"}],
            "active": "cae:ana",
            "tabs": [{"id": "ana", "k": "cae", "key": "cae:ana"}],
            "jobs": [],
            "runs": [],
        }
        self.state: Data = {
            "index": "s",
            "catalog": [["p", "本机", "user"]],
            "systems": [["s", "p", "自建", "C-01", "engine", 1, "user"]],
            "states": {"s": self.system},
        }
        self.start()
        self.revision = 0
        self.save()
        self.scope: Data = {
            "analysis": kind,
            "system_id": "s",
            "object_id": "engine",
            "analysis_id": "ana",
            "case_id": "default",
            "revision": "",
            "snapshot_id": "",
            "project_id": self.headers["x-ve-project-id"],
        }

    def start(self) -> None:
        app = create_app(self.root / "project", agent_home=self.root / "agent")
        self.client = self.stack.enter_context(
            TestClient(app, base_url="http://localhost")
        )

    def save(self) -> None:
        response = self.client.put(
            SESSION, json={"expected_revision": self.revision, "state": self.state}
        )
        assert response.status_code == 200, response.text
        self.revision += 1
        saved = self.client.get(SESSION)
        assert saved.json() == {"revision": self.revision, "state": self.state}
        self.headers = {
            k: saved.headers[k] for k in ("x-ve-project-id", "x-ve-workspace")
        }

    def post(self, op: str, data: Data | None = None, status: int = 200) -> Data:
        payload = {"revision": self.revision, "scope": self.scope, **(data or {})}
        response = self.client.post(URL + op, json=payload, headers=self.headers)
        assert response.status_code == status, (op, response.text)
        value = dict(response.json())
        if status == 200:
            assert value["source"] == "simulation" and value["adoptable"] is False
        else:
            assert "raw" not in value and "observed" not in value
        return value

    def freeze(self) -> Data:
        preflight = self.post("preflight", {"params": self.params})
        assert preflight["scope"] == self.scope and "freeze_id" not in preflight
        digest = trial_models.digest([self.scope, preflight["params"]])
        assert preflight["input_sha256"] == digest
        frozen = self.post("freeze", {"params": self.params, "input_sha256": digest})
        assert frozen == preflight | {"freeze_id": frozen["freeze_id"]}
        return {
            "freeze_id": frozen["freeze_id"],
            "input_sha256": digest,
            "request_id": "test-1",
            "confirmed": True,
        }

    def run(self, command: Data) -> Data:
        ticket = self.post("submit", command)
        assert ticket.keys() == IDENTITY | {"scope", "source", "adoptable"}
        assert ticket["scope"] == self.scope
        assert all(
            ticket[k] == command[k] for k in ("request_id", "freeze_id", "input_sha256")
        )
        return {k: ticket[k] for k in IDENTITY}


@pytest.fixture(params=["harmonic", "steady_heat"])
def trial(tmp_path: Path, request: pytest.FixtureRequest) -> Iterator[Workbench]:
    with ExitStack() as stack:
        yield Workbench(tmp_path, request.param, stack)


def test_empty_revision_confirm_replay_restart_and_extract(trial: Workbench) -> None:
    t = trial
    command = t.freeze()
    for invalid in (False, 1, "true", None):
        t.post("submit", command | {"confirmed": invalid}, 422)
    t.post("submit", {k: v for k, v in command.items() if k != "confirmed"}, 422)
    assert t.post("history")["tickets"] == []
    first = t.run(command)
    assert t.run(command) == first
    t.stack.close()
    t.start()
    assert t.run(command) == first
    second = t.run(command | {"request_id": "test-2"})
    assert (
        second["ticket_id"] != first["ticket_id"]
        and second["run_id"] != first["run_id"]
    )
    assert second["output_sha256"] == first["output_sha256"]
    assert t.post("history")["tickets"] == [
        item | {"scope": t.scope} for item in (second, first)
    ]
    result = t.post("extract", first)
    assert result == t.post("extract", first)
    assert result["prior"] is False and result["comparison"]["passed"] is True
    assert trial_models.digest(result["raw"]) == first["output_sha256"]
    assert result["observed"]["kind"] == t.kind
    if t.kind == "harmonic":
        assert [row["frequency_hz"] for row in result["observed"]["curve"]] == t.params[
            "frequencies_hz"
        ]
    else:
        assert result["observed"]["field"]["unit"] == "K"
        assert result["observed"]["rate_x_w"] == pytest.approx(20)
    # 合成试验和回看均不写工作台、运行、作业或采信状态。
    assert t.client.get(SESSION).json() == {"state": t.state, "revision": 1}


def test_history_is_readonly_across_edits_and_revisions(trial: Workbench) -> None:
    t = trial
    command = t.freeze()
    first = t.run(command)
    t.system["nodes"][1]["inputVersion"] = 1
    t.save()
    t.post("history", {"revision": 1}, 409)
    t.post("submit", command | {"request_id": "stale"}, 409)
    assert t.post("extract", first)["prior"] is True
    original = t.scope
    for node in t.system["nodes"]:
        node.update(rev="V2", vtSnap="snapshot-2")
    t.scope = original | {"revision": "V2", "snapshot_id": "snapshot-2"}
    t.save()
    t.post("submit", command | {"request_id": "stale"}, 409)
    t.post("extract", first | {"scope": original}, 409)
    historical = t.post("extract", first)
    assert historical["scope"] == original and historical["prior"] is True
    second = t.freeze() | {"request_id": "fresh"}
    assert second["input_sha256"] != command["input_sha256"]
    t.system["tabs"][0]["vtLook"] = "old"
    t.save()
    t.post("preflight", {"params": t.params}, 409)
    t.post("submit", second, 409)
    assert t.post("history")["tickets"] == [first | {"scope": original}]
    assert t.post("extract", first) == historical


def test_mixed_identities_and_reused_request(trial: Workbench) -> None:
    t = trial
    command = t.freeze()
    first = t.run(command)
    t.params.update({"mass_kg": 2} if t.kind == "harmonic" else {"left_k": 330})
    t.post("freeze", {"params": t.params, "input_sha256": first["input_sha256"]}, 409)
    other = t.freeze()
    t.post("submit", other, 422)
    t.post("submit", other | {"input_sha256": first["input_sha256"]}, 409)
    second = t.run(other | {"request_id": "test-2"})
    for key in IDENTITY:
        assert first[key] != second[key]
        t.post("extract", first | {key: second[key]}, 409)
    t.post("extract", first | {"ticket_id": "ticket-" + "0" * 32}, 404)
    t.post("submit", command | {"freeze_id": "freeze-" + "0" * 32}, 404)
    assert t.run(command) == first


def test_foreign_workspace_project_and_case(trial: Workbench) -> None:
    t = trial
    command = t.freeze()
    ticket = t.run(command)
    payload = {"scope": t.scope, "revision": 1, **command}
    for header in t.headers:
        for headers in (
            {k: v for k, v in t.headers.items() if k != header},
            t.headers | {header: "other"},
        ):
            assert (
                t.client.post(URL + "submit", json=payload, headers=headers).status_code
                == 409
            )
    for key in (
        "case_id",
        "project_id",
        "system_id",
        "object_id",
        "analysis_id",
        "revision",
        "snapshot_id",
        "analysis",
    ):
        value = (
            ("steady_heat" if t.kind == "harmonic" else "harmonic")
            if key == "analysis"
            else "other"
        )
        t.post("extract", ticket | {"scope": t.scope | {key: value}}, 409)
    # 即使带着另一个工程的合法票据，未保存的空工作区也不能建试验库。
    empty = t.root / "empty"
    with TestClient(
        create_app(empty, agent_home=t.root / "empty-agent"),
        base_url="http://localhost",
    ) as blank:
        initial = blank.get(SESSION)
        assert initial.json() == {"state": None, "revision": 0}
        headers = t.headers | {"x-ve-workspace": initial.headers["x-ve-workspace"]}
        assert (
            blank.post(
                URL + "submit", json=payload | {"revision": 0}, headers=headers
            ).status_code
            == 409
        )
    assert not (empty / "analysis-trials").exists()
    assert not (empty / "data").exists()
    other = Workbench(t.root / "other", t.kind, t.stack)
    other.post("submit", command | {"scope": t.scope}, 409)
    other.post("submit", command, 404)
    other.post("extract", ticket, 404)
    assert other.post("history")["tickets"] == []
    # 切换到同一工程中的另一工况，原票据不可借用。
    t.system["nodes"][1]["cases"] = [{"id": "case2"}]
    t.system["edges"][0]["targetCaseId"] = "case2"
    t.scope["case_id"] = "case2"
    t.save()
    assert t.post("history")["tickets"] == []
    t.post("submit", command, 409)
    t.post("extract", ticket, 409)


def test_reject_wrong_source_and_implicit_authority(trial: Workbench) -> None:
    t = trial
    command = t.freeze()
    baseline = deepcopy(t.state)
    for key in (
        "builtin",
        "restored",
        "systemKey",
        "recoveredFrom",
        "standalone",
        "counterpart",
        "readOnly",
        "historic",
        "mappingIssue",
        "flowMissing",
        "active",
        "activeCase",
        "edge",
    ):
        t.state = deepcopy(baseline)
        system = t.state["states"]["s"]
        if key in ("builtin", "restored"):
            t.state["systems"][0][6] = key
        elif key in ("systemKey", "recoveredFrom", "active"):
            system[key] = "other"
        elif key == "activeCase":
            system[key] = {"ana": "other"}
        elif key == "edge":
            system["edges"][0]["sourceVersion"] = 3
        else:
            system["nodes"][1][key] = True
        t.save()
        t.post("preflight", {"params": t.params}, 409)
        t.post("submit", command, 409)
        if key in ("builtin", "restored", "systemKey", "recoveredFrom"):
            t.post("history", status=409)


def test_strategy_and_flow_geometry_must_still_match(trial: Workbench) -> None:
    t = trial
    edge = t.system["edges"][0]
    edge.update(
        input="geometry",
        output="geometry",
        dataType="geometry",
        unit="mm",
        port="参与几何",
        sourceRev="",
        sourceVersion=0,
    )
    analysis = t.system["nodes"][1]
    analysis["strategyId"] = "plan1"
    t.save()
    command = t.freeze()
    ticket = t.run(command)
    analysis["strategyId"] = "plan2"
    t.save()
    t.post("submit", command | {"request_id": "new"}, 409)
    assert t.post("extract", ticket)["prior"] is True
    assert t.freeze()["input_sha256"] != ticket["input_sha256"]
    analysis["strategyId"] = "plan1"
    for edges in (
        [],
        [edge | {"unit": "m"}],
        [edge | {"sourceSnap": "other"}],
        [edge | {"sourceCaseId": "other"}],
        [edge | {"input": "modes"}],
        [edge, edge | {"a": "extra"}],
    ):
        t.system["edges"] = edges
        t.save()
        t.post("preflight", {"params": t.params}, 409)
        t.post("submit", command | {"request_id": "new"}, 409)
        assert t.post("extract", ticket)["prior"] is True


def test_external_or_stale_case_only_allows_readback(trial: Workbench) -> None:
    t = trial
    command = t.freeze()
    original = t.run(command)
    baseline = deepcopy(t.system["nodes"][1])
    for patch in (
        {"externalMesh": {"sha256": "a" * 64}},
        {"externalBinding": {"unit": "mm"}},
        {"cases": [{"id": "default", "externalCase": True}]},
        {"cases": [{"id": "default", "rev": "old"}]},
    ):
        t.system["nodes"][1] = baseline | patch
        t.save()
        t.post("preflight", {"params": t.params}, 409)
        t.post("submit", command | {"request_id": "new"}, 409)
        assert t.post("history")["tickets"] == [original | {"scope": t.scope}]
        result = t.post("extract", original)
        assert result["ticket_id"] == original["ticket_id"] and result["prior"] is True


def test_invalid_parameters_and_request_boundaries(trial: Workbench) -> None:
    t = trial
    invalid = (
        {"excitation_hz": [0, 25]} if t.kind == "harmonic" else {"conductivity_w_mk": 0}
    )
    examples: list[Data | None] = [
        None,
        {},
        t.params | invalid,
        t.params | {"command": "unsupported"},
    ]
    for values in examples:
        t.post("preflight", {"params": values}, 422)
    for bad in (
        {"revision": True},
        {"scope": t.scope | {"extra": "bad"}},
        {"unexpected": 1},
    ):
        t.post("preflight", {"params": t.params, **bad}, 422)
    t.post("adopt", status=404)
    for raw, status in (
        (b'{"scope":{},"scope":{},"revision":1}', 422),
        (b"x" * (128 * 1024 + 1), 413),
    ):
        response = t.client.post(URL + "history", headers=t.headers, content=raw)
        assert response.status_code == status
    assert t.post("history")["tickets"] == []


def test_damaged_archive_cannot_replay_or_extract(trial: Workbench) -> None:
    t = trial
    command = t.freeze()
    ticket = t.run(command)
    path = t.root / "project" / "analysis-trials" / "archive.sqlite"
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("UPDATE ticket SET raw=x'7b7d'")
    t.post("submit", command, 409)
    t.post("history", status=409)
    t.post("extract", ticket, 409)


@pytest.mark.parametrize("kind", list(trial_models.NAMES))
def test_full_trial_catalog(tmp_path: Path, kind: str) -> None:
    with ExitStack() as stack:
        t = Workbench(tmp_path, kind, stack)
        bench = structural_bench if kind in structural_bench.MODELS else thermal_bench
        for index, example in enumerate((bench.example, bench.example_ch12)):
            t.params = example(kind)
            ticket = t.run(t.freeze() | {"request_id": f"catalog-{index}"})
            result = t.post("extract", ticket)
            assert result["comparison"]["passed"] is True
            assert result["observed"]["input"] == t.params
            assert result["raw"]["adapter"] == trial_models.ADAPTERS[kind]
            assert result["prior"] is False
        assert len(t.post("history")["tickets"]) == 2
        assert t.client.get(SESSION).json()["revision"] == 1


def test_group_requires_live_membership_and_saved_params(trial: Workbench) -> None:
    t = trial
    t.system["tabs"].append({"k": "flow", "id": "", "key": "flow:"})
    t.system["active"] = "flow:"
    case = {"id": "copy", "rev": "", "trialCase": True, "trialValues": t.params}
    t.system["nodes"][1]["cases"] = [{"id": "default", "trialValues": t.params}, case]
    members = [
        {"id": "ana", "caseId": cid, "strategyId": "ana"} for cid in ("default", "copy")
    ]
    group = {
        "id": "group",
        "ids": ["ana"],
        "trials": True,
        "members": members,
        "fold": True,
    }
    t.system["graph"] = {"groups": [group]}
    t.scope["case_id"] = "copy"
    t.save()
    params = {"group_id": "group", "params": t.params}
    t.post("preflight", {"params": t.params}, 409)
    t.post("preflight", params | {"group_id": "outside"}, 409)
    t.post("preflight", params | {"params": {}}, 409)
    ok = t.post("preflight", params)
    digest = ok["input_sha256"]
    frozen = t.post("freeze", params | {"input_sha256": digest})
    submit = {
        "group_id": "group",
        "input_sha256": digest,
        "freeze_id": frozen["freeze_id"],
        "confirmed": True,
        "request_id": "group-copy",
    }
    t.post("submit", submit | {"confirmed": False}, 422)
    group["members"] = members[:1]
    t.save()
    t.post("submit", submit, 409)
    group["members"] = members
    group["fold"] = False
    t.save()
    ticket = t.post("submit", submit)
    assert ticket["scope"]["case_id"] == "copy"
    assert t.post("submit", submit) == ticket
    assert (
        t.post(
            "history", {"group_id": "group", "scope": t.scope | {"case_id": "default"}}
        )["tickets"]
        == []
    )
    case["trialValues"] = t.params | (
        {"mass_kg": 2} if t.kind == "harmonic" else {"left_k": 400}
    )
    t.save()
    t.post("submit", submit | {"request_id": "stale"}, 409)
    t.post("preflight", params, 409)
