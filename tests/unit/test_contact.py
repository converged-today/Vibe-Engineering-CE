"""第 04、05、08、09 章。AC-029/031/037 分段。合成几何与原生链路分开。"""

import json
import math
import os
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from vibe_engineering.api.contact import contact_router
from vibe_engineering.api.step_mesh import step_mesh_router
from vibe_engineering.solver import contact_geometry as geom
from vibe_engineering.solver import (
    contact_jobs,
    contact_results,
    jobs,
    model_run,
    r05,
    step_mesh,
)
from vibe_engineering.solver.contact import Conditions, build
from vibe_engineering.solver.model_input import InvalidModel, parse_model

API = "/api/personal/contact"
MESH = "/api/personal/step-mesh"
MID = "a" * 64


def _boxes(gap: float = 0, offset: float = 0) -> tuple[bytes, dict[str, Any]]:
    """合成几何。每体沿对角线剖分为六个正向四面体，独立给出面映射。"""
    lines = ["*NODE"]
    elements = ["*ELEMENT,TYPE=C3D4,ELSET=SOLID"]
    faces = []
    for b in range(2):
        for i in range(8):
            xyz = (
                10 * (i % 2) + offset * b,
                10 * ((i >> 1) % 2),
                10 * (i >> 2) + (10 + gap) * b,
            )
            lines.append(f"{8 * b + i + 1}," + ",".join(map(str, xyz)))
        for j, (n, m) in enumerate(((2, 4), (4, 3), (3, 7), (7, 5), (5, 6), (6, 2)), 1):
            elements.append(
                f"{6 * b + j}," + ",".join(str(8 * b + k) for k in (1, n, m, 8))
            )
        for i, (e1, e2, side) in enumerate(
            ((3, 4, 1), (1, 6, 3), (5, 6, 1), (2, 3, 3), (1, 2, 1), (4, 5, 3)), 1
        ):
            faces.append(
                {
                    "id": i + b * 6,
                    "body": b + 1,
                    "kind": "Plane",
                    "sides": [[e1 + 6 * b, side], [e2 + 6 * b, side]],
                }
            )
    data = ("\n".join(lines + elements) + "\n").encode()
    return data, {"schema": 1, "mesh_sha256": sha256(data).hexdigest(), "faces": faces}


def _params(c: dict[str, Any]) -> dict[str, Any]:
    return {key: c[key] for key in geom.Pair.model_fields} | {
        "confirmed": True,
        "guide": "xmin-ymin",
        "young_mpa": 210000,
        "poisson": 0.3,
        "force_n": 1000,
    }


def _client(root: Path, solver: Path, gmsh: Path | None = None) -> TestClient:
    app = FastAPI()
    app.include_router(contact_router(root, solver))
    if gmsh:
        app.include_router(step_mesh_router(root, gmsh))
    return TestClient(app)


def test_geometry_drives_pair_not_topology_order() -> None:
    mesh, topo = _boxes()
    for face in topo["faces"]:
        face["body"] = 3 - face["body"]
        face["id"] += 120
    topo["faces"].reverse()
    stack = geom.inspect(MID, mesh, json.dumps(topo).encode())
    c = stack.candidate
    assert (c.master_body, c.slave_body, c.master_face, c.slave_face) == (
        2,
        1,
        126,
        131,
    )
    assert c.area_mm2 == 100 and c.gap_mm == 0 and c.normal_dot == -1
    assert stack.regions[126].nodes.isdisjoint(stack.regions[131].nodes)
    record, deck = build(stack, Conditions.model_validate(_params(c.model_dump())))
    assert (record.nodes, record.elements, record.constrained_dofs) == (16, 12, 20)
    assert math.fsum(deck.loads.values()) == pytest.approx(-1000)
    assert {n for n, d in deck.fixed if d == 3} == {1, 2, 3, 4}
    assert not deck.fixed.intersection(deck.loads)
    assert all(len(tri) == 3 for tri in stack.regions[131].triangles.values())
    assert (
        b"*CONTACT PAIR,INTERACTION=LAW,TYPE=SURFACE TO SURFACE\nSLAB,BASE"
        in deck.normalized
    )
    assert not any(k in deck.normalized for k in (b"*TIE", b"*EQUATION", b"*FRICTION"))
    with pytest.raises(InvalidModel):
        parse_model(deck.normalized.decode())


