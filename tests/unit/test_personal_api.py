"""M1 工作台会话回归。使用隔离目录、合成界面状态和真实 SQLite。"""

import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from hashlib import sha256
from pathlib import Path
from threading import Barrier
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from vibe_engineering.api.app import create_app
from vibe_engineering.api.personal import MAX_BODY_BYTES, personal_router
from vibe_engineering.workspace.project_files import ProjectFiles

URL = "/api/personal/session"
JSON = {"Content-Type": "application/json; charset=utf-8"}
EMPTY = {"revision": 0, "state": None}


def test_same_port_after_workspace_switch(tmp_path: Path) -> None:
    origin = "http://127.0.0.1:8765"
    with TestClient(create_app(tmp_path / "a"), base_url=origin) as first:
        response = first.get(URL)
        key = response.headers["x-ve-workspace"]
        assert response.headers["x-ve-kit"] == "0"
        assert response.headers["x-ve-archive"] == "0"
        assert response.headers["cache-control"] == "no-store"
    with TestClient(create_app(tmp_path / "b"), base_url=origin) as second:
        body = {"expected_revision": 0, "state": _state()}
        assert (
            second.put(URL, json=body, headers={"X-VE-Workspace": key}).status_code
            == 409
        )
        assert (
            second.put(
                URL, json=body, headers={"Origin": "http://localhost:9999"}
            ).status_code
            == 403
        )
        assert second.get(URL).json() == EMPTY
        assert not (tmp_path / "b").exists()


def test_ambiguous_command_headers_never_create_a_project(tmp_path: Path) -> None:
    work = tmp_path / "duplicate"
    with TestClient(create_app(work), base_url="http://localhost") as client:
        key = client.get(URL).headers["x-ve-workspace"]
        body = {"expected_revision": 0, "state": _state()}
        for name, value in (
            ("X-VE-Workspace", key),
            ("X-VE-Project-Id", "a" * 32),
            ("Idempotency-Key", "one"),
            ("Content-Type", "application/json"),
        ):
            for second in (value, "different"):
                headers = [(name, value), (name.lower(), second)]
                result = client.put(URL, json=body, headers=headers)
                assert result.status_code == 422 and "重复" in result.json()["detail"]
        for name in ("Origin", "Sec-Fetch-Site"):
            assert (
                client.put(
                    URL,
                    json=body,
                    headers=[(name, "http://localhost"), (name.lower(), "other")],
                ).status_code
                == 403
            )
        assert client.get(URL).json() == EMPTY
        assert not work.exists()


def test_personal_kit_only_exposes_editor_and_manual(tmp_path: Path) -> None:
    kit = tmp_path / "kit"
    (kit / "SolidCraft").mkdir(parents=True)
    (kit / "SolidCraft/embed.js").write_bytes(b"/* editor */")
    (kit / "02-开发文档.html").write_bytes(b"manual")
    (kit / "01-交互原型.html").write_bytes(b"fixture")
    app = create_app(tmp_path / "work", personal_kit=kit)
    with TestClient(app, base_url="http://127.0.0.1") as client:
        assert client.get(URL).headers["x-ve-kit"] == "1"
        assert client.get("/SolidCraft/embed.js").content == b"/* editor */"
        manual = client.get("/02-开发文档.html")
        assert manual.content == b"manual"
        assert "sandbox" in manual.headers["content-security-policy"]
        assert client.get("/01-交互原型.html").status_code == 404
        assert client.get("/api/iteration/validation").status_code == 404


def _client(workspace: Path) -> TestClient:
    app = FastAPI()
    app.include_router(personal_router(workspace))
    return TestClient(app)


