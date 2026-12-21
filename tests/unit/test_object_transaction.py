"""第 08、09 章 AC-013～017。隔离工作区的结构编辑、重送和中断恢复。"""

import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
from test_project_objects import _objects, _single, _state
from test_session_patch import SESSION, _client, _key
from vibe_engineering.workspace.project import ProjectStore
from vibe_engineering.workspace.project_state import (
    InvalidPatch,
    ObjectConflict,
    SessionPatch,
    encode_state,
)

type Data = dict[str, Any]
PART = {"id": "new", "type": "part", "name": "私有零件", "parent": "root", "rev": "V1"}
LINK = {"kind": "reference", "a": "new", "b": "part", "label": "私有关联"}


def _payload(base: int = 1, **changes: Any) -> Data:
    return {
        "expected_revision": base,
        "states": {},
        "transactions": {"a": {"base": base, **changes}},
    }


def _patch(data: Data) -> SessionPatch:
    return SessionPatch.parse(bytearray(json.dumps(data).encode()))


def _create() -> Data:
    return _payload(
        upserts={"new": PART},
        order=["root", "new", "part"],
        fields={
            "edges": [LINK],
            "selected": "new",
            "graph": {"pos": {"new": {"x": 15, "y": 2}}},
        },
    )


def test_api_create_move_unlink_and_remove_are_replayable(tmp_path: Path) -> None:
    store = ProjectStore(tmp_path)
    store.save(0, encode_state(_state()))
    first = _objects(store)
    with _client(tmp_path) as client:

        def edit(payload: Data, key: str) -> int:
            response = client.patch(SESSION, headers=_key(key), json=payload)
            assert response.status_code == 200, response.text
            return int(response.json()["revision"])

        assert edit(_create(), "create") == 2
        current = _objects(store)
        assert (
            list(current) == ["root", "new", "part"]
            and current["part"] == first["part"]
        )
        assert current["new"]["version"] == 1
        before = client.get(SESSION).json()
        move = _payload(2, fields={"graph": {"pos": {"new": {"x": 10, "y": 5}}}})
        assert edit(move, "position") == 3 and _objects(store) == current
        assert edit(_payload(3, fields={"edges": []}), "unlink") == 4
        assert edit(_payload(4, fields={"edges": [LINK]}), "undo") == 5
        assert _objects(store) == current
        assert (
            edit(_payload(5, upserts={"new": PART | {"parent": "part"}}), "move") == 6
        )
        assert _objects(store)["new"]["version"] == 2
        remove = _payload(
            6, remove=["new"], fields={"edges": [], "selected": "root"}, unset=["graph"]
        )
        assert edit(remove, "remove") == 7
        assert _objects(store) == first
        assert edit(_create(), "create") == 2
        assert client.get("/api/personal/recovery/2").json() == before
        receipt = client.post(
            SESSION + "/receipt",
            json=_create(),
            headers=_key("create") | {"X-VE-Method": "PATCH"},
        )
        assert receipt.json()["event_seq"] == receipt.json()["revision"] == 2
        assert (
            client.patch(SESSION, json=move, headers=_key("create")).json()["detail"][
                "code"
            ]
            == "REQUEST_ID_REUSED"
        )
        events = client.get("/api/personal/events?after=1").json()["events"]
        assert len(events) == 6 and "私有" not in str(events)
        assert events[0]["relation_changes"] == [
            {
                "kind": "reference",
                "change": "created",
                "source_id": "new",
                "target_id": "part",
                "system_id": "a",
            }
        ]
        assert events[1]["movements"] == [
            {"kind": "position", "object_id": "new", "system_id": "a"}
        ]
        assert events[4]["movements"][0]["kind"] == "parent"
        assert events[5]["object_changes"][0]["change"] == "deleted"
        assert events[5]["relation_changes"][0]["change"] == "deleted"
        assert not any(e["object_changes"] for e in events[1:4])
        assert _objects(store, "b")["root"]["version"] == 1


def test_merge_preserves_other_edits_and_conflicts_with_changed_endpoints(
    tmp_path: Path,
) -> None:
    store = ProjectStore(tmp_path)
    state = _state()
    part = state["states"]["a"]["nodes"][1]
    store.save(0, encode_state(state))
    validations = []

    def other_window(body: bytes) -> None:
        validations.append(body)
        if len(validations) == 1:
            assert store.patch(_single(part | {"rib": 5}), "other", lambda _: None) == 2

    add = _patch(_payload(upserts={"new": PART}))
    assert store.patch(add, "insert", other_window) == 3
    assert len(validations) == 2 and _objects(store)["new"]["version"] == 1
    state["states"]["a"]["nodes"] = [
        state["states"]["a"]["nodes"][0],
        part | {"rib": 5},
        PART,
    ]
    assert store.read() == (3, encode_state(state))
    assert (
        store.patch(_single(part | {"rib": 7}, 3, 3), "other-again", lambda _: None)
        == 4
    )
    with _client(tmp_path) as client:
        response = client.patch(
            SESSION, json=_payload(3, fields={"edges": [LINK]}), headers=_key("stale")
        )
        assert response.status_code == 409
        assert response.json()["detail"]["object_ids"] == ["part"]
    # 改回相同内容也已有新版本，旧连接不能跳过核对。
    assert store.patch(_single(part | {"rib": 5}, 4, 4), "revert", lambda _: None) == 5
    with pytest.raises(ObjectConflict):
        store.patch(
            _patch(_payload(3, fields={"edges": [LINK]})), "stale", lambda _: None
        )
    assert store.receipt("stale") is None
    assert store.snapshot()[3] == 5


