"""AC-064、065。仅操作内存中的前端会话结构，不发起计算。"""

import json
from copy import deepcopy
from typing import Any

import pytest
from vibe_engineering.agent.actions import apply_modes, propose
from vibe_engineering.workspace.project_state import SessionPatch, encode_state

type State = dict[str, Any]
_KEY = '["local","modal","block","frequency","V8","",4]'
_SCOPE = '["local","block","V8","",4]'
_TARGET = ("ice", "modal", "bare", 8)


@pytest.fixture
def state() -> State:
    nodes = [
        {"id": "engine", "type": "assembly", "rev": "V3"},
        {"id": "block", "type": "part", "rev": "V8", "vtSnap": "base-block-V8"},
        {
            "id": "modal",
            "type": "analysis",
            "kind": "模态分析",
            "rev": "V8",
            "parent": "block",
            "input": "block",
            "solver": "CalculiX",
            "vtRun": "ENG-502",
            "vtCaeKey": _KEY,
            "vtSnap": "base-block-V8",
            "status": "已完成",
            "value": "638 Hz",
            "mesh": "M5",
            "cases": [
                {"id": "bare", "rev": "V8", "value": "638 Hz"},
                {"id": "old", "rev": "V7", "value": "609 Hz", "historic": True},
            ],
        },
        {"id": "stress", "type": "analysis", "kind": "静力分析", "value": "174 MPa"},
    ]
    control = {
        "id": "control",
        "uid": "control",
        "v": {"modes": 6, "scope": "最低阶次"},
    }
    config = {
        "version": 1,
        "mesh": "M5",
        "nodes": [control],
        "sets": [],
        "runs": [{"id": "FZ"}],
    }
    view = {"key": _KEY, "scope": _SCOPE, "mesh": "M5", "rev": "V8", "pid": "block"}
    system = {
        "systemKey": "ice",
        "nodes": nodes,
        "cae": {"modal": view},
        "activeCase": {},
        "ceData": {
            "configs": {_KEY: config},
            "meshes": [
                {
                    "id": "M5",
                    "scope": _SCOPE,
                    "input": {"scope": _SCOPE, "geometry": ["B1"]},
                }
            ],
        },
        "runs": [
            {"id": "ENG-502", "node": "modal", "value": "638 Hz", "accepted": True}
        ],
        "jobs": [{"id": "J", "node": "modal", "status": "done"}],
        "frozen": [{"id": "F", "node": "modal", "input": deepcopy(config)}],
    }
    return {
        "catalog": [["ICE", "发动机开发"]],
        "systems": [
            ["ice", "ICE", "发动机", "ICE-01", "engine"],
            ["other", "ICE", "副本", "ICE-02", "engine"],
        ],
        "states": {"ice": system, "other": deepcopy(system)},
        "index": "ice",
    }


def test_preview_apply_and_patch_only_target(state: State) -> None:
    original = deepcopy(state)
    preview = propose(state, *_TARGET)
    digest = preview["evidence"]
    assert json.loads(json.dumps(preview)) == {
        "before": 6,
        "after": 8,
        "evidence": digest,
        "revision": "V8",
        "mesh": "M5",
        "version": 1,
    }
    assert len(bytes.fromhex(digest)) == 32
    assert propose(json.loads(encode_state(state)), *_TARGET) == preview
    result = apply_modes(state, *_TARGET, digest)
    assert state == original
    expected = deepcopy(original)
    system = expected["states"]["ice"]
    node = system["nodes"][2]
    node.update(value="", status="待复算")
    del node["vtRun"]
    node["cases"][0]["value"] = ""
    config = system["ceData"]["configs"][_KEY]
    config["version"] = 2
    config["nodes"][0]["v"]["modes"] = 8
    assert result == expected
    patch = SessionPatch.parse(
        bytearray(
            json.dumps(
                {"expected_revision": 1, "states": {"ice": result["states"]["ice"]}}
            ).encode()
        )
    )
    assert json.loads(patch.merge(1, encode_state(state))) == expected
    with pytest.raises(ValueError, match="失效"):
        apply_modes(result, *_TARGET, digest)
    with pytest.raises(ValueError, match="重复"):
        apply_modes(result, *_TARGET, propose(result, *_TARGET)["evidence"])


