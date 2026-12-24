"""本机 STEP 网格生成、按输入与离散参数复用、按摘要回读。"""

import json
import os
import re
import stat
import subprocess
import time
from collections.abc import Awaitable, Callable
from functools import partial
from hashlib import file_digest, sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any, Literal

import anyio
from pydantic import BaseModel, ConfigDict, Field

from . import r05
from .model_input import MAX_ELEMENTS, MAX_INPUT, MAX_NODES
from .step_limits import worker_job
from .step_source import MAX_STEP, InvalidStep, inspect_source
from .step_topology import MAX_TOPOLOGY

TIMEOUT = 60.0
GMSH_VERSION = "4.15.2"
GRADED = ("gap-graded", "clamp-graded")
REFINED = ("gap-refined", "clamp-refined", *GRADED, "clamp-balanced")
# 已核验 Windows gmsh-local 环境。uv 可将包文件硬链接到缓存，逐文件核对摘要。
_GMSH = {
    "Scripts/python.exe": "0b471133e110cfb53a061cad528ce8e517d7b9ac41a0a396c39ad795a487fc14",
    "pyvenv.cfg": "ba37f7b721dbc928b4f62a713a9f1118ef32bc2700b08bfa7c4779013620bfed",
    "Lib/site-packages/gmsh.py": "a56ebe69dc57a3ea15eee191cae4f1881b06784174b2d9df306a98bdd8b06606",
    "Lib/gmsh-4.15.dll": "6cac3eefb477265d9fa60bbd869dbbbf7c7ca4cb308c0f8f2b43e91d43de3c1c",
}
type Disconnected = Callable[[], Awaitable[bool]]


class CancelledMesh(Exception):
    """浏览器已取消请求。"""


class RejectedMesh(InvalidStep):
    """质量未通过，只允许将失败尝试的坐标和指标用于一次诊断。"""

    def __init__(self, reason: str, report: dict[str, Any]):
        super().__init__(reason)
        self.report = report


class DamagedMesh(Exception):
    """保留的资料不完整或与原摘要不符。"""


def mesh_root(workspace: Path) -> Path:
    """为含 64 位摘要和临时层级的归档使用 Windows 扩展路径。"""
    base = os.path.abspath(workspace)
    if os.name == "nt" and not base.startswith("\\\\?\\"):
        if base.startswith("\\\\"):
            base = "UNC\\" + base[2:]
        base = "\\\\?\\" + base
    return Path(base).resolve() / "step-mesh"


class _Metrics(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)
    nodes: int = Field(ge=4, le=MAX_NODES)
    elements: int = Field(ge=1, le=MAX_ELEMENTS)
    solids: int = Field(ge=1, le=64)
    size_mm: float = Field(gt=0)
    bounds_mm: list[float] = Field(min_length=6, max_length=6)
    min_quality: float = Field(ge=0.01)
    min_det_jac: float = Field(gt=0)
    worst_element: int = Field(ge=1)
    volume_mm3: float = Field(gt=0)
    mesh_volume_mm3: float = Field(gt=0)
    strategy: str | None = None


class MeshSummary(_Metrics):
    mesh_id: str
    input_sha256: str
    mesh_sha256: str
    topology_sha256: str | None = Field(default=None, pattern="^[a-f0-9]{64}$")
    source_unit: str
    order: int
    fineness: int
    requested_size_mm: float
    element_type: Literal["C3D4", "C3D10"]
    elset: Literal["SOLID"] = "SOLID"
    quality_metric: Literal["minSICN"] = "minSICN"
    gmsh_version: str = GMSH_VERSION


_PYTHON_31210 = {
    "python.exe": "4d6f5f81a4bca11191c4c7c6b43632694d0a4ce74e068619d8fdc161d469859a",
    "python312.dll": "9a0e3435aaa680d868150f87ab3e388ad2eebc22f87e036155c7b4eda8cd2120",
    "python3.dll": "fb975a606e7fbf74f64260e3f60c3490b4f74a183c0926fd6ed1ac4c52ac7b1c",
}


def _portable_gmsh_config(gmsh: Path, digest: str) -> bool:
    # Python Software Foundation 的 Windows NuGet 包。仅允许相邻的固定布局。
    # uv 写入绝对 home，按安装目录重建完整配置，不能只检查 Python 版本号。
    base = gmsh.absolute().parent / "python-nuget"
    home = base / "tools"
    config = (
        f"home = {home}\n"
        "implementation = CPython\n"
        "uv = 0.14.0\n"
        "version_info = 3.12.10\n"
        "python-version = 3.12\n"
        "include-system-site-packages = false\n"
    )
    if sha256(config.encode("utf-8")).hexdigest() != digest:
        return False
    for folder in (base, home):
        r05.check_path(folder, directory=True)
    return all(r05.digest(home / name) == value for name, value in _PYTHON_31210.items())


