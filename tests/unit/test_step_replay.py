"""第 03 章 4.1、04 章，STEP 整体几何准备，独立复核派生件。"""

import base64
import math
import os
import subprocess
from hashlib import sha256
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, patch

import anyio
import pytest
from pydantic import ValidationError
from vibe_engineering.solver import step_replay as replay
from vibe_engineering.solver.step_mesh import (
    CancelledMesh,
    DamagedMesh,
    create_mesh,
    mesh_root,
)

SCALE = {"operation": "scale", "factors": [2, 1, 1]}
MOVE = {"operation": "translate", "axis": "X", "unit": "m", "value": 0.003}
CUT = {"operation": "split", "axis": "X", "unit": "cm", "value": 1}
TURN = {"operation": "rotate", "axis": "Z", "angle_deg": 90}
REQUEST = {
    "mesh_id": "a" * 64,
    "input_sha256": "b" * 64,
    "steps": [SCALE, MOVE, CUT, TURN],
}


def test_strict_steps() -> None:
    spec = replay.ReplayInput.model_validate(REQUEST)
    assert [row.get("value_mm") for row in spec.history()] == [None, 3, 10, None]
    for steps in (
        [],
        [CUT] * 9,
        [SCALE | {"factors": [1, 2]}],
        [SCALE | {"factors": [1, -1, 1]}],
        [SCALE | {"factors": [1, True, 1]}],
        [SCALE | {"factors": [1, 0, 1]}],
        [SCALE | {"factors": [1, 1, 101]}],
        [MOVE | {"axis": "A"}],
        [MOVE | {"unit": "deg"}],
        [MOVE | {"value": math.nan}],
        [MOVE | {"value": 1001}],
        [MOVE | {"value": "10"}],
        [TURN | {"angle_deg": 361}],
        [CUT | {"operation": "run"}],
        [CUT | {"path": "file.step"}],
    ):
        with pytest.raises(ValidationError):
            replay.ReplayInput.model_validate(REQUEST | {"steps": steps})
    for fields in (
        {"mesh_id": "../other"},
        {"input_sha256": "0" * 63},
        {"command": "run"},
    ):
        with pytest.raises(ValidationError):
            replay.ReplayInput.model_validate(REQUEST | fields)


async def connected() -> bool:
    return False


def test_missing_or_cancelled_never_runs(tmp_path: Path) -> None:
    spec = replay.ReplayInput.model_validate(REQUEST)
    with patch.object(replay, "worker_job") as job:
        with pytest.raises(LookupError):
            anyio.run(replay.replay, tmp_path, tmp_path, spec, connected)
        with pytest.raises(CancelledMesh):
            anyio.run(replay._run, tmp_path, tmp_path, AsyncMock(return_value=True))
        job.assert_not_called()
    assert not list(tmp_path.iterdir())


def test_worker_stops_without_output(tmp_path: Path) -> None:
    with (
        patch.object(replay, "worker_job") as job,
        patch.object(subprocess, "Popen") as popen,
    ):
        job.return_value.__enter__.return_value = "test"
        child = popen.return_value.__enter__.return_value
        child.poll.return_value = None
        with patch.object(replay, "TIMEOUT", 0), pytest.raises(TimeoutError):
            anyio.run(replay._run, tmp_path, tmp_path, connected)
        with pytest.raises(CancelledMesh):
            anyio.run(
                replay._run, tmp_path, tmp_path, AsyncMock(side_effect=[False, True])
            )
        assert child.kill.call_count == child.wait.call_count == 2
        assert popen.call_args.kwargs["env"]["VE_STEP_JOB"] == "test"
        assert popen.call_args.args[0][1] == "-ISB"
    assert not list(tmp_path.iterdir())


def test_real_step_geometry(tmp_path: Path) -> None:
    if not os.getenv("VE_STEP_GMSH"):
        pytest.skip("请设置已核验的 VE_STEP_GMSH 环境。")
    anyio.run(_geometry, tmp_path, Path(os.environ["VE_STEP_GMSH"]))


async def _geometry(work: Path, gmsh: Path) -> None:
    samples = Path(__file__).resolve().parents[2] / "examples/personal-v1"
    root = mesh_root(work)
    cube = (samples / "cube.step").read_bytes()

    async def generate(data: bytes) -> replay.ReplayInput:
        mesh = await create_mesh(root, gmsh, data, 0.0, 1, 5, connected)
        return replay.ReplayInput.model_validate(
            {**REQUEST, "mesh_id": mesh.mesh_id, "input_sha256": mesh.input_sha256}
        )

    def receipts() -> dict[Path, tuple[int, bytes]]:
        return {
            p: (p.stat().st_mtime_ns, sha256(p.read_bytes()).digest())
            for p in root.rglob("*")
            if p.is_file()
        }

    async def prepare(
        spec: replay.ReplayInput, steps: list[dict[str, Any]]
    ) -> dict[str, Any]:
        history = replay.ReplayInput.model_validate(
            {**spec.model_dump(), "steps": steps}
        )
        before = receipts()
        out = await replay.replay(work, gmsh, history, connected)
        assert receipts() == before
        assert out["mesh_id"] == spec.mesh_id
        digest = spec.input_sha256
        for entry in out["steps"]:
            assert entry["input_sha256"] == digest
            digest = entry["output_sha256"]
        if out["status"] == "blocked":
            assert out["after"] is out["step_sha256"] is out["step_base64"] is None
        else:
            assert (
                sha256(base64.b64decode(out["step_base64"], validate=True)).hexdigest()
                == digest
                == out["step_sha256"]
            )
        return out

    plain = await generate(cube)
    failed = await prepare(plain, [SCALE, CUT | {"value": 3}, MOVE])
    assert [s["status"] for s in failed["steps"]] == ["done", "failed", "paused"]
    assert failed["steps"][1]["after"] is None and failed["steps"][2]["before"] is None
    success = await prepare(plain, [SCALE, MOVE, CUT, TURN])
    assert [s["status"] for s in success["steps"]] == ["done"] * 4
    assert success["steps"][0]["output_sha256"] == failed["steps"][0]["output_sha256"]
    assert success["after"]["bounds_mm"] == pytest.approx(
        [-10, 3, 0, 0, 23, 10], abs=1e-6
    )
    assert success["after"]["solids"] == 2
    assert success["after"]["volume_mm3"] == pytest.approx(2000.0)
    assert success == await prepare(plain, [SCALE, MOVE, CUT, TURN])
    regenerated = await generate(base64.b64decode(success["step_base64"]))
    assert regenerated.input_sha256 == success["step_sha256"]
    metre = await generate(cube.replace(b".MILLI.,.METRE.", b"$,.METRE."))
    shifted = await prepare(metre, [MOVE])
    assert shifted["source_unit"] == "m"
    assert shifted["after"]["bounds_mm"] == pytest.approx(
        [3, 0, 0, 10003, 10000, 10000], abs=1e-6
    )
    plate = await generate((samples / "plate-hole.step").read_bytes())
    round_wall = await prepare(plate, [SCALE | {"factors": [2] * 3}, CUT])
    assert round_wall["after"]["volume_mm3"] == pytest.approx(
        round_wall["before"]["volume_mm3"] * 8
    )
    mismatch = plain.model_copy(update={"input_sha256": plate.input_sha256})
    with patch.object(replay, "_run") as worker:
        with pytest.raises(DamagedMesh):
            await replay.replay(work, gmsh, mismatch, connected)
        (root / plain.mesh_id / "input.step").write_bytes(cube + b"\n")
        with pytest.raises(DamagedMesh):
            await replay.replay(work, gmsh, plain, connected)
        worker.assert_not_called()
