"""AC-020、024：仅允许对登记网格提交面号和有符号偏移，拒绝后可重试。"""

import json
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Event
from unittest.mock import patch

import anyio
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from vibe_engineering.api import step_edit
from vibe_engineering.solver.step_mesh import CancelledMesh, DamagedMesh
from vibe_engineering.solver.step_source import InvalidStep

PATH = "/api/personal/step-edit"
HEADERS = {"Content-Type": "application/json; charset=utf-8"}
SOURCE = {
    "mesh_id": "1" * 64,
    "input_sha256": "2" * 64,
    "mesh_sha256": "3" * 64,
    "topology_sha256": "4" * 64,
}
MOVE = {"face_id": 2, "offset_mm": -1}
PLAN = {**SOURCE, "steps": [MOVE]}
RAW = json.dumps(PLAN).encode()


@pytest.fixture
def client(tmp_path: Path) -> Iterator[TestClient]:
    app = FastAPI()
    app.include_router(step_edit.step_edit_router(tmp_path, tmp_path / "gmsh"))
    with TestClient(app) as test_client:
        yield test_client


def test_step_edit_requires_registered_source_and_strict_steps(
    client: TestClient,
) -> None:
    with patch.object(step_edit, "replay") as replay:
        for key in SOURCE:
            missing = {k: v for k, v in PLAN.items() if k != key}
            assert client.post(PATH, json=missing).status_code == 422
            assert client.post(PATH, json=PLAN | {key: "g" * 64}).status_code == 422
        invalid: list[dict[str, object]] = [
            {"steps": []},
            {"steps": [MOVE] * 9},
            {"path": "other.step"},
            {"command": "run"},
            {"step_base64": "YWJj"},
        ]
        for fields in invalid:
            assert client.post(PATH, json=PLAN | fields).status_code == 422
        for step in (
            {"offset_mm": 1},
            {"face_id": 1},
            MOVE | {"selection": {"normal": [1, 0, 0]}},
            MOVE | {"operation": "scale"},
            MOVE | {"unit": "m"},
            MOVE | {"area_mm2": 20},
            *(MOVE | {"face_id": x} for x in (0, -1, 1.5, True, "2")),
            *(MOVE | {"offset_mm": x} for x in (0, 9e-5, -9e-5, 1e7, -1e7, True, "2")),
        ):
            body = {**SOURCE, "steps": [MOVE, step]}
            assert client.post(PATH, json=body).status_code == 422, step
        replay.assert_not_called()


def test_step_edit_json_envelope_and_budget(client: TestClient) -> None:
    with patch.object(step_edit, "replay", return_value={"ok": True}) as replay:
        assert client.post(PATH + "?mode=run", json=PLAN).status_code == 422
        assert client.post(PATH, content=RAW).status_code == 422
        for raw in (
            b"\xff",
            b"[" * 1500 + b"]" * 1500,
            RAW.replace(b'"steps":', b'"steps": [], "steps":'),
            RAW.replace(b'"face_id":', b'"face_id": 1, "face_id":'),
            RAW.replace(b"-1", b"NaN"),
            RAW.replace(b"-1", b"-Infinity"),
            RAW.replace(b"-1", b"1e999"),
            RAW.replace(b"-1", b"9" * 3000),
        ):
            assert client.post(PATH, content=raw, headers=HEADERS).status_code == 422
        over = client.post(PATH, content=RAW.ljust(4097), headers=HEADERS)
        assert over.status_code == 413
        replay.assert_not_called()
        exact = client.post(PATH, content=RAW.ljust(4096), headers=HEADERS)
        assert exact.status_code == 200
        replay.assert_awaited_once()


def test_step_edit_dispatch_and_recovery(client: TestClient, tmp_path: Path) -> None:
    failures = [
        (LookupError(), 404),
        (InvalidStep("无法读取实体。"), 422),
        (DamagedMesh(), 409),
        (CancelledMesh(), 499),
        (TimeoutError(), 504),
        (OSError(), 503),
    ]
    steps = [MOVE | {"offset_mm": d} for d in (1e-4, -1e-4, 1e6, -1e6)] * 2
    plan = {**SOURCE, "steps": steps}
    with patch.object(step_edit, "replay") as replay:
        with patch.object(step_edit, "_body", side_effect=TimeoutError):
            assert client.post(PATH, json=PLAN).status_code == 408
            replay.assert_not_called()
        replay.side_effect = [exc for exc, _ in failures] + [{"ok": True}]
        for _, code in failures:
            assert client.post(PATH, json=PLAN).status_code == code
        assert client.post(PATH, json=plan).json() == {"ok": True}
        assert replay.await_args is not None
        workspace, gmsh, spec, disconnected = replay.await_args.args
        assert (workspace, gmsh) == (tmp_path, tmp_path / "gmsh")
        assert spec.model_dump() == plan
        assert callable(disconnected)


def test_step_edit_rejects_parallel_preview(client: TestClient) -> None:
    entered, release = Event(), Event()

    async def preview(*args: object) -> dict[str, bool]:
        entered.set()
        assert await anyio.to_thread.run_sync(release.wait, 10)
        return {"ok": True}

    with (
        patch.object(step_edit, "replay", side_effect=preview) as replay,
        ThreadPoolExecutor(max_workers=1) as pool,
    ):
        first = pool.submit(client.post, PATH, json=PLAN)
        try:
            assert entered.wait(10)
            assert client.post(PATH, json=PLAN).status_code == 429
            replay.assert_awaited_once()
        finally:
            release.set()
        assert first.result().status_code == 200
        assert client.post(PATH, json=PLAN).status_code == 200
