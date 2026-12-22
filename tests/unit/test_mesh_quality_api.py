"""AC-034 由本机生成目录或已恢复的内容库只读重建网格质量。"""

import json
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from threading import Barrier, Event
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sample_inputs import sample_file
from vibe_engineering.api import step_mesh as mesh_api
from vibe_engineering.api.app import create_app
from vibe_engineering.solver import mesh_quality, step_mesh
from vibe_engineering.solver.model_input import MAX_INPUT
from vibe_engineering.workspace.portable import BlobStore

BASE = "/api/personal/step-mesh"
SOURCE = Path(__file__).resolve().parents[2] / "examples/personal-v1/statics-twins.step"


@pytest.fixture
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    monkeypatch.setattr(mesh_api, "check_gmsh", lambda _: None)
    with TestClient(
        create_app(tmp_path, gmsh=tmp_path), base_url="http://127.0.0.1:8765"
    ) as session:
        yield session


def _sha(data: bytes) -> str:
    return sha256(data).hexdigest()


def _files(root: Path) -> dict[Path, str]:
    return {f: _sha(f.read_bytes()) if f.is_file() else "" for f in root.rglob("*")}


def _blob(client: TestClient, data: bytes) -> str:
    key = _sha(data)
    assert client.put("/api/personal/blobs/" + key, content=data).is_success
    return key


@dataclass
class _Case:
    summary: dict[str, Any]
    stored: dict[str, Any]
    files: dict[str, bytes]

    @property
    def url(self) -> str:
        return f"{BASE}/{self.summary['mesh_id']}/quality"

    def local(self, root: Path) -> Path:
        target = step_mesh.mesh_root(root) / str(self.summary["mesh_id"])
        target.mkdir(parents=True)
        raw = json.dumps(self.summary).encode()
        (target / "summary.json").write_bytes(raw)
        (target / "summary.sha256").write_bytes(sha256(raw).digest())
        for name, data in self.files.items():
            (target / name).write_bytes(data)
        return target

    def restore(self, client: TestClient) -> None:
        for data in self.files.values():
            _blob(client, data)


def _case(order: int = 1, profile: str | None = None) -> _Case:
    # 两个独立直角四面体，第二个高度减半。最小雅可比 1/2，minSICN 2/3。
    width = 4 if order == 1 else 10
    kind = f"C3D{width}"
    lines = ["*NODE"]
    cells = [f"*ELEMENT,TYPE={kind},ELSET=SOLID"]
    faces: list[dict[str, Any]] = []
    for i, height in enumerate((1, 0.5)):
        points: list[tuple[float, float, float]] = [
            (0, 0, 0),
            (1, 0, 0),
            (0, 1, 0),
            (0, 0, height),
        ]
        if order == 2:
            points.extend(
                [
                    (0.5, 0, 0),
                    (0.5, 0.5, 0),
                    (0, 0.5, 0),
                    (0, 0, height / 2),
                    (0.5, 0, height / 2),
                    (0, 0.5, height / 2),
                ]
            )
        for j, (x, y, z) in enumerate(points, 1):
            lines.append(f"{i * width + j},{x + 3 * i},{y},{z}")
        ids = range(i * width + 1, i * width + width + 1)
        cells.append(f"{i + 1}," + ",".join(map(str, ids)))
        for side in range(1, 5):
            faces.append(
                {
                    "id": len(faces) + 1,
                    "body": i + 1,
                    "kind": "Plane",
                    "sides": [[i + 1, side]],
                }
            )
    mesh = ("\n".join(lines + cells) + "\n").encode()
    topo = json.dumps({"schema": 1, "mesh_sha256": _sha(mesh), "faces": faces}).encode()
    source = sample_file(SOURCE).read_bytes()
    files = {"input.step": source, "mesh.inp": mesh, "topology.json": topo}
    fields: dict[str, Any] = {
        "nodes": width * 2,
        "elements": 2,
        "solids": 2,
        "element_type": kind,
        "worst_element": 2,
        "min_quality": 2 / 3 + 1e-14,
        "input_sha256": _sha(source),
        "mesh_sha256": _sha(mesh),
        "topology_sha256": _sha(topo),
    }
    mid = step_mesh._identity(_sha(source), 1.0, order, 5, strategy=profile)
    settings: dict[str, Any] = {"size_mm": 1, "order": str(order), "fineness": "5"}
    if profile:
        settings["profile"] = profile
    summary = {
        **fields,
        "mesh_id": mid,
        "min_det_jac": 0.5,
        "strategy": profile or "default",
        "size_mm": 1.0,
        "source_unit": "mm",
        "requested_size_mm": 1.0,
        "fineness": 5,
        "order": order,
        "bounds_mm": [0, 0, 0, 4, 1, 1],
        "volume_mm3": 0.25,
        "mesh_volume_mm3": 0.25,
    }
    return _Case(summary, {**fields, "settings": settings}, files)


