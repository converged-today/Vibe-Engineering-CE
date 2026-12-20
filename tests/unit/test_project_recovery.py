"""AC-016 / VER-05。临时工程使用真实 SQLite、文件及异常退出的独立写入进程。"""

import errno
import json
import sqlite3
import subprocess
import sys
from contextlib import closing
from datetime import datetime
from hashlib import sha256
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from vibe_engineering.api.app import create_app
from vibe_engineering.workspace import project_files
from vibe_engineering.workspace.project_files import ProjectFiles

SESSION = "/api/personal/session"
RECOVERY = "/api/personal/recovery"
KEY = {"Idempotency-Key": "save-2"}


def _client(root: Path) -> TestClient:
    return TestClient(
        create_app(root, web_dist=root / "unused"), base_url="http://127.0.0.1"
    )


def _save(value: int) -> dict[str, Any]:
    return {
        "expected_revision": value - 1,
        "state": {
            "index": "ice",
            "catalog": [["p", "工程"]],
            "systems": [["ice", "p", "发动机", "ICE", "model"]],
            "states": {"ice": {"nodes": [{"id": "block", "value": value}]}},
        },
    }


def _expected(value: int) -> dict[str, Any]:
    return {"revision": value, "state": _save(value)["state"]}


def _files(root: Path) -> dict[str, bytes]:
    return {
        str(p.relative_to(root)): sha256(p.read_bytes()).digest()
        for p in root.rglob("*")
        if p.is_file()
    }


def test_read_only_history_and_move(tmp_path: Path) -> None:
    root = tmp_path / "工程 甲"
    with _client(root) as client:
        assert client.get(RECOVERY).json()["checkpoints"] == []
        assert client.get(RECOVERY + "/1").status_code == 404
        assert not root.exists()
        for value in (1, 2):
            assert client.put(SESSION, json=_save(value)).json() == {"revision": value}
        # 键顺序不同的相同状态共用对象，不改变保存点的身份。
        repeat = dict(reversed(list(_save(1)["state"].items())))
        assert client.put(
            SESSION, json={"expected_revision": 2, "state": repeat}
        ).json() == {"revision": 3}

    root = root.rename(tmp_path / "迁移 后")
    header = json.loads((root / "project.vibe").read_bytes())
    assert UUID(header["projectId"]).version == 4
    assert header["formatVersion"] == "1.0"
    assert header["metadata"] == "data/project.sqlite"
    files = ProjectFiles(root / "data")
    assert files.database.is_file()
    assert not list(files.staging.iterdir())
    assert len(list(files.objects.glob("*/*"))) == 2
    original = _files(root)
    with _client(root) as client:
        report = client.get(RECOVERY).json()
        assert report["revision"] == 3
        points = report["checkpoints"]
        assert [p["revision"] for p in points] == [3, 2, 1]
        assert points[0]["sha256"] == points[-1]["sha256"]
        assert report["damaged"] == []
        for point in points:
            revision = point["revision"]
            assert datetime.fromisoformat(point["created_at"]).utcoffset() is not None
            body = files.location(point["sha256"]).read_bytes()
            assert sha256(body).hexdigest() == point["sha256"]
            assert client.get(f"{RECOVERY}/{revision}").json() == {
                "revision": revision,
                "state": json.loads(body),
            }
        assert client.get(SESSION).json() == {"revision": 3, "state": repeat}
        assert client.get(RECOVERY + "/4").status_code == 404
        assert client.get(RECOVERY + "/0").status_code == 404
        assert (
            client.get(RECOVERY + "/1", headers={"X-VE-Workspace": "old"}).status_code
            == 409
        )
        assert client.put(RECOVERY + "/1", json={}).status_code == 405
    assert _files(root) == original