@pytest.mark.parametrize(
    ("gap", "offset", "reason"),
    [
        (-0.02, 0, "穿透"),
        (0.05, 0, "间隙"),
        (0, 11, "孤立"),
        (0, 0.1, "重合"),
        (0, 10, "孤立"),
    ],
)
def test_pair_blockers(gap: float, offset: float, reason: str) -> None:
    mesh, topo = _boxes(gap, offset)
    with pytest.raises(InvalidModel, match=reason):
        geom.inspect(MID, mesh, json.dumps(topo).encode())


@pytest.mark.parametrize(
    "bad",
    [
        {"body": 2},
        {"id": 2},
        {"body": True},
        {"kind": "Cylinder"},
        {"sides": []},
        {"sides": [[1, 1], [1, 1]]},
        {"sides": [[3, 1]]},
        {"sides": [[3, 1], [4, 7]]},
        {"sides": [[999, 1]]},
        {"sides": [[3, 1, 1]]},
        {"sides": [[3, 1], [4, True]]},
        {"command": "ccx"},
    ],
)
def test_invalid_topology(bad: dict[str, Any]) -> None:
    mesh, topo = _boxes()
    topo["faces"][0].update(bad)
    with pytest.raises(InvalidModel):
        geom.inspect(MID, mesh, json.dumps(topo).encode())


def test_reject_unbound_or_welded_mesh() -> None:
    mesh, topo = _boxes()
    raw = json.dumps(topo).encode()
    with pytest.raises(InvalidModel, match="版本"):
        geom.inspect(MID, mesh + b"\n", raw)
    for invalid in (
        mesh + b"*INCLUDE,INPUT=f\n",
        mesh.replace(b"1,1,2,4,8", b"1,2,1,4,8"),
        mesh.replace(b",9,", b",5,"),
        mesh.replace(b"*ELEMENT", b"17,0,0,0\n*ELEMENT"),
    ):
        topo["mesh_sha256"] = sha256(invalid).hexdigest()
        with pytest.raises(InvalidModel):
            geom.inspect(MID, invalid, json.dumps(topo).encode())


def test_reject_untrusted_requests(tmp_path: Path) -> None:
    with _client(tmp_path, tmp_path) as client:
        url = API + "/candidates"
        for obj in (
            {"mesh_id": "../../foo"},
            {"mesh_id": MID, "solver": "ccx.exe"},
            {"path": "x"},
            [MID],
        ):
            assert client.post(url, json=obj).status_code == 422
        assert (
            client.post(url + "?command=ccx", json={"mesh_id": MID}).status_code == 422
        )
        for content, code in [
            (f'{{"mesh_id":"{MID}","mesh_id":"{MID}"}}', 422),
            (" " * 5000, 413),
        ]:
            assert (
                client.post(
                    url, content=content, headers={"Content-Type": "application/json"}
                ).status_code
                == code
            )
        assert client.post(url, json={"mesh_id": MID}).status_code == 404
        assert client.get(API + "/jobs/job-abc").status_code == 404
        assert client.get(API + "/models/a").status_code == 404
    assert not list(tmp_path.iterdir())


