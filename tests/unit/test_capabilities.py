"""第 07、09 章。能力目录与兼容响应头必须来自同一份配置。"""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from vibe_engineering.api.app import create_app
from vibe_engineering.api.capabilities import capabilities


def test_get_capabilities_is_read_only_and_scoped(tmp_path: Path) -> None:
    workspace = tmp_path / "private"
    url = "/api/personal/capabilities"
    with TestClient(create_app(workspace), base_url="http://localhost") as client:
        response = client.get(url)
        assert not workspace.exists()
        assert response.status_code == 200
        assert response.headers["cache-control"] == "no-store"
        assert str(workspace) not in response.text
        assert client.get(url, headers={"X-VE-Workspace": "other"}).status_code == 409
        catalog = response.json()
        headers = client.get("/api/personal/session").headers
        assert headers["x-ve-workspace"] == response.headers["x-ve-workspace"]
        assert headers["x-ve-capabilities"] == str(catalog["schema_version"]) == "1"
        assert headers["x-ve-session-patch"] == headers["x-ve-object-patch"] == "1"
        assert headers["x-ve-blob-chunks"] == "1"
        assert headers["x-ve-project-activity"] == "1"
        assert headers["x-ve-session-events"] == headers["x-ve-session-receipts"] == "1"
        assert catalog["features"]["deck-summaries"]["missing"] == [
            "calculix",
            "modal-deck",
        ]
        for name, item in catalog["features"].items():
            assert (headers["x-ve-" + name] == "1") is item["available"]
        assert catalog["features"]["contact"]["missing"] == ["gmsh", "calculix"]
        assert catalog["features"]["kit"]["missing"] == ["personal-kit"]
        assert catalog["deck"] is None and not catalog["replay_sources"]


@pytest.mark.parametrize("gmsh", [False, True])
@pytest.mark.parametrize("solver", [False, True])
def test_features_require_all_dependencies(gmsh: bool, solver: bool) -> None:
    catalog = capabilities(
        gmsh=gmsh,
        solver=solver,
        kit=True,
        archive=False,
        replay_sources=["sample"] if gmsh else [],
        deck="a" * 64 if solver else None,
    )
    assert catalog.features["step-edit"].available is gmsh
    for name in (
        "models",
        "model-batches",
        "job-browser",
        "model-summaries",
        "model-reports",
        "model-extraction",
        "deck-summaries",
        "deck-extraction",
        "scheduler",
        "scheduler-resources",
        "restart-drill",
        "job-cancel",
        "job-stop",
        "job-logs",
        "job-live-logs",
        "job-log-export",
    ):
        assert catalog.features[name].available is solver
    for name in (
        "contact",
        "mechanics-v4",
        "job-summaries",
        "mesh-extraction",
        "mesh-plans",
    ):
        assert catalog.features[name].available is (gmsh and solver)
    headers = catalog.legacy_headers()
    assert ("X-VE-Replay-Sources" in headers) is gmsh
    assert ("X-VE-Deck" in headers) is solver