@pytest.mark.parametrize("secondary", [True, False])
def test_user_case_without_demo_mesh(state: State, secondary: bool) -> None:
    system = state["states"]["ice"]
    del system["systemKey"]
    node = system["nodes"][2]
    node["id"] = "ana"
    del node["mesh"], node["cases"]
    if secondary:
        node["cases"] = [
            {"id": "default", "value": "638 Hz"},
            {"id": "alt", "externalCase": True, "rev": "V8", "value": "9 Hz"},
        ]
        system["activeCase"] = {"ana": "alt"}
    slot = "alt" if secondary else ""
    key = node["vtCaeKey"] = f'["local","ana","block","frequency","V8","{slot}",null]'
    system["cae"] = {
        "ana": {
            "key": key,
            "scope": '["local","block","V8","",null]',
            "mesh": "",
            "pid": "block",
            "rev": "V8",
        }
    }
    configs = system["ceData"]["configs"]
    configs[key] = deepcopy(configs[_KEY])
    configs[key]["mesh"] = ""
    args = ("ice", "ana", slot or "default", 24)
    result = apply_modes(state, *args, propose(state, *args)["evidence"])["states"][
        "ice"
    ]
    assert result["ceData"]["configs"][_KEY] == configs[_KEY]
    assert result["ceData"]["configs"][key]["nodes"][0]["v"]["modes"] == 24
    expected = deepcopy(node)
    target = expected["cases"][1] if secondary else expected
    target.update(status="待复算", value="")
    target.pop("vtRun", None)
    assert result["nodes"][2] == expected


@pytest.mark.parametrize(
    "change",
    [
        "new_mesh",
        "mesh_input",
        "settings",
        "version",
        "input",
        "snapshot",
        "step",
        "system",
        "modes",
    ],
)
def test_old_evidence_is_invalid(state: State, change: str) -> None:
    digest = propose(state, *_TARGET)["evidence"]
    system = state["states"]["ice"]
    source, node = system["nodes"][1:3]
    config = system["ceData"]["configs"][_KEY]
    mesh = system["ceData"]["meshes"][0]
    args = _TARGET
    match change:
        case "new_mesh":
            mesh["id"] = config["mesh"] = node["mesh"] = system["cae"]["modal"][
                "mesh"
            ] = "M6"
        case "mesh_input":
            mesh["input"]["geometry"] = ["B2"]
        case "settings":
            config["sets"].append({"id": "H04", "ids": ["F1"]})
        case "version":
            config["version"] += 1
        case "input":
            node["inputVersion"] = 1
        case "snapshot":
            node["vtSnap"] = source["vtSnap"] = "other"
        case "step":
            source["stepMesh"] = {
                "selected": 1,
                "versions": [{"mesh_id": "a"}, {"mesh_id": "b"}],
            }
        case "system":
            state["index"] = "other"
            args = ("other", "modal", "bare", 8)
        case "modes":
            args = ("ice", "modal", "bare", 9)
    before = deepcopy(state)
    assert propose(state, *args)["evidence"] != digest
    with pytest.raises(ValueError, match="失效"):
        apply_modes(state, *args, digest)
    assert state == before