@pytest.mark.parametrize(
    ("order", "profile"), [(1, None), (2, None), *((1, s) for s in step_mesh.REFINED)]
)
def test_original_equals_restored(
    tmp_path: Path, client: TestClient, order: int, profile: str | None
) -> None:
    item = _case(order, profile)
    assert client.get(item.url).status_code == 404 and not _files(tmp_path)
    item.restore(client)
    before = _files(tmp_path)
    recovered = client.post(item.url, json=item.stored)
    assert recovered.status_code == 200, recovered.text[:160]
    assert before == _files(tmp_path)
    item.local(tmp_path)
    before = _files(tmp_path)
    current = client.get(item.url)
    assert current.content == recovered.content
    assert current.headers["cache-control"] == "no-store"
    assert client.post(item.url, json=item.stored).status_code == 409
    assert _files(tmp_path) == before
    info = current.json()
    for key in (
        "mesh_id",
        "input_sha256",
        "mesh_sha256",
        "topology_sha256",
        "element_type",
    ):
        assert info[key] == item.summary[key]
    assert info["schema"] == 1 and info["status"] == "accepted" and info["reason"] == ""
    assert len(info["points"]) == item.summary["nodes"]
    assert [c["body"] for c in info["cells"]] == [1, 2]
    second = info["cells"][1]
    assert second["id"] == 2 and second["det_jac_mm3"] == 0.5
    assert second["min_sicn"] == pytest.approx(2 / 3)
    assert second["nodes"] == list(range(5, 9) if order == 1 else range(11, 21))


@pytest.mark.parametrize(
    "name",
    ["summary.json", "summary.sha256", "input.step", "mesh.inp", "topology.json"],
)
def test_broken_local_never_uses_backup(
    tmp_path: Path, client: TestClient, name: str
) -> None:
    item = _case()
    item.restore(client)
    folder = item.local(tmp_path)
    (folder / name).unlink()
    before = _files(tmp_path)
    assert client.get(item.url).status_code == 409
    assert client.post(item.url, json=item.stored).status_code == 409
    assert _files(tmp_path) == before


@pytest.mark.parametrize(
    "field,value",
    [
        ("elements", 3),
        ("nodes", 10),
        ("solids", 1),
        ("element_type", "C3D10"),
        ("gmsh_version", "other"),
        ("worst_element", 1),
        ("worst_element", 3),
        ("min_quality", 0.66),
        ("min_det_jac", 0.45),
        ("mesh_volume_mm3", 0.247),
    ],
)
def test_summary_with_valid_hash_is_not_enough(
    tmp_path: Path, client: TestClient, field: str, value: object
) -> None:
    item = _case()
    item.summary[field] = value
    item.local(tmp_path)
    assert client.get(item.url).status_code == 409


@pytest.mark.parametrize(
    "bad",
    [
        {"nodes": 7},
        {"elements": 3},
        {"solids": 3},
        {"worst_element": 1},
        {"min_quality": 0.62},
        {"settings": {"size_mm": 1, "order": 1, "fineness": 8}},
        {"topology_sha256": "a" * 64},
        {"mesh_sha256": "d" * 64},
        {"input_sha256": "0" * 64},
    ],
)
def test_restored_mismatch(
    tmp_path: Path, client: TestClient, bad: dict[str, Any]
) -> None:
    item = _case()
    item.restore(client)
    before = _files(tmp_path)
    assert client.post(item.url, json={**item.stored, **bad}).status_code == 409
    assert before == _files(tmp_path)


