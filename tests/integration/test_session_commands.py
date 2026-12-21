"""第 08、09 章。跨窗口保存、重连与工作区身份，只使用临时工程。"""

import json
import subprocess
import sys
from pathlib import Path

from fastapi.testclient import TestClient
from vibe_engineering.api.app import create_app

SESSION = "/api/personal/session"
RECEIPT = SESSION + "/receipt"
EVENTS = "/api/personal/events"
FIRST = {
    "expected_revision": 0,
    "state": {
        "index": "a",
        "catalog": [["P", "夹具"]],
        "systems": [["a", "P", "支架", "A01", "blank"]],
        "states": {"a": {"nodes": [{"id": "part"}], "memory": "private"}},
    },
}
EDIT = {
    "expected_revision": 1,
    "states": {"a": {"nodes": [{"id": "part", "rev": "V1"}]}},
}
KEY = {"Idempotency-Key": "write-1"}
PROJECT = "X-VE-Project-Id"


def client(root: Path) -> TestClient:
    return TestClient(create_app(root), base_url="http://localhost")


def test_read_empty_and_validate_queries(tmp_path: Path) -> None:
    root = tmp_path / "empty"
    with client(root) as api:
        initial = api.get(SESSION)
        assert initial.headers["X-VE-Event-Cursor"] == "0"
        assert PROJECT not in initial.headers
        assert api.get(EVENTS).json() == {
            "project_id": None,
            "cursor": 0,
            "events": [],
            "has_more": False,
        }
        assert api.get(RECEIPT, headers=KEY).status_code == 404
        result = api.post(RECEIPT, json=FIRST, headers={**KEY, "X-VE-Method": "PUT"})
        assert result.status_code == 404
        assert result.json()["detail"]["code"] == "RECEIPT_NOT_FOUND"
        for query in [
            "limit=0",
            "limit=101",
            "after=-1",
            "after=9223372036854775808",
            "workspace=other",
        ]:
            assert api.get(EVENTS + "?" + query).status_code == 422
        assert api.post(RECEIPT, json=FIRST, headers=KEY).status_code == 422
        assert api.put(SESSION, json=FIRST, headers={PROJECT: "bad"}).status_code == 422
        assert api.get(EVENTS, headers={"X-VE-Workspace": "other"}).status_code == 409
        assert not root.exists()


def test_lost_response_and_replay_after_restart(tmp_path: Path) -> None:
    with client(tmp_path) as api:
        first = api.put(SESSION, json=FIRST, headers=KEY)
        project = first.headers[PROJECT]
        headers = {PROJECT: project, "Idempotency-Key": "edit"}
        assert api.patch(SESSION, json=EDIT, headers=headers).json() == {"revision": 2}
        assert api.patch(SESSION, json=EDIT, headers=headers).json() == {"revision": 2}
    with client(tmp_path) as api:
        snap = api.get(SESSION)
        assert snap.headers[PROJECT] == project
        assert snap.headers["X-VE-Event-Cursor"] == "2"
        assert "X-VE-Event-Cursor" not in api.get("/api/personal/recovery/1").headers
        for method, body, original, revision in [
            ("PUT", FIRST, KEY, 1),
            ("PATCH", EDIT, headers, 2),
        ]:
            query = {**original, PROJECT: project, "X-VE-Method": method}
            receipt = api.get(RECEIPT, headers=query)
            assert receipt.json() == {
                "method": method,
                "request_id": original["Idempotency-Key"],
                "revision": revision,
                "event_seq": revision,
                "project_id": project,
            }
            assert api.post(RECEIPT, headers=query, json=body).json() == receipt.json()
            other = {**body, "expected_revision": 99}
            for rejected in [
                api.post(RECEIPT, headers=query, json=other),
                api.request(method, SESSION, headers=query, json=other),
            ]:
                assert rejected.status_code == 409
                assert rejected.json()["detail"]["code"] == "REQUEST_ID_REUSED"
        page = api.get(EVENTS + "?limit=1", headers=headers).json()
        assert page["has_more"] and page["cursor"] == 1
        assert page["events"][0]["systems"] == ["a"]
        assert "private" not in json.dumps(page)
        second = api.get(EVENTS + "?after=1", headers=headers).json()
        assert not second["has_more"] and second["cursor"] == 2
        assert second["events"][0]["request_id"] == "edit"
        assert (
            api.get(EVENTS + "?after=3", headers=headers).json()["detail"]["code"]
            == "RESYNC_REQUIRED"
        )
        assert api.get(SESSION).json() == snap.json()