def test_approval_and_atomic_freeze(tmp_path: Path) -> None:
    mesh, topo = _boxes()
    raw = json.dumps(topo).encode()
    stack = geom.inspect(MID, mesh, raw)
    params = _params(stack.candidate.model_dump())
    with (
        patch.object(contact_jobs, "read_stack", return_value=(stack, mesh, raw)),
        patch.object(r05, "check_solver"),
        patch.object(jobs._worker, "submit") as dispatch,
        _client(tmp_path, tmp_path) as client,
    ):
        for bad in (
            {"confirmed": False},
            {"confirmed": 1},
            {"confirmed": "true"},
            {"master_face": 11},
            {"master_face": 11, "slave_face": 6},
            {"slave_face": 99},
            {"support_face": 6},
            {"load_face": 11},
            {"guide": "auto"},
            {"force_n": 0},
            {"force_n": 1e6},
            {"poisson": 0.5},
            {"young_mpa": -1},
            {"solver": "ccx"},
            {"candidate_sha256": "f" * 64},
        ):
            response = client.post(API + "/preflight", json=params | bad)
            assert response.status_code == 422 and "detail" in response.json()
        for missing in params:
            request = {k: v for k, v in params.items() if k != missing}
            assert client.post(API + "/preflight", json=request).status_code == 422
        assert not list(tmp_path.iterdir())

        def freeze(_: int) -> dict[str, Any]:
            record: dict[str, Any] = client.post(API + "/preflight", json=params).json()
            return record

        with ThreadPoolExecutor(4) as pool:
            records = list(pool.map(freeze, range(8)))
        before = records[0]
        assert all(r == before for r in records)
        url = API + "/models/" + before["model_id"]
        assert client.get(url).json() == before
        assert client.get(API + "/jobs").json() == {"jobs": []}
        assert (
            client.post(
                url + "/jobs", json={"request_id": "x", "file": "a"}
            ).status_code
            == 422
        )
        folder = contact_jobs.ContactQueue(tmp_path, tmp_path).root / before["model_id"]
        for name in ("input.inp", "mesh.inp", "topology.json", "model.json"):
            path = folder / name
            original = path.read_bytes()
            path.write_bytes(original + b"*INCLUDE,INPUT=anything\n")
            try:
                assert (
                    client.post(url + "/jobs", json={"request_id": "x"}).status_code
                    == 409
                )
                assert client.post(API + "/preflight", json=params).status_code == 409
                assert path.read_bytes() != original
            finally:
                path.write_bytes(original)
        dispatch.assert_not_called()


def test_interrupted_delivery_and_unknown_never_restart(tmp_path: Path) -> None:
    mesh, topo = _boxes()
    raw = json.dumps(topo).encode()
    stack = geom.inspect(MID, mesh, raw)
    queue = contact_jobs.ContactQueue(tmp_path, tmp_path)
    with (
        patch.object(contact_jobs, "read_stack", return_value=(stack, mesh, raw)),
        patch.object(r05, "check_solver"),
        patch.object(jobs._worker, "submit", side_effect=RuntimeError) as dispatch,
    ):
        model = queue.freeze(
            Conditions.model_validate(_params(stack.candidate.model_dump()))
        )
        with pytest.raises(OSError):
            queue.submit(model.model_id, "once")
        ticket = queue.submit(model.model_id, "once")
        assert (
            ticket.status == "unknown"
            and ticket.run_id is None
            and ticket.contact_force_n is None
        )
        assert dispatch.call_count == 1
        # 模拟作业目录整体失联。独立回执仍保留，请求不会再派发。
        folder = queue.root / ticket.job_id
        folder.rename(queue.root / "detached")
        assert queue.submit(model.model_id, "once").status == "unknown"
        assert queue.read()[0].ticket_id == ticket.ticket_id
        assert dispatch.call_count == 1
        # 单张回执损坏只阻断该请求，不影响其他模型或新请求。
        contact_jobs._receipt(folder).write_bytes(b"truncated")
        with pytest.raises(contact_jobs.Conflict):
            queue.submit(model.model_id, "once")
        with pytest.raises(OSError):
            queue.submit(model.model_id, "another")
        assert dispatch.call_count == 2
        assert [t.request_id for t in queue.read()] == ["another"]


