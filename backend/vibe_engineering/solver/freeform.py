"""把本机 STEP 只读副本交给 OCC，按登记网格重新核对每一个面和刚体变换。"""

import json
import math
import os
import subprocess
from collections import defaultdict
from dataclasses import dataclass, field, replace
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Annotated

from pydantic import Field

from . import step_mesh
from .assembly_mapping_geometry import Matrix, Transform, _rotate
from .contact_geometry import Label, Strict, _cross
from .model_input import InvalidModel, Vector
from .step_limits import worker_job
from .step_source import MAX_STEP, inspect_source
from .topology_mapping import MappingInput, Mesh, Surface
from .topology_mapping_geometry import TOL, Region

type Residual = Annotated[float, Field(ge=0, le=TOL)]
type Area = Annotated[float, Field(gt=0)]


class _Geometry(Strict):
    id: Label
    kind: str
    center_mm: Vector
    area_mm2: Area
    point_mm: Vector
    axis: Vector
    max_corner_mm: Residual


class _Match(Strict):
    source: Label
    target: Label
    point_mm: Vector
    axis: Vector
    loops: Label
    edges: Label
    surface_samples: Label
    boundary_samples: Label
    max_surface_mm: Residual
    max_boundary_mm: Residual
    max_normal_error: Annotated[float, Field(ge=0, le=1e-5)]
    common_area_mm2: Area

    def evidence(self) -> dict[str, object]:
        return {
            **self.model_dump(exclude={"source", "target", "point_mm", "axis"}),
            "tolerance_mm": TOL,
        }


class _Pose(Strict):
    source_body: Label
    target_body: Label
    rotation: Matrix
    translation_mm: Vector
    faces: list[_Match] = Field(min_length=1)


class _Report(Strict):
    source: list[_Geometry]
    target: list[_Geometry]
    options: list[_Pose] = Field(max_length=8192)


@dataclass(kw_only=True)
class Patch(Region):
    kind: str
    point: Vector
    corner_error: float

    def describe(self) -> dict[str, object]:
        return {
            **super().describe(),
            "kind": self.kind,
            "point_mm": self.point,
            "max_corner_mm": self.corner_error,
        }


@dataclass
class Verified(Transform):
    proof: dict[int, _Match]


@dataclass
class Evidence:
    source: dict[int, list[Region]] = field(default_factory=dict)
    target: dict[int, list[Region]] = field(default_factory=dict)
    poses: dict[tuple[int, int], list[Transform]] = field(default_factory=dict)


def _snapshot(root: Path, ref: Mesh, path: Path) -> None:
    data = step_mesh._read(root / ref.mesh_id / "input.step", MAX_STEP)
    if (
        sha256(data).hexdigest() != ref.input_sha256
        or inspect_source(data) != ref.source_unit
    ):
        raise step_mesh.DamagedMesh
    path.write_bytes(data.removeprefix(b"\xef\xbb\xbf").strip())


def _faces(surface: Surface, bodies: set[int]) -> list[dict[str, object]]:
    records = []
    for i, f in sorted(surface.faces.items()):
        row: dict[str, object] = {"id": i, "body": f.body, "kind": f.kind}
        if f.body in bodies:
            # C3D10 使用直边中点。它们进入支承核对，不得当作曲面插值点。
            corners = sorted({n for tri in f.triangles.values() for n in tri[:3]})
            row["corners"] = [surface.points[n] for n in corners]
        records.append(row)
    return records


