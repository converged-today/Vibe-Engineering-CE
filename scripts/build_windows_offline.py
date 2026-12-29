"""把已自检的 Tauri 发行目录和固定版本的介质打成 Windows 离线包。构建时也不下载。"""

import argparse
import hashlib
import json
import shutil
import sys
import tarfile
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from build_tauri import stage as stage_resources
from desktop_launch import EXPECTED, PUBLIC_PAYLOAD, TITLE
from offline_windows import APP, SYSTEM, checked, digest
from tauri_runtime import inventory
from vibe_engineering.api.kit import PUBLIC_HELP

CAD = "Vibe-Engineering-Personal-V1.zip"
CCX = "calculix_2.24_4win.zip"
SOURCE = "ccx_2.24.src.tar.bz2"
PYTHON = "python.3.12.10.nupkg"
GMSH = "gmsh-4.15.2-py2.py3-none-win_amd64.whl"
CODEX = "openai-codex-0.180.0-win32-x64.tgz"
LICENSE = "codex-LICENSE.txt"
PINS = {
    CAD: EXPECTED,
    CCX: "8c22c627a2e134b988121a9028a4b0c20fa9aa834448c94040c5cefadee49905",
    SOURCE: "aacf7a861a3612f742171dfbe6e3dbecf4b1b59ddd1188f3a45fd51b25639005",
    PYTHON: "0eb85c2dfccccf1b17352de4c397f69194035b7d37149eacc16f1147d93de3b8",
    GMSH: "7b36083bb410fa27c5d0e052929d1a9844a5b09169d66017b72b41aabd49d711",
    CODEX: "a268036769577a16341c3adfa83671ad659d18e955f8293ef803ef8ada7774ed",
    LICENSE: "d17f227e4df5da1600391338865ce0f3055211760a36688f816941d58232d8dc",
    **{name: value[0] for name, value in SYSTEM.items()},
}


def public_kit(cad: ZipFile) -> dict[str, bytes]:
    # 保留工作台的本地帮助 URL，仅从发布附件中读取编辑器和随附声明。
    files = {
        name.removeprefix(TITLE + "/"): cad.read(name)
        for name in cad.namelist()
        if name.startswith(f"{TITLE}/SolidCraft/") and not name.endswith("/")
    }
    help_page = ROOT / "scripts/offline_help.html"
    files[PUBLIC_HELP] = (help_page.read_text("utf-8").rstrip() + "\n").encode()
    fingerprint = hashlib.sha256()
    for name, data in sorted(files.items()):
        fingerprint.update(name.encode() + b"\0" + hashlib.sha256(data).digest())
    if fingerprint.hexdigest() != PUBLIC_PAYLOAD:
        raise ValueError("离线版编辑器或使用说明与发布清单不符。")
    return files


def components(sources: Path, media: Path) -> dict[str, object]:
    index: dict[str, object] = {}

    def package(name: str, files: dict[str, bytes]) -> None:
        print(f"打包 {name}…", flush=True)
        path = media / (name + ".zip")
        with ZipFile(path, "x") as archive:
            for entry, data in sorted(files.items()):
                archive.writestr(
                    ZipInfo(entry), data, compress_type=ZIP_DEFLATED, compresslevel=2
                )
        index[name] = {
            "sha256": digest(path),
            "files": {k: hashlib.sha256(v).hexdigest() for k, v in files.items()},
        }

    with ZipFile(sources / CAD) as cad:
        package("SolidCraft", public_kit(cad))
    with ZipFile(sources / CCX) as ccx:
        package(
            "CalculiX",
            {
                "ccx.exe": ccx.read("calculix_2.24_4win/ccx_i4_static.exe"),
                "README_Install": ccx.read("calculix_2.24_4win/README_Install"),
                SOURCE: (sources / SOURCE).read_bytes(),
            },
        )
    with ZipFile(sources / PYTHON) as py, ZipFile(sources / GMSH) as gmsh:
        # 仅保留运行所需标准库、动态库、许可证，不复制开发机的 venv 或 pip 缓存。
        files = {
            "python-nuget/" + name: py.read(name)
            for name in py.namelist()
            if name.startswith("tools/")
            and not name.startswith(
                ("tools/Lib/site-packages/", "tools/include/", "tools/libs/")
            )
            and name.endswith((".py", ".pyd", ".dll", ".txt", "/python.exe"))
        }
        base = "gmsh-4.15.2.data/data/"
        files.update(
            {
                "gmsh/Scripts/python.exe": py.read(
                    "tools/Lib/venv/scripts/nt/python.exe"
                ),
                "gmsh/Lib/site-packages/gmsh.py": gmsh.read("gmsh.py"),
                "gmsh/Lib/gmsh-4.15.dll": gmsh.read(base + "lib/gmsh-4.15.dll"),
                "gmsh/LICENSE.txt": gmsh.read(base + "share/doc/gmsh/LICENSE.txt"),
            }
        )
        package("gmsh", files)
    prefix = "package/vendor/x86_64-pc-windows-msvc/"
    with tarfile.open(sources / CODEX, "r:gz") as tar:
        files = {"LICENSE.txt": (sources / LICENSE).read_bytes()}
        for item in tar:
            if item.isfile() and item.name.startswith(prefix):
                stream = tar.extractfile(item)
                if stream is None:
                    raise ValueError(item.name)
                files[item.name.removeprefix(prefix)] = stream.read()
        if "bin/codex.exe" not in files:
            raise ValueError("缺少 Codex CLI。")
        package("Codex", files)
    return index


