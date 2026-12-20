"""按同一二阶四面体四个侧面分别核对中间节点、约束、导入边界和票据隔离。"""

import json
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import patch

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from vibe_engineering.api.models import model_router
from vibe_engineering.solver import step_mesh
from vibe_engineering.solver.model_input import InvalidModel, parse_model
from vibe_engineering.solver.surface_support import SurfaceInput, support_deck

MESH = b"""*NODE
1,0,0,0
2,1,0,0
3,0,1,0
4,0,0,1
5,0.5,0,0
6,0.5,0.5,0
7,0,0.5,0
8,0,0,0.5
9,0.5,0,0.5
10,0,0.5,0.5
*ELEMENT,TYPE=C3D10,ELSET=SOLID
1,1,2,3,4,5,6,7,8,9,10
"""
HASH = sha256(MESH).hexdigest()
CAD = b"fixture"
TOPOLOGY = json.dumps(
    {
        "schema": 1,
        "mesh_sha256": HASH,
        "faces": [
            {"body": 1, "kind": "Plane", "id": i, "sides": [[1, i]]}
            for i in range(1, 5)
        ],
    }
).encode()
ROWS = [
    [1, 2, 3, 5, 6, 7],
    [1, 2, 4, 5, 8, 9],
    [2, 3, 4, 6, 9, 10],
    [1, 3, 4, 7, 8, 10],
]
URL = "/api/personal/surface-models"


def payload(face: int = 1) -> dict[str, Any]:
    side = (face - 1) % 4 + 1
    signature = json.dumps(
        [[face], [[1, side]], ROWS[side - 1]], separators=(",", ":")
    ).encode()
    return {
        "name": "端面.inp",
        "mesh_id": "1" * 64,
        "input_sha256": sha256(CAD).hexdigest(),
        "mesh_sha256": HASH,
        "topology_sha256": sha256(TOPOLOGY).hexdigest(),
        "selection_sha256": sha256(signature).hexdigest(),
        "ids": [face],
        "young_mpa": 210000,
        "density_kg_m3": 7850,
        "poisson": 0.3,
        "modes": 2,
    }


@pytest.fixture
def client(tmp_path: Path) -> TestClient:
    app = FastAPI()
    app.include_router(model_router(tmp_path, tmp_path / "never.exe"))
    return TestClient(app)


@pytest.fixture(autouse=True)
def archive(monkeypatch: pytest.MonkeyPatch) -> None:
    summary = SimpleNamespace(
        input_sha256=sha256(CAD).hexdigest(), mesh_sha256=HASH, solids=1
    )
    monkeypatch.setattr(step_mesh, "read_mesh", lambda *_: (summary, MESH))
    monkeypatch.setattr(step_mesh, "read_topology", lambda *_: TOPOLOGY)


@pytest.mark.parametrize("face", range(1, 9))
def test_label_or_side(tmp_path: Path, client: TestClient, face: int) -> None:
    spec = SurfaceInput(**payload(face))
    source = support_deck(tmp_path, spec)
    deck = parse_model(source)
    assert deck.fixed == {(i, d) for i in ROWS[(face - 1) % 4] for d in (1, 2, 3)}
    assert f"** FACE IDS {face}\n" in source and spec.selection_sha256 in source
    assert b"FACE IDS" not in deck.normalized
    response = client.post(URL, json=spec.model_dump())
    assert response.status_code == 200, response.text
    assert response.json()["constrained_dofs"] == 18
    assert response.json()["input_sha256"] == sha256(source.encode()).hexdigest()
    assert client.get("/api/personal/model-jobs").json() == {"jobs": []}


@pytest.mark.parametrize(
    "change",
    [
        {"ids": []},
        {"ids": [1, 1]},
        {"ids": [1, 5]},
        {"ids": [9]},
        {"ids": [True]},
        {"ids": [2]},
        {"topology_sha256": "a" * 64},
        {"selection_sha256": "0" * 64},
        {"input_sha256": "f" * 64},
        {"mesh_sha256": "e" * 64},
        {"mesh_id": "../mesh"},
        {"name": "../job.inp"},
        {"density_kg_m3": 0},
        {"young_mpa": 0},
        {"poisson": 0.5},
        {"modes": 25},
        {"argv": []},
    ],
)
def test_rejects(client: TestClient, change: dict[str, Any]) -> None:
    assert client.post(URL, json=payload() | change).status_code == 422
    assert not client.get("/api/personal/model-jobs").json()["jobs"]


def test_invalid_body(client: TestClient) -> None:
    duplicate = json.dumps(payload())[:-1] + ',"ids":[1]}'
    assert (
        client.post(
            URL, content=duplicate, headers={"content-type": "application/json"}
        ).status_code
        == 422
    )
    assert client.post(URL, content=duplicate).status_code == 422
    assert client.post(URL + "?mesh_id=1", json=payload()).status_code == 422
    assert (
        client.post(
            URL,
            content="a" * (2 * 1024**2 + 1),
            headers={"content-type": "application/json"},
        ).status_code
        == 413
    )


@pytest.mark.parametrize("exc", [LookupError, step_mesh.DamagedMesh])
def test_no_archive(client: TestClient, exc: type[Exception]) -> None:
    with patch.object(step_mesh, "read_mesh", side_effect=exc):
        assert client.post(URL, json=payload()).status_code == 422


def test_missing_face(tmp_path: Path) -> None:
    data = json.loads(TOPOLOGY)
    data["faces"].pop()
    raw = json.dumps(data).encode()
    spec = SurfaceInput(**(payload() | {"topology_sha256": sha256(raw).hexdigest()}))
    with (
        patch.object(step_mesh, "read_topology", return_value=raw),
        pytest.raises(InvalidModel, match="完整覆盖"),
    ):
        support_deck(tmp_path, spec)
