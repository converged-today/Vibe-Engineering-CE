"""STEP 直接编辑。仅接受本机网格的面号与新偏移距离，重放不登记派生件。"""

import base64
import json
import math
import os
import subprocess
import time
from functools import partial
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

import anyio
from pydantic import Field, field_validator

from . import topology_mapping as mapping
from .contact_geometry import Strict
from .step_edit_worker import FAILURES
from .step_limits import worker_job
from .step_mesh import (
    GMSH_VERSION,
    TIMEOUT,
    CancelledMesh,
    DamagedMesh,
    Disconnected,
    MeshSummary,
    _cleanup_worker,
    _read,
    check_gmsh,
    mesh_root,
    read_mesh,
)
from .step_replay import Digest, _State
from .step_source import MAX_STEP, InvalidStep, inspect_source
from .topology_mapping_geometry import _normal


class Offset(Strict):
    face_id: int = Field(gt=0, le=120000)
    offset_mm: float

    @field_validator("offset_mm")
    @classmethod
    def check_length(cls, value: float) -> float:
        if not 0.0001 <= abs(value) <= 1e6:
            raise ValueError("偏移量为零、过小或超限。")
        return value


class EditInput(Strict):
    mesh_id: Digest
    input_sha256: Digest
    mesh_sha256: Digest
    topology_sha256: Digest
    steps: list[Offset] = Field(min_length=1, max_length=8)


class _Selection(Strict):
    body: int = Field(ge=1, le=64)
    area_mm2: float = Field(gt=0)
    normal: list[float] = Field(min_length=3, max_length=3)
    center_mm: list[float] = Field(min_length=3, max_length=3)


class _Record(Strict):
    states: list[_State] = Field(min_length=1, max_length=9)
    selections: list[_Selection] = Field(max_length=8)
    failure: str | None


def _source(workspace: Path, spec: EditInput) -> tuple[MeshSummary, bytes]:
    root = mesh_root(workspace)
    summary, _ = read_mesh(root, spec.mesh_id)
    if any(
        getattr(summary, k) != v for k, v in spec.model_dump(exclude={"steps"}).items()
    ):
        raise DamagedMesh
    source = _read(root / spec.mesh_id / "input.step", MAX_STEP)
    if (
        sha256(source).hexdigest() != spec.input_sha256
        or inspect_source(source) != summary.source_unit
        or summary.gmsh_version != GMSH_VERSION
    ):
        raise DamagedMesh
    return summary, source


def _evidence(workspace: Path, summary: MeshSummary, spec: EditInput) -> dict[str, Any]:
    # 外表面覆盖、连通体、二阶中点、单元侧及节点方向沿用支承复核。
    ref = mapping.Mesh.model_validate(
        summary.model_dump(include=set(mapping.Mesh.model_fields))
    )
    surface = mapping._read(mesh_root(workspace), ref)
    targets: dict[int, Any] = {}
    for key in {s.face_id for s in spec.steps}:
        f = surface.faces.get(key)
        if not f or f.kind != "Plane":
            targets[key] = {"error": "missing" if not f else "curved"}
            continue
        # OCC 的圆弧与二阶直边的弦不同。中点已校验，圆周位置只取角点。
        edges: set[tuple[int, int]] = set()
        axis = None
        for side, tri in f.triangles.items():
            n = _normal(surface.points, side, tri)
            unit = [x / math.hypot(*n) for x in n]
            if axis is None:
                axis = unit
            elif math.dist(axis, unit) > 1e-6:
                raise DamagedMesh
            for i in range(3):
                a, b = tri[i], tri[(i + 1) % 3]
                edges.symmetric_difference_update([(min(a, b), max(a, b))])
        rim = sorted({i for pair in edges for i in pair})
        if not rim or len(rim) != len(edges):
            raise DamagedMesh
        targets[key] = {
            "normal": axis,
            "body": f.body,
            "rim": [surface.points[i] for i in rim],
        }
    return {"targets": targets, "steps": [s.model_dump() for s in spec.steps]}


