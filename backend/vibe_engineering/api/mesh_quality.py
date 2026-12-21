"""已生成 STEP 网格的只读质量核对。恢复副本只能引用本工作区对象。"""

import math
import re
from collections.abc import Buffer
from io import BytesIO
from pathlib import Path
from threading import BoundedSemaphore
from typing import Literal, Self

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import Field, field_validator, model_validator
from starlette.concurrency import run_in_threadpool

from vibe_engineering.solver import mesh_quality, step_mesh
from vibe_engineering.solver.contact_geometry import Digest, Strict
from vibe_engineering.solver.model_input import MAX_ELEMENTS, MAX_INPUT, MAX_NODES
from vibe_engineering.solver.step_source import MAX_STEP, inspect_source
from vibe_engineering.solver.step_topology import MAX_TOPOLOGY
from vibe_engineering.workspace.portable import BlobStore, CorruptBlob, MissingBlob
from vibe_engineering.workspace.project_files import entry
from vibe_engineering.workspace.project_state import decode


class _Settings(Strict):
    size_mm: float = Field(ge=0, le=1e9)
    order: int = Field(ge=1, le=2)
    fineness: int = Field(ge=1, le=10)
    profile: str | None = None

    @field_validator("order", "fineness", mode="before")
    @classmethod
    def _select(cls, value: object) -> object:
        # step.js 旧版选择器直接保存了字符串。
        if isinstance(value, str) and re.fullmatch("10|[1-9]", value):
            return int(value)
        return value

    @field_validator("profile")
    @classmethod
    def _profile(cls, value: str | None) -> str:
        if value is None or value not in step_mesh.REFINED:
            raise ValueError
        return value


class _Restored(Strict):
    input_sha256: Digest
    mesh_sha256: Digest
    topology_sha256: Digest | None
    settings: _Settings
    nodes: int = Field(ge=4, le=MAX_NODES)
    elements: int = Field(ge=1, le=MAX_ELEMENTS)
    solids: int = Field(ge=1, le=64)
    element_type: Literal["C3D4", "C3D10"]
    min_quality: float | None = Field(default=None, ge=0.01)
    worst_element: int | None = Field(default=None, ge=1)

    @model_validator(mode="after")
    def _check(self) -> Self:
        if (
            any(
                getattr(self, k) is None
                for k in self.model_fields_set - {"topology_sha256"}
            )
            or self.settings.order != (1 if self.element_type == "C3D4" else 2)
            or (self.worst_element is not None and self.worst_element > self.elements)
            or (
                self.settings.profile
                and (
                    self.solids != 2
                    or self.settings.order != 1
                    or self.settings.size_mm <= 0
                    or self.topology_sha256 is None
                )
            )
        ):
            raise ValueError
        return self


class _Limited(BytesIO):
    """按文件角色在内存中限量接收，BlobStore 同时核对路径与实际内容摘要。"""

    def __init__(self, limit: int) -> None:
        super().__init__()
        self.limit = limit

    def write(self, data: Buffer, /) -> int:
        if self.tell() + memoryview(data).nbytes > self.limit:
            raise HTTPException(413, "恢复文件超出对应 STEP、网格或面拓扑的大小限制。")
        return super().write(data)


def _restored(
    store: BlobStore, mesh_id: str, s: _Restored
) -> tuple[bytes, bytes | None]:
    cfg = s.settings
    if (
        step_mesh._identity(
            s.input_sha256,
            cfg.size_mm,
            cfg.order,
            cfg.fineness,
            legacy=s.topology_sha256 is None,
            strategy=cfg.profile,
        )
        != mesh_id
    ):
        raise step_mesh.DamagedMesh

    def read(digest: str, limit: int) -> bytes:
        with _Limited(limit) as target:
            store.read(digest, target)
            return target.getvalue()

    inspect_source(read(s.input_sha256, MAX_STEP))
    data = read(s.mesh_sha256, MAX_INPUT)
    topology = read(s.topology_sha256, MAX_TOPOLOGY) if s.topology_sha256 else None
    return data, topology


