"""AC-020、024：用本机 OCC 验证单面偏移、选区证据和失败隔离。"""

import base64
import json
import math
import os
from hashlib import sha256
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, patch

import anyio
import pytest
from vibe_engineering.solver import step_edit as edit
from vibe_engineering.solver import step_edit_worker as worker
from vibe_engineering.solver.step_mesh import (
    CancelledMesh,
    DamagedMesh,
    MeshSummary,
    create_mesh,
    mesh_root,
)

SAMPLES = Path(__file__).resolve().parents[2] / "examples/personal-v1"


async def connected() -> bool:
    return False


def test_worker_requires_live_request(tmp_path: Path) -> None:
    with patch.object(edit, "worker_job") as job, pytest.raises(CancelledMesh):
        anyio.run(edit._run, tmp_path, tmp_path, AsyncMock(return_value=True))
    job.assert_not_called()


@pytest.fixture(scope="module")
def gmsh() -> Path:
    if not os.environ.get("VE_STEP_GMSH"):
        pytest.skip("请设置已核验的 VE_STEP_GMSH。")
    return Path(os.environ["VE_STEP_GMSH"])


def _generate(
    work: Path, gmsh: Path, source: bytes, order: int = 1, size: float = 0.0
) -> MeshSummary:
    return anyio.run(
        create_mesh, mesh_root(work), gmsh, source, size, order, 5, connected
    )


def _plan(mesh: MeshSummary, *steps: tuple[int, float]) -> edit.EditInput:
    return edit.EditInput.model_validate(
        {
            **mesh.model_dump(
                include={"mesh_id", "mesh_sha256", "input_sha256", "topology_sha256"}
            ),
            "steps": [{"face_id": i, "offset_mm": v} for i, v in steps],
        }
    )


def _preview(work: Path, gmsh: Path, plan: edit.EditInput) -> dict[str, Any]:
    root = mesh_root(work)

    def files() -> dict[Path, tuple[int, str]]:
        return {
            p: (p.stat().st_mtime_ns, sha256(p.read_bytes()).hexdigest())
            for p in root.rglob("*")
            if p.is_file()
        }

    before = files()
    out = anyio.run(edit.replay, work, gmsh, plan, connected)
    assert files() == before
    digest = plan.input_sha256
    state = out["before"]
    for i, row in enumerate(out["steps"], 1):
        assert row["index"] == i
        assert row["input_sha256"] == digest and row["before"] == state
        state = row["after"]
        digest = row["output_sha256"]
    if out["status"] == "blocked":
        assert out["after"] is out["step_base64"] is out["step_sha256"] is None
    else:
        assert out["after"] == state
        assert (
            sha256(base64.b64decode(out["step_base64"], validate=True)).hexdigest()
            == out["step_sha256"]
            == digest
        )
    return out


def test_plate_hole_and_replay(tmp_path: Path, gmsh: Path) -> None:
    source = (SAMPLES / "plate-hole.step").read_bytes()
    mesh = _generate(tmp_path, gmsh, source, 2, 3.0)
    area = 800 - 16 * math.pi
    # F3 是 +Z 带孔面，同一面可重放。第二步回读的几何面序已改变。
    plan = _plan(mesh, (3, 3), (3, -1))
    result = _preview(tmp_path, gmsh, plan)
    assert result["status"] == "completed"
    assert result["steps"][0]["selection"]["area_mm2"] == pytest.approx(area)
    assert result["steps"][1]["selection"]["center_mm"] == pytest.approx([20, 10, 9])
    assert result["after"]["volume_mm3"] == pytest.approx(area * 8)
    assert result == _preview(tmp_path, gmsh, plan)
    derived = _generate(tmp_path, gmsh, base64.b64decode(result["step_base64"]), 2, 3.0)
    assert derived.input_sha256 == result["step_sha256"]
    assert derived.bounds_mm == pytest.approx([0, 0, 0, 40, 20, 8], abs=1e-6)
    assert derived.volume_mm3 == pytest.approx(area * 8)
    assert mesh.input_sha256 == sha256(source).hexdigest()
    # 只动左平面，不拉伸孔的直径和中心，随后端面面积也须按新几何重算。
    changed = _preview(tmp_path, gmsh, _plan(mesh, (1, -5), (3, -1), (2, 2)))
    assert changed["after"]["bounds_mm"] == pytest.approx(
        [5, -2, 0, 40, 20, 5], abs=1e-6
    )
    assert changed["steps"][1]["selection"]["area_mm2"] == pytest.approx(area - 100)
    assert changed["after"]["volume_mm3"] == pytest.approx((35 * 22 - 16 * math.pi) * 5)


