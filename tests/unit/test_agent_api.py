"""第 07、09 章 AC-018、063–069。独立主机配置、两个项目与真实离线子进程。"""

import json
import shutil
import sys
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from vibe_engineering.api.app import create_app

SAMPLES = Path(__file__).resolve().parents[2] / "examples" / "agent"
SESSION = "/api/personal/session"
KEY = '["local","modal","block","frequency","V8","",4]'
type Data = dict[str, Any]


def _project() -> Data:
    control = {
        "id": "control",
        "uid": "control",
        "v": {"modes": 6, "scope": "最低阶次"},
    }
    system = {
        "systemKey": "ice",
        "nodes": [
            {"id": "block", "type": "part", "rev": "V8"},
            {
                "id": "modal",
                "type": "analysis",
                "kind": "模态分析",
                "rev": "V8",
                "input": "block",
                "cases": [{"id": "bare", "rev": "V8"}],
            },
            {
                "id": "stress",
                "type": "analysis",
                "kind": "静力分析",
                "value": "174 MPa",
            },
        ],
        "cae": {
            "modal": {
                "key": KEY,
                "mesh": "",
                "scope": '["local","block","V8","",4]',
                "pid": "block",
                "rev": "V8",
            }
        },
        "ceData": {"configs": {KEY: {"version": 1, "nodes": [control], "mesh": ""}}},
    }
    return {
        "index": "ice",
        "catalog": [["A", "甲"], ["B", "乙"]],
        "systems": [["ice", "A", "甲", "A1", "ice"], ["edu", "B", "乙", "B1", "edu"]],
        "states": {"ice": system, "edu": {"nodes": [{"id": "block"}]}},
    }


class Workbench:
    def __init__(self, root: Path):
        self.root = root
        self.home = root / "private"
        shutil.copytree(SAMPLES, self.home / "imports")
        argv = {
            "example." + k: [sys.executable, "-I", str(SAMPLES / k / "main.py")]
            for k in ("cli", "mcp")
        }
        (self.home / "commands.json").write_text(json.dumps(argv))
        self.start()
        self.save(_project(), 0)

    def start(self) -> None:
        self.client = TestClient(
            create_app(self.root / "engineering", agent_home=self.home),
            base_url="http://localhost",
        )

    def save(self, state: Data, revision: int) -> None:
        r = self.client.put(
            SESSION, json={"state": state, "expected_revision": revision}
        )
        assert r.status_code == 200, r.text

    def snapshot(self) -> Data:
        return dict(self.client.get(SESSION).json())

    def post(
        self,
        op: str,
        data: Data | None = None,
        *,
        second: bool = False,
        error: int = 200,
    ) -> Data:
        session = self.client.get(SESSION)
        headers = {k: session.headers[k] for k in ("x-ve-workspace", "x-ve-project-id")}
        body = {
            "system": "edu" if second else "ice",
            "catalog": "B" if second else "A",
            "revision": session.json()["revision"],
            "data": data or {},
        }
        r = self.client.post("/api/personal/agent/" + op, json=body, headers=headers)
        assert r.status_code == error, (op, r.text)
        return dict(r.json())

    def connect(self, name: str) -> Data:
        source = {"kind": "directory", "path": name}
        preview = self.post("preview", {"source": source})
        ref = {k: preview[k] for k in ("id", "digest")}
        self.post("install", {"source": source, "digest": ref["digest"]})
        self.post("enable", ref, error=409)
        self.post("probe", ref)
        self.post("enable", ref)
        return ref

    def suggest(self, ref: Data) -> Data:
        return self.post(
            "ask",
            {
                **ref,
                "node_id": "modal",
                "case_id": "bare",
                "question": "改为 8 阶",
                "confirmed": True,
                "request_id": uuid4().hex,
            },
        )

    def grant(self, ref: Data) -> Data:
        answer = self.suggest(ref)
        assert "proposal" in answer, answer
        return self.post("grant", {"token": answer["proposal"]["token"]})


@pytest.fixture
def bench(tmp_path: Path) -> Workbench:
    return Workbench(tmp_path)


def test_script_reviews_scoped_to_user_system(bench: Workbench) -> None:
    bench.post("rsi", error=409)
    project = _project()
    for row in project["systems"]:
        row.extend([0, "user"])
    project["states"]["ice"]["nodes"][0]["stepMesh"] = {
        "versions": [
            {
                "mesh_id": "a" * 64,
                "element_type": "C3D10",
                "nodes": 1001,
                "elements": 220,
            }
        ]
    }
    bench.save(project, 1)
    bench.post("rsi_tick")
    a = bench.post("rsi")
    assert a["pending"] == 1 and "学习版" in a["inbox"][0]["detail"]
    bench.post("rsi_settings", {"enabled": True, "batch": 2, "days": 5})
    data = {"name": "model.py", "source": "import abaqus\nmdb.saveAs('private-label')"}
    report = bench.post("rsi_import", data)
    assert report["selected"] == 1 and report["pending"] == 0
    assert "private-label" not in str(report)
    assert "另存工程" in bench.post("rsi_export", {"report": 1})["markdown"]
    bench.start()
    assert bench.post("rsi_import", data)["pending"] == 0
    assert not bench.post("memories")["items"]
    b = bench.post("rsi", second=True)
    assert a["folder"] != b["folder"] and not b["reports"] and not b["pending"]
    assert b["settings"]["batch"] == 5
    bench.post("rsi_history", {"report": 1}, second=True, error=409)
    bench.post("rsi_export", {"report": True}, error=409)
    bench.post("rsi_import", dict(data, path="C:/test"), error=409)
    bench.post("rsi_import", dict(data, name="../test.py"), error=409)
    bench.post("rsi_settings", {"enabled": True, "batch": 2, "days": 0}, error=409)
    assert bench.post("rsi_review")["selected"] == 1


