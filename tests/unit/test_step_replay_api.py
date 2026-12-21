"""两种几何准备共用限流和重放入口，不得错派工作进程。"""

from pathlib import Path
from unittest.mock import patch

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from vibe_engineering.api import cover_replay

PATH = "/api/personal/step-replay"
SUBJECT = {"mesh_id": "1" * 64, "input_sha256": "e" * 64}
PLAN = {
    **SUBJECT,
    "steps": [{"operation": "split", "axis": "Y", "value": 2, "unit": "cm"}],
}


@pytest.mark.parametrize(
    ("payload", "code"),
    [
        (b'{"steps":[],"steps":[]}', 422),
        (b" " * 4097, 413),
        (b"\xff", 422),
    ],
)
def test_replay_rejects_invalid_body(tmp_path: Path, payload: bytes, code: int) -> None:
    app = FastAPI()
    app.include_router(cover_replay.cover_replay_router(tmp_path, tmp_path))
    with TestClient(app) as client, patch.object(cover_replay, "replay_step") as run:
        r = client.post(
            PATH, content=payload, headers={"Content-Type": "application/json"}
        )
        assert r.status_code == code
        run.assert_not_called()


def test_replay_dispatch_and_recovery(tmp_path: Path) -> None:
    app = FastAPI()
    app.include_router(cover_replay.cover_replay_router(tmp_path, tmp_path))
    with (
        TestClient(app) as client,
        patch.object(cover_replay, "replay") as special,
        patch.object(cover_replay, "replay_step") as run,
    ):
        assert (
            client.post(
                PATH, json={**SUBJECT, "targets": ["H01", "H02", "H03"]}
            ).status_code
            == 422
        )
        assert (
            client.post(PATH.replace("step-", "cover-"), json=PLAN).status_code == 422
        )
        assert (
            client.post(PATH, json={**PLAN, "import": "demo.step"}).status_code == 422
        )
        assert client.post(PATH + "?mode=run", json=PLAN).status_code == 422
        run.assert_not_called()
        run.side_effect = [TimeoutError, LookupError, {"ok": True}]
        assert client.post(PATH, json=PLAN).status_code == 504
        assert client.post(PATH, json=PLAN).status_code == 404
        assert client.post(PATH, json=PLAN).json() == {"ok": True}
        assert run.await_args.args[2].history()[0]["value_mm"] == 20
        special.assert_not_called()