def test_other_project_on_same_path_rejects_old_window(tmp_path: Path) -> None:
    root = tmp_path / "project"
    with client(root) as api:
        identity = api.put(SESSION, json=FIRST, headers=KEY).headers[PROJECT]
        root.rename(tmp_path / "saved")
        current = api.put(SESSION, json=FIRST, headers=KEY)
        assert current.headers[PROJECT] != identity
        foreign = {**KEY, PROJECT: identity}
        for result in [
            api.get(EVENTS, headers=foreign),
            api.get(RECEIPT, headers=foreign),
            api.patch(
                SESSION,
                json=EDIT,
                headers={PROJECT: identity, "Idempotency-Key": "edit"},
            ),
            api.put(SESSION, json={**FIRST, "expected_revision": 1}, headers=foreign),
        ]:
            assert result.status_code == 409
            assert result.json()["detail"]["code"] == "RESYNC_REQUIRED"
        assert api.get(SESSION).json()["revision"] == 1


def test_cli_and_browser_share_read_only_queries(tmp_path: Path) -> None:
    def run(command: str, args: dict[str, object], status: int = 0) -> object:
        result = subprocess.run(
            [
                sys.executable,
                "-X",
                "utf8",
                "-m",
                "vibe_engineering.cli",
                "--workspace",
                str(tmp_path),
                "session." + command,
                json.dumps(args),
            ],
            check=False,
            capture_output=True,
            encoding="utf-8",
            timeout=20,
        )
        assert result.returncode == status, result.stderr
        return json.loads(result.stdout)

    assert run("receipt", {"request_id": "missing"}, 1) == {
        "ok": False,
        "error": {"code": "RECEIPT_NOT_FOUND"},
    }
    assert not list(tmp_path.iterdir())
    with client(tmp_path) as api:
        project = api.put(SESSION, json=FIRST, headers=KEY).headers[PROJECT]
        assert run("events", {"project_id": project, "after": 0}) == {
            "ok": True,
            "data": api.get(EVENTS).json(),
        }
        assert run("receipt", {"project_id": project, "request_id": "write-1"}) == {
            "ok": True,
            "data": api.get(RECEIPT, headers=KEY).json(),
        }
        queries: list[tuple[str, str, dict[str, str | int]]] = [
            ("objects", "/objects", {"system_id": "a", "revision": 1}),
            ("history", "/objects/history", {"system_id": "a", "object_id": "part"}),
        ]
        for command, path, args in queries:
            assert run(command, {"project_id": project, **args}) == {
                "ok": True,
                "data": api.get("/api/personal" + path, params=args).json(),
            }
        assert run("objects", {"system_id": "a", "revision": 2}, 1) == {
            "ok": False,
            "error": {"code": "CHECKPOINT_NOT_FOUND"},
        }
        assert run("events", {"limit": True}, 1) == {
            "ok": False,
            "error": {"code": "INVALID_ARGUMENT"},
        }
        assert not (tmp_path / "flow.sqlite3").exists()
        assert api.get(SESSION).json()["revision"] == 1