async def _run(gmsh: Path, folder: Path, disconnected: Disconnected) -> None:
    if await disconnected():
        raise CancelledMesh
    env = {k: os.environ[k] for k in ("SystemRoot", "WINDIR") if k in os.environ}
    env.update(TEMP=str(folder), TMP=str(folder), OMP_NUM_THREADS="1")
    args = [
        str(gmsh / "Scripts/python.exe"),
        "-ISB",
        str(Path(__file__).with_name("step_edit_worker.py")),
    ]
    with worker_job() as job:
        env["VE_STEP_JOB"] = job
        deadline = time.monotonic() + TIMEOUT
        launch = partial(
            subprocess.Popen,
            args,
            cwd=folder,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        with await anyio.to_thread.run_sync(launch) as process:
            try:
                while process.poll() is None:
                    if time.monotonic() >= deadline:
                        raise TimeoutError
                    if await disconnected():
                        raise CancelledMesh
                    await anyio.sleep(0.08)
            finally:
                if process.poll() is None:
                    process.kill()
                    process.wait()
    if process.returncode == 3:
        raise OSError("无法启动受限子进程或访问工作目录。")
    if process.returncode:
        raise InvalidStep("无法读取闭合 STEP 实体或重放超过资源预算。")


def _report(
    folder: Path, summary: MeshSummary, plan: dict[str, Any], spec: EditInput
) -> dict[str, Any]:
    record = _Record.model_validate_json(_read(folder / "report.json", 16384))
    states = record.states
    count = len(states) - 1
    initial = states[0]
    if (
        initial.sha256 != spec.input_sha256
        or initial.solids != summary.solids
        or not math.isclose(initial.volume_mm3, summary.volume_mm3, rel_tol=1e-7)
        or count > len(spec.steps)
        or len(record.selections) != count
        or (count < len(spec.steps)) != (record.failure is not None)
        or (record.failure is not None and record.failure not in FAILURES)
    ):
        raise DamagedMesh
    data = b""
    rows = []
    shifts: dict[int, float] = {}
    for i, op in enumerate(spec.steps, 1):
        row: dict[str, Any] = {
            "operation": "offset",
            **op.model_dump(),
            "index": i,
            "selection": None,
            "input_sha256": None,
            "output_sha256": None,
            "before": None,
            "after": None,
        }
        rows.append(row)
        if i > count + 1:
            row.update(status="paused", message="等待上游步骤修复。")
            continue
        before = states[i - 1]
        row.update(input_sha256=before.sha256, before=before.metrics())
        if i > count:
            if not record.failure:
                raise DamagedMesh
            row.update(status="failed", message=FAILURES[record.failure])
            continue
        selection = record.selections[i - 1]
        target = plan["targets"][op.face_id]
        after = states[i]
        data = _read(folder / f"step{i}.step", MAX_STEP)
        if selection.body != target.get("body") or selection.body > before.solids:
            raise DamagedMesh
        axis = selection.normal
        position = math.sumprod(axis, selection.center_mm) - math.sumprod(
            axis, target["rim"][0]
        )
        shift = shifts.get(op.face_id, 0.0)
        if (
            sha256(data).hexdigest() != after.sha256
            or inspect_source(data) != "mm"
            or before.solids != after.solids
            or after.sha256 == before.sha256
            or math.dist(axis, target["normal"]) > 1e-6
            or abs(position - shift) > 1e-5
            or any(
                not state.bounds_mm[k] - 1e-5
                <= v + delta * axis[k]
                <= state.bounds_mm[k + 3] + 1e-5
                for state, delta in ((before, 0.0), (after, op.offset_mm))
                for k, v in enumerate(selection.center_mm)
            )
            or not math.isclose(
                after.volume_mm3 - before.volume_mm3,
                selection.area_mm2 * op.offset_mm,
                rel_tol=1e-5,
                abs_tol=1e-7,
            )
            or (after.volume_mm3 - before.volume_mm3) * op.offset_mm <= 0
        ):
            raise DamagedMesh
        shifts[op.face_id] = shift + op.offset_mm
        row.update(
            output_sha256=after.sha256,
            after=after.metrics(),
            selection=selection.model_dump(),
            status="done",
            message="已回读闭合实体并核对移动后的平面。",
        )
    blocked = record.failure is not None
    return {
        **spec.model_dump(exclude={"steps"}),
        "kernel": f"Gmsh {GMSH_VERSION} / OpenCASCADE",
        "source_unit": summary.source_unit,
        "status": "blocked" if blocked else "completed",
        "before": initial.metrics(),
        "after": None if blocked else states[-1].metrics(),
        "steps": rows,
        "step_sha256": None if blocked else states[-1].sha256,
        "step_base64": None if blocked else base64.b64encode(data).decode("ascii"),
    }


async def replay(
    workspace: Path, gmsh: Path, spec: EditInput, disconnected: Disconnected
) -> dict[str, Any]:
    summary, source = await anyio.to_thread.run_sync(_source, workspace, spec)
    plan = await anyio.to_thread.run_sync(_evidence, workspace, summary, spec)
    gmsh = gmsh.absolute()
    await anyio.to_thread.run_sync(check_gmsh, gmsh)
    temporary = TemporaryDirectory(prefix="ve-edit-")
    try:
        folder = Path(temporary.name)
        (folder / "source.step").write_bytes(source)
        (folder / "history.json").write_text(
            json.dumps(plan, allow_nan=False), encoding="ascii"
        )
        await _run(gmsh, folder, disconnected)
        result = await anyio.to_thread.run_sync(_report, folder, summary, plan, spec)
        if (summary, source) != await anyio.to_thread.run_sync(
            _source, workspace, spec
        ):
            raise DamagedMesh
        if await disconnected():
            raise CancelledMesh
        return result
    finally:
        with anyio.CancelScope(shield=True):
            await anyio.to_thread.run_sync(_cleanup_worker, temporary)