@pytest.mark.parametrize(
    ("failure", "expected"),
    [
        (OSError("solver"), "failed"),
        (subprocess.TimeoutExpired("ccx", 180), "failed"),
    ],
)
def test_cannot_launch_or_timed_out(
    tmp_path: Path, failure: Exception, expected: str
) -> None:
    mesh, topo = _boxes()
    raw = json.dumps(topo).encode()
    stack = geom.inspect(MID, mesh, raw)
    queue = contact_jobs.ContactQueue(tmp_path, tmp_path)
    with (
        patch.object(contact_jobs, "read_stack", return_value=(stack, mesh, raw)),
        patch.object(r05, "check_solver"),
        patch.object(model_run, "solve", side_effect=failure) as solve,
    ):
        model = queue.freeze(
            Conditions.model_validate(_params(stack.candidate.model_dump()))
        )
        ticket = queue.submit(model.model_id, "failed-attempt")
        jobs._worker.submit(lambda: None).result(timeout=10)
        failed = queue.submit(model.model_id, ticket.request_id)
        assert failed.status == expected and failed.job_id == ticket.job_id
        assert failed.run_id is None and failed.pid is None and failed.finished_at
        assert failed.reaction_z_n is None and failed.contact_force_n is None
        solve.assert_called_once()


def _poll(client: TestClient, job_id: str) -> dict[str, Any]:
    end = time.monotonic() + 30
    while time.monotonic() < end:
        record: dict[str, Any] = client.get(API + "/jobs/" + job_id).json()
        if record["status"] not in ("queued", "running"):
            assert record["status"] == "completed", record
            return record
        time.sleep(0.03)
    raise AssertionError("接触运行超时")


