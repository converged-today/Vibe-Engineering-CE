"""第 08、09 章。只使用临时目录、合成系统与真实 SQLite 事务。"""

import json
import sqlite3
from contextlib import closing
from hashlib import sha256
from pathlib import Path
from typing import Any

import pytest
from vibe_engineering.workspace.project import Conflict, ProjectStore, ResyncRequired
from vibe_engineering.workspace.project_state import SessionPatch, encode_state


def _body(value: object = False) -> bytes:
    return encode_state(
        {
            "index": "b",
            "catalog": [["p", "未公开的项目名"]],
            "systems": [
                ["b", "p", "同名", "b", "gear"],
                ["a", "p", "同名", "a", "gear"],
            ],
            "states": {
                "a": {"nodes": [{"id": "root", "name": "隐私", "value": value}]},
                "b": {"nodes": [{"id": "root", "name": "隐私"}]},
            },
        }
    )


def _patch(expected: int, **changes: Any) -> SessionPatch:
    payload = {"expected_revision": expected, "states": {}, **changes}
    return SessionPatch.parse(bytearray(json.dumps(payload).encode()))


def _validated(_: bytes) -> None:
    pass


def test_empty_store_is_read_only_and_rejects_foreign_id(tmp_path: Path) -> None:
    root = tmp_path / "empty"
    store = ProjectStore(root)
    assert store.snapshot() == (0, None, None, 0)
    assert store.receipt("missing") is None
    assert store.events(0, 1) == {
        "project_id": None,
        "cursor": 0,
        "events": [],
        "has_more": False,
    }
    with pytest.raises(ResyncRequired):
        store.events(1, 10)
    with pytest.raises(ResyncRequired):
        store.events(0, 10, "old")
    with pytest.raises(ResyncRequired):
        store.receipt("key", "old")
    with pytest.raises(ResyncRequired):
        store.save(0, _body(), "key", project_id="old")
    with pytest.raises(ResyncRequired):
        store.patch(_patch(0, index="b"), "key", _validated, project_id="old")
    assert not root.exists()


def test_replay_and_cursors_only_show_actual_changes(tmp_path: Path) -> None:
    store = ProjectStore(tmp_path)
    assert store.save(0, _body(), "put") == 1
    rev, body, identity, cursor = store.snapshot()
    assert identity and (rev, body, cursor) == (1, _body(), 1)
    metadata = json.loads(_body())
    del metadata["states"], metadata["index"]
    change = _patch(1, states=json.loads(_body(0))["states"], metadata=metadata)
    assert store.patch(change, "patch", _validated, project_id=identity) == 2
    assert store.save(2, _body(0)) == 3
    assert store.save(0, _body(), "put") == 1
    assert store.patch(change, "patch", _validated) == 2
    with pytest.raises(Conflict):
        store.patch(_patch(1, index="a"), "patch", _validated)
    change_view = _patch(1, index="a", metadata={**metadata, "favorite": "私有内容"})
    assert store.patch(change_view, "view", _validated) == 4
    assert store.patch(_patch(4, states={"b": None}), "delete", _validated) == 5
    restarted = ProjectStore(tmp_path)
    assert restarted.snapshot()[3] == 5
    first = restarted.events(0, 2, identity)
    assert (
        first["cursor"] == 2 and first["has_more"] and first["project_id"] == identity
    )
    rest = restarted.events(2, 10)
    assert rest["cursor"] == 5 and not rest["has_more"]
    start, end = first["events"], rest["events"]
    assert isinstance(start, list) and isinstance(end, list)
    events = start + end
    assert [event["seq"] for event in events] == [1, 2, 3, 4, 5]
    assert [event["systems"] for event in events] == [["a", "b"], ["a"], [], [], ["b"]]
    assert [event["index_changed"] for event in events] == [
        True,
        False,
        False,
        True,
        False,
    ]
    assert [event["metadata_changed"] for event in events] == [
        True,
        False,
        False,
        True,
        False,
    ]
    assert [event["request_id"] for event in events] == [
        "put",
        "patch",
        None,
        "view",
        "delete",
    ]
    assert all(event["kind"] == "session.saved" for event in events)
    assert events[2]["object_changes"] == []
    for private in ("隐私", "私有内容", "未公开的项目名"):
        assert private not in str(events)
    assert restarted.receipt("put") == {
        "project_id": identity,
        "revision": 1,
        "request_id": "put",
        "method": "PUT",
        "fingerprint": sha256(_body()).hexdigest(),
        "event_seq": 1,
    }
    assert restarted.receipt("patch", identity) == {
        "project_id": identity,
        "revision": 2,
        "request_id": "patch",
        "method": "PATCH",
        "fingerprint": change.fingerprint,
        "event_seq": 2,
    }
    assert restarted.events(5, 2)["events"] == []
    for invalid in (-1, 6):
        with pytest.raises(ResyncRequired):
            restarted.events(invalid, 1)
    with pytest.raises(ValueError):
        restarted.events(0, 0)


