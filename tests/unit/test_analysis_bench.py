"""AC-044～051 的算例协议。回读使用合成数据，不能触发求解或工程保存。"""

from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from vibe_engineering.api.app import create_app

ROOT = "/api/personal/analysis-bench/"
KINDS = (
    "harmonic",
    "transient",
    "plastic",
    "buckling",
    "fatigue",
    "steady_heat",
    "transient_heat",
    "thermal_stress",
)


@pytest.fixture
def bench(tmp_path: Path) -> Iterator[TestClient]:
    path = tmp_path / "project"
    with TestClient(
        create_app(path, agent_home=tmp_path / "agent"), base_url="http://localhost"
    ) as client:
        before = client.get("/api/personal/session")
        client.headers["x-ve-workspace"] = before.headers["x-ve-workspace"]
        assert client.get("/api/personal/capabilities").json()["features"][
            "analysis-bench"
        ]["available"]
        yield client
        assert client.get("/api/personal/session").content == before.content
        assert not (path / "data" / "project.sqlite").exists()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("preset", ("params", "chapter12"))
def test_roundtrip(bench: TestClient, kind: str, preset: str) -> None:
    base = ROOT + kind
    params = bench.get(base).json()[preset]
    frozen = bench.post(base + "/freeze", json={"params": params}).json()
    assert frozen["params"] == params
    assert frozen["kind"] == kind
    headers = {"x-ve-input": frozen["input_sha256"]}
    verify = base + "/verify"
    assert bench.post(verify, json=frozen, headers=headers).status_code == 422
    frozen["observed"] = frozen.pop("reference")
    report = bench.post(verify, json=frozen, headers=headers).json()
    assert report["passed"] and report["differences"]
    assert bench.post(verify, json=frozen).status_code == 409
    assert (
        bench.post(
            verify, json={**frozen, "kind": "other"}, headers=headers
        ).status_code
        == 409
    )
    assert (
        bench.post(verify, json={**frozen, "params": {}}, headers=headers).status_code
        == 409
    )
    del frozen["observed"]["model"]
    assert not bench.post(verify, json=frozen, headers=headers).json()["passed"]


def test_invalid(bench: TestClient) -> None:
    base = ROOT + "harmonic"
    url = base + "/freeze"
    assert bench.get(ROOT + "unknown").status_code == 404
    for raw in (
        '{"params":{},"params":{}}',
        '{"params":{"mass_kg":NaN}}',
        '{"params":{"mass_kg":1e999}}',
        '{"params":{"command":"run"}}',
        '{"params":{},"path":"x"}',
        "[]",
        "[" * 1300 + "]" * 1300,
    ):
        assert bench.post(url, content=raw).status_code == 422
    assert bench.post(url, content=b"x" * (512 * 1024 + 1)).status_code == 413
    params = bench.get(base).json()["params"]
    first = bench.post(url, json={"params": params}).json()
    params["mass_kg"] = 1
    again = bench.post(url, json={"params": dict(reversed(params.items()))}).json()
    assert first["input_sha256"] == again["input_sha256"]
    bench.headers.pop("x-ve-workspace")
    assert bench.get(base).status_code == 409
    assert (
        bench.post(
            url, json={"params": params}, headers={"x-ve-workspace": "mismatch"}
        ).status_code
        == 409
    )
