"""为 Tauri 准备可移动的 CPython 和锁定的生产依赖。第 09、10 章 AC-070、074。"""

import argparse
import csv
import hashlib
import json
import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
VERSION = "3.12.16"
MANIFEST = "ve-runtime.json"
WINDOWS = "windows-x86_64"
# Astral python-build-standalone 20261201，Windows x64 筛选后含 _pth 的 547 项运行文件。
WIN_CORE = "b55c5181f56055cf84245d42d718d2fc5c1c52e27ceee33e90e14d475fe278c4"
EXCLUDED = {
    "__pycache__",
    "__phello__",
    "site-packages",
    "test",
    "idlelib",
    "tkinter",
    "turtledemo",
    "lib2to3",
    "ensurepip",
    "venv",
}
MODULES = {".py", ".so", ".dylib", ".dll", ".pyd", ".typed", ".pyi"}


def uv(*args: str | Path) -> None:
    # 构建机的虚拟环境、开发依赖以及自定义解释器镜像均不进入分发目录。
    env = {
        k: v
        for k, v in os.environ.items()
        if not k.startswith("UV_")
        or k in {"UV_CACHE_DIR", "UV_SYSTEM_CERTS", "UV_OFFLINE"}
    }
    env.pop("VIRTUAL_ENV", None)
    subprocess.run(
        ["uv", "--no-config", *args],
        env=env,
        cwd=ROOT,
        check=True,
        stdout=subprocess.DEVNULL,
    )


def regular(path: Path) -> None:
    if path.is_symlink() or path.is_junction() or not path.is_file():
        raise ValueError(f"运行文件缺失或包含链接，已停止。{path.name}")


def copy_file(source: Path, dest: Path) -> None:
    regular(source)
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy(source, dest)


def interpreter(source: Path, target: Path, windows: bool) -> tuple[Path, Path]:
    """仅从全新下载目录取运行文件，不复制开发机的 Python 或 site-packages。"""
    if windows:
        exe, lib = Path("python.exe"), Path("Lib")
        for item in [source / exe, source / "LICENSE.txt", *source.glob("*.dll")]:
            copy_file(item, target / item.name)
        for item in (source / "DLLs").iterdir():
            if item.suffix in {".dll", ".pyd"} and not item.name.startswith(
                ("_test", "_tk", "tk", "tcl", "_ctypes_test")
            ):
                copy_file(item, target / "DLLs" / item.name)
        # 禁止从注册表或用户目录补入另一份解释器的包。
        (target / "python312._pth").write_bytes(b"Lib\nDLLs\nLib/site-packages\n")
    else:
        exe, lib = Path("bin/python3.12"), Path("lib/python3.12")
        copy_file(source / exe, target / exe)
        copy_file(source / lib / "LICENSE.txt", target / lib / "LICENSE.txt")
    for item in (source / lib).rglob("*"):
        rel = item.relative_to(source / lib)
        if rel.parts[0] in EXCLUDED or item.suffix not in {".py", ".so"}:
            continue
        if item.name.startswith(("_tkinter.", "_test")):
            continue
        dest = target / lib / rel
        copy_file(item, dest)
        if item.name.startswith("_sysconfigdata_"):
            # uv 把临时安装目录写入 macOS 构建变量。运行时改为使用随包的根目录。
            prefix = json.dumps(str(source), ensure_ascii=False)[1:-1]
            data = dest.read_text("utf-8").replace(prefix, "@VE_PYTHON@")
            data += """
import sys
build_time_vars = {
    k: v.replace('@VE_PYTHON@', sys.base_prefix) if isinstance(v, str) else v
    for k, v in build_time_vars.items()
}
"""
            dest.write_text(data, "utf-8")
    copy_file(source / "BUILD", target / "BUILD")
    return target / exe, target / lib / "site-packages"


def dependencies(exe: Path, site: Path, tmp: Path, cross: bool) -> None:
    requirements = tmp / "requirements.txt"
    uv(
        "export",
        "--locked",
        "--no-default-groups",
        "--no-emit-project",
        "--no-header",
        "--no-annotate",
        "--python",
        exe,
        "-o",
        requirements,
    )
    flags = (
        ["--python-platform", "x86_64-pc-windows-msvc", "--python-version", VERSION]
        if cross
        else []
    )
    uv(
        "pip",
        "install",
        "--only-binary",
        ":all:",
        "--require-hashes",
        "--link-mode",
        "copy",
        "--python",
        exe,
        *flags,
        "--target",
        tmp / "wheels",
        "-r",
        requirements,
    )
    copy_wheels(tmp / "wheels", site)


def copy_wheels(source: Path, site: Path) -> None:
    # 剔除带有构建机绝对路径的命令行包装器、头文件、教程与静态库。
    # 全量保留 .dist-info 下第三方许可、METADATA 和 SBOM。
    copied: set[str] = set()
    for item in source.rglob("*"):
        if item.is_dir():
            continue
        rel = item.relative_to(source)
        if not rel.parts[0].endswith(".dist-info") and (
            item.suffix not in MODULES or rel.parts[0] in {"bin", "Scripts"}
        ):
            continue
        copy_file(item, site / rel)
        copied.add(rel.as_posix())
    for info in site.glob("*.dist-info"):
        if not any(
            p.name.upper().startswith(("LICENSE", "COPYING"))
            for p in info.rglob("*")
            if p.is_file() and p.stat().st_size
        ):
            raise ValueError(f"{info.name} 缺少许可文件。")
        record = info / "RECORD"
        with record.open(encoding="utf-8", newline="") as stream:
            rows = [row for row in csv.reader(stream) if row[0] in copied]
        with record.open("w", encoding="utf-8", newline="") as stream:
            csv.writer(stream, lineterminator="\n").writerows(rows)


