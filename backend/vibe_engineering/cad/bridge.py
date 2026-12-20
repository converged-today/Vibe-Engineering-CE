"""本机端盖改型与 STEP 表面回读。调用方提供工程文件，不接收程序名或附加参数。"""

import json
import os
import re
import shutil
import subprocess
from hashlib import file_digest
from pathlib import Path

from vibe_engineering.core.errors import Refused

_TOOLS = "请检查本机 Node、SolidCraft、Gmsh 环境和 CE 脚本。"
_INPUT = "请核对修订、原始文件及新输出位置。"
_NATIVE_FILES = {"native.json", "editor.html"} | {
    f"{revision}.{ext}"
    for revision in ("R04", "R05")
    for ext in ("native.json", "step", "png")
}


def _file(path: Path, label: str) -> Path:
    try:
        if (
            path.is_absolute()
            and path.resolve(strict=True) == path
            and path.is_file()
            and path.stat().st_size
        ):
            return path
    except (OSError, RuntimeError):
        pass
    raise Refused("CAD_FILE", f"{label} 缺失、为空或路径已重定向。", _TOOLS)


def _digest(path: Path) -> str:
    try:
        with path.open("rb") as stream:
            return file_digest(stream, "sha256").hexdigest()
    except OSError as exc:
        raise Refused("CAD_FILE", "无法读取指定设计文件。", _INPUT) from exc


def _check_files(folder: Path, expected: set[str]) -> None:
    try:
        if {item.name for item in folder.iterdir()} == expected:
            for name in expected:
                _file(folder / name, name)
            return
    except OSError:
        pass
    raise Refused("CAD_FILE", "改型目录中缺少必需资料或存在额外文件。", _INPUT)


def _run(stage: str, exe: Path, script: Path, *args: str | Path) -> None:
    # 脚本从自身位置导入同目录模块。禁用用户站点、环境注入及字节码写入。
    env = {
        key: value
        for key, value in os.environ.items()
        if not key.upper().startswith(("PYTHON", "NODE_", "PLAYWRIGHT_", "CCX_"))
    }
    env.update(PYTHONUTF8="1", PYTHONDONTWRITEBYTECODE="1", PYTHONNOUSERSITE="1")
    try:
        result = subprocess.run(
            [str(exe), str(script), *map(str, args)],
            cwd=script.parent.parent,
            shell=False,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            timeout=240,
            check=False,
            env=env,
        )
    except subprocess.TimeoutExpired as exc:
        raise Refused("CAD_TIMEOUT", f"{stage}超时。", _TOOLS) from exc
    except OSError as exc:
        raise Refused("CAD_TOOL", f"{stage}进程无法启动。", _TOOLS) from exc
    if result.returncode:
        # stderr 可能含完整本机路径和工具堆栈，不能直接送回浏览器。
        cause = subprocess.CalledProcessError(
            result.returncode, result.args, stderr=result.stderr
        )
        raise Refused(
            "CAD_TOOL", f"{stage}失败，退出码 {result.returncode}。", _INPUT
        ) from cause


