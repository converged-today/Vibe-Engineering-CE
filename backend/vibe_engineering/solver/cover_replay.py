"""公开端盖 A 件，按三步孔位历史派生只读 STEP 预览。"""

import base64
import os
import subprocess
import time
from functools import partial
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Annotated, Any, Self

import anyio
from pydantic import Field, model_validator

from .contact_geometry import Strict
from .cover_replay_worker import CENTERS, RADIUS, Z
from .step_limits import worker_job
from .step_mesh import (
    GMSH_VERSION,
    TIMEOUT,
    CancelledMesh,
    DamagedMesh,
    Disconnected,
    _read,
    check_gmsh,
    mesh_root,
    read_mesh,
)
from .step_source import MAX_STEP, InvalidStep, inspect_source

# 仅限已核验的一件原始端盖及两件由 make_mapping_samples.py 派生的端盖。
_ORIGINAL = "14d1fcdc13a462ad19a24eb3f6b04b3d4e6d9ec35d4b7384a25868ffb5072804"
_SPLIT = "6a48ecd066500cae6533f56fd74f1baacdc48df15fce01efa7d0cb8fe95bab37"
_MISSING = "42cfb42a32a697c3670f7cc21d01a57e040455130b14f7262b9651d91db2bbf8"
REPLAY_SOURCES = (_ORIGINAL, _SPLIT, _MISSING)
Digest = Annotated[str, Field(pattern="^[0-9a-f]{64}$")]


class ReplayInput(Strict):
    mesh_id: Digest
    input_sha256: Digest
    targets: list[str] = Field(min_length=3, max_length=3)

    @model_validator(mode="after")
    def validate_targets(self) -> Self:
        if len(set(self.targets)) != 3 or any(t not in CENTERS for t in self.targets):
            raise ValueError("请指定三个互不重复的孔位。")
        return self


class _State(Strict):
    sha256: Digest
    volume_mm3: float = Field(gt=0)
    face_count: int = Field(gt=0)
    faces: dict[str, list[int]]


def _source(workspace: Path, spec: ReplayInput) -> tuple[bytes, float]:
    root = mesh_root(workspace)
    summary, _ = read_mesh(root, spec.mesh_id)
    if summary.input_sha256 != spec.input_sha256:
        raise DamagedMesh
    if spec.input_sha256 not in REPLAY_SOURCES:
        raise InvalidStep("仅支持已核验的公开 R05 端盖及其拆孔、缺孔样件。")
    source = _read(root / spec.mesh_id / "input.step", MAX_STEP)
    if (
        sha256(source).hexdigest() != spec.input_sha256
        or summary.solids != 1
        or summary.source_unit != "mm"
        or inspect_source(source) != "mm"
    ):
        raise DamagedMesh
    return source, summary.volume_mm3


async def _run(
    gmsh: Path, folder: Path, targets: list[str], disconnected: Disconnected
) -> None:
    if await disconnected():
        raise CancelledMesh
    env = {k: os.environ[k] for k in ("SystemRoot", "WINDIR") if k in os.environ}
    env.update(TEMP=str(folder), TMP=str(folder), OMP_NUM_THREADS="1")
    args = [
        str(gmsh / "Scripts/python.exe"),
        "-ISB",
        str(Path(__file__).with_name("cover_replay_worker.py")),
        *targets,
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
        raise OSError("受限子进程无法启动。")
    if process.returncode:
        raise InvalidStep("无法验证端盖分割后的实体或孔壁，已停止重放。")


def _state(
    folder: Path, index: int, digest: str, volume: float, counts: dict[str, int]
) -> _State:
    snap = _State.model_validate_json(_read(folder / f"state{index}.json", 4096))
    tags = [tag for faces in snap.faces.values() for tag in faces]
    if (
        snap.sha256 != digest
        or abs(snap.volume_mm3 - volume) > 1e-6
        or {k: len(v) for k, v in snap.faces.items()} != counts
        or len(tags) != len(set(tags))
        or any(not 1 <= tag <= snap.face_count for tag in tags)
    ):
        raise DamagedMesh
    return snap


def _report(folder: Path, spec: ReplayInput, volume: float) -> dict[str, Any]:
    counts = dict.fromkeys(CENTERS, 1)
    if spec.input_sha256 != _ORIGINAL:
        counts["H01"] = 2
    if spec.input_sha256 == _MISSING:
        counts["H04"] = 0
    state = _state(folder, 0, spec.input_sha256, volume, counts)
    steps = []
    data = b""
    blocked = False
    for index, key in enumerate(spec.targets, 1):
        step: dict[str, Any] = {
            "index": index,
            "operation": "split_bore",
            "target": key,
            "center_mm": list(CENTERS[key]),
            "radius_mm": RADIUS,
            "z_mm": Z,
            "input_sha256": None,
            "output_sha256": None,
            "before_faces": [],
            "after_faces": [],
            "candidates": [],
        }
        steps.append(step)
        if blocked:
            step.update(status="paused", message="等待上游步骤修复。")
            continue
        before = state.faces[key]
        step.update(
            input_sha256=state.sha256,
            before_faces=before,
            volume_before_mm3=state.volume_mm3,
        )
        if not before:
            blocked = True
            step.update(
                status="failed",
                message=f"{key} 的孔壁缺失，请重新选择目标。",
                candidates=[
                    k for k in CENTERS if state.faces[k] and k not in spec.targets
                ],
            )
            continue
        if len(before) == 2:
            step.update(
                status="satisfied",
                message="孔壁已在 z = 3 mm 分割，已核实两片完整覆盖。",
            )
        else:
            data = _read(folder / f"step{index}.step", MAX_STEP)
            counts[key] = 2
            updated = _state(folder, index, sha256(data).hexdigest(), volume, counts)
            if (
                updated.face_count != state.face_count + 1
                or updated.sha256 == state.sha256
                or inspect_source(data) != "mm"
            ):
                raise DamagedMesh
            state = updated
            step.update(status="done", message="已在 z = 3 mm 分割并回读孔壁。")
        step.update(
            output_sha256=state.sha256,
            after_faces=state.faces[key],
            volume_after_mm3=state.volume_mm3,
        )
    return {
        "status": "blocked" if blocked else "completed",
        "mesh_id": spec.mesh_id,
        "input_sha256": spec.input_sha256,
        "kernel": f"Gmsh {GMSH_VERSION} / OpenCASCADE",
        "steps": steps,
        "step_sha256": None if blocked else state.sha256,
        "step_base64": None if blocked else base64.b64encode(data).decode("ascii"),
    }


async def replay(
    workspace: Path, gmsh: Path, spec: ReplayInput, disconnected: Disconnected
) -> dict[str, Any]:
    source, volume = await anyio.to_thread.run_sync(_source, workspace, spec)
    await anyio.to_thread.run_sync(check_gmsh, gmsh)
    with TemporaryDirectory(prefix="ve-replay-") as temp:
        folder = Path(temp)
        (folder / "source.step").write_bytes(source)
        await _run(gmsh, folder, spec.targets, disconnected)
        report = await anyio.to_thread.run_sync(_report, folder, spec, volume)
        # 重放期间本机留档若被移除或更换，不向工作台交付过期预览。
        if (source, volume) != await anyio.to_thread.run_sync(_source, workspace, spec):
            raise DamagedMesh
        if await disconnected():
            raise CancelledMesh
        return report
