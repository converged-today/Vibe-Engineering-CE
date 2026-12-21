"""AC-007、013–016。临时工作区内验证对象身份、保存点与变更日志。"""

import json
import sqlite3
from contextlib import closing
from hashlib import sha256
from pathlib import Path
from typing import Any

import pytest
from vibe_engineering.workspace.project import (
    Conflict,
    MissingCheckpoint,
    ProjectStore,
    ResyncRequired,
)
from vibe_engineering.workspace.project_events import EventLog
from vibe_engineering.workspace.project_state import (
    InvalidPatch,
    SessionPatch,
    encode_state,
)


def _state() -> dict[str, Any]:
    return {
        "index": "a",
        "catalog": [["p", "一"], ["q", "二"]],
        "systems": [["a", "p", "同名", "A", "gear"], ["b", "q", "同名", "B", "gear"]],
        "states": {
            "a": {
                "nodes": [
                    {
                        "id": "root",
                        "name": "同名",
                        "type": "assembly",
                        "rev": "V1",
                        "parent": "",
                    },
                    {
                        "id": "part",
                        "type": "part",
                        "name": "支架",
                        "parent": "root",
                        "rib": 3,
                    },
                ]
            },
            "b": {
                "nodes": [
                    {
                        "id": "root",
                        "name": "同名",
                        "type": "assembly",
                        "rev": "V1",
                        "parent": "",
                    }
                ]
            },
        },
    }


def _objects(
    store: ProjectStore, system: str = "a", revision: int | None = None
) -> dict[str, Any]:
    rows = store.objects(system, revision)["objects"]
    assert isinstance(rows, list)
    return {row["object_id"]: row for row in rows}


def _patch(expected: int, states: dict[str, Any]) -> SessionPatch:
    return SessionPatch.parse(
        bytearray(
            json.dumps({"expected_revision": expected, "states": states}).encode()
        )
    )


def test_system_scoped_history_and_restore(tmp_path: Path) -> None:
    store = ProjectStore(tmp_path / "work")
    assert store.objects("a")["indexed"] is False
    assert store.object_history("a", "missing")["history"] == []
    assert not store.root.exists()
    data = _state()
    store.save(0, encode_state(data))
    initial = _objects(store)
    assert initial["part"]["version"] == 1 and initial["part"]["changed_revision"] == 1
    assert initial["part"]["parent"] == "root" and initial["root"]["rev"] == "V1"
    assert len(initial["part"]["sha256"]) == 64
    a = data["states"]["a"]
    a["nodes"].reverse()
    a["selected"] = "part"
    a["nodes"][0]["selected"] = True
    a["graph"] = {"cam": [1, 2], "pick": ["part"]}
    data["index"] = "b"
    store.save(1, encode_state(data))
    assert _objects(store) == initial
    a["nodes"][0]["rib"] = 4
    a["nodes"][1]["name"] = "新名"
    change = _patch(2, {"a": a})
    assert store.patch(change, "p", lambda _: None) == 3
    assert store.patch(change, "p", lambda _: None) == 3
    assert _objects(store)["part"]["version"] == 2
    assert _objects(store, "b")["root"]["name"] == "同名"
    assert _objects(store, "b")["root"]["version"] == 1
    assert _objects(store, revision=2) == initial
    assert store.patch(_patch(3, {"a": None}), "drop", lambda _: None) == 4
    assert _objects(store) == {}
    assert store.save(4, encode_state(_state())) == 5
    assert _objects(store)["part"]["version"] == 4
    page = store.object_history("a", "part", limit=2)
    assert page["has_more"] and page["cursor"] == 2
    first = page["history"]
    assert isinstance(first, list)
    assert [row["revision"] for row in first] == [1, 3]
    assert [row["change"] for row in first] == ["created", "updated"]
    tail = store.object_history("a", "part", after=2)
    assert not tail["has_more"] and tail["cursor"] == 4
    assert tail["history"] == [
        {"revision": 4, "version": 3, "change": "deleted", "sha256": None},
        {
            "revision": 5,
            "version": 4,
            "change": "created",
            "sha256": initial["part"]["sha256"],
        },
    ]
    with pytest.raises(ResyncRequired):
        store.object_history("a", "part", after=5)
    with pytest.raises(ResyncRequired):
        store.object_history("a", "part", "other")
    with pytest.raises(ResyncRequired):
        store.objects("a", project_id="other")
    with pytest.raises(MissingCheckpoint):
        store.objects("a", 10)