def test_ask_grant_revoke_restart_and_duplicate(bench: Workbench) -> None:
    old = bench.snapshot()
    cli = bench.connect("cli")
    plan = bench.grant(cli)
    bench.post("revoke", plan)
    bench.post("apply", {**plan, "request_id": "revoked"}, error=409)
    grant = bench.grant(cli)
    assert bench.snapshot() == old
    request = {**grant, "request_id": "modes.once"}
    bench.post("apply", request, second=True, error=409)
    receipt = bench.post("apply", request)
    assert (receipt["before"], receipt["after"], receipt["revision"]) == (6, 8, 2)
    assert receipt == bench.post("apply", request)
    bench.post("apply", {**request, "grant": "other"}, error=409)
    bench.start()
    assert receipt == bench.post("apply", request)
    bench.post("apply", {**request, "request_id": "restart"}, error=409)
    new = bench.snapshot()
    assert new["revision"] == 2
    state = new["state"]["states"]["ice"]
    assert state["ceData"]["configs"][KEY]["nodes"][0]["v"]["modes"] == 8
    assert state["nodes"][2] == old["state"]["states"]["ice"]["nodes"][2]
    assert grant["grant"] not in json.dumps(new)
    assert not state.get("jobs")


def test_changed_inputs_and_disconnect_block_apply(bench: Workbench) -> None:
    ref = bench.connect("cli")
    pending = bench.grant(ref)
    plan = bench.suggest(ref)["proposal"]
    state = bench.snapshot()["state"]
    state["states"]["ice"]["ceData"]["configs"][KEY]["version"] += 1
    bench.save(state, 1)
    bench.post("grant", {"token": plan["token"]}, error=409)
    bench.post("apply", {**pending, "request_id": "stale"}, error=409)
    fresh = bench.grant(ref)
    bench.post("disable", ref)
    bench.post("probe", ref)
    bench.post("enable", ref)
    bench.post("apply", {**fresh, "request_id": "disabled"}, error=409)
    assert bench.snapshot()["revision"] == 2


def test_project_isolation_methods_and_read_only_tools(bench: Workbench) -> None:
    first = bench.snapshot()
    skill = bench.connect("skill")
    bench.post("default", skill)
    assert not bench.post("list", second=True)["activity"]
    assert not bench.post("list", second=True)["plugins"][0]["default"]
    bench.post("probe", skill, second=True)
    bench.post("enable", skill, second=True)
    bench.post("disable", skill)
    body = {
        **skill,
        "confirmed": True,
        "tool": "read.method",
        "arguments": {},
        "request_id": "read.1",
    }
    assert "text" in bench.post("invoke", body, second=True)
    bench.post("invoke", body, error=409)
    bench.post("uninstall", skill, error=409)
    for name, tool, args, key in (
        ("mcp", "lookup", {"query": "支承"}, "value"),
        (
            "support-coverage",
            "inspect.supportCoverage",
            json.loads((SAMPLES / "missing-h04.json").read_bytes()),
            "coverage",
        ),
    ):
        ref = bench.connect(name)
        call = {
            **ref,
            "confirmed": True,
            "tool": tool,
            "arguments": args,
            "request_id": name,
        }
        bench.post("invoke", {**call, "confirmed": False}, error=409)
        bench.post("invoke", {**call, "command": "other"}, error=409)
        result = bench.post("invoke", call)
        assert result[key]
        if key == "coverage":
            assert result[key] == "7/8"
        bench.post("invoke", call, error=409)
    assert bench.snapshot() == first


def test_memory_scope_revision_and_deactivation(bench: Workbench) -> None:
    entry = {
        "title": "核对",
        "condition": "modal",
        "evidence": "输入 M5",
        "content": "核对网格版本",
        "active": True,
        "revision": 0,
    }
    saved = bench.post("remember", entry)
    assert bench.post("recall")["items"] == [saved]
    assert bench.post("memories", second=True)["items"] == []
    bench.post("remember", saved, second=True, error=409)
    disabled = bench.post("remember", {**saved, "active": False})
    bench.post("remember", saved, error=409)
    bench.start()
    assert bench.post("recall")["items"] == []
    assert bench.post("memories")["items"] == [disabled]
    assert bench.snapshot()["revision"] == 1


def test_broken_tool_config_does_not_block_manual_work(bench: Workbench) -> None:
    (bench.home / "commands.json").write_text('{"example.cli":["relative"]}')
    bench.start()
    bench.connect("skill")
    source = {"kind": "directory", "path": "cli"}
    preview = bench.post("preview", {"source": source})
    digest = preview["digest"]
    bench.post("install", {"source": source, "digest": digest})
    assert (
        "commands.json"
        in bench.post("probe", {"id": preview["id"], "digest": digest}, error=409)[
            "detail"
        ]
    )
    assert bench.snapshot()["revision"] == 1


def test_mapping_diagnosis_keeps_evidence_and_refuses_old_proposal(
    bench: Workbench,
) -> None:
    ref = bench.connect("cli")
    original = bench.suggest(ref)
    state = bench.snapshot()["state"]
    state["states"]["ice"]["nodes"][1]["mappingIssue"] = "H04"
    bench.save(state, 1)
    result = bench.suggest(ref)
    assert "歧义" in result["text"] and "proposal" not in result
    assert result["reference"]["evidence"] != original["reference"]["evidence"]
    bench.post("grant", {"token": original["proposal"]["token"]}, error=409)
    assert bench.snapshot()["revision"] == 2