def test_replay_checks_original_body_and_revision(tmp_path: Path) -> None:
    with _client(tmp_path) as client:
        assert client.put(SESSION, json=_save(1)).status_code == 200
        assert client.put(SESSION, json=_save(2), headers=KEY).status_code == 200
        assert client.put(SESSION, json=_save(3)).status_code == 200
    with _client(tmp_path) as client:
        assert client.put(SESSION, json=_save(2), headers=KEY).json() == {"revision": 2}
        different = {**_save(2), "state": _save(1)["state"]}
        assert client.put(SESSION, json=different, headers=KEY).status_code == 409
        assert client.get(SESSION).json() == _expected(3)


# 仅在子进程替换真实 I/O 边界。os._exit 跳过 Python 的 finally 与连接上下文。
_CRASH = """
import os, sys
from pathlib import Path
from unittest.mock import patch
from vibe_engineering.workspace.project import ProjectStore, ProjectFiles, _Project

root, stage = sys.argv[1:]
store = ProjectStore(Path(root))
body = sys.stdin.buffer.read()

def interrupt(function):
    def invoke(*args, **kwargs):
        function(*args, **kwargs)
        os._exit(73)
    return invoke

if stage == "write":
    patch.object(os, "fsync", interrupt(os.fsync)).start()
if stage == "publish":
    patch.object(ProjectFiles, "publish", interrupt(ProjectFiles.publish)).start()
if stage == "register":
    patch.object(_Project, "register", interrupt(_Project.register)).start()
if stage == "spill":
    register = _Project.register
    def spill(project, *args):
        project.db.execute("PRAGMA cache_size=1")
        project.db.execute("PRAGMA cache_spill=1")
        register(project, *args)
        os._exit(73)
    patch.object(_Project, "register", spill).start()

store.save(1, body, "save-2")
if stage == "committed":
    os._exit(73)
"""


@pytest.mark.parametrize(
    "stage", ["write", "publish", "register", "spill", "committed"]
)
def test_abrupt_exit_and_retry(tmp_path: Path, stage: str) -> None:
    with _client(tmp_path) as client:
        assert client.put(SESSION, json=_save(1)).status_code == 200
    state = json.dumps(
        _save(2)["state"], sort_keys=True, ensure_ascii=False, separators=(",", ":")
    ).encode()
    stopped = subprocess.run(
        [sys.executable, "-B", "-c", _CRASH, str(tmp_path), stage],
        check=False,
        input=state,
        capture_output=True,
        timeout=20,
    )
    assert stopped.returncode == 73, stopped.stderr

    current = 2 if stage == "committed" else 1
    with _client(tmp_path) as client:
        assert client.get(SESSION).json() == _expected(current)
        assert client.get(RECOVERY + "/1").json() == _expected(1)
        report = client.get(RECOVERY).json()
        assert report["damaged"] == []
        assert report["revision"] == current
        assert [p["revision"] for p in report["checkpoints"]] == list(
            range(current, 0, -1)
        )
        assert report["pending"] == {
            "staged": int(stage == "write"),
            "unreferenced": int(stage in ("publish", "register", "spill")),
        }
        # 响应丢失后重送原请求，已提交的返回旧回执，其余安全重试。
        for _ in range(2):
            assert client.put(SESSION, json=_save(2), headers=KEY).json() == {
                "revision": 2
            }
        assert client.put(SESSION, json=_save(2)).status_code == 409
        assert client.put(SESSION, json=_save(3), headers=KEY).status_code == 409

    with _client(tmp_path) as client:
        assert client.get(SESSION).json() == _expected(2)
        final = client.get(RECOVERY).json()
        assert [p["revision"] for p in final["checkpoints"]] == [2, 1]
        assert final["pending"] == {"staged": 0, "unreferenced": 0}
    with closing(sqlite3.connect(tmp_path / "data/project.sqlite")) as db:
        assert db.execute("PRAGMA integrity_check").fetchall() == [("ok",)]
        assert db.execute(
            "SELECT revision, request_id FROM checkpoint ORDER BY revision"
        ).fetchall() == [(1, None), (2, "save-2")]
    # pytest -s 可直接留存分阶段的完整性报告，避免向工程目录写测试日志。
    print(
        json.dumps(
            {
                "stage": stage,
                "reopened": report,
                "retried": final,
                "sqlite_integrity_check": "ok",
            }
        )
    )