def _state(label: str = "草稿") -> dict[str, Any]:
    return {
        "index": "ice",
        "catalog": [["ICE", "发动机开发"], ["E01", "新能源动力平台"]],
        "systems": [
            ["ice", "ICE", "总成", "ICE-01", "engine", 1],
            ["edu", "E01", "总成", "EDU-01", "drive"],
            ["new", "E01", "未打开", "NEW-01", "gear", -1],
        ],
        "states": {
            "ice": {
                "nodes": [{"id": "engine"}, {"id": "block", "name": "气缸体"}],
                "tabs": [{"k": "flow"}, {"k": "cad", "id": "block", "pinned": True}],
                "runs": [{"id": "DEMO-490", "value": "638 Hz"}],
                "graph": {"cam": [1.25, -2, 0], "draft": label},
                "active": "cad:block",
            },
            "edu": {"nodes": [{"id": "engine"}], "active": "flow:"},
        },
        "config": {"max": 2},
        "future": [{"未定义": None}, False],
    }


def test_missing_or_torn_cad_does_not_publish_a_checkpoint(tmp_path: Path) -> None:
    original = _state()
    changed = _state("带文件的草稿")
    doc = b"sample-cad" * 20000
    digest = sha256(doc).hexdigest()
    changed["states"]["ice"]["snaps"] = [{"data": {"ref": {"blob_sha256": digest}}}]
    request = {"expected_revision": 1, "state": changed}
    with TestClient(create_app(tmp_path), base_url="http://127.0.0.1") as client:
        _put(client, 0, original)
        assert client.put(URL, json=request).status_code == 422
        assert client.get(URL).json() == {"revision": 1, "state": original}
        assert client.put("/api/personal/blobs/" + digest, content=doc).is_success
        assert client.put(URL, json=request).json() == {"revision": 2}
        assert "x-ve-cad-damaged" not in client.get(URL).headers
        path = tmp_path / "data" / "cad" / "sha256" / digest
        path.write_bytes(doc[:-1] + b"!")
        damaged = client.get(URL)
        assert damaged.headers["x-ve-cad-damaged"] == "1"
        assert damaged.json()["revision"] == 2
        assert (
            client.put(URL, json=request | {"expected_revision": 2}).status_code == 422
        )
        earlier = client.get("/api/personal/recovery/1")
        assert "x-ve-cad-damaged" not in earlier.headers
        assert earlier.json()["state"] == original


def _put(client: TestClient, version: int, state: dict[str, Any]) -> None:
    r = client.put(URL, json={"expected_revision": version, "state": state})
    assert r.status_code == 200
    assert r.json() == {"revision": version + 1}


def test_round_trip_and_isolation(tmp_path: Path) -> None:
    one, two = tmp_path / "工作 区甲", tmp_path / "乙"
    marker = tmp_path / "must-not-run"
    state = _state(f"__import__('pathlib').Path({str(marker)!r}).touch()")
    state["future"].append("'); DROP TABLE session; --")
    with _client(one) as client:
        assert client.get(URL).json() == EMPTY
        assert not one.exists()
        _put(client, 0, state)
    with _client(two) as other, _client(one) as restarted:
        assert other.get(URL).json() == EMPTY
        _put(other, 0, _state("乙"))
        assert restarted.get(URL).json() == {"revision": 1, "state": state}
        state["index"] = "edu"
        _put(restarted, 1, state)
        assert other.get(URL).json() == {"revision": 1, "state": _state("乙")}
    with _client(one) as client:
        assert client.get(URL).json() == {"revision": 2, "state": state}
    assert not marker.exists()
    assert {p.name for p in one.iterdir()} == {"project.vibe", "data"}
    assert (one / "data/project.sqlite").is_file()


@pytest.mark.parametrize("revision", [0, 1])
def test_only_one_writer_wins(tmp_path: Path, revision: int) -> None:
    if revision:
        with _client(tmp_path) as client:
            _put(client, 0, _state())
    barrier = Barrier(2)

    def save(name: str) -> tuple[int, str]:
        with _client(tmp_path) as client:
            barrier.wait(timeout=10)
            r = client.put(
                URL, json={"expected_revision": revision, "state": _state(name)}
            )
            if r.status_code == 409:
                assert r.json()["detail"]["revision"] == revision + 1
            return r.status_code, name

    with ThreadPoolExecutor(max_workers=2) as pool:
        winner, loser = sorted(pool.map(save, ["甲", "乙"]))
    assert (winner[0], loser[0]) == (200, 409)
    with _client(tmp_path) as client:
        assert client.get(URL).json() == {
            "revision": revision + 1,
            "state": _state(winner[1]),
        }