@pytest.mark.parametrize(
    "invalid",
    [
        {"base": False, "remove": ["part"]},
        {"upserts": {"new": PART | {"id": "other"}}},
        {"remove": ["part", "part"]},
        {"upserts": {"new": PART}, "remove": ["new"]},
        {"fields": {"nodes": [PART]}},
        {"fields": {"edges": []}, "unset": ["edges"]},
        {"order": ["root"]},
        {"order": ["part", "part"]},
        {"remove": ["root"]},
        {"upserts": {"new": PART | {"parent": "absent"}}},
        {"upserts": {"part": {"id": "part", "type": "doc"}}},
        {"fields": {"edges": [LINK]}},
        {"fields": {"edges": [LINK | {"a": "part"}]}},
        {"fields": {"edges": [LINK | {"a": "root"}] * 2}},
        {"fields": {"edges": [LINK | {"a": "root", "kind": "ownership"}]}},
        {
            "fields": {
                "edges": [
                    {"a": "part", "b": "root", "kind": "data"},
                    {"a": "root", "b": "part", "kind": "data"},
                ]
            }
        },
    ],
)
def test_reject_illegal_objects_without_writes(tmp_path: Path, invalid: Data) -> None:
    store = ProjectStore(tmp_path)
    store.save(0, encode_state(_state()))
    start = store.snapshot()
    command = _payload()
    command["transactions"]["a"].update(invalid)
    with _client(tmp_path) as client:
        for data in (
            command,
            _create() | {"states": {"a": None}},
            _create() | {"objects": {"a": {"new": {"base": 1, "node": PART}}}},
        ):
            assert (
                client.patch(SESSION, json=data, headers=_key("bad")).status_code == 422
            )
    assert store.snapshot() == start and store.receipt("bad") is None


def test_geometry_replacement_is_atomic_and_checked(tmp_path: Path) -> None:
    store = ProjectStore(tmp_path)
    state = _state()
    target = {
        "id": "modal",
        "type": "analysis",
        "kind": "模态分析",
        "parent": "part",
        "input": "part",
        "rev": "V1",
        "inputVersion": 2,
    }
    state["states"]["a"]["nodes"].extend([PART, target])
    store.save(0, encode_state(state))
    edge = {
        "id": "e1",
        "a": "new",
        "b": "modal",
        "kind": "data",
        "input": "geometry",
        "output": "geometry",
        "port": "参与几何",
        "sourceRev": "V1",
        "targetRev": "V1",
        "sourceVersion": 0,
        "targetVersion": 2,
        "dataType": "geometry",
        "unit": "mm",
    }
    replace = {
        "modal": target
        | {"input": "new", "inputVersion": 3, "status": "待复核", "value": ""}
    }
    with pytest.raises(InvalidPatch):
        store.patch(_patch(_payload(fields={"edges": [edge]})), "bind", lambda _: None)
    for patch in (
        {"unit": "m"},
        {"targetVersion": 1},
        {"sourceRev": "V0"},
        {"targetCaseId": "other"},
    ):
        with pytest.raises(InvalidPatch):
            store.patch(
                _patch(_payload(fields={"edges": [edge | patch]}, upserts=replace)),
                "bind",
                lambda _: None,
            )
    assert store.snapshot()[0] == 1 and not store.receipt("bind")
    assert (
        store.patch(
            _patch(_payload(fields={"edges": [edge]}, upserts=replace)),
            "bind",
            lambda _: None,
        )
        == 2
    )
    assert _objects(store)["modal"]["version"] == 2
    assert _objects(store)["part"]["version"] == 1
    assert store.read(1) == (1, encode_state(state))
    disconnected = replace["modal"] | {
        "input": "",
        "inputVersion": 4,
        "status": "待补输入",
        "flowMissing": ["geometry"],
    }
    assert (
        store.patch(
            _patch(_payload(2, fields={"edges": []}, upserts={"modal": disconnected})),
            "detach",
            lambda _: None,
        )
        == 3
    )
    with pytest.raises(InvalidPatch):
        store.patch(
            _patch(
                _payload(
                    3,
                    fields={"edges": [edge]},
                    upserts={"modal": replace["modal"] | {"value": "fake"}},
                )
            ),
            "undo1",
            lambda _: None,
        )
    assert (
        store.patch(
            _patch(_payload(3, fields={"edges": [edge]}, upserts=replace)),
            "undo1",
            lambda _: None,
        )
        == 4
    )
    assert (
        store.patch(
            _patch(_payload(4, fields={"edges": []}, upserts={"modal": target})),
            "undo2",
            lambda _: None,
        )
        == 5
    )
    assert _objects(store)["modal"]["version"] == 5


