"""从已验证的 STEP 网格原件逐步重放参数化几何准备，仅返回完整预览。"""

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
from typing import Annotated, Any, Literal, Self

import anyio
from pydantic import Field, model_validator

from .contact_geometry import Strict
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
from .step_replay_worker import _FAILURES
from .step_source import _MM_PER_UNIT, MAX_STEP, InvalidStep, inspect_source

Digest = Annotated[str, Field(pattern="^[0-9a-f]{64}$")]
Axis = Literal["X", "Y", "Z"]
Ratio = Annotated[float, Field(ge=0.01, le=100)]


class _Scale(Strict):
    operation: Literal["scale"]
    factors: list[Ratio] = Field(min_length=3, max_length=3)


class _Move(Strict):
    operation: Literal["translate", "split"]
    axis: Axis
    value: float
    unit: Literal["mm", "cm", "m", "in", "ft", "um"]

    @model_validator(mode="after")
    def check_size(self) -> Self:
        if abs(self.value * _MM_PER_UNIT[self.unit]) > 1e6:
            raise ValueError("平移或分割位置超出范围。")
        return self


class _Rotate(Strict):
    operation: Literal["rotate"]
    axis: Axis
    angle_deg: float = Field(ge=-360, le=360)


class ReplayInput(Strict):
    mesh_id: Digest
    input_sha256: Digest
    steps: list[
        Annotated[_Scale | _Move | _Rotate, Field(discriminator="operation")]
    ] = Field(min_length=1, max_length=8)

    def history(self) -> list[dict[str, Any]]:
        values = []
        for step in self.steps:
            row = step.model_dump()
            if isinstance(step, _Move):
                row["value_mm"] = step.value * _MM_PER_UNIT[step.unit]
            values.append(row)
        return values


class _State(Strict):
    sha256: Digest
    solids: int = Field(ge=1, le=64)
    bounds_mm: list[Annotated[float, Field(ge=-1e8, le=1e8)]] = Field(
        min_length=6, max_length=6
    )
    volume_mm3: float = Field(gt=0)

    def metrics(self) -> dict[str, Any]:
        if any(self.bounds_mm[i] >= self.bounds_mm[i + 3] for i in range(3)):
            raise DamagedMesh
        return self.model_dump(exclude={"sha256"})


class _Record(Strict):
    states: list[_State] = Field(min_length=1, max_length=9)
    failure: Literal["intersection", "geometry", "limits", "scale"] | None


def _source(workspace: Path, spec: ReplayInput) -> tuple[MeshSummary, bytes]:
    root = mesh_root(workspace)
    summary, _ = read_mesh(root, spec.mesh_id)
    if summary.input_sha256 != spec.input_sha256:
        raise DamagedMesh
    source = _read(root / spec.mesh_id / "input.step", MAX_STEP)
    if (
        sha256(source).hexdigest() != spec.input_sha256
        or inspect_source(source) != summary.source_unit
    ):
        raise DamagedMesh
    return summary, source


async def _run(gmsh: Path, folder: Path, disconnected: Disconnected) -> None:
    if await disconnected():
        raise CancelledMesh
    env = {k: os.environ[k] for k in ("SystemRoot", "WINDIR") if k in os.environ}
    env.update(TEMP=str(folder), TMP=str(folder), OMP_NUM_THREADS="1")
    args = [
        str(gmsh / "Scripts/python.exe"),
        "-ISB",
        str(Path(__file__).with_name("step_replay_worker.py")),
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


def _report(folder: Path, summary: MeshSummary, spec: ReplayInput) -> dict[str, Any]:
    record = _Record.model_validate_json(_read(folder / "report.json", 16384))
    states = record.states
    count = len(states) - 1
    initial = states[0]
    if (
        initial.sha256 != spec.input_sha256
        or initial.solids != summary.solids
        or not math.isclose(initial.volume_mm3, summary.volume_mm3, rel_tol=1e-7)
        or count > len(spec.steps)
        or (count < len(spec.steps)) != (record.failure is not None)
    ):
        raise DamagedMesh
    steps = []
    data = b""
    for i, op in enumerate(spec.history(), 1):
        row = {
            **op,
            "index": i,
            "input_sha256": None,
            "output_sha256": None,
            "before": None,
            "after": None,
        }
        steps.append(row)
        if i > count + 1:
            row.update(status="paused", message="等待上游步骤修复。")
            continue
        before = states[i - 1]
        row.update(input_sha256=before.sha256, before=before.metrics())
        if i > count:
            if not record.failure:
                raise DamagedMesh
            row.update(status="failed", message=_FAILURES[record.failure])
            continue
        after = states[i]
        data = _read(folder / f"step{i}.step", MAX_STEP)
        change = after.solids - before.solids
        if (
            sha256(data).hexdigest() != after.sha256
            or inspect_source(data) != "mm"
            or (change <= 0 if op["operation"] == "split" else change != 0)
            or not math.isclose(
                after.volume_mm3,
                before.volume_mm3 * math.prod(op.get("factors", [])),
                rel_tol=1e-5,
            )
        ):
            raise DamagedMesh
        row.update(
            output_sha256=after.sha256,
            after=after.metrics(),
            status="done",
            message="已重放并回读闭合实体。",
        )
    blocked = record.failure is not None
    return {
        "mesh_id": spec.mesh_id,
        "input_sha256": initial.sha256,
        "kernel": f"Gmsh {GMSH_VERSION} / OpenCASCADE",
        "source_unit": summary.source_unit,
        "status": "blocked" if blocked else "completed",
        "before": initial.metrics(),
        "after": None if blocked else states[-1].metrics(),
        "steps": steps,
        "step_sha256": None if blocked else states[-1].sha256,
        "step_base64": None if blocked else base64.b64encode(data).decode("ascii"),
    }


async def replay(
    workspace: Path, gmsh: Path, spec: ReplayInput, disconnected: Disconnected
) -> dict[str, Any]:
    summary, source = await anyio.to_thread.run_sync(_source, workspace, spec)
    gmsh = gmsh.absolute()
    await anyio.to_thread.run_sync(check_gmsh, gmsh)
    temporary = TemporaryDirectory(prefix="ve-prepare-")
    try:
        folder = Path(temporary.name)
        (folder / "source.step").write_bytes(source)
        (folder / "history.json").write_text(
            json.dumps(spec.history(), allow_nan=False), encoding="ascii"
        )
        await _run(gmsh, folder, disconnected)
        result = await anyio.to_thread.run_sync(_report, folder, summary, spec)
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
