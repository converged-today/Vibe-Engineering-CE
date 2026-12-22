"""第 05 章 §7。无求解器、无 CAD、无后台队列的断点演练。"""

import json
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from pathlib import Path
from typing import Any
from unittest.mock import patch
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from vibe_engineering.api.restart_drill import restart_drill_router
from vibe_engineering.solver import restart_drill as drill
from vibe_engineering.workspace.project import ProjectStore
from vibe_engineering.workspace.project_files import transaction

type Data = dict[str, Any]
URL = "/api/personal/restart-drill/"


def _client(root: Path) -> TestClient:
    store = ProjectStore(root)
    if not store.snapshot()[2]:
        store.save(
            0,
            b'{"index":"s","catalog":[["c","C"]],"systems":[["s","c","S","1","part"]],"states":{"s":{"nodes":[]}}}',
        )
    project = store.snapshot()[2]
    assert project
    app = FastAPI()
    app.include_router(restart_drill_router(root))
    return TestClient(
        app, headers={"X-VE-Project-Id": project, "X-VE-Workspace": "local"}
    )


def _id() -> Data:
    return {"request_id": str(uuid4()), "confirmed": True}


def _command(original: Data, index: int = 0) -> Data:
    point = original["checkpoints"][index]
    return {
        **_id(),
        "attempt_id": original["attempt_id"],
        "step": point["step"],
        "input_sha256": original["input_sha256"],
        "checkpoint_sha256": point["checkpoint_sha256"],
    }


def _post(client: TestClient, op: str, cmd: Data, code: int = 200) -> Data:
    response = client.post(URL + op, json=cmd)
    assert response.status_code == code, response.text
    result: Data = response.json()
    return result


def test_resume_reopens_and_continues_selected_step_only(tmp_path: Path) -> None:
    cmd = _id()
    client = _client(tmp_path)
    assert _post(client, "history", {})["items"] == []
    assert not (tmp_path / "restart-drill.sqlite3").exists()
    point = ProjectStore(tmp_path).snapshot()
    first = _post(client, "begin", cmd)
    original = first["items"][0]["original"]
    assert original["status"] == "interrupted"
    assert [p["step"] for p in original["checkpoints"]] == [100, 250]
    again = _client(tmp_path)
    resume = _command(original, 1)
    with patch.object(drill, "_integrate", wraps=drill._integrate) as integrate:
        assert _post(again, "history", {}) == _post(again, "begin", cmd) == first
        integrate.assert_not_called()
        with ThreadPoolExecutor(2) as pool:
            a, b = pool.map(lambda _: _post(again, "resume", resume), range(2))
        assert a == b == _post(again, "history", {})
        state = original["checkpoints"][1]
        integrate.assert_called_once_with(250, 500, state["x_m"], state["v_m_s"])
        (chain,) = a["items"]
        (child,) = chain["continuations"]
        assert child["command"] == resume and child["status"] == "completed"
        assert original["attempt_id"] != child["attempt_id"]
        assert chain["original"] == original
        _post(again, "resume", {**resume, **_id()}, 409)
        _post(
            again, "resume", {**resume, "attempt_id": child["attempt_id"], **_id()}, 409
        )
        _post(
            again, "begin", {"request_id": resume["request_id"], "confirmed": True}, 409
        )
        assert integrate.call_count == 1
    assert child["result"] == drill._integrate(0, 500, 0.01, 0)
    other = _post(again, "resume", _command(original))
    assert [a["command"]["step"] for a in other["items"][0]["continuations"]] == [
        250,
        100,
    ]
    assert _post(_client(tmp_path), "history", {}) == other
    assert ProjectStore(tmp_path).snapshot() == point


def test_identity_and_compatibility(tmp_path: Path) -> None:
    http = _client(tmp_path)
    old = _post(http, "begin", _id())["items"][0]["original"]
    current = _post(http, "begin", _id())["items"][0]["original"]
    cmd = _command(old)
    with patch.object(drill, "_integrate", side_effect=AssertionError):
        for body in (
            {"confirmed": 1},
            {"confirmed": False},
            {"step": True},
            {"file": "mesh.inp"},
            {"attempt_id": "job-123"},
        ):
            _post(http, "resume", {**cmd, **body}, 422)
        for body in (
            {"step": 250},
            {"attempt_id": str(uuid4())},
            {"input_sha256": "a" * 64},
            {"checkpoint_sha256": _command(current)["checkpoint_sha256"]},
        ):
            _post(http, "resume", {**cmd, **body}, 409)
        with patch.object(drill, "ADAPTER", "drill.verlet/2"):
            _post(http, "resume", cmd, 409)
        with patch.dict(drill.INPUT, dt_s=0.005):
            _post(http, "resume", cmd, 409)
        with patch.object(drill, "_runtime", return_value="b" * 64):
            _post(http, "resume", cmd, 409)
        assert all(not c["continuations"] for c in _post(http, "history", {})["items"])
        assert (
            http.post(
                URL + "resume", json=cmd, headers={"x-ve-project-id": str(uuid4())}
            ).status_code
            == 409
        )
        assert (
            http.post(
                URL + "resume", json=cmd, headers={"x-ve-workspace": ""}
            ).status_code
            == 422
        )
        _post(_client(tmp_path / "other"), "resume", cmd, 409)


@pytest.mark.parametrize(
    "fault", ["tamper", "unknown", "wrong_state", "missing", "corrupt"]
)
def test_bad_checkpoint_refused(tmp_path: Path, fault: str) -> None:
    http = _client(tmp_path)
    original = _post(http, "begin", _id())["items"][0]["original"]
    cmd = _command(original)
    with transaction(tmp_path / "restart-drill.sqlite3", mode="rw") as db:
        if fault == "missing":
            db.execute("DELETE FROM attempts")
        elif fault == "corrupt":
            db.execute("UPDATE attempts SET body=x'00'")
        else:
            if fault == "unknown":
                original["status"] = "unknown"
            else:
                p = original["checkpoints"][0]
                p["x_m"] += 1
                if fault == "wrong_state":
                    context = {k: v for k, v in original.items() if k != "checkpoints"}
                    state = {k: v for k, v in p.items() if k != "checkpoint_sha256"}
                    p["checkpoint_sha256"] = cmd["checkpoint_sha256"] = drill._digest(
                        [context, state]
                    )
            body = json.dumps(original).encode()
            db.execute(
                "UPDATE attempts SET body=?,checksum=?", (body, sha256(body).digest())
            )
    with patch.object(drill, "_integrate", side_effect=AssertionError):
        _post(http, "resume", cmd, 409)