def test_viewing_trial_does_not_create_a_design_version(tmp_path: Path) -> None:
    store = ProjectStore(tmp_path)
    data = _state()
    state = data["states"]["a"]
    part: dict[str, Any] = {
        "active": "V1",
        "view": "V1",
        "adopted": "V1",
        "entries": {
            "V1": {"records": [{"id": "design"}]},
            "V1-T1": {"records": [{"id": "trial"}]},
        },
    }
    state["vt"] = {"parts": {"part": part}}
    state["nodes"].extend(
        [
            {
                "id": "check",
                "type": "analysis",
                "input": "part",
                "rev": "V1",
                "value": "25",
            },
            {"id": "doc", "type": "doc"},
            {"id": "req", "type": "req"},
        ]
    )
    state["lib"] = {"docs": {"doc": {"body": "文档正文"}}, "req": {"req": {"list": []}}}
    store.save(0, encode_state(data))
    part["active"] = part["view"] = "V1-T1"
    part["entries"]["V1"]["focus"] = {"check": "first"}
    state["nodes"][1].update(rev="V1-T1", rib=5, vtSnap="trial")
    state["nodes"][2].update(rev="V1-T1", value="20", vtSnap="trial", status="完成")
    state["lib"]["docs"]["doc"].update(editing=True, draft="草稿")
    store.save(1, encode_state(data))
    assert all(row["version"] == 1 for row in _objects(store).values())
    part["entries"]["V1-T1"]["records"].append({"id": "new", "rib": 6})
    state["lib"]["docs"]["doc"]["body"] = "文档更新"
    state["lib"]["req"]["req"]["list"].append({"id": "指标", "limit": 5})
    store.save(2, encode_state(data))
    assert {k for k, row in _objects(store).items() if row["version"] == 2} == {
        "part",
        "doc",
        "req",
    }
    events = store.events(1, 2)["events"]
    assert isinstance(events, list) and events[0]["object_changes"] == []
    assert events[1]["object_changes"] == [
        {"system_id": "a", "object_id": key, "version": 2, "change": "updated"}
        for key in ("doc", "part", "req")
    ]
    assert not any(
        secret in str(events) for secret in ("文档更新", "指标", "草稿", "支架")
    )


def test_existing_checkpoint_has_no_fabricated_versions(tmp_path: Path) -> None:
    store = ProjectStore(tmp_path)
    store._initialize(None)
    with store._open(write=True) as project:
        project.register(17, encode_state(_state()), "2026-01-01T00:00:00+00:00", None)
        EventLog(project.db, project.project_id).append(
            17, '{"systems":["a","b"],"metadata_changed":true,"index_changed":true}'
        )
    before = store.files.database.read_bytes()
    assert _objects(store)["root"]["version"] is None
    assert store.object_history("b", "root")["history"] == []
    assert before == store.files.database.read_bytes()
    a = _state()["states"]["a"]
    a["nodes"][1]["rib"] = 6
    assert store.patch(_patch(17, {"a": a}), "edit", lambda _: None) == 18
    events = store.events(0, 2)["events"]
    assert isinstance(events, list) and events[0]["object_changes"] == []
    assert events[1]["revision"] == 18 and events[1]["seq"] == 2
    assert _objects(store, revision=17)["part"]["changed_revision"] is None
    b = _objects(store, "b")["root"]
    assert store.object_history("b", "root")["history"] == [
        {"revision": 18, "version": 1, "change": "baseline", "sha256": b["sha256"]}
    ]


