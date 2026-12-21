"""AC-007、016、071。隔离目录内用合成系统执行增量保存和历史回读。"""

import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from hashlib import sha256
from pathlib import Path
from threading import Barrier
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from vibe_engineering.api.personal import MAX_BODY_BYTES, personal_router
from vibe_engineering.workspace import project
from vibe_engineering.workspace.portable import BlobStore
from vibe_engineering.workspace.project_files import ProjectFiles

SESSION = "/api/personal/session"
RECOVERY = "/api/personal/recovery"
META = {
    "catalog": [["a", "样例", "builtin"], ["b", "自建", "user"]],
    "systems": [
        ["one", "a", "同名", "A", "gear", 1, "builtin"],
        ["two", "b", "同名", "B", "gear", 2, "user"],
    ],
    "future": {"收藏": ["two"]},
}


def _client(path: Path) -> TestClient:
    app = FastAPI()
    app.include_router(personal_router(path))
    return TestClient(app)


def _key(value: str) -> dict[str, str]:
    return {"Idempotency-Key": value}


def _system(value: object) -> dict[str, Any]:
    return {"nodes": [{"id": "root", "value": value}]}


def _seed() -> dict[str, Any]:
    return {
        "expected_revision": 0,
        "metadata": META,
        "index": "one",
        "states": {"one": _system(False), "two": _system(2)},
    }


def _init(client: TestClient) -> None:
    assert client.patch(SESSION, headers=_key("init"), json=_seed()).json() == {
        "revision": 1
    }


@pytest.mark.parametrize("other,expected", [("two", [200, 200]), ("one", [200, 409])])
def test_two_windows(tmp_path: Path, other: str, expected: list[int]) -> None:
    with _client(tmp_path) as client:
        _init(client)
    barrier = Barrier(2)

    def change(item: tuple[str, int]) -> int:
        key, number = item
        with _client(tmp_path) as window:
            barrier.wait(timeout=10)
            return window.patch(
                SESSION,
                headers=_key(str(number)),
                json={"expected_revision": 1, "states": {key: _system(number)}},
            ).status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(change, [("one", 3), (other, 4)])) == expected
    with _client(tmp_path) as reader:
        snapshot = reader.get(SESSION).json()
        if other == "two":
            assert snapshot["state"] == {
                **META,
                "index": "one",
                "states": {"one": _system(3), "two": _system(4)},
            }
        else:
            assert snapshot["revision"] == 2
            assert snapshot["state"]["states"]["two"] == _system(2)


def test_unseen_writes_and_explicit_view_changes(tmp_path: Path) -> None:
    with _client(tmp_path) as client:
        _init(client)
        meta = {**META, "future": {"收藏": []}}
        a = {
            "expected_revision": 1,
            "states": {"one": _system(0)},
            "metadata": meta,
            "index": "two",
        }
        b = {"expected_revision": 1, "states": {"two": _system(3)}}
        assert client.patch(SESSION, headers=_key("a"), json=a).json() == {
            "revision": 2
        }
        assert client.patch(SESSION, headers=_key("b"), json=b).json() == {
            "revision": 3
        }
        saved = client.get(SESSION).json()
        assert saved["state"]["index"] == "two"
        assert saved["state"]["future"] == meta["future"]
        stale_changes: list[dict[str, Any]] = [
            {
                "states": {"one": _system(4), "two": _system(5)},
                "bases": {"states": {"one": 1, "two": 3}},
            },
            {"states": {}, "metadata": META, "bases": {"metadata": 1}},
            {"states": {"one": None}, "bases": {"states": {"one": 1}}},
        ]
        for stale in stale_changes:
            r = client.patch(
                SESSION, headers=_key("c"), json={"expected_revision": 3, **stale}
            )
            assert r.status_code == 409
            assert r.json()["detail"]["revision"] == 3
        assert client.get(SESSION).json() == saved
        switch = {"expected_revision": 1, "states": {}, "index": "one"}
        assert client.patch(SESSION, headers=_key("view"), json=switch).json() == {
            "revision": 4
        }
        remove = {"expected_revision": 4, "states": {"two": None}}
        assert client.patch(SESSION, headers=_key("remove"), json=remove).json() == {
            "revision": 5
        }
        assert client.get(SESSION).json()["state"]["states"] == {"one": _system(0)}
        assert client.get(RECOVERY + "/3").json() == saved