def _diagnose(
    mesh_id: str,
    s: step_mesh.MeshSummary | _Restored,
    data: bytes,
    topology: bytes | None,
) -> JSONResponse:
    report = mesh_quality.from_inp(data, topology)
    mesh_quality.validate_report(report)
    cells = report["cells"]
    if (
        report["element_type"] != s.element_type
        or len(report["points"]) != s.nodes
        or len(cells) != s.elements
        or {c["body"] for c in cells} != set(range(1, s.solids + 1))
    ):
        raise step_mesh.DamagedMesh
    quality = min(c["min_sicn"] for c in cells)
    jac = min(c["det_jac_mm3"] for c in cells)

    # INP 用 14 位有效数字。并列最低值按源编号核实，避免重排后误判。
    def matches(value: float) -> bool:
        return math.isclose(value, quality, rel_tol=1e-7, abs_tol=1e-9)

    if (
        jac <= 0
        or quality < 0.01
        or (s.min_quality is not None and not matches(s.min_quality))
        or (
            s.worst_element is not None
            and (
                not 1 <= s.worst_element <= s.elements
                or not matches(cells[s.worst_element - 1]["min_sicn"])
            )
        )
    ):
        raise step_mesh.DamagedMesh
    if isinstance(s, step_mesh.MeshSummary):
        volume = math.fsum(c["det_jac_mm3"] for c in cells) / 6
        if (
            s.gmsh_version != step_mesh.GMSH_VERSION
            or s.order != (1 if s.element_type == "C3D4" else 2)
            or not math.isclose(s.min_det_jac, jac, rel_tol=1e-6)
            or not math.isclose(s.mesh_volume_mm3, volume, rel_tol=1e-6)
        ):
            raise step_mesh.DamagedMesh
    return JSONResponse(
        {
            **report,
            "status": "accepted",
            "mesh_id": mesh_id,
            "input_sha256": s.input_sha256,
            "mesh_sha256": s.mesh_sha256,
            "topology_sha256": s.topology_sha256,
            "reason": "",
        }
    )


def quality_router(workspace: Path) -> APIRouter:
    router = APIRouter(prefix="/api/personal/step-mesh")
    root = step_mesh.mesh_root(workspace)
    store = BlobStore(workspace)
    slots = BoundedSemaphore(2)

    def require_absent(mesh_id: str) -> None:
        if entry(root, directory=True) and entry(root / mesh_id, directory=True):
            raise HTTPException(409, "本机已有该网格版本，请直接读取原始网格。")

    def check(mesh_id: str, recovered: _Restored | None) -> JSONResponse:
        if not re.fullmatch("[0-9a-f]{64}", mesh_id):
            raise HTTPException(404, "未找到该网格版本。")
        if not slots.acquire(blocking=False):
            raise HTTPException(429, "网格质量核对繁忙，请稍后重试。")
        try:
            if recovered is None:
                try:
                    summary, data, topology = step_mesh._read_bundle(root, mesh_id)
                except LookupError as exc:
                    raise HTTPException(404, "未找到本机原始网格。") from exc
                return _diagnose(mesh_id, summary, data, topology)
            require_absent(mesh_id)
            raw, mapping = _restored(store, mesh_id, recovered)
            result = _diagnose(mesh_id, recovered, raw, mapping)
            require_absent(mesh_id)
            return result
        except (
            step_mesh.DamagedMesh,
            LookupError,
            TypeError,
            MissingBlob,
            CorruptBlob,
            ValueError,
            ArithmeticError,
            RecursionError,
        ) as exc:
            raise HTTPException(
                409, "网格、面拓扑或质量摘要不完整或与版本不符。"
            ) from exc
        except OSError as exc:
            raise HTTPException(503, "无法读取网格，请检查本机工作区。") from exc
        finally:
            slots.release()

    @router.get("/{mesh_id}/quality")
    @router.post("/{mesh_id}/quality")
    async def quality(mesh_id: str, request: Request) -> JSONResponse:
        if request.query_params:
            raise HTTPException(422, "网格质量核对不接受查询参数。")
        restored = None
        if request.method == "POST":
            if (
                request.headers.get("content-type", "")
                .partition(";")[0]
                .strip()
                .lower()
                != "application/json"
            ):
                raise HTTPException(422, "请仅提交网格版本的 JSON 引用。")
            payload = bytearray()
            async for chunk in request.stream():
                if len(payload) + len(chunk) > 4096:
                    raise HTTPException(413, "网格引用超过 4 KiB。")
                payload.extend(chunk)
            try:
                restored = _Restored.model_validate(decode(payload))
            except (ValueError, ArithmeticError, RecursionError) as exc:
                raise HTTPException(
                    422, "请核对网格参数、文件摘要和版本信息。"
                ) from exc
        return await run_in_threadpool(check, mesh_id, restored)

    return router