def test_object_index_failure_rolls_back_and_preserves_history(tmp_path: Path) -> None:
    store = ProjectStore(tmp_path)
    body = encode_state(_state())
    store.save(0, body)
    a = _state()["states"]["a"]
    a["nodes"][1]["rib"] = 5
    change = _patch(1, {"a": a})
    with closing(sqlite3.connect(store.files.database)) as db, db:
        db.execute(
            "CREATE TRIGGER interrupt AFTER INSERT ON object_version BEGIN SELECT RAISE(FAIL,'stop'); END"
        )
    with pytest.raises(sqlite3.Error):
        store.patch(change, "retry", lambda _: None)
    assert store.snapshot()[0] == store.events(0, 10)["cursor"] == 1
    assert store.object_history("a", "part")["cursor"] == 1
    assert store.receipt("retry") is None
    with closing(sqlite3.connect(store.files.database)) as db, db:
        db.execute("DROP TRIGGER interrupt")
    assert store.patch(change, "retry", lambda _: None) == 2
    with closing(sqlite3.connect(store.files.database)) as db, db:
        db.execute("UPDATE object_version SET sha256='broken' WHERE revision=2")
    with pytest.raises(OSError):
        store.object_history("a", "part")
    with pytest.raises(OSError):
        store.objects("a")
    assert store.read(1) == (1, body)
    assert _objects(store, revision=1)["part"]["version"] == 1


def _edit(expected: int, objects: object, **extra: Any) -> SessionPatch:
    payload = {"expected_revision": expected, "states": {}, "objects": objects, **extra}
    return SessionPatch.parse(bytearray(json.dumps(payload).encode()))


def _single(node: dict[str, Any], base: int = 1, expected: int = 1) -> SessionPatch:
    return _edit(expected, {"a": {node["id"]: {"base": base, "node": node}}})


def test_parallel_updates_inside_one_system_and_retry(tmp_path: Path) -> None:
    store = ProjectStore(tmp_path)
    data = _state()
    store.save(0, encode_state(data))
    a = data["states"]["a"]
    root, part = a["nodes"]
    rename = _single({**root, "name": "更新对象"})
    resize = _single({**part, "rib": 5})
    validated = []

    def interleaved(body: bytes) -> None:
        # 第一个请求正在写锁外复核 CAD 时，另一个窗口完成同系统的不同节点保存。
        validated.append(body)
        if len(validated) == 1:
            assert store.patch(resize, "resize", lambda _: None) == 2

    assert store.patch(rename, "rename", interleaved) == 3
    assert len(validated) == 2
    a["nodes"] = [{**root, "name": "更新对象"}, {**part, "rib": 5}]
    assert store.read() == (3, encode_state(data))
    assert _objects(store, "b")["root"]["version"] == 1
    assert store.patch(resize, "resize", lambda _: pytest.fail("重送不再次执行")) == 2
    assert store.patch(rename, "rename", lambda _: None) == 3
    receipt = store.receipt("rename")
    assert receipt and receipt["fingerprint"] == rename.fingerprint
    assert receipt["revision"] == receipt["event_seq"] == 3
    for stale, request in [
        (_single({**part, "rib": 9}, expected=3), "stale"),
        (_single({**part, "rib": 5}, base=3, expected=3), "resize"),
        (_single({**root, "name": "新名"}), "other"),
    ]:
        with pytest.raises(Conflict):
            store.patch(stale, request, lambda _: None)
    assert store.snapshot()[3] == 3
    events = store.events(1, 10)["events"]
    assert isinstance(events, list)
    assert [e["object_changes"] for e in events] == [
        [{"system_id": "a", "object_id": key, "version": 2, "change": "updated"}]
        for key in ("part", "root")
    ]
    # 两个系统中存在同名同 ID 节点。不同系统可同时使用节点更改和整系统替换。
    b = data["states"]["b"]
    b["nodes"][0]["name"] = "独立项目"
    both = _edit(
        3,
        {
            "a": {
                "root": {"base": 3, "node": root},
                "part": {"base": 2, "node": part},
            }
        },
        states={"b": b},
        bases={"states": {"b": 1}},
        index="b",
    )
    assert store.patch(both, "mixed", lambda _: None) == 4
    assert _objects(store)["root"]["name"] == root["name"]
    assert _objects(store, "b")["root"]["name"] == "独立项目"
    assert _objects(store)["part"]["version"] == 3