def test_legacy_put_patch_retry_and_integrity(tmp_path: Path) -> None:
    state = {**META, "index": "one", "states": _seed()["states"]}
    initial = {"expected_revision": 0, "state": state}
    update = {"expected_revision": 1, "states": {"two": _system(3)}}
    with _client(tmp_path) as client:
        assert client.put(SESSION, headers=_key("put"), json=initial).json() == {
            "revision": 1
        }
        assert (
            client.patch(SESSION, headers=_key("put"), json=update).status_code == 409
        )
        assert client.patch(SESSION, headers=_key("patch"), json=update).json() == {
            "revision": 2
        }
        same = {"expected_revision": 1, "state": client.get(SESSION).json()["state"]}
        assert client.put(SESSION, headers=_key("patch"), json=same).status_code == 409
        assert client.put(
            SESSION, headers=_key("later"), json={**initial, "expected_revision": 2}
        ).json() == {"revision": 3}
    with _client(tmp_path) as reader:
        assert reader.put(SESSION, headers=_key("put"), json=initial).json() == {
            "revision": 1
        }
        reordered = dict(reversed(list(update.items())))
        assert reader.patch(SESSION, headers=_key("patch"), json=reordered).json() == {
            "revision": 2
        }
        repeated: list[dict[str, Any]] = [
            {"expected_revision": 2},
            {"index": "one"},
            {"states": {"two": _system(4)}},
        ]
        for change in repeated:
            assert (
                reader.patch(
                    SESSION, headers=_key("patch"), json={**update, **change}
                ).status_code
                == 409
            )
        assert reader.get(SESSION).json() == {"revision": 3, "state": state}
        with closing(sqlite3.connect(tmp_path / "data/project.sqlite")) as db, db:
            db.execute("UPDATE checkpoint SET patch_sha256=NULL WHERE revision=2")
        assert (
            reader.patch(SESSION, headers=_key("patch"), json=update).status_code == 503
        )
        assert reader.get(RECOVERY).json()["damaged"] == [2]


def test_invalid_or_missing_cad_and_damaged_base(tmp_path: Path) -> None:
    with _client(tmp_path) as client:
        assert client.patch(SESSION, json=_seed()).status_code == 422
        invalid: list[dict[str, Any]] = [
            {"expected_revision": False},
            {"states": []},
            {"states": {"one": {"nodes": []}}},
            {"states": {"missing": _system(3)}},
            {"index": "absent"},
            {"extra": []},
            {"metadata": {**META, "index": "two"}},
            {"metadata": None},
            {"index": None},
            {"bases": {"states": {"one": 1}}},
            {"bases": {"states": {"other": 0}}},
            {"bases": {"metadata": False}},
            {"bases": {"state": {}}},
            {"states": {"one": _system({"blob_sha256": "f" * 64})}},
        ]
        for changes in invalid:
            assert (
                client.patch(
                    SESSION, headers=_key("init"), json={**_seed(), **changes}
                ).status_code
                == 422
            )
        assert list(tmp_path.iterdir()) == []
        _init(client)
        update = {"expected_revision": 1, "states": {"two": _system(3)}}
        assert client.patch(SESSION, headers=_key("a"), json=update).is_success
        digest = client.get(RECOVERY).json()["checkpoints"][-1]["sha256"]
        ProjectFiles(tmp_path / "data").location(digest).write_bytes(b"bad")
        stale = {"expected_revision": 1, "states": {"one": _system(5)}}
        assert client.patch(SESSION, headers=_key("b"), json=stale).status_code == 503
        assert client.get(SESSION).json()["revision"] == 2
        assert client.get(RECOVERY).json()["damaged"] == [1]


