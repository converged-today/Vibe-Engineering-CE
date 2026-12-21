"""第 03 章 4.1 / AC-024，端盖几何准备重放与断点修复。"""

import base64
import json
import os
import subprocess
from hashlib import sha256
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient
from vibe_engineering.api.cover_replay import cover_replay_router
from vibe_engineering.api.step_mesh import step_mesh_router
from vibe_engineering.solver import cover_replay as replay
from vibe_engineering.solver.step_mesh import DamagedMesh, mesh_root

URL = "/api/personal/cover-replay"
TARGETS = ["H01", "H04", "H02"]
ORIGINAL, SPLIT, MISSING = replay.REPLAY_SOURCES


def client_for(folder: Path, gmsh: Path) -> TestClient:
    app = FastAPI()
    app.include_router(cover_replay_router(folder, gmsh))
    app.include_router(step_mesh_router(folder, gmsh))
    return TestClient(app)


def test_untrusted_replay_request_never_launches(tmp_path: Path) -> None:
    spec = {"mesh_id": "b" * 64, "input_sha256": ORIGINAL, "targets": TARGETS}
    with client_for(tmp_path, tmp_path) as c, patch.object(replay, "_run") as worker:
        for extra in (
            {"path": "other.step"},
            {"command": "run"},
            {"mesh_id": "../mesh"},
            {"input_sha256": "0" * 63},
            {"targets": ["H01", "H04"]},
            {"targets": ["H02", "H02", "H04"]},
            {"targets": ["H01", "H09", "H02"]},
            {"targets": ["H01", "-c", "H02"]},
        ):
            assert c.post(URL, json=spec | extra).status_code == 422
        headers = {"Content-Type": "application/json"}
        body = json.dumps(spec)[:-1] + ',"targets":["H02","H04","H08"]}'
        assert c.post(URL, content=body, headers=headers).status_code == 422
        assert c.post(URL, content=b" " * 4097, headers=headers).status_code == 413
        assert c.post(URL, content=b"{}").status_code == 422
        assert c.post(URL + "?path=1", json=spec).status_code == 422
        assert c.post(URL, json=spec).status_code == 404
        worker.assert_not_called()
    assert not list(tmp_path.iterdir())


def test_timeout_or_disconnect_stops_replay(tmp_path: Path) -> None:
    request = {"mesh_id": "a" * 64, "input_sha256": ORIGINAL, "targets": TARGETS}
    with (
        client_for(tmp_path, tmp_path) as client,
        patch.object(replay, "_source", return_value=(b"test", 1.0)),
        patch.object(replay, "check_gmsh"),
        patch.object(replay, "worker_job") as job,
        patch.object(subprocess, "Popen") as popen,
        patch.object(replay, "_report") as report,
    ):
        job.return_value.__enter__.return_value = "test"
        child = popen.return_value.__enter__.return_value
        child.poll.return_value = None
        with patch.object(replay, "TIMEOUT", 0.0):
            assert client.post(URL, json=request).status_code == 504
        disconnect = AsyncMock(side_effect=[False, True])
        with patch.object(Request, "is_disconnected", disconnect):
            assert client.post(URL, json=request).status_code == 499
        assert child.kill.call_count == child.wait.call_count == 2
        assert popen.call_args.args[0][1] == "-ISB"
        assert popen.call_args.kwargs["env"]["VE_STEP_JOB"] == "test"
        assert not popen.call_args.kwargs["cwd"].exists()
        report.assert_not_called()


def test_blocked_state_keeps_only_verified_prefix(tmp_path: Path) -> None:
    # 仅模拟受限进程的面核验记录，不生成实体。真实回读见下方实机用例。
    missing_faces = {
        "H01": [8, 9],
        "H02": [7],
        "H03": [4],
        "H04": [],
        "H05": [5],
        "H06": [6],
        "H07": [11],
        "H08": [12],
    }
    snap = {
        "sha256": MISSING,
        "volume_mm3": 10.0,
        "face_count": 52,
        "faces": missing_faces,
    }
    path = tmp_path / "state0.json"
    path.write_text(json.dumps(snap))
    spec = replay.ReplayInput(mesh_id="a" * 64, input_sha256=MISSING, targets=TARGETS)
    record = replay._report(tmp_path, spec, 10.0)
    assert record["status"] == "blocked"
    assert record["step_base64"] is record["step_sha256"] is None
    done, failed, paused = record["steps"]
    assert done["status"] == "satisfied"
    assert done["before_faces"] == done["after_faces"] == [8, 9]
    assert done["input_sha256"] == done["output_sha256"] == MISSING
    assert failed["status"] == "failed" and failed["target"] == "H04"
    assert failed["input_sha256"] == MISSING and failed["output_sha256"] is None
    assert failed["candidates"] == ["H03", "H05", "H06", "H07", "H08"]
    assert paused["status"] == "paused"
    assert paused["input_sha256"] is paused["output_sha256"] is None
    for change in (
        {"sha256": SPLIT},
        {"volume_mm3": 10.1},
        {"face_count": 11},
        {"faces": missing_faces | {"H04": [8]}},
        {"faces": missing_faces | {"H01": [8, 8]}},
        {"faces": missing_faces | {"H01": [8]}},
    ):
        path.write_text(json.dumps(snap | change))
        with pytest.raises(DamagedMesh):
            replay._report(tmp_path, spec, 10.0)