def test_reject_invalid_without_replacing_session(tmp_path: Path) -> None:
    with _client(tmp_path) as client:
        _put(client, 0, _state())
        good = {"expected_revision": 1, "state": _state("不应写入")}
        for value in [False, True, -1, 1.0, "1", None]:
            assert (
                client.put(URL, json={**good, "expected_revision": value}).status_code
                == 422
            )
        for data in [
            {},
            {"state": _state()},
            {"expected_revision": 1},
            {**good, "path": "../"},
        ]:
            assert client.put(URL, json=data).status_code == 422
        changes: list[dict[str, Any]] = [
            {"index": 0, "states": []},
            {"index": "new"},
            {"states": {}},
            {"catalog": []},
            {"systems": ["ice"]},
            {"states": {"ice": None}},
            {"states": {"ice": {"nodes": []}}},
            {"states": {"ice": {"nodes": [{"id": "a"}, {"id": "a"}]}}},
            {"states": {**_state()["states"], "unknown": {"nodes": [{"id": "a"}]}}},
            {"states": {**_state()["states"], "edu": {"nodes": "x"}}},
        ]
        for patch in changes:
            assert (
                client.put(
                    URL, json={**good, "state": {**_state(), **patch}}
                ).status_code
                == 422
            )
        raw = json.dumps(good).encode()
        for bad in [
            b"{",
            b"\xff",
            b"NaN",
            b"Infinity",
            b"1e999",
            rb'"\ud800"',
            b'{"x":0,"x":1}',
            b"[" * 70 + b"]" * 70,
        ]:
            body = raw.replace(b'"max": 2', b'"max": ' + bad)
            assert client.put(URL, content=body, headers=JSON).status_code == 422
        for body in [b"[]", b"null", b'{"expected_revision":1,"state":null}']:
            assert client.put(URL, content=body, headers=JSON).status_code == 422
        assert (
            client.put(
                URL, content=raw, headers={"Content-Type": "text/plain"}
            ).status_code
            == 422
        )
        assert client.get(URL).json() == {"revision": 1, "state": _state()}


def test_stream_limit_counts_bytes_without_content_length(tmp_path: Path) -> None:
    raw = json.dumps(
        {"expected_revision": 1, "state": _state()}, ensure_ascii=False
    ).encode()
    padded = raw.ljust(MAX_BODY_BYTES)
    with _client(tmp_path) as client:
        _put(client, 0, _state("原稿"))
        assert (
            client.put(URL, content=iter([padded, b" "]), headers=JSON).status_code
            == 413
        )
        assert client.get(URL).json() == {"revision": 1, "state": _state("原稿")}
        assert client.put(URL, content=padded, headers=JSON).json() == {"revision": 2}


def test_write_interruption_rolls_back(tmp_path: Path) -> None:
    with _client(tmp_path) as client:
        _put(client, 0, _state())
        with closing(sqlite3.connect(tmp_path / "data/project.sqlite")) as db:
            db.execute(
                "CREATE TRIGGER interrupt AFTER INSERT ON checkpoint "
                "BEGIN SELECT RAISE(FAIL, '模拟中断'); END"
            )
        assert (
            client.put(
                URL, json={"expected_revision": 1, "state": _state("新")}
            ).status_code
            == 503
        )
    with _client(tmp_path) as client:
        assert client.get(URL).json() == {"revision": 1, "state": _state()}


def _legacy(root: Path, revision: int = 1) -> Path:
    """按旧版实际表结构写隔离样本，不读取开发者工作区。"""
    path = root / "personal.sqlite3"
    body = json.dumps(_state(), ensure_ascii=False, separators=(",", ":")).encode()
    digest = sha256(str(revision).encode() + b":" + body).digest()
    with closing(sqlite3.connect(path)) as db, db:
        db.execute(
            "CREATE TABLE session (id INTEGER PRIMARY KEY CHECK(id=1), "
            "revision INTEGER NOT NULL, body BLOB NOT NULL, digest BLOB NOT NULL)"
        )
        db.execute("INSERT INTO session VALUES(1, ?, ?, ?)", (revision, body, digest))
    return path