def test_individual_requests_and_checkpoint_size(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with _client(tmp_path) as client:
        _init(client)
        large = _system("a" * 600_000)
        for revision, key in enumerate(("one", "two"), start=1):
            payload = {"expected_revision": revision, "states": {key: large}}
            assert client.patch(SESSION, headers=_key(key), json=payload).json() == {
                "revision": revision + 1
            }
        saved = client.get(SESSION)
        assert len(saved.content) > MAX_BODY_BYTES
        assert client.get(RECOVERY + "/3").json() == saved.json()
        assert client.get(RECOVERY).json()["damaged"] == []
        payload = {
            "expected_revision": 3,
            "states": {"one": _system("a" * MAX_BODY_BYTES)},
        }
        assert (
            client.patch(SESSION, headers=_key("oversize"), json=payload).status_code
            == 413
        )
        monkeypatch.setattr(project, "MAX_CHECKPOINT_BYTES", 1_210_000)
        payload["states"] = {"one": _system("a" * 620_000)}
        assert (
            client.patch(SESSION, headers=_key("oversize"), json=payload).status_code
            == 413
        )
        assert client.get(SESSION).json() == saved.json()


def test_old_session_migration_keeps_original(tmp_path: Path) -> None:
    path = tmp_path / "personal.sqlite3"
    body = json.dumps({**META, "states": _seed()["states"], "index": "one"}).encode()
    with closing(sqlite3.connect(path)) as db, db:
        db.execute(
            "CREATE TABLE session (id INTEGER PRIMARY KEY, revision INTEGER, body BLOB, digest BLOB)"
        )
        db.execute(
            "INSERT INTO session VALUES(1,7,?,?)", (body, sha256(b"7:" + body).digest())
        )
    before = path.read_bytes()
    with _client(tmp_path) as client:
        update = {"expected_revision": 7, "states": {"two": _system(4)}}
        assert (
            client.patch(
                SESSION, headers=_key("p"), json={**update, "index": "missing"}
            ).status_code
            == 422
        )
        assert list(tmp_path.iterdir()) == [path]
        assert client.patch(SESSION, headers=_key("p"), json=update).json() == {
            "revision": 8
        }
        assert client.get(RECOVERY + "/7").json()["state"] == json.loads(body)
    assert path.read_bytes() == before


def test_patch_rolls_back_receipt_and_schema_on_interruption(tmp_path: Path) -> None:
    path = tmp_path / "data/project.sqlite"
    with _client(tmp_path) as client:
        state = {**META, "index": "one", "states": _seed()["states"]}
        initial = {"expected_revision": 0, "state": state}
        assert client.put(SESSION, json=initial).is_success
        with closing(sqlite3.connect(path)) as db, db:
            db.execute(
                "CREATE TRIGGER interrupt AFTER INSERT ON checkpoint "
                "BEGIN SELECT RAISE(FAIL, '模拟中断'); END"
            )
        update = {"expected_revision": 1, "states": {"one": _system(4)}}
        assert (
            client.patch(SESSION, headers=_key("retry"), json=update).status_code == 503
        )
        with closing(sqlite3.connect(path)) as db, db:
            assert "patch_sha256" not in {
                row[1] for row in db.execute("PRAGMA table_info(checkpoint)")
            }
            db.execute("DROP TRIGGER interrupt")
        assert client.get(SESSION).json() == {"revision": 1, "state": state}
        assert client.patch(SESSION, headers=_key("retry"), json=update).json() == {
            "revision": 2
        }


def test_damaged_unmodified_cad_blocks_merged_checkpoint(tmp_path: Path) -> None:
    cad = BlobStore(tmp_path)
    content = b"synthetic"
    digest = sha256(content).hexdigest()
    with cad.staging() as folder:
        (folder / digest).write_bytes(content)
        cad.publish(folder, {digest: len(content)})
    seed = _seed()
    seed["states"]["one"] = _system({"blob_sha256": digest})
    with _client(tmp_path) as client:
        assert client.patch(SESSION, headers=_key("init"), json=seed).is_success
        (cad.objects / digest).write_bytes(b"syntheti!")
        update = {"expected_revision": 1, "states": {"two": _system(4)}}
        assert (
            client.patch(SESSION, headers=_key("partial"), json=update).status_code
            == 422
        )
        result = client.get(SESSION)
        assert result.json()["revision"] == 1
        assert result.headers["X-VE-CAD-Damaged"] == "1"
