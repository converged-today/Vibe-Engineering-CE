"""同一工作区的 API、命令行与事务边界。"""

import json
import sqlite3
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from threading import Barrier
from typing import TYPE_CHECKING

import pytest
from fastapi.testclient import TestClient
from vibe_engineering.api.app import create_app
from vibe_engineering.workspace.store import FlowStore

if TYPE_CHECKING:
    from httpx2 import Response

BASE_URL = "http://127.0.0.1:8765"
ACCEPT = {"run_id": "A", "expected_revision": 0}


def client(root: Path) -> TestClient:
    return TestClient(create_app(root), base_url=BASE_URL)


def test_queries_do_not_create_legacy_database(tmp_path: Path) -> None:
    root = tmp_path / "查询"
    with client(root) as api:
        assert api.get("/api/status").status_code == 200
        assert (
            api.post(
                "/api/commands/preview_limit",
                json={"expected_revision": 0, "limit_hz": "520"},
            ).status_code
            == 200
        )
        assert api.post("/api/commands/unknown", json={}).status_code == 404
        assert not root.exists()
        assert api.get("/api/personal/session").status_code == 200
        assert api.get("/api/status").status_code == 200
        assert not (root / "flow.sqlite3").exists()
    subprocess.run(
        [
            sys.executable,
            "-m",
            "vibe_engineering.cli",
            "--workspace",
            str(root),
            "status",
        ],
        check=True,
        capture_output=True,
        timeout=20,
    )
    assert not (root / "flow.sqlite3").exists()


def test_preview_restart_and_cli_share_only_the_selected_workspace(
    tmp_path: Path,
) -> None:
    root = tmp_path / "本机 工程"
    change = {"expected_revision": 1, "limit_hz": "520"}
    with client(root) as api:
        initial = api.get("/api/status").json()
        saved = api.post("/api/commands/accept", json=ACCEPT).json()
        assert saved["diff"] == {"from_revision": 0, "to_revision": 1}
        preview = api.post("/api/commands/preview_limit", json=change).json()
        assert preview["diff"] is None
        assert preview["data"]["summary"]["verdict"] == "failed"
        assert preview["data"]["summary"]["items"][1]["candidates"] == [
            {"run_id": "F", "margin": "-33.8"}
        ]
        assert preview["data"]["project"] == saved["data"]["project"]

    with client(root) as reopened, client(tmp_path / "其他工程") as other:
        assert reopened.get("/api/status").json()["data"] == saved["data"]
        command = [
            sys.executable,
            "-X",
            "utf8",
            "-m",
            "vibe_engineering.cli",
            "--workspace",
            str(root),
            "set_limit",
            json.dumps(change),
        ]
        result = subprocess.run(
            command,
            cwd=root,
            capture_output=True,
            encoding="utf-8",
            check=True,
            timeout=20,
        )
        updated = json.loads(result.stdout)["data"]
        assert updated["summary"] == preview["data"]["summary"]
        assert reopened.get("/api/status").json()["data"] == updated
        assert other.get("/api/status").json() == initial


def test_failed_first_command_does_not_leave_empty_database(tmp_path: Path) -> None:
    with client(tmp_path) as api:
        before = api.get("/api/status").json()
        stale = api.post("/api/commands/accept", json={**ACCEPT, "expected_revision": 5})
        assert stale.status_code == 409
        assert api.get("/api/status").json() == before
        assert api.post("/api/commands/accept", json=ACCEPT).status_code == 200
        db = tmp_path / "flow.sqlite3"
        db.rename(tmp_path / "moved.sqlite3")
        assert api.get("/api/status").status_code == 503
        assert api.post("/api/commands/accept", json=ACCEPT).status_code == 503
        assert not db.exists()


def test_concurrent_first_open_and_writes_commit_once(tmp_path: Path) -> None:
    root = tmp_path / "新工作区"
    start = Barrier(2)

    def submit() -> "Response":
        start.wait(timeout=10)
        with client(root) as api:
            start.wait(timeout=10)
            return api.post("/api/commands/accept", json=ACCEPT)

    with ThreadPoolExecutor(max_workers=2) as pool:
        writes = [pool.submit(submit) for _ in range(2)]
        success, stale = sorted(
            (w.result() for w in writes), key=lambda r: r.status_code
        )
    assert (success.status_code, stale.status_code) == (200, 409)
    assert stale.json()["error"]["code"] == "STALE"
    with client(root) as reopened:
        current = reopened.get("/api/status").json()["data"]
        assert current == success.json()["data"]
        assert len(current["project"]["history"]) == 1


def test_reopen_does_not_replace_missing_project_with_demo(tmp_path: Path) -> None:
    with client(tmp_path) as api:
        assert api.post("/api/commands/accept", json=ACCEPT).status_code == 200
    with closing(sqlite3.connect(tmp_path / "flow.sqlite3")) as db, db:
        db.execute("DELETE FROM project WHERE id=1")

    with client(tmp_path) as reopened:
        for response in (
            reopened.get("/api/status"),
            reopened.post("/api/commands/accept", json=ACCEPT),
        ):
            assert response.status_code == 409
            assert response.json()["error"]["code"] == "INVALID_PROJECT"


@pytest.mark.parametrize(
    ("headers", "extra", "status", "code"),
    [
        ({}, {"workspace": "../outside"}, 422, "INVALID_ARGUMENT"),
        ({"origin": "http://127.0.0.1:9000"}, {}, 403, "ORIGIN"),
        ({"host": "example.com"}, {}, 403, "ORIGIN"),
        ({"sec-fetch-site": "cross-site"}, {}, 403, "ORIGIN"),
    ],
)
def test_rejected_writes_leave_state_unchanged(
    tmp_path: Path,
    headers: dict[str, str],
    extra: dict[str, str],
    status: int,
    code: str,
) -> None:
    with client(tmp_path) as api:
        before = api.get("/api/status").json()
        response = api.post(
            "/api/commands/accept", json=ACCEPT | extra, headers=headers
        )
        assert response.status_code == status
        assert response.json()["error"]["code"] == code
        assert api.get("/api/status").json() == before


def test_invalid_readback_rolls_back_the_write(tmp_path: Path) -> None:
    FlowStore(tmp_path)
    with client(tmp_path) as api:
        before = api.get("/api/status").json()
        # 在事务内部模拟磁盘记录损坏，要求回读失败后仍能打开原记录。
        with closing(sqlite3.connect(tmp_path / "flow.sqlite3")) as db:
            db.execute(
                "CREATE TRIGGER corrupt AFTER UPDATE ON project "
                "BEGIN UPDATE project SET body='{}' WHERE id=NEW.id; END"
            )
        response = api.post("/api/commands/accept", json=ACCEPT)
        assert response.status_code == 409
        assert response.json()["error"]["code"] == "INVALID_PROJECT"
        assert api.get("/api/status").json() == before