def digest(path: Path) -> str:
    regular(path)
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def inventory(root: Path) -> str:
    value = hashlib.sha256()
    for item in sorted(root.rglob("*")):
        if item.is_symlink() or item.is_junction():
            raise ValueError("运行目录含链接。")
        if item.is_dir() or item == root / MANIFEST:
            continue
        value.update(item.relative_to(root).as_posix().encode() + b"\0")
        if os.name != "nt":
            value.update(b"X" if item.stat().st_mode & 0o111 else b"-")
        value.update(bytes.fromhex(digest(item)))
    return value.hexdigest()


def check_win_core(stage: Path) -> None:
    value = hashlib.sha256()
    for name in sorted(
        p.relative_to(stage).as_posix() for p in stage.rglob("*") if p.is_file()
    ):
        value.update(name.encode() + b"\0")
        value.update(bytes.fromhex(digest(stage / name)))
    if value.hexdigest() != WIN_CORE:
        raise ValueError("Windows CPython 运行库与锁定的 20261201 发行件不一致。")


def check_win_payload(stage: Path, site: Path) -> None:
    # 交叉构建仅核验文件，不在 Mac 执行 Windows 二进制文件。
    for name in (
        "fastapi/__init__.py",
        "uvicorn/__init__.py",
        "pydantic_core/_pydantic_core.cp312-win_amd64.pyd",
        "pymupdf/_mupdf.pyd",
        "pymupdf/_extra.pyd",
        "pymupdf/mupdfcpp64.dll",
    ):
        regular(site / name)
    for item in stage.rglob("*"):
        if item.suffix in {".so", ".dylib"}:
            raise ValueError("Windows 运行目录混入了其他平台的依赖。")
        if item.suffix.lower() not in {".dll", ".pyd", ".exe"}:
            continue
        with item.open("rb") as stream:
            header = stream.read(64)
            stream.seek(int.from_bytes(header[60:64], "little"))
            if header[:2] != b"MZ" or stream.read(6) != b"PE\0\0\x64\x86":
                raise ValueError(f"{item.name} 不是 Windows x64 运行文件。")


def smoke(exe: Path, base: Path) -> None:
    code = """
import ctypes, sqlite3, ssl, sys, sysconfig
from pathlib import Path
import fastapi, pydantic, pymupdf, uvicorn
assert sys.flags.isolated and sys.version.split()[0] == sys.argv[1]
assert Path(sys.base_prefix).resolve() == Path.cwd()
assert all(Path(p).resolve().is_relative_to(Path.cwd()) for p in sys.path)
assert Path(sysconfig.get_path("stdlib")).resolve().is_relative_to(Path.cwd())
with pymupdf.open() as doc:
    doc.new_page().insert_text((50, 50), "CE")
    with pymupdf.open(stream=doc.tobytes(), filetype="pdf") as reopened:
        assert reopened[0].get_text().strip() == "CE"
"""
    subprocess.run(
        [exe, "-I", "-B", "-X", "utf8", "-c", code, VERSION],
        cwd=base,
        timeout=60,
        check=True,
    )


def build(output: Path, target: str = "native") -> Path:
    if sys.platform not in {"darwin", "win32"}:
        raise ValueError("请在目标 macOS 或 Windows 开发机打包。")
    if target not in {"native", WINDOWS}:
        raise ValueError("未知的运行平台。")
    windows = sys.platform == "win32" or target == WINDOWS
    cross = windows and sys.platform != "win32"
    if sys.platform == "win32" and platform.machine().lower() not in {
        "amd64",
        "x86_64",
    }:
        raise ValueError("当前 Windows 运行库需要 x64 构建环境。")
    output = output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    folder = output / "python"
    marker = folder / MANIFEST
    inputs = {
        "version": VERSION,
        "platform": sys.platform,
        "arch": platform.machine(),
        "target": WINDOWS if windows else "native",
        "uv.lock": digest(ROOT / "uv.lock"),
        "project": digest(ROOT / "pyproject.toml"),
        "builder": digest(Path(__file__)),
    }
    if folder.is_symlink() or folder.is_junction():
        raise ValueError("输出目录不能是链接。")
    if folder.exists():
        regular(marker)
        saved = json.loads(marker.read_bytes())
        if saved["files"] != inventory(folder):
            raise ValueError("既有运行目录已被修改，请指定新的输出目录。")
        if saved["inputs"] == inputs:
            return folder
    with TemporaryDirectory(dir=output) as work:
        tmp = Path(work)
        managed = tmp / "managed"
        uv(
            "python",
            "install",
            "--no-registry",
            "--no-bin",
            "--install-dir",
            managed,
            f"cpython-{VERSION}" + ("-windows-x86_64-none" if windows else ""),
        )
        (source,) = managed.glob(f"cpython-{VERSION}-*")
        stage = tmp / "python"
        exe, site = interpreter(source, stage, windows)
        if windows:
            check_win_core(stage)
        host = Path(sys.executable) if cross else source / exe.relative_to(stage)
        dependencies(host, site, tmp, cross)
        if windows:
            check_win_payload(stage, site)
        if not cross:
            smoke(exe, stage)
        (stage / MANIFEST).write_text(
            json.dumps({"inputs": inputs, "files": inventory(stage)}, indent=2), "utf-8"
        )
        old = tmp / "previous"
        if folder.exists():
            folder.rename(old)
        try:
            stage.rename(folder)
        except OSError:
            if old.exists():
                old.rename(folder)
            raise
    return folder


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--target", choices=["native", WINDOWS], default="native")
    args = parser.parse_args()
    try:
        print(build(args.output, args.target))
    except (ValueError, OSError, subprocess.SubprocessError) as error:
        raise SystemExit(f"构建桌面 Python 运行时失败。{error}") from None