def test_real_occ_replay(tmp_path: Path) -> None:
    if not (os.getenv("VE_STEP_GMSH") and os.getenv("VE_COVER_SAMPLES")):
        pytest.skip("实测需要 VE_STEP_GMSH 和含三份公开件的 VE_COVER_SAMPLES")
    env = Path(os.environ["VE_STEP_GMSH"])
    samples = Path(os.environ["VE_COVER_SAMPLES"])
    root = mesh_root(tmp_path)

    def receipts() -> dict[Path, tuple[str, int]]:
        return {
            p: (sha256(p.read_bytes()).hexdigest(), p.stat().st_mtime_ns)
            for p in root.rglob("*")
            if p.is_file()
        }

    with client_for(tmp_path, env) as c:
        meshes: dict[str, str] = {}
        for stem, digest in zip(
            ("R05", "R05-split-H01", "R05-split-H01-missing-H04"),
            replay.REPLAY_SOURCES,
            strict=True,
        ):
            source = (samples / f"{stem}.step").read_bytes()
            assert sha256(source).hexdigest() == digest
            r = c.post(
                "/api/personal/step-mesh?size_mm=10&order=2&fineness=5", content=source
            )
            assert r.status_code == 200, r.text[:250]
            meshes[digest] = r.json()["mesh_id"]
        previous = receipts()
        assert previous
        for digest, targets, statuses in (
            (ORIGINAL, TARGETS, ["done", "done", "done"]),
            (SPLIT, TARGETS, ["satisfied", "done", "done"]),
            (MISSING, TARGETS, ["satisfied", "failed", "paused"]),
            (MISSING, ["H03", "H04", "H02"], ["done", "failed", "paused"]),
            (MISSING, ["H01", "H03", "H02"], ["satisfied", "done", "done"]),
        ):
            body = {
                "mesh_id": meshes[digest],
                "input_sha256": digest,
                "targets": targets,
            }
            r = c.post(URL, json=body)
            assert r.status_code == 200, r.text[:250]
            record = r.json()
            steps = record["steps"]
            assert [step["status"] for step in steps] == statuses
            assert [step["target"] for step in steps] == targets
            last = digest
            for step in steps:
                assert step["input_sha256"] == last
                last = step["output_sha256"]
                if step["status"] == "done":
                    assert (
                        len(step["before_faces"]) == 1 and len(step["after_faces"]) == 2
                    )
                    assert (
                        abs(step["volume_before_mm3"] - step["volume_after_mm3"]) < 1e-6
                    )
            if digest == ORIGINAL:
                assert steps[0]["output_sha256"] == SPLIT
            if "failed" in statuses:
                assert record["status"] == "blocked"
                assert record["step_base64"] is record["step_sha256"] is None
            else:
                assert record["status"] == "completed"
                data = base64.b64decode(record["step_base64"], validate=True)
                assert sha256(data).hexdigest() == last == record["step_sha256"]
            assert previous == receipts()
        wrong = {
            "mesh_id": meshes[ORIGINAL],
            "input_sha256": MISSING,
            "targets": TARGETS,
        }
        assert c.post(URL, json=wrong).status_code == 409
        assert previous == receipts()
        # 破坏仅位于本次 pytest 工作区的网格副本，验证服务在启动前拒绝。
        local = root / meshes[MISSING] / "mesh.inp"
        local.write_bytes(local.read_bytes() + b"\n")
        with patch.object(replay, "_run") as worker:
            assert (
                c.post(URL, json=wrong | {"mesh_id": meshes[MISSING]}).status_code
                == 409
            )
            worker.assert_not_called()