@pytest.mark.parametrize("failure", ["disk_full", "bad_readback"])
def test_partial_staging(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, failure: str
) -> None:
    original = project_files.write_file

    def broken(path: Path, body: bytes) -> str:
        if failure == "disk_full":
            original(path, body[:10])
            raise OSError(errno.ENOSPC, "disk full")
        digest = original(path, body)
        path.write_bytes(b"x" * len(body))
        return digest

    with _client(tmp_path) as client:
        assert client.put(SESSION, json=_save(1)).status_code == 200
        with monkeypatch.context() as patch:
            patch.setattr(project_files, "write_file", broken)
            assert client.put(SESSION, json=_save(2)).status_code == 503
    with _client(tmp_path) as client:
        assert client.get(SESSION).json() == _expected(1)
        assert client.get(RECOVERY).json()["pending"]["staged"] == 1
        assert client.put(SESSION, json=_save(2)).status_code == 200
        assert client.get(RECOVERY).json()["pending"]["staged"] == 0


@pytest.mark.parametrize("fault", ["missing", "altered", "metadata", "deleted"])
def test_damaged_head_preserves_previous(tmp_path: Path, fault: str) -> None:
    with _client(tmp_path) as client:
        for value in (1, 2):
            assert client.put(SESSION, json=_save(value)).status_code == 200
        digest = client.get(RECOVERY).json()["checkpoints"][0]["sha256"]
    files = ProjectFiles(tmp_path / "data")
    target = files.location(digest)
    if fault == "deleted":
        with closing(sqlite3.connect(files.database)) as db, db:
            db.execute("DELETE FROM checkpoint WHERE revision=2")
    elif fault == "metadata":
        with closing(sqlite3.connect(files.database)) as db, db:
            db.execute("UPDATE checkpoint SET created_at='bad' WHERE revision=2")
    elif fault == "missing":
        target.unlink()
    else:
        target.write_bytes(b"x" * target.stat().st_size)
    with _client(tmp_path) as client:
        assert client.get(SESSION).status_code == 503
        assert client.put(SESSION, json=_save(3)).status_code == 503
        assert client.put(SESSION, json=_save(1)).status_code == 503
        report = client.get(RECOVERY).json()
        assert report["revision"] == 2
        assert report["damaged"] == [2]
        assert [p["revision"] for p in report["checkpoints"]] == [1]
        assert client.get(RECOVERY + "/1").json() == _expected(1)
        assert client.get(RECOVERY + "/2").status_code == 503


def test_damaged_history_cannot_be_reused(tmp_path: Path) -> None:
    with _client(tmp_path) as client:
        for value in (1, 2):
            assert client.put(SESSION, json=_save(value)).status_code == 200
        fingerprint = client.get(RECOVERY).json()["checkpoints"][-1]["sha256"]
        target = ProjectFiles(tmp_path / "data").location(fingerprint)
        target.write_bytes(b"damaged")
        assert client.get(RECOVERY).json()["damaged"] == [1]
        assert client.get(RECOVERY + "/1").status_code == 503
        repeat = {**_save(1), "expected_revision": 2}
        assert client.put(SESSION, json=repeat).status_code == 503
        assert target.read_bytes() == b"damaged"
        assert client.get(SESSION).json() == _expected(2)


@pytest.mark.parametrize("file", ["project.vibe", "data/project.sqlite"])
@pytest.mark.parametrize("corrupt", [False, True])
def test_missing_or_corrupt_entry(tmp_path: Path, file: str, corrupt: bool) -> None:
    with _client(tmp_path) as client:
        assert client.put(SESSION, json=_save(1)).status_code == 200
    path = tmp_path / file
    if corrupt:
        path.write_bytes(b"")
    else:
        path.unlink()
    with _client(tmp_path) as client:
        assert client.get(SESSION).status_code == 503
        assert client.get(RECOVERY).status_code == 503
        assert client.put(SESSION, json=_save(1)).status_code == 503
    assert path.exists() == corrupt
    if corrupt:
        assert path.read_bytes() == b""