def test_legacy_migration_on_successful_put(tmp_path: Path) -> None:
    path = _legacy(tmp_path, 19)
    original = path.read_bytes()
    recovery = "/api/personal/recovery"
    with _client(tmp_path) as client:
        last = {"revision": 19, "state": _state()}
        assert client.get(URL).json() == last
        assert client.get(recovery + "/19").json() == last
        before = client.get(recovery).json()["checkpoints"]
        assert [p["revision"] for p in before] == [19]
        assert (
            client.put(
                URL, json={"expected_revision": 0, "state": _state()}
            ).status_code
            == 409
        )
        assert list(tmp_path.iterdir()) == [path]
        _put(client, 19, _state("新"))
    with _client(tmp_path) as client:
        assert client.get(URL).json() == {"revision": 20, "state": _state("新")}
        assert client.get(recovery + "/19").json() == last
        assert client.get(recovery).json()["checkpoints"][1:] == before
        assert client.get(recovery + "/18").status_code == 404
    assert path.read_bytes() == original


def test_invalid_legacy_state_with_consistent_digest(tmp_path: Path) -> None:
    path = _legacy(tmp_path)
    with closing(sqlite3.connect(path)) as db, db:
        db.execute(
            "UPDATE session SET body=?,digest=?",
            (b"{}", sha256(b"1:{}").digest()),
        )
    with _client(tmp_path) as client:
        assert client.get(URL).status_code == 503
        assert client.get("/api/personal/recovery").status_code == 503
        assert (
            client.put(
                URL, json={"expected_revision": 1, "state": _state()}
            ).status_code
            == 503
        )
    assert list(tmp_path.iterdir()) == [path]


def test_failed_legacy_migration_keeps_original(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = _legacy(tmp_path, 5)
    original = path.read_bytes()

    def fail(self: ProjectFiles, body: bytes) -> str:
        raise OSError("模拟迁移中断")

    with _client(tmp_path) as client, monkeypatch.context() as patch:
        patch.setattr(ProjectFiles, "publish", fail)
        assert (
            client.put(
                URL, json={"expected_revision": 5, "state": _state("新")}
            ).status_code
            == 503
        )
    assert list(tmp_path.iterdir()) == [path]
    with _client(tmp_path) as client:
        assert client.get(URL).json() == {"revision": 5, "state": _state()}
        _put(client, 5, _state("新"))
    assert path.read_bytes() == original


@pytest.mark.parametrize(
    "sql",
    [
        "DELETE FROM session",
        "UPDATE session SET body=x'7b7d'",
        "UPDATE session SET revision=2",
    ],
)
def test_corrupt_session_never_reset(tmp_path: Path, sql: str) -> None:
    path = _legacy(tmp_path)
    with closing(sqlite3.connect(path)) as db, db:
        db.execute(sql)
    before = path.read_bytes()
    with _client(tmp_path) as client:
        assert client.get(URL).status_code == 503
        assert (
            client.put(
                URL, json={"expected_revision": 0, "state": _state()}
            ).status_code
            == 503
        )
    assert path.read_bytes() == before
    assert list(tmp_path.iterdir()) == [path]


def test_refuse_linked_database(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    original = tmp_path / "elsewhere"
    original.write_bytes(b"")
    target = tmp_path / "personal.sqlite3"
    try:
        target.hardlink_to(original)
    except PermissionError:
        # Windows 沙箱可能不允许创建硬链接，此时模拟文件元数据。
        lstat = Path.lstat

        def linked_stat(path: Path) -> object:
            if path == target:
                return SimpleNamespace(st_mode=original.stat().st_mode, st_nlink=2)
            return lstat(path)

        monkeypatch.setattr(Path, "lstat", linked_stat)
    with _client(tmp_path) as client:
        assert client.get(URL).status_code == 503
        assert (
            client.put(
                URL, json={"expected_revision": 0, "state": _state()}
            ).status_code
            == 503
        )
    assert original.read_bytes() == b""