def test_no_new_identity_with_damaged_or_oversize_blobs(
    tmp_path: Path, client: TestClient
) -> None:
    item = _case()
    assert client.post(item.url, json=item.stored).status_code == 409 and not _files(
        tmp_path
    )
    item.restore(client)
    payload = item.stored.copy()
    payload["mesh_sha256"] = _blob(client, b"A" * (MAX_INPUT + 1))
    assert client.post(item.url, json=payload).status_code == 413
    payload["mesh_sha256"] = _blob(
        client, item.files["mesh.inp"].replace(b"0.5", b"0.6")
    )
    assert client.post(item.url, json=payload).status_code == 409
    topology = json.loads(item.files["topology.json"])
    topology["faces"].pop()
    bad = _blob(client, json.dumps(topology).encode())
    assert (
        client.post(item.url, json={**item.stored, "topology_sha256": bad}).status_code
        == 409
    )
    (BlobStore(tmp_path).objects / item.stored["mesh_sha256"]).write_bytes(b"broken")
    assert client.post(item.url, json=item.stored).status_code == 409
    assert not (tmp_path / "step-mesh").exists()


def test_body_and_workspace_guards(tmp_path: Path, client: TestClient) -> None:
    item = _case()
    assert client.get(item.url + "?file=input.step").status_code == 422
    assert client.get(BASE + "/ABC/quality").status_code == 404
    assert client.get(item.url, headers={"X-VE-Workspace": "other"}).status_code == 409
    assert (
        client.post(
            item.url, json=item.stored, headers={"Origin": "http://localhost:9999"}
        ).status_code
        == 403
    )
    assert client.post(item.url, content=b"{}").status_code == 422
    headers = {"Content-Type": "application/json; charset=utf-8"}
    assert (
        client.post(item.url, headers=headers, content=b" " * 4097).status_code == 413
    )
    for data in [b"[", b'{"nodes":2,"nodes":3}', b"[]", b"\xff"]:
        assert client.post(item.url, headers=headers, content=data).status_code == 422
    for change in (
        {"x": 1},
        {"path": "../../x"},
        {"command": "run"},
        {"nodes": True},
        {"min_quality": None},
        {"mesh_sha256": "/tmp/x"},
    ):
        assert client.post(item.url, json={**item.stored, **change}).status_code == 422
    for change in (
        {"profile": None},
        {"profile": "other"},
        {"size_mm": -1},
        {"order": True},
        {"order": "2"},
        {"fineness": "01"},
    ):
        body = {**item.stored, "settings": {**item.stored["settings"], **change}}
        assert client.post(item.url, json=body).status_code == 422
    assert not _files(tmp_path)


def test_recovery_cannot_hide_concurrent_publish(
    tmp_path: Path, client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    item = _case()
    item.restore(client)
    check = mesh_quality.validate_report

    def publish(report: dict[str, Any]) -> None:
        check(report)
        item.local(tmp_path)

    with monkeypatch.context() as changes:
        changes.setattr(mesh_quality, "validate_report", publish)
        assert client.post(item.url, json=item.stored).status_code == 409
    assert client.get(item.url).status_code == 200


def test_recompute_optional_metadata_and_reject_bad_quality(client: TestClient) -> None:
    item = _case()
    item.restore(client)
    body = {
        k: v
        for k, v in item.stored.items()
        if k not in {"min_quality", "worst_element"}
    }
    assert client.post(item.url, json=body).status_code == 200
    mesh = item.files["mesh.inp"].replace(b"0.5", b"0.000001")
    topo = json.loads(item.files["topology.json"])
    topo["mesh_sha256"] = body["mesh_sha256"] = _blob(client, mesh)
    body["topology_sha256"] = _blob(client, json.dumps(topo).encode())
    assert client.post(item.url, json=body).status_code == 409


def test_concurrent_limit_released(
    tmp_path: Path, client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    item = _case()
    item.local(tmp_path)
    check = mesh_quality.validate_report
    ready = Barrier(3)
    resume = Event()

    def delayed(report: dict[str, Any]) -> None:
        check(report)
        ready.wait(10)
        assert resume.wait(10)

    with monkeypatch.context() as changes, ThreadPoolExecutor(max_workers=2) as pool:
        changes.setattr(mesh_quality, "validate_report", delayed)
        waiting = [pool.submit(client.get, item.url) for _ in range(2)]
        try:
            ready.wait(10)
            assert client.get(item.url).status_code == 429
        finally:
            resume.set()
        assert [r.result().status_code for r in waiting] == [200, 200]
    assert client.get(item.url).status_code == 200