def test_old_checkpoint_does_not_generate_history(tmp_path: Path) -> None:
    store = ProjectStore(tmp_path)
    store._initialize(None)
    with store._open(write=True) as project:
        project.register(17, _body(), "2026-01-01T00:00:00+00:00", "old-request")
    original = store.files.database.read_bytes()
    old_revision, old_body, identity, cursor = store.snapshot()
    assert identity and (old_revision, old_body, cursor) == (17, _body(), 0)
    assert store.events(0, 100)["events"] == []
    old = store.receipt("old-request")
    assert old is not None and old["event_seq"] is None
    assert store.files.database.read_bytes() == original
    assert store.save(17, _body(1), "first-new") == 18
    assert store.snapshot() == (18, _body(1), identity, 1)
    assert store.receipt("old-request") == old
    new = store.receipt("first-new")
    assert new is not None and (new["event_seq"], new["revision"]) == (1, 18)


def test_event_error_rolls_back_and_preserves_recovery(tmp_path: Path) -> None:
    store = ProjectStore(tmp_path)
    store.save(0, _body(), "initial")
    before = store.snapshot()
    with closing(sqlite3.connect(store.files.database)) as db, db:
        db.execute(
            "CREATE TRIGGER broken AFTER INSERT ON session_event BEGIN SELECT RAISE(FAIL,'interrupt'); END"
        )
    with pytest.raises(sqlite3.Error):
        store.patch(_patch(1, index="a"), "retry", _validated)
    assert store.receipt("retry") is None
    assert store.snapshot() == before
    with closing(sqlite3.connect(store.files.database)) as db, db:
        db.execute("DROP TRIGGER broken")
    assert store.patch(_patch(1, index="a"), "retry", _validated) == 2
    with closing(sqlite3.connect(store.files.database)) as db, db:
        db.execute("UPDATE session_event SET changes='{}' WHERE seq=2")
    with pytest.raises(OSError):
        store.events(0, 10)
    with pytest.raises(OSError):
        store.receipt("retry")
    with pytest.raises(OSError):
        store.snapshot()
    with pytest.raises(OSError):
        store.save(2, _body(), "blocked")
    assert store.recovery()["damaged"] == []
    assert store.read()[0] == 2
    assert store.read(1) == (1, _body())
    store.files.location(sha256(_body()).hexdigest()).write_bytes(b"torn")
    with pytest.raises(OSError):
        store.receipt("initial")


def test_project_swap_during_validation_cannot_publish(tmp_path: Path) -> None:
    work = tmp_path / "work"
    store = ProjectStore(work)
    store.save(0, _body(), "first")
    identity = store.snapshot()[2]

    def swap(_: bytes) -> None:
        work.rename(tmp_path / "previous")
        ProjectStore(work).save(0, _body(), "other")

    with pytest.raises(ResyncRequired):
        store.patch(_patch(1, index="a"), "same", swap, project_id=identity)
    with pytest.raises(ResyncRequired):
        store.save(1, _body(1), "same", project_id=identity)
    with pytest.raises(ResyncRequired):
        store.events(0, 2, identity)
    with pytest.raises(ResyncRequired):
        store.receipt("other", identity)
    assert store.snapshot()[0] == 1
    assert store.receipt("same") is None