def test_object_base_checks_projection_library_and_recreation(tmp_path: Path) -> None:
    data = _state()
    state = data["states"]["a"]
    doc = {"id": "doc", "type": "doc", "name": "说明"}
    state["nodes"].append(doc)
    state["lib"] = {"docs": {"doc": {"body": "初始正文"}}}
    store = ProjectStore(tmp_path)
    store.save(0, encode_state(data))
    state["nodes"][0]["selected"] = True
    state["lib"]["docs"]["doc"]["body"] = "新正文"
    state["nodes"].pop(1)
    store.save(1, encode_state(data))
    root, part = _state()["states"]["a"]["nodes"]
    for target in [root, doc, part]:
        with pytest.raises(Conflict):
            store.patch(
                _single({**target, "name": "不允许覆盖"}), "stale", lambda _: None
            )
    state["nodes"].insert(1, part)
    store.save(2, encode_state(data))
    assert _objects(store)["part"]["version"] == 3
    with pytest.raises(Conflict):
        store.patch(_single({**part, "rib": 9}), "stale", lambda _: None)
    assert store.snapshot()[0] == 3


def test_object_base_missing_corrupt_or_unknown(tmp_path: Path) -> None:
    store = ProjectStore(tmp_path)
    body = encode_state(_state())
    store._initialize(None)
    with store._open(write=True) as project:
        project.register(17, body, "2026-01-01T00:00:00+00:00", None)
    root, part = _state()["states"]["a"]["nodes"]
    with pytest.raises(Conflict):
        store.patch(_single(part, base=16, expected=17), "no-base", lambda _: None)
    with pytest.raises(InvalidPatch):
        store.patch(_single({"id": "new"}, base=17, expected=17), "new", lambda _: None)
    rename = _single({**root, "name": "新名称"}, base=17, expected=17)
    assert store.patch(rename, "rename", lambda _: None) == 18
    update = _single({**part, "rib": 5}, base=17, expected=18)
    original = store.files.location(sha256(body).hexdigest())
    original.write_bytes(b"bad")
    with pytest.raises(OSError):
        store.patch(update, "bad", lambda _: None)
    assert store.receipt("bad") is None
    assert store.snapshot()[0] == 18
    original.write_bytes(body)
    assert store.patch(update, "valid", lambda _: None) == 19


def test_object_patch_rejects_illegal_payloads_and_relationship_changes(
    tmp_path: Path,
) -> None:
    store = ProjectStore(tmp_path)
    data = _state()
    state = data["states"]["a"]
    node = {"id": "test", "type": "analysis", "parent": "root", "input": "part"}
    state["nodes"].append(node)
    store.save(0, encode_state(data))
    update = {"base": 1, "node": node}
    objects = {"a": {"test": update}}
    invalid_inputs: list[object] = [
        None,
        [],
        {},
        {"a": {}},
        {"a": []},
        {"a": {"test": None}},
    ]
    for invalid in invalid_inputs:
        with pytest.raises(ValueError):
            _edit(1, invalid)
    for edit in [
        {"node": node},
        {"base": 1},
        {**update, "extra": 1},
        {**update, "node": None},
        {**update, "node": {"id": "other"}},
        *({**update, "base": v} for v in (True, 1.0, 0, 2, "1")),
    ]:
        with pytest.raises(ValueError):
            _edit(1, {"a": {"test": edit}})
    with pytest.raises(ValueError):
        _edit(1, objects, states={"a": state})
    with pytest.raises(ValueError):
        _edit(1, objects, bases={"states": {"a": 1}})
    changes: list[dict[str, Any]] = [
        {"parent": "part"},
        {"input": None},
        {"type": "part"},
    ]
    for change in changes:
        with pytest.raises(InvalidPatch):
            store.patch(_single({**node, **change}), "illegal", lambda _: None)
    with pytest.raises(InvalidPatch):
        store.patch(_single({"id": "test"}), "incomplete", lambda _: None)
    assert store.read() == (1, encode_state(data))


