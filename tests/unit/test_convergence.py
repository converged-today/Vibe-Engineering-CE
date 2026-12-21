"""AC-034 以归档为唯一来源，覆盖同工况核对、连续两次加密及近零判读。"""

from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient
from vibe_engineering.api import step_mesh
from vibe_engineering.api.app import create_app
from vibe_engineering.solver import convergence as cv
from vibe_engineering.solver import r05
from vibe_engineering.solver.mechanics_jobs import MechanicsQueue

IDS = ["job-" + str(i) * 32 for i in range(1, 4)]
BASE = "/api/personal/"
ORIGIN = "http://127.0.0.1:8765"


def _samples(kind: str) -> dict[str, Any]:
    samples: dict[str, Any] = {}
    for i, key in enumerate(IDS, 1):
        digit = str(i)
        mesh = digit * 64
        settings: dict[str, Any] = {
            "mesh_id": mesh,
            "candidate_sha256": mesh,
            "confirmed": True,
            "support_face": 1,
            "vector": [0, 0, -0.05],
        }
        if kind == "clamp":
            settings["connectors"] = [
                {
                    "mesh_id": mesh,
                    "id": digit,
                    "name": digit,
                    "enabled": True,
                    "display": {},
                    "force": 1000,
                    "head": 4,
                }
            ]
        model = {
            "settings": settings,
            "nodes": 100 * i,
            "elements": 200 * i,
            "penalty_n_mm3": 1e6,
            "mesh_sha256": mesh,
            "pairs": [
                {"master_face": 3, "slave_face": 9, "master_body": 1, "slave_body": 2}
            ],
        }
        job = {
            "version": 1,
            "previous_job_id": None,
            "kind": kind,
            "job_id": key,
            "request_id": "request-" + digit * 32,
            "ticket_id": "ticket-" + digit * 32,
            "model_id": kind + "-" + mesh,
            "input_sha256": mesh,
            "mesh_id": mesh,
            "candidate_sha256": mesh,
            "model": model,
            "run_id": "run-" + digit * 32,
            "status": "completed",
        }
        metrics = [
            {
                "key": k,
                "label": k,
                "unit": unit,
                "value": {
                    "first_closed_step": 7,
                    "balance": 0.001,
                    "probe_x": 0,
                    "probe_y": 0,
                }.get(k, 10),
            }
            for k, (unit, _) in cv._LIMITS[kind].items()
        ]
        samples[key] = {
            "job": job,
            "precision": {"region": "中央", "metrics": metrics},
            "mesh_options": {"strategy": "default"},
            "mesh_size_mm": 4 - i,
            "source_sha256": "a" * 64,
        }
    return samples


def _post(
    tmp: Path, kind: str, records: dict[str, Any], ids: list[str] | None = None
) -> tuple[int, dict[str, Any]]:
    with patch.object(step_mesh, "check_gmsh"), patch.object(r05, "check_solver"):
        app = create_app(
            tmp / "工作区",
            web_dist=tmp / "absent",
            gmsh=tmp / "gmsh",
            solver=tmp / "ccx.exe",
        )
    with (
        TestClient(app, base_url=ORIGIN) as http,
        patch.object(MechanicsQueue, "precision", side_effect=records.__getitem__),
        patch.object(MechanicsQueue, "submit") as sent,
    ):
        key = http.get(BASE + "session").headers["x-ve-workspace"]
        http.headers.update({"X-VE-Workspace": key, "Origin": ORIGIN})
        response = http.post(
            BASE + kind + "/convergence",
            json={"job_ids": ids if ids is not None else list(reversed(IDS))},
        )
        sent.assert_not_called()
        return response.status_code, response.json()


@pytest.mark.parametrize("kind", ["gap", "clamp"])
def test_ordered(tmp_path: Path, kind: str) -> None:
    status, data = _post(tmp_path, kind, _samples(kind))
    assert status == 200 and data["status"] == "stable"
    assert [r["job_id"] for r in data["runs"]] == IDS
    assert data["rows"][0]["differences"] == [{"absolute": 0, "percent": 0}] * 2
    assert data["rows"][0]["passed"] is True