@pytest.mark.parametrize(
    "problem",
    [
        "node",
        "case",
        "control",
        "mesh",
        "mapping",
        "wrong_key",
        "rev",
        "scope",
        "history",
        "missing",
        "disabled",
        "interval",
        "dimension",
        "active",
        "source",
    ],
)
def test_reject_ambiguous_or_read_only(state: State, problem: str) -> None:
    digest = propose(state, *_TARGET)["evidence"]
    system = state["states"]["ice"]
    node = system["nodes"][2]
    config = system["ceData"]["configs"][_KEY]
    control = config["nodes"][0]
    match problem:
        case "node":
            system["nodes"].append(deepcopy(node))
        case "case":
            node["cases"].append(deepcopy(node["cases"][0]))
        case "control":
            config["nodes"].append({"id": "other", "uid": "control"})
        case "mesh":
            system["ceData"]["meshes"].append({"id": "M5"})
        case "mapping":
            node["mappingIssue"] = "/private/secret"
        case "wrong_key":
            key = _KEY.replace("modal", "stress")
            system["cae"]["modal"]["key"] = node["vtCaeKey"] = key
            system["ceData"]["configs"][key] = config
        case "rev":
            system["nodes"][1]["rev"] = "V9"
        case "scope":
            system["ceData"]["meshes"][0]["input"]["scope"] = _SCOPE.replace("V8", "V9")
        case "history":
            node["cases"][0]["historic"] = True
        case "missing":
            del system["ceData"]
        case "disabled":
            control["disabled"] = True
        case "interval":
            control["v"]["scope"] = "频率区间"
        case "dimension":
            config["nodes"].append(
                {"id": "numerics", "v": {"subspace": "指定维数", "dimension": 8}}
            )
        case "active":
            system["activeCase"]["modal"] = "old"
        case "source":
            system.update(
                active="history", tabs=[{"key": "history", "k": "caeHistory"}]
            )
    before = deepcopy(state)
    with pytest.raises(ValueError, match="[一-龥]") as exc:
        propose(state, *_TARGET)
    assert "secret" not in str(exc.value)
    with pytest.raises(ValueError, match="[一-龥]"):
        apply_modes(state, *_TARGET, digest)
    assert state == before


@pytest.mark.parametrize("modes", [True, 0, -1, 25, 1.5, "8", None])
def test_mode_range_and_type(state: State, modes: Any) -> None:
    with pytest.raises(ValueError, match="整数"):
        propose(state, "ice", "modal", "bare", modes)


def test_non_modal_and_wrong_case(state: State) -> None:
    for node, case in [
        ("stress", "default"),
        ("engine", "default"),
        ("modal", "default"),
        ("modal", "old"),
    ]:
        with pytest.raises(ValueError, match="模态|工况"):
            propose(state, "ice", node, case, 8)


def test_trial_configuration_belongs_to_one_design_snapshot(state: State) -> None:
    system = state["states"]["ice"]
    source, node = system["nodes"][1:3]
    rev = "V8-T1"
    source.update(rev=rev, vtSnap="snap")
    node.update(rev=rev, vtSnap="snap")
    node["cases"][0]["rev"] = rev
    system["vt"] = {"parts": {"block": {"active": rev}}}
    key = node["vtCaeKey"] = '["local","modal","block","frequency","V8-T1","",4,"snap"]'
    scope = '["local","block","V8-T1","",4,"snap"]'
    system["cae"]["modal"].update(key=key, scope=scope, rev=rev)
    db = system["ceData"]
    db["configs"][key] = deepcopy(db["configs"][_KEY])
    db["meshes"][0].update(scope=scope, input={"scope": scope})
    digest = propose(state, *_TARGET)["evidence"]
    updated = apply_modes(state, *_TARGET, digest)["states"]["ice"]
    assert updated["ceData"]["configs"][_KEY] == db["configs"][_KEY]
    assert updated["ceData"]["configs"][key]["version"] == 2
    source["vtSnap"] = node["vtSnap"] = "another"
    with pytest.raises(ValueError, match="版本"):
        propose(state, *_TARGET)


def test_step_mesh_switch_and_shared_settings(state: State) -> None:
    system = state["states"]["ice"]
    source = system["nodes"][1]
    source["stepMesh"] = {
        "selected": 0,
        "versions": [{"mesh_id": "m1"}, {"mesh_id": "m2"}],
    }
    digest = propose(state, *_TARGET)["evidence"]
    source["stepMesh"]["selected"] = 1
    with pytest.raises(ValueError, match="失效"):
        apply_modes(state, *_TARGET, digest)
    system["cae"]["stress"] = {"key": _KEY}
    with pytest.raises(ValueError, match="歧义"):
        propose(state, *_TARGET)