def test_actual_contact_and_long_workspace(tmp_path: Path) -> None:
    gmsh = os.getenv("VE_STEP_GMSH")
    ccx = os.getenv("VE_V1_CCX")
    if not gmsh or not ccx:
        pytest.skip("设置 VE_STEP_GMSH 和 VE_V1_CCX 以运行原生接触链路。")
    source = (
        Path(__file__).parents[2] / "examples/personal-v1/contact-stack.step"
    ).read_bytes()
    work = tmp_path / ("接触 压紧 " * 23 + "甲") / ("实算 长目录 " * 20 + "乙")
    assert len(str(work)) > 260
    queue = contact_jobs.ContactQueue(work, Path(ccx))
    first_id = {"request_id": "ccx-real-1"}
    with _client(work, Path(ccx), Path(gmsh)) as client:
        mesh = client.post(MESH, content=source).json()
        mid = mesh["mesh_id"]
        raw = client.get(f"{MESH}/{mid}/topology.json").content
        assert sha256(raw).hexdigest() == mesh["topology_sha256"]
        candidate = client.post(API + "/candidates", json={"mesh_id": mid}).json()
        assert candidate["area_mm2"] == pytest.approx(100)
        params = _params(candidate)
        other_mesh = client.post(MESH + "?fineness=7", content=source).json()["mesh_id"]
        assert (
            client.post(
                API + "/preflight", json=params | {"mesh_id": other_mesh}
            ).status_code
            == 422
        )
        quadratic = client.post(MESH + "?order=2", content=source).json()["mesh_id"]
        assert (
            client.post(API + "/candidates", json={"mesh_id": quadratic}).status_code
            == 422
        )
        path = step_mesh.mesh_root(work) / mid / "topology.json"
        path.write_bytes(raw[:-1])
        try:
            assert client.post(API + "/preflight", json=params).status_code == 409
        finally:
            path.write_bytes(raw)
        model = client.post(API + "/preflight", json=params).json()
        half = client.post(API + "/preflight", json=params | {"force_n": 500}).json()
        assert model["model_id"] != half["model_id"]
        assert client.get(API + "/jobs").json() == {"jobs": []}
        submit = API + "/models/" + model["model_id"] + "/jobs"
        reduced = API + "/models/" + half["model_id"] + "/jobs"

        def send(_: int) -> dict[str, Any]:
            response = client.post(submit, json=first_id)
            assert response.status_code == 200, response.text
            ticket: dict[str, Any] = response.json()
            return ticket

        with patch.object(model_run, "solve", wraps=model_run.solve) as launch:
            with ThreadPoolExecutor(4) as pool:
                receipts = list(pool.map(send, range(6)))
            assert len({r["ticket_id"] for r in receipts}) == 1
            queued = next(r for r in receipts if r["status"] == "queued")
            assert not queued["run_id"] and queued["contact_force_n"] is None
            job = _poll(client, queued["job_id"])
            assert launch.call_count == 1
        assert client.post(reduced, json=first_id).status_code == 409
        assert client.post(submit, json=first_id).json() == job
        assert job["reaction_z_n"] == pytest.approx(1000, rel=1e-5)
        assert job["contact_force_n"] == pytest.approx(1000, rel=1e-5)
        assert job["shear_force_n"] == 0 and job["contact_points"] > 0
        assert job["contact_area_mm2"] == pytest.approx(100, rel=0.005)
        assert job["balance_error"] < 1e-5
        # 单轴自由横向膨胀，Z 压缩 = 两块体压缩 + 线性法向罚柔度。
        strain = 10 / 210000
        peak = math.hypot(3 * strain, 3 * strain, 20.1 * strain)
        assert job["max_displacement_mm"] == pytest.approx(peak, rel=0.001)
        assert job["max_overclosure_mm"] == pytest.approx(0.1 * strain, rel=0.005)
        rerun = _poll(
            client, client.post(submit, json={"request_id": "retry"}).json()["job_id"]
        )
        assert rerun["previous_job_id"] == job["job_id"]
        assert (
            rerun["run_id"] != job["run_id"] and rerun["ticket_id"] != job["ticket_id"]
        )
        other = _poll(
            client, client.post(reduced, json={"request_id": "half"}).json()["job_id"]
        )
        assert other["contact_force_n"] == pytest.approx(500)
        assert other["max_displacement_mm"] == pytest.approx(peak / 2, rel=0.001)
        url = API + "/jobs/" + job["job_id"]
        assert "Job finished" in client.get(url + "/log").json()["text"]
        run = queue.root / job["job_id"] / "run"
        for name in ("started.json", "mod.inp", *contact_results.OUTPUTS):
            item = run / name
            original = item.read_bytes()
            item.write_bytes(original[:-1])
            try:
                invalid = client.get(url).json()
                assert invalid["status"] == "incomplete"
                assert all(
                    invalid[k] is None for k in contact_results.Results.model_fields
                )
                if name in ("started.json", "ccx.log"):
                    assert client.get(url + "/log").status_code == 409
            finally:
                item.write_bytes(original)
        frozen, stack, deck = queue.frozen(model["model_id"])
        dat = (run / "mod.dat").read_bytes()
        for bad in (
            dat.replace(b"-1.000000E+03", b"-5.000000E+02"),
            dat.split(b"statistics for slave")[0],
        ):
            assert bad != dat
            (run / "mod.dat").write_bytes(bad)
            try:
                with pytest.raises(ValueError):
                    contact_results.extract(run, frozen, stack, deck)
            finally:
                (run / "mod.dat").write_bytes(dat)
        assert client.get(url).json() == job
        assert len(client.get(API + "/jobs").json()["jobs"]) == 3
    # 真正重开解释器，重送原号不能触发一次新派发。
    script = """
import sys,json
from pathlib import Path
from unittest.mock import patch
from vibe_engineering.solver import contact_jobs, jobs
q=contact_jobs.ContactQueue(Path(sys.argv[1]),Path(sys.argv[2]))
with patch.object(jobs._worker,'submit') as dispatch:
    print(q.submit(sys.argv[3],'ccx-real-1').model_dump_json())
    dispatch.assert_not_called()
"""
    process = subprocess.run(
        [
            sys.executable,
            "-B",
            "-X",
            "utf8",
            "-c",
            script,
            str(work),
            ccx,
            model["model_id"],
        ],
        check=True,
        capture_output=True,
        timeout=30,
    )
    assert json.loads(process.stdout) == job