def check_gmsh(gmsh: Path) -> None:
    for sub in (".", "Scripts", "Lib", "Lib/site-packages"):
        r05.check_path(gmsh / sub, directory=True)
    # gmsh.py 会优先在包目录内寻找 DLL，禁止覆盖已核对的 Lib 副本。
    for sub in (".", "lib", "bin"):
        if os.path.lexists(gmsh / "Lib/site-packages" / sub / "gmsh-4.15.dll"):
            raise ValueError("Gmsh 目录存在冲突的动态库。")
    for filename, expected in _GMSH.items():
        path = gmsh / filename
        info = path.lstat()
        if (
            not stat.S_ISREG(info.st_mode)
            or getattr(info, "st_file_attributes", 0)
            & stat.FILE_ATTRIBUTE_REPARSE_POINT
            or info.st_size > 100 * 1024**2
        ):
            raise ValueError("Gmsh 环境文件异常。")
        with path.open("rb") as stream:
            actual = file_digest(stream, "sha256").hexdigest()
        if actual != expected and not (
            filename == "pyvenv.cfg" and _portable_gmsh_config(gmsh, actual)
        ):
            raise ValueError("请核对 Gmsh 4.15.2 环境和文件摘要。")


def _read(path: Path, limit: int) -> bytes:
    if not 0 < r05.check_path(path).st_size <= limit:
        raise DamagedMesh
    with path.open("rb") as stream:
        content = stream.read(limit + 1)
    if len(content) > limit:
        raise DamagedMesh
    return content


def _identity(
    digest: str,
    size: float,
    order: int,
    fineness: int,
    *,
    legacy: bool = False,
    strategy: str | None = None,
) -> str:
    schema = "step-v2" if legacy else "step-v3"
    if strategy in REFINED:
        if legacy or order != 1 or size <= 0:
            raise DamagedMesh
        generation = (
            6 if strategy == "clamp-balanced" else 5 if strategy in GRADED else 4
        )
        schema = f"step-v{generation}-{strategy}"
    config = [
        schema,
        GMSH_VERSION,
        digest,
        float(size),
        order,
        fineness,
    ]
    return sha256(json.dumps(config).encode("ascii")).hexdigest()


def _read_bundle(root: Path, mesh_id: str) -> tuple[MeshSummary, bytes, bytes | None]:
    if not re.fullmatch("[a-f0-9]{64}", mesh_id):
        raise LookupError
    folder = root / mesh_id
    try:
        r05.check_path(root, directory=True)
        r05.check_path(folder, directory=True)
    except FileNotFoundError as exc:
        raise LookupError from exc
    try:
        raw = _read(folder / "summary.json", 4096)
        if sha256(raw).digest() != _read(folder / "summary.sha256", 32):
            raise DamagedMesh
        summary = MeshSummary.model_validate_json(raw)
        source = _read(folder / "input.step", MAX_STEP)
        mesh = _read(folder / "mesh.inp", MAX_INPUT)
        if (
            mesh_id != summary.mesh_id
            or (
                summary.strategy in REFINED
                and (summary.solids != 2 or summary.element_type != "C3D4")
            )
            or summary.input_sha256 != sha256(source).hexdigest()
            or summary.mesh_sha256 != sha256(mesh).hexdigest()
            or _identity(
                summary.input_sha256,
                summary.requested_size_mm,
                summary.order,
                summary.fineness,
                legacy=summary.topology_sha256 is None,
                strategy=summary.strategy,
            )
            != mesh_id
        ):
            raise DamagedMesh
        topology = None
        if summary.topology_sha256 is not None:
            topology = _read(folder / "topology.json", MAX_TOPOLOGY)
            if sha256(topology).hexdigest() != summary.topology_sha256:
                raise DamagedMesh
            mapping = json.loads(topology.decode("utf-8"))
            if (
                not isinstance(mapping, dict)
                or mapping.keys() != {"schema", "mesh_sha256", "faces"}
                or type(mapping["schema"]) is not int
                or mapping.get("schema") != 1
                or mapping.get("mesh_sha256") != summary.mesh_sha256
                or not isinstance(mapping.get("faces"), list)
                or not summary.solids <= len(mapping["faces"]) <= 4 * summary.elements
            ):
                raise DamagedMesh
        return summary, mesh, topology
    except (ValueError, OSError, RecursionError) as exc:
        raise DamagedMesh from exc


def read_mesh(root: Path, mesh_id: str) -> tuple[MeshSummary, bytes]:
    summary, mesh, _ = _read_bundle(root, mesh_id)
    return summary, mesh


def read_topology(root: Path, mesh_id: str) -> bytes:
    _, _, topology = _read_bundle(root, mesh_id)
    if topology is None:
        raise LookupError
    return topology


def _rejection(folder: Path, order: int) -> InvalidStep:
    reason = _read(folder / "error.txt", 4096).decode("utf-8")
    path = folder / "rejected.json"
    if not os.path.lexists(path):
        return InvalidStep(reason)
    from .mesh_quality import validate_report

    try:
        report = json.loads(_read(path, 12 * 1024**2))
        validate_report(report)
        if report["element_type"] != ("C3D4" if order == 1 else "C3D10") or not any(
            cell["min_sicn"] < 0.01 or cell["det_jac_mm3"] <= 0
            for cell in report["cells"]
        ):
            raise DamagedMesh
    except (ValueError, TypeError, KeyError, ArithmeticError, RecursionError) as exc:
        raise DamagedMesh from exc
    return RejectedMesh(reason, report)