def test_no_partial_and_no_wall_damage(tmp_path: Path, gmsh: Path) -> None:
    mesh = _generate(tmp_path, gmsh, (SAMPLES / "plate-hole.step").read_bytes())
    for target, reason in [
        ((3, -9), "through"),
        ((7, 2), "curved"),
        ((999, 2), "missing"),
        ((1, -17), "wall"),
        ((1, -16), "wall"),
    ]:
        result = _preview(tmp_path, gmsh, _plan(mesh, (3, 3), target, (6, 1)))
        assert [row["status"] for row in result["steps"]] == [
            "done",
            "failed",
            "paused",
        ]
        assert result["steps"][1]["message"] == worker.FAILURES[reason]
        assert result["steps"][2]["before"] is None


def test_metre_and_all_directions(tmp_path: Path, gmsh: Path) -> None:
    source = (
        (SAMPLES / "cube.step").read_bytes().replace(b".MILLI.,.METRE.", b"$,.METRE.")
    )
    mesh = _generate(tmp_path, gmsh, source)
    result = _preview(
        tmp_path, gmsh, _plan(mesh, (2, 4), (1, -1), (4, 5), (3, -2), (5, 3), (6, -1))
    )
    assert result["source_unit"] == "m"
    assert result["after"]["bounds_mm"] == pytest.approx(
        [1, 2, -3, 10004, 10005, 9999], abs=1e-6
    )
    assert result["after"]["volume_mm3"] == pytest.approx(10003 * 10003 * 10002)
    assert (
        _generate(tmp_path, gmsh, base64.b64decode(result["step_base64"])).source_unit
        == "mm"
    )


def test_oblique_face_multibody(tmp_path: Path, gmsh: Path) -> None:
    mesh = _generate(tmp_path, gmsh, (SAMPLES / "connector-tilted.step").read_bytes())
    out = _preview(tmp_path, gmsh, _plan(mesh, (1, 2), (1, -1)))
    a, b = [row["selection"] for row in out["steps"]]
    assert a["body"] == b["body"] == 1
    assert min(map(abs, a["normal"])) > 0.2
    assert b["center_mm"] == pytest.approx(
        [v + 2 * n for v, n in zip(a["center_mm"], a["normal"], strict=True)]
    )
    assert out["after"]["solids"] == 2 and out["after"]["volume_mm3"] == pytest.approx(
        mesh.volume_mm3 + 108
    )


def test_oblique_perforated_planes_and_collision(tmp_path: Path, gmsh: Path) -> None:
    mesh = _generate(tmp_path, gmsh, (SAMPLES / "connector-tilted.step").read_bytes())
    result = _preview(tmp_path, gmsh, _plan(mesh, (3, 1), (13, 1)))
    first, second = (s["selection"] for s in result["steps"])
    assert [first["body"], second["body"]] == [1, 2]
    assert first["normal"] == pytest.approx(second["normal"])
    assert min(map(abs, first["normal"])) > 0.05
    assert result["after"]["volume_mm3"] == pytest.approx(
        mesh.volume_mm3 + 2 * 491.17699835
    )
    clash = _preview(tmp_path, gmsh, _plan(mesh, (3, 2.5)))
    assert clash["steps"][0]["message"] == worker.FAILURES["collision"]


def test_mismatched_evidence(tmp_path: Path, gmsh: Path) -> None:
    mesh = _generate(tmp_path, gmsh, (SAMPLES / "cube.step").read_bytes())
    plan = _plan(mesh, (1, 1))
    for key in ("input_sha256", "mesh_sha256", "topology_sha256"):
        with patch.object(edit, "_run") as run, pytest.raises(DamagedMesh):
            anyio.run(
                edit.replay,
                tmp_path,
                gmsh,
                plan.model_copy(update={key: "0" * 64}),
                connected,
            )
        run.assert_not_called()
    # 拒绝交换整套合法单元侧，即使三份本地摘要均重新计算过。
    folder = mesh_root(tmp_path) / mesh.mesh_id
    topo = json.loads((folder / "topology.json").read_bytes())
    a, b = topo["faces"][:2]
    a["sides"], b["sides"] = b["sides"], a["sides"]
    raw = json.dumps(topo).encode()
    (folder / "topology.json").write_bytes(raw)
    mesh.topology_sha256 = sha256(raw).hexdigest()
    summary = mesh.model_dump_json().encode()
    (folder / "summary.json").write_bytes(summary)
    (folder / "summary.sha256").write_bytes(sha256(summary).digest())
    out = _preview(tmp_path, gmsh, _plan(mesh, (1, 1)))
    assert out["steps"][0]["message"] == worker.FAILURES["evidence"]
    (folder / "topology.json").write_bytes(b"{}")
    with pytest.raises(DamagedMesh):
        anyio.run(edit.replay, tmp_path, gmsh, _plan(mesh, (1, 2)), connected)