@pytest.mark.parametrize("mode", ["analysis", "standalone", "doc"])
def test_workbench_and_legacy_edges_can_disconnect_and_undo(
    tmp_path: Path, mode: str
) -> None:
    store = ProjectStore(tmp_path)
    state = _state()
    system = state["states"]["a"]
    geometry = mode != "doc"
    target: Data = {
        "id": "child",
        "type": "analysis" if geometry else "doc",
        "parent": "part",
        "rev": "V1",
        "value": "old",
    }
    edge = {
        "a": "part",
        "b": "child",
        "kind": "data",
        "label": "几何输入" if geometry else "工程数据",
    }
    if geometry:
        target.update(input="part", standalone=False)
        if mode == "standalone":
            system["nodes"].append(
                target | {"standalone": True, "parent": "root", "input": "root"}
            )
        store.save(0, encode_state(state))
        assert (
            store.patch(
                _patch(_payload(fields={"edges": [edge]}, upserts={"child": target})),
                "create",
                lambda _: None,
            )
            == 2
        )
    else:
        system["nodes"].append(target)
        system["edges"] = [edge]
        store.save(0, encode_state(state))
    base, original = store.read()
    version = _objects(store)["child"]["version"]
    with pytest.raises(InvalidPatch):
        store.patch(
            _patch(_payload(base, fields={"edges": []})), "invalid", lambda _: None
        )
    depart = target | {"value": "", "status": "待复核", "inputVersion": 1}
    if geometry:
        depart.update(input="", status="待补输入", flowMissing=["geometry"])
    assert (
        store.patch(
            _patch(_payload(base, fields={"edges": []}, upserts={"child": depart})),
            "detach",
            lambda _: None,
        )
        == base + 1
    )
    assert (
        store.patch(
            _patch(
                _payload(base + 1, fields={"edges": [edge]}, upserts={"child": target})
            ),
            "restore",
            lambda _: None,
        )
        == base + 2
    )
    assert store.read() == (base + 2, original)
    assert _objects(store)["child"]["version"] == version + 2


def test_requirement_verdict_is_valid_document_evidence(tmp_path: Path) -> None:
    store = ProjectStore(tmp_path)
    state = _state()
    req = {"id": "req", "type": "req", "parent": "root", "rev": "V1"}
    doc = {"id": "doc", "type": "doc", "parent": "root", "rev": "V2"}
    state["states"]["a"]["nodes"].extend([req, doc])
    store.save(0, encode_state(state))
    edge = {
        "id": "e",
        "kind": "data",
        "a": "req",
        "b": "doc",
        "sourceRev": "V1",
        "targetRev": "V2",
        "sourceVersion": 0,
        "targetVersion": 0,
        "input": "evidence",
        "output": "verdict",
        "port": "分析依据",
        "dataType": "verdict",
        "unit": "1",
    }
    changed = doc | {"inputVersion": 1, "status": "待复核", "value": ""}
    assert (
        store.patch(
            _patch(_payload(fields={"edges": [edge]}, upserts={"doc": changed})),
            "evidence",
            lambda _: None,
        )
        == 2
    )
    assert _objects(store)["doc"]["version"] == 2


_CRASH = """
import os,sys
from pathlib import Path
from unittest.mock import patch
from vibe_engineering.workspace import project_files as files
from vibe_engineering.workspace.project import ProjectStore
from vibe_engineering.workspace.project_events import EventLog
from vibe_engineering.workspace.project_state import SessionPatch
root,stage=sys.argv[1:]
store=ProjectStore(Path(root))
def interrupt(fn):
    def invoke(*args,**kwargs):
        fn(*args,**kwargs)
        os._exit(73)
    return invoke
target,name={'write':(files,'write_file'),'publish':(files,'publish_path'),'register':(EventLog,'append')}[stage]
with patch.object(target,name,interrupt(getattr(target,name))):
    store.patch(SessionPatch.parse(bytearray(sys.stdin.buffer.read())),'create',lambda _:None)
"""


@pytest.mark.parametrize("stage", ["write", "publish", "register"])
def test_abrupt_exit_leaves_no_object_event_or_receipt(
    tmp_path: Path, stage: str
) -> None:
    store = ProjectStore(tmp_path)
    store.save(0, encode_state(_state()))
    start = store.snapshot()
    stopped = subprocess.run(
        [sys.executable, "-B", "-c", _CRASH, str(tmp_path), stage],
        capture_output=True,
        input=json.dumps(_create()).encode(),
        timeout=10,
        check=False,
    )
    assert stopped.returncode == 73, stopped.stderr
    store = ProjectStore(tmp_path)
    assert store.snapshot() == start and store.receipt("create") is None
    assert "new" not in _objects(store) and not store.events(1, 20)["events"]
    assert store.patch(_patch(_create()), "create", lambda _: None) == 2
    assert _objects(store)["new"]["version"] == 1 and store.snapshot()[3] == 2