async def _run(
    gmsh: Path,
    folder: Path,
    size: float,
    order: int,
    fineness: int,
    disconnected: Disconnected,
    profile: str | None = None,
) -> _Metrics:
    env = {k: os.environ[k] for k in ("SystemRoot", "WINDIR") if k in os.environ}
    env.update(TEMP=str(folder), TMP=str(folder), OMP_NUM_THREADS="1")
    if await disconnected():
        raise CancelledMesh
    args = [
        str(gmsh / "Scripts/python.exe"),
        "-ISB",
        str(Path(__file__).with_name("step_worker.py")),
        str(size),
        str(order),
        str(fineness),
    ]
    if profile is not None:
        args.append(profile)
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
    if process.returncode == 2:
        raise await anyio.to_thread.run_sync(_rejection, folder, order)
    if process.returncode == 3:
        raise OSError("无法启动受限子进程")
    if process.returncode:
        raise InvalidStep("Gmsh 无法划分该 STEP，请检查实体闭合性、几何与网格尺寸。")
    metrics = _Metrics.model_validate_json(_read(folder / "result.json", 4096))
    if metrics.worst_element > metrics.elements or (size and size != metrics.size_mm):
        raise DamagedMesh
    return metrics


def _cleanup_worker(temporary: TemporaryDirectory[str]) -> None:
    # 虚拟环境启动器退出后，真正的 Python 进程可能仍短暂占用 cwd。
    # 仅重试 Windows 共享冲突，避免清理失败掩盖超时或取消。
    retries = 20
    for attempt in range(retries + 1):
        try:
            temporary.cleanup()
            return
        except PermissionError as exc:
            if getattr(exc, "winerror", None) != 32 or attempt == retries:
                raise
            time.sleep(0.05)


async def create_mesh(
    root: Path,
    gmsh: Path,
    source: bytes,
    size: float,
    order: int,
    fineness: int,
    disconnected: Disconnected,
    *,
    profile: str | None = None,
) -> MeshSummary:
    if profile is not None and (profile not in REFINED or order != 1 or size <= 0):
        raise InvalidStep("请选择手动正边长和一次四面体进行局部加密。")
    source_unit = await anyio.to_thread.run_sync(inspect_source, source)
    digest = sha256(source).hexdigest()
    mesh_id = _identity(digest, size, order, fineness, strategy=profile)
    try:
        summary, _ = await anyio.to_thread.run_sync(read_mesh, root, mesh_id)
        return summary
    except LookupError:
        pass
    await anyio.to_thread.run_sync(check_gmsh, gmsh)
    root.mkdir(parents=True, exist_ok=True)
    r05.check_path(root, directory=True)
    # CreateProcess 的 cwd 即使有扩展前缀也有长度限制。独立生成目录与
    # 长路径归档分离，仍只在目标卷内用 rename 完成发布。
    temporary = TemporaryDirectory(prefix="ve-step-")
    try:
        folder = Path(temporary.name)
        (folder / "source.step").write_bytes(
            source.removeprefix(b"\xef\xbb\xbf").strip()
        )
        args = (gmsh, folder, size, order, fineness, disconnected)
        result = await _run(*args, profile=profile) if profile else await _run(*args)
        if (profile or result.strategy in REFINED) and (
            result.strategy != profile or result.solids != 2
        ):
            raise DamagedMesh
        mesh = _read(folder / "mesh.inp", MAX_INPUT)
        topology = _read(folder / "topology.json", MAX_TOPOLOGY)
    finally:
        with anyio.CancelScope(shield=True):
            await anyio.to_thread.run_sync(_cleanup_worker, temporary)
    with TemporaryDirectory(dir=root, prefix=".pending-") as pending:
        folder = Path(pending)
        summary = MeshSummary(
            **result.model_dump(),
            mesh_id=mesh_id,
            input_sha256=digest,
            mesh_sha256=sha256(mesh).hexdigest(),
            topology_sha256=sha256(topology).hexdigest(),
            order=order,
            fineness=fineness,
            requested_size_mm=size,
            source_unit=source_unit,
            element_type="C3D4" if order == 1 else "C3D10",
        )
        # 只发布白名单产物，忽略 Gmsh 的临时文件。发布前回读并核对所有摘要。
        target = folder / mesh_id
        target.mkdir()
        raw = summary.model_dump_json().encode("utf-8")
        for name, data in (
            ("input.step", source),
            ("mesh.inp", mesh),
            ("topology.json", topology),
            ("summary.json", raw),
            ("summary.sha256", sha256(raw).digest()),
        ):
            with (target / name).open("xb") as out:
                out.write(data)
        await anyio.to_thread.run_sync(read_mesh, folder, mesh_id)
        if await disconnected():
            raise CancelledMesh
        try:
            target.rename(root / mesh_id)
        except FileExistsError:
            prior, _ = read_mesh(root, mesh_id)
            return prior
        return summary