class Bridge:
    def __init__(self, base: Path) -> None:
        self.base = base.resolve(strict=True)
        self.scripts = self.base / "Vibe-Engineering-CE/scripts"
        self.editor = self.base / "outputs/Vibe-Engineering-开源个人版V1文档/SolidCraft"
        self.gmsh = self.base / "Vibe-CAE/build/gmsh-local/Scripts/python.exe"
        installed = shutil.which("node")
        self.node = Path(installed) if installed else None

    def _path(self, path: Path, *, new: bool = False) -> Path:
        path = path.absolute()
        protected = (
            self.scripts.parent / "workspace",
            self.scripts.parent / "frontend/dist",
            self.base / "Vibe-CAE/workspace",
        )
        # 历史包可提供原件，不允许把草稿或预览写回原包。
        if new and (
            os.path.lexists(path)
            or any(re.match(r"M0-\d{8}-R", part, re.IGNORECASE) for part in path.parts)
        ):
            raise Refused("INVALID_ARGUMENT", "输出已存在或位于历史包中。", _INPUT)
        try:
            if (
                path.is_relative_to(self.base)
                and not any(path.is_relative_to(root) for root in protected)
                and path.parent.resolve(strict=True) == path.parent
                and ":" not in path.name
                and not path.is_reserved()
            ):
                return path
        except (OSError, RuntimeError):
            pass
        raise Refused("INVALID_ARGUMENT", "文件路径无效或位于受保护目录。", _INPUT)

    def edit(self, source: Path, out: Path, rib_mm: int) -> None:
        """在全新目录改型并独立回读，不发布修订。"""
        if source.name != "R04.native.json" or type(rib_mm) is not int or rib_mm != 5:
            raise Refused("INVALID_ARGUMENT", "仅允许从 R04 原生件改至 5 mm。", _INPUT)
        source = _file(self._path(source), "R04 原生件")
        before = _digest(source)
        out = self._path(out, new=True)
        if self.node is None or self.node.name.lower() != "node.exe":
            raise Refused("CAD_TOOL", "未找到本机 Node 可执行文件。", _TOOLS)
        node = _file(self.node, "Node")
        _file(self.editor / "build.json", "SolidCraft 版本记录")
        _file(self.editor / "embed.js", "SolidCraft 编辑器")
        edit = _file(self.scripts / "m3_solidcraft.mjs", "SolidCraft 改型脚本")
        check = _file(self.scripts / "m3_native_check.py", "原生件回读脚本")
        python = _file(self.gmsh, "Gmsh Python")
        _run(
            "SolidCraft 改型",
            node,
            edit,
            "--editor",
            self.editor,
            "--source",
            source,
            "--rib-mm",
            str(rib_mm),
            "--out",
            out,
        )
        _check_files(out, _NATIVE_FILES)
        if _digest(source) != before or _digest(out / "R04.native.json") != before:
            raise Refused("EVIDENCE_CORRUPT", "R04 重开副本与原始件不符。", _INPUT)
        geometry = self._path(out / "geometry.json", new=True)
        _run("Gmsh 几何回读", python, check, "--native", out, "--out", geometry)
        _check_files(out, _NATIVE_FILES | {"geometry.json"})
        if _digest(source) != before:
            raise Refused("EVIDENCE_CORRUPT", "改型期间 R04 源文件发生变化。", _INPUT)

    def surface(self, step: Path, sha: str, revision: str, out: Path) -> None:
        """仅提取指定 STEP 的表面，不执行求解。"""
        if (
            revision not in ("R04", "R05")
            or step.name != f"{revision}.step"
            or not isinstance(sha, str)
            or not re.fullmatch("[0-9a-f]{64}", sha)
            or out.suffix.lower() != ".json"
        ):
            raise Refused("INVALID_ARGUMENT", "STEP 修订、摘要或输出格式无效。", _INPUT)
        step = _file(self._path(step), f"{revision} STEP")
        out = self._path(out, new=True)
        if _digest(step) != sha:
            raise Refused("EVIDENCE_CORRUPT", "STEP 摘要与指定修订不符。", _INPUT)
        script = _file(self.scripts / "m3_surface.py", "STEP 表面提取脚本")
        python = _file(self.gmsh, "Gmsh Python")
        _run(
            "Gmsh 表面提取",
            python,
            script,
            "--step",
            step,
            "--sha256",
            sha,
            "--revision",
            revision,
            "--out",
            out,
        )
        try:
            data = json.loads(_file(out, "STEP 表面记录").read_bytes())
        except (OSError, ValueError) as exc:
            raise Refused(
                "EVIDENCE_CORRUPT", "无法读取 STEP 表面记录。", _INPUT
            ) from exc
        if (
            not isinstance(data, dict)
            or data.get("revision") != revision
            or data.get("step_sha256") != sha
            or _digest(step) != sha
        ):
            raise Refused("EVIDENCE_CORRUPT", "表面记录与指定 STEP 不符。", _INPUT)
