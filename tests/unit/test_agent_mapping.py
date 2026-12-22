"""第 07 章 AC-065。临时工作区、合成网格和本机只读 CLI，不派发求解。"""

import json
from hashlib import sha256
from io import BytesIO
from pathlib import Path

import pytest
from test_agent_api import KEY, Data, Workbench
from vibe_engineering.agent.host import fingerprint
from vibe_engineering.agent.runtime import Runtime
from vibe_engineering.workspace.portable import BlobStore


def _blob(bench: Workbench, content: bytes) -> dict[str, str]:
    digest = sha256(content).hexdigest()
    BlobStore(bench.root / "engineering").put(digest, BytesIO(content))
    return {"blob_sha256": digest}


def test_geometry_mapping_blocks_suggestion_and_previous_grant(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    bench = Workbench(tmp_path)
    cli = bench.connect("cli")
    grant = bench.grant(cli)
    plan = bench.suggest(cli)["proposal"]
    state = bench.snapshot()["state"]
    source = state["states"]["ice"]["nodes"][0]
    mesh = _blob(bench, b"synthetic mesh")
    topology = _blob(bench, b"synthetic topology")
    step = _blob(bench, b"synthetic geometry")
    source.update(
        mappingIssue="H04",
        stepMesh={
            "source": step,
            "selected": 0,
            "versions": [{"mesh_id": "a" * 64, "mesh": mesh, "topology": topology}],
        },
    )
    bench.save(state, 1)
    before = bench.snapshot()
    answer = bench.suggest(cli)
    assert "歧义" in answer["text"] and "proposal" not in answer
    ref = answer["reference"]
    assert ref["mapping_position"] == "H04" and ref["mapping_source"] == "几何来源"
    assert ref["step_mesh_digest"] == mesh["blob_sha256"]
    assert ref["topology_digest"] == topology["blob_sha256"]
    assert ref["step_digest"] == step["blob_sha256"]
    assert "synthetic" not in str(ref)
    bench.post("grant", {"token": plan["token"]}, error=409)
    bench.post("apply", {**grant, "request_id": "stale"}, error=409)
    # 即便外部程序返回合法阶数建议，也不生成可授权的操作。
    monkeypatch.setattr(
        Runtime,
        "ask",
        lambda *_: {
            "text": "请求写入",
            "proposal": {
                "tool": "setup.apply",
                "node_id": "modal",
                "case_id": "bare",
                "modes": 8,
            },
        },
    )
    assert "proposal" not in bench.suggest(cli)
    assert bench.snapshot() == before


def test_same_mesh_label_changed_input_revokes_proposal_and_authorization(
    tmp_path: Path,
) -> None:
    bench = Workbench(tmp_path)
    cli = bench.connect("cli")
    state = bench.snapshot()["state"]
    system = state["states"]["ice"]
    system["nodes"][1]["mesh"] = system["cae"]["modal"]["mesh"] = system["ceData"][
        "configs"
    ][KEY]["mesh"] = "M5"
    scope = system["cae"]["modal"]["scope"]
    mesh = {"id": "M5", "scope": scope, "input": {"scope": scope, "geometry": ["B1"]}}
    system["ceData"]["meshes"] = [mesh]
    bench.save(state, 1)
    original = bench.suggest(cli)
    assert original["reference"]["mesh_digest"] == fingerprint(mesh)
    grant = bench.grant(cli)
    mesh["input"] = {"scope": scope, "geometry": ["B2"]}
    bench.save(state, 2)
    changed = bench.suggest(cli)
    assert changed["reference"]["mesh_digest"] != original["reference"]["mesh_digest"]
    assert changed["reference"]["evidence"] != original["reference"]["evidence"]
    bench.post("grant", {"token": original["proposal"]["token"]}, error=409)
    bench.post("apply", {**grant, "request_id": "changed"}, error=409)
    assert bench.snapshot() == {"revision": 3, "state": state}


def test_case_diagnosis_sends_only_selected_external_digest(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    bench = Workbench(tmp_path)
    cli = bench.connect("cli")
    state = bench.snapshot()["state"]
    system = state["states"]["ice"]
    node = system["nodes"][1]
    node["externalMesh"] = {"source": _blob(bench, b"other case")}
    target = _blob(bench, b"selected")
    node["cases"] = [
        {"id": "default"},
        {
            "id": "bare",
            "externalCase": True,
            "externalMesh": {"source": target, "name": "local-name.inp"},
            "mappingIssue": "sensitive private text",
        },
    ]
    system["activeCase"] = {"modal": "bare"}
    bench.save(state, 1)
    sent: Data = {}

    def consult(self: Runtime, manifest: Data, payload: Data, request_id: str) -> Data:
        sent.update(payload)
        return {"text": "只读"}

    monkeypatch.setattr(Runtime, "ask", consult)
    result = bench.suggest(cli)
    assert "proposal" not in result
    assert sent["context"]["external_mesh_digest"] == target["blob_sha256"]
    assert sent["context"]["mapping_source"] == "当前工况"
    assert "mapping_position" not in sent["context"]
    wire = json.dumps([sent, result])
    assert "sensitive private text" not in wire and "local-name.inp" not in wire
    assert node["externalMesh"]["source"]["blob_sha256"] not in wire
    assert bench.snapshot() == {"revision": 2, "state": state}