def _run(gmsh: Path, folder: Path) -> _Report:
    step_mesh.check_gmsh(gmsh)
    env = {k: os.environ[k] for k in ("SystemRoot", "WINDIR") if k in os.environ}
    env.update(TEMP=str(folder), TMP=str(folder), OMP_NUM_THREADS="1")
    args = [
        str(gmsh / "Scripts/python.exe"),
        "-ISB",
        str(Path(__file__).with_name("freeform_worker.py")),
    ]
    with worker_job() as job:
        env["VE_STEP_JOB"] = job
        try:
            result = subprocess.run(
                args,
                env=env,
                cwd=folder,
                timeout=step_mesh.TIMEOUT,
                check=False,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        except subprocess.TimeoutExpired as exc:
            raise InvalidModel("曲面和边界复核超时，请减少装配规模。") from exc
    if result.returncode:
        raise InvalidModel("无法核实 STEP 原件的曲面、裁剪边界或网格角点，已停止映射。")
    return _Report.model_validate_json(
        step_mesh._read(folder / "result.json", 8 * 1024**2)
    )


def _patches(
    surface: Surface, bodies: set[int], rows: list[_Geometry]
) -> dict[int, list[Region]]:
    ids = {f.id for f in surface.faces.values() if f.body in bodies}
    if len(rows) != len(ids) or {r.id for r in rows} != ids:
        raise step_mesh.DamagedMesh
    groups: dict[int, list[Region]] = defaultdict(list)
    for info in rows:
        face = surface.faces[info.id]
        if face.kind != info.kind or abs(math.hypot(*info.axis) - 1) > 1e-7:
            raise step_mesh.DamagedMesh
        groups[face.body].append(
            Patch(
                [info.id],
                info.center_mm,
                info.axis,
                info.area_mm2,
                label=f"F{info.id}",
                kind=info.kind,
                point=info.point_mm,
                corner_error=info.max_corner_mm,
            )
        )
    return dict(groups)


def _verify(report: _Pose, data: Evidence) -> Verified:
    x, y, z = report.rotation
    if (
        any(abs(math.hypot(*v) - 1) > 1e-8 for v in (x, y, z))
        or math.dist(_cross(x, y), z) > 1e-8
        or abs(math.sumprod(x, y)) > 1e-8
    ):
        raise step_mesh.DamagedMesh
    old = {p.ids[0]: p for p in data.source.get(report.source_body, [])}
    new = {p.ids[0]: p for p in data.target.get(report.target_body, [])}
    matches = {m.source: m for m in report.faces}
    if (
        matches.keys() != old.keys()
        or {m.target for m in report.faces} != new.keys()
        or not len(report.faces) == len(old) == len(new)
    ):
        raise step_mesh.DamagedMesh
    pose = Verified(report.rotation, report.translation_mm, {}, matches)
    for i, m in matches.items():
        a, b = old[i], new[m.target]
        if (
            not isinstance(a, Patch)
            or not isinstance(b, Patch)
            or a.kind != b.kind
            or math.dist(pose.point(a.center), b.center) > TOL
            or math.dist(pose.point(a.point), m.point_mm) > m.max_surface_mm + 1e-10
            or math.dist(_rotate(pose.rotation, a.axis), m.axis)
            > m.max_normal_error + 1e-10
            or m.boundary_samples != m.edges * 17
            or m.edges < m.loops
            or m.surface_samples < 6
            or not all(
                math.isclose(r.area, m.common_area_mm2, rel_tol=1e-7) for r in (a, b)
            )
        ):
            raise step_mesh.DamagedMesh
        # 目标点是来源标记的实际投影。即使换向或重新参数化，也不得另取一个中心点。
        pose.mapping[i] = replace(b, point=m.point_mm, axis=m.axis)
    return pose


def compare(
    root: Path, gmsh: Path | None, src: Surface, dst: Surface, spec: MappingInput
) -> Evidence:
    wanted = {src.faces[i].body for i in spec.ids}
    old = {
        f.body for f in src.faces.values() if f.kind not in ("Plane", "Cylinder")
    } & wanted
    if not old:
        return Evidence()
    if gmsh is None:
        raise InvalidModel("自由曲面装配需要本机 Gmsh 复核 STEP 原件。")

    # 仅对面类型和数量可能一致的目标体提取完整证据，其他体不进入配对。
    def kinds(mesh: Surface) -> dict[int, tuple[str, ...]]:
        groups: dict[int, list[str]] = defaultdict(list)
        for face in mesh.faces.values():
            groups[face.body].append(face.kind)
        return {k: tuple(sorted(v)) for k, v in groups.items()}

    signatures = {v for k, v in kinds(src).items() if k in old}
    new = {k for k, v in kinds(dst).items() if v in signatures}
    temporary = TemporaryDirectory(prefix="ve-freeform-")
    try:
        folder = Path(temporary.name)
        _snapshot(root, spec.source, folder / "source.step")
        _snapshot(root, spec.target, folder / "target.step")
        (folder / "faces.json").write_text(
            json.dumps([_faces(src, old), _faces(dst, new)], allow_nan=False),
            encoding="ascii",
        )
        report = _run(gmsh, folder)
    finally:
        step_mesh._cleanup_worker(temporary)
    data = Evidence(
        _patches(src, old, report.source), _patches(dst, new, report.target)
    )
    for item in report.options:
        data.poses.setdefault((item.source_body, item.target_body), []).append(
            _verify(item, data)
        )
    return data