@pytest.mark.parametrize(
    "ids",
    [[], IDS[:2], IDS + IDS[:1], [IDS[0]] * 3, ["../outside"], ["job-" + "A" * 32]],
)
def test_bad_selection(tmp_path: Path, ids: list[str]) -> None:
    assert _post(tmp_path, "gap", {}, ids)[0] == 422


def test_single_is_not_convergence(tmp_path: Path) -> None:
    _, data = _post(tmp_path, "clamp", _samples("clamp"), IDS[:1])
    assert data["status"] == "single"
    assert all(r["passed"] is None and not r["differences"] for r in data["rows"])


@pytest.mark.parametrize(
    "change",
    [
        "source",
        "strategy",
        "load",
        "support",
        "region",
        "inverted",
        "body",
        "face",
        "elements",
        "size",
        "digest",
        "preload",
        "edge",
    ],
)
def test_mismatches(tmp_path: Path, change: str) -> None:
    records = _samples("clamp")
    item = records[IDS[1]]
    model = item["job"]["model"]
    cases = {
        "source": (item, "source_sha256", "b" * 64),
        "strategy": (item["mesh_options"], "strategy", "clamp-refined"),
        "load": (model["settings"], "vector", [0, 0, 0.05]),
        "support": (model["settings"], "support_face", 7),
        "region": (item["precision"], "region", "另一选区"),
        "inverted": (model["pairs"][0], "master_face", 9),
        "body": (model["pairs"][0], "slave_body", 3),
        "face": (model["pairs"][0], "slave_face", 10),
        "elements": (model, "elements", 200),
        "size": (item, "mesh_size_mm", 1),
        "digest": (model, "mesh_sha256", "1" * 64),
        "preload": (model["settings"]["connectors"][0], "force", 1050),
        "edge": (model["settings"]["connectors"][0], "head", 5),
    }
    target, key, val = cases[change]
    target[key] = val
    assert _post(tmp_path, "clamp", records)[0] == 422


@pytest.mark.parametrize("field", ["unit", "missing", "label", "id", "status"])
def test_source_guard(tmp_path: Path, field: str) -> None:
    records = _samples("gap")
    item = records[IDS[0]]
    if field == "missing":
        item["precision"]["metrics"].pop()
    elif field in ("status", "id"):
        item["job"]["status" if field == "status" else "job_id"] = (
            "failed" if field == "status" else IDS[1]
        )
    else:
        item["precision"]["metrics"][0][field] = "Pa"
    assert _post(tmp_path, "gap", records)[0] == (422 if field == "label" else 409)


@pytest.mark.parametrize(
    ("kind", "index", "metric", "value", "state"),
    [
        ("gap", 0, "local_pressure_mpa", 11.1, "unstable"),
        ("gap", 2, "contact_area_mm2", 11, "unstable"),
        ("gap", 1, "first_closed_step", 8, "unstable"),
        ("gap", 2, "contact_force_n", 1e-9, "indeterminate"),
        ("clamp", 1, "balance", 0.11, "unstable"),
        ("clamp", 0, "probe_z", -10, "unstable"),
        ("clamp", 2, "head_peak", 11, "unstable"),
    ],
)
def test_both_intervals(
    tmp_path: Path, kind: str, index: int, metric: str, value: float, state: str
) -> None:
    records = _samples(kind)
    row = next(
        m for m in records[IDS[index]]["precision"]["metrics"] if m["key"] == metric
    )
    row["value"] = value
    status, data = _post(tmp_path, kind, records)
    assert status == 200 and data["status"] == state
    if state == "indeterminate":
        entry = next(r for r in data["rows"] if r["key"] == metric)
        assert entry["differences"][1]["percent"] is None
        assert entry["differences"][1]["absolute"] > 9