def build(sources: Path, release: Path, output: Path) -> None:
    if output.exists() or output.with_suffix(".zip").exists():
        raise ValueError("输出已存在，请指定新目录，避免覆盖正在运行的工作台。")
    for name, expected in PINS.items():
        checked(sources / name, expected)
    runtime = release / "runtime"
    py = runtime / "python"
    manifest = json.loads((py / "ve-runtime.json").read_bytes())
    if manifest["inputs"]["target"] != "windows-x86_64":
        raise ValueError("请重新构建并自检 Windows Tauri 发行版。")
    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output.parent) as temp:
        stage = Path(temp) / "windows-x64"
        app, media = stage / "app", stage / "packages"
        media.mkdir(parents=True)
        for name in SYSTEM:
            shutil.copyfile(sources / name, media / name)
        app.mkdir()
        shutil.copyfile(release / APP, app / APP)
        dest = app / "runtime"
        stage_resources(runtime / "web", dest)
        # 构建缓存的摘要只覆盖解释器和第三方依赖。产品代码按 Tauri 清单另行组装。
        shutil.copytree(
            py, dest / "python", ignore=shutil.ignore_patterns("vibe_engineering")
        )
        if inventory(dest / "python") != manifest["files"]:
            raise ValueError("内置 Python 或生产依赖已变化，请重新构建。")
        (dest / "backend/vibe_engineering").rename(
            dest / "python/Lib/site-packages/vibe_engineering"
        )
        (dest / "backend").rmdir()
        index = components(sources, media)
        index["app"] = {
            p.relative_to(app).as_posix(): digest(p)
            for p in app.rglob("*")
            if p.is_file()
        }
        launcher = stage / "offline_windows.py"
        shutil.copyfile(ROOT / "scripts" / launcher.name, launcher)
        index["launcher"] = digest(launcher)
        meta = stage / "manifest.json"
        meta.write_text(json.dumps(index, indent=2, sort_keys=True), encoding="utf-8")
        for name, args in (("一键启动.cmd", "%*"), ("登录 Codex.cmd", "--login")):
            script = (
                "@echo off\nsetlocal\nchcp 65001 >nul\n"
                'cd /d "%~dp0" || exit /b 1\n'
                f'"app\\runtime\\python\\python.exe" -I -B -X utf8 -u "offline_windows.py" --manifest-sha256 {digest(meta)} {args}\n'
                'set "rc=%errorlevel%"\nif not "%rc%"=="0" if "%~1"=="" pause\nexit /b %rc%\n'
            )
            (stage / name).write_text(script, encoding="ascii", newline="\r\n")
        (stage / "使用说明.txt").write_text(
            "Windows x64  请完整解压，在本地磁盘双击“一键启动.cmd”。\n"
            "首次启动会检查本机环境，缺少的工具将从 packages 安装。仅微软运行库可能请求系统授权。\n"
            "工程保存在 %LOCALAPPDATA%\\org.vibeengineering.ce.desktop\\workspace。升级前请保存并退出。\n"
            "建模、网格和 CalculiX 可离线使用。要使用在线助手，请联网双击“登录 Codex.cmd”，"
            "并在工作台的本机配置里确认连接。Abaqus 需客户另有已授权的 2026 LE 安装。\n"
            "此包为未做发行签名的预览版。请从 GitHub Releases 下载，核对 SHA-256，并保留许可证及来源声明。\n",
            encoding="utf-8-sig",
        )
        print("正在生成交付 ZIP…", flush=True)
        archive = Path(temp) / "delivery.zip"
        with ZipFile(archive, "x") as delivery:
            for p in sorted(stage.rglob("*")):
                if p.is_file():
                    delivery.write(
                        p,
                        p.relative_to(stage),
                        0 if p.parent == media else ZIP_DEFLATED,
                    )
        sha = digest(archive)
        stage.rename(output)
        archive.rename(output.with_suffix(".zip"))
        output.with_suffix(".zip.sha256").write_text(
            f"{sha}  {output.name}.zip\n", "ascii"
        )
        print(output, sha)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--sources", type=Path, default=ROOT / "offline/sources")
    parser.add_argument(
        "--release", type=Path, default=ROOT / "src-tauri/target/release"
    )
    parser.add_argument("--output", type=Path, default=ROOT / "offline/windows-x64")
    args = parser.parse_args()
    build(args.sources.resolve(), args.release.resolve(), args.output.resolve())