def test_legacy_single_external_mesh_keeps_original_digest(tmp_path: Path) -> None:
    store = ProjectStore(tmp_path)
    data = _state()
    state = data["states"]["a"]
    state["vt"] = {
        "parts": {"part": {"active": "V1", "entries": {"V1": {}, "V1-T1": {}}}}
    }
    node: dict[str, Any] = {
        "id": "check",
        "type": "analysis",
        "parent": "part",
        "input": "part",
        "rev": "V1",
        "solver": "CalculiX",
        "externalMesh": {"unit": "mm"},
        "externalBinding": {"model": "old"},
        "cases": [{"id": "default", "name": "主工况", "rev": "V1", "value": "2"}],
    }
    state["nodes"].append(node)
    # 原版以当前节点为准，分析的求解器、修订和工况结果不进入摘要。
    old_projection = {k: v for k, v in node.items() if k not in {"solver", "rev"}}
    old_projection["cases"] = [{"id": "default", "name": "主工况"}]
    old_digest = sha256(
        json.dumps(
            {"node": old_projection},
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        ).encode()
    ).hexdigest()
    store.save(0, encode_state(data))
    assert _objects(store)["check"]["sha256"] == old_digest
    node["externalCaseSchema"] = 1
    store.save(1, encode_state(data))
    assert _objects(store)["check"]["version"] == 2
    assert _objects(store, revision=1)["check"]["sha256"] == old_digest
    entries = state["vt"]["parts"]["part"]["entries"]
    entries["V1"]["states"] = {"check": dict(node)}
    state["vt"]["parts"]["part"]["active"] = "V1-T1"
    node["rev"] = "V1-T1"
    for key in ("externalMesh", "externalBinding"):
        del node[key]
    store.save(2, encode_state(data))
    assert _objects(store)["check"]["version"] == 2


@pytest.mark.parametrize("marker", [True, False])
def test_external_cases_follow_design_and_not_current_view(
    tmp_path: Path, marker: bool
) -> None:
    store = ProjectStore(tmp_path)
    data = _state()
    state = data["states"]["a"]

    def inputs(rev: str) -> dict[str, Any]:
        return {
            "rev": rev,
            "solver": "CalculiX",
            "externalMesh": {"unit": "mm", "source": rev},
            "externalBinding": {"model": rev},
            "cases": [
                {"id": "default", "name": "主工况", "rev": rev, "value": "1"},
                {
                    "id": "extra",
                    "name": "附加工况",
                    "rev": rev,
                    "externalCase": True,
                    "solver": "CalculiX",
                    "externalMesh": {"source": rev + "-extra"},
                    "externalBinding": {"model": rev + "-extra"},
                },
            ],
        }

    node = {
        "id": "check",
        "type": "analysis",
        "parent": "part",
        "input": "part",
        "externalSubmissions": [{"ticket": "original"}],
        **inputs("V1"),
    }
    if marker:
        node["externalCaseSchema"] = 1
    state["nodes"].append(node)
    inactive = inputs("V1-T1")
    entries: dict[str, Any] = {"V1": {}, "V1-T1": {"states": {"check": inactive}}}
    variants: dict[str, Any] = {"active": "V1", "view": "V1", "entries": entries}
    state["vt"] = {"parts": {"part": variants}}
    store.save(0, encode_state(data))
    initial = _objects(store)["check"]
    # remember() 将离开方案写入对应状态，活动方案上的旧缓存可能已过时。
    archived = inputs("V1")
    archived["externalSubmissions"] = [{"ticket": "ignored"}]
    entries["V1"]["states"] = {"check": archived}
    variants["active"] = "V1-T1"
    node.update(inputs("V1-T1"))
    node["cases"][1].update(status="已完成", value="2")
    state["activeCase"] = {"check": "extra"}
    inactive["externalBinding"] = {"model": "ignored-cache"}
    store.save(1, encode_state(data))
    assert _objects(store)["check"]["sha256"] == initial["sha256"]
    assert _objects(store)["check"]["version"] == 1
    stale = _single({**node, "name": "未见新绑定"}, 2, 2)
    archived["cases"][1]["externalBinding"] = {"model": "replaced"}
    store.save(2, encode_state(data))
    with pytest.raises(Conflict):
        store.patch(stale, "stale", lambda _: None)
    node["externalBinding"] = {"model": "new"}
    store.save(3, encode_state(data))
    node["cases"][1]["solver"] = "other"
    store.save(4, encode_state(data))
    archived["externalMesh"]["unit"] = "m"
    store.save(5, encode_state(data))
    assert _objects(store)["check"]["version"] == 5
    assert _objects(store)["part"]["version"] == 1
    events = store.events(1, 10)["events"]
    assert isinstance(events, list) and events[0]["object_changes"] == []
    for version, event in enumerate(events[1:], 2):
        assert event["object_changes"] == [
            {
                "system_id": "a",
                "object_id": "check",
                "version": version,
                "change": "updated",
            }
        ]
    assert "replaced" not in str(events)