def test_object_history_page_is_read_only_and_scoped(tmp_path: Path) -> None:
    objects = "/api/personal/objects"
    history = objects + "/history?system_id=a&object_id=part"
    with client(tmp_path) as api:
        project = api.put(SESSION, json=FIRST, headers=KEY).headers[PROJECT]
        assert (
            api.patch(
                SESSION, json=EDIT, headers={"Idempotency-Key": "edit"}
            ).status_code
            == 200
        )
        snapshot = api.get(SESSION).json()
        current = api.get(objects + "?system_id=a", headers={PROJECT: project}).json()
        assert current["indexed"] and current["objects"][0]["version"] == 2
        previous = api.get(objects + "?system_id=a&revision=1").json()
        assert previous["objects"][0]["version"] == 1
        assert api.get(objects + "?system_id=a&revision=3").status_code == 404
        page = api.get(history + "&limit=1").json()
        assert page["cursor"] == 1 and page["has_more"]
        assert page["history"][0]["sha256"] == previous["objects"][0]["sha256"]
        last = api.get(history + "&after=1").json()
        assert last["cursor"] == 2 and not last["has_more"]
        assert last["history"][0]["sha256"] == current["objects"][0]["sha256"]
        assert api.get(EVENTS + "?after=1").json()["events"][0]["object_changes"] == [
            {"system_id": "a", "object_id": "part", "version": 2, "change": "updated"}
        ]
        assert api.get(history + "&after=3").status_code == 409
        assert (
            api.get(
                history, headers={PROJECT: "00000000-0000-0000-0000-000000000000"}
            ).status_code
            == 409
        )
        for query in ["&limit=0", "&after=-1", "&include_private=true"]:
            assert api.get(history + query).status_code == 422
        assert api.get(SESSION).json() == snapshot


def test_node_edits_merge_across_clients_and_replay_after_restart(
    tmp_path: Path,
) -> None:
    with client(tmp_path) as api:
        initial = json.loads(json.dumps(FIRST))
        initial["state"]["states"]["a"]["nodes"].append({"id": "other"})
        first = api.put(SESSION, json=initial, headers=KEY)
        project = first.headers[PROJECT]

        def edit(key: str, name: str) -> dict[str, object]:
            return {
                "expected_revision": 1,
                "states": {},
                "objects": {"a": {key: {"base": 1, "node": {"id": key, "name": name}}}},
            }

        left = {PROJECT: project, "Idempotency-Key": "left"}
        right = {PROJECT: project, "Idempotency-Key": "right"}
        assert api.patch(SESSION, json=edit("part", "底板"), headers=left).json() == {
            "revision": 2
        }
        command = edit("other", "顶板")
        assert api.patch(SESSION, json=command, headers=right).json() == {"revision": 3}
    with client(tmp_path) as api:
        assert api.patch(SESSION, json=command, headers=right).json() == {"revision": 3}
        assert (
            api.post(
                RECEIPT, json=command, headers={**right, "X-VE-Method": "PATCH"}
            ).json()["revision"]
            == 3
        )
        newer = edit("part", "旧版覆盖")
        assert (
            api.patch(SESSION, json=newer, headers=right).json()["detail"]["code"]
            == "REQUEST_ID_REUSED"
        )
        unique = {PROJECT: project, "Idempotency-Key": "third"}
        assert api.patch(SESSION, json=newer, headers=unique).status_code == 409
        for malformed in [
            {**command, "states": {"a": None}},
            {
                **command,
                "objects": {"a": {"part": {"base": True, "node": {"id": "part"}}}},
            },
            {
                **command,
                "objects": {"a": {"part": {"base": 1, "node": {"id": "other"}}}},
            },
        ]:
            assert api.patch(SESSION, json=malformed, headers=unique).status_code == 422
        state = api.get(SESSION).json()
        assert state["revision"] == 3 and state["state"]["states"]["a"] == {
            "nodes": [{"id": "part", "name": "底板"}, {"id": "other", "name": "顶板"}],
            "memory": "private",
        }
        events = api.get(EVENTS + "?after=1").json()["events"]
        assert [x["object_changes"][0]["object_id"] for x in events] == [
            "part",
            "other",
        ]
