"""首启与更新只处理前端构建和经过核验的本机工具。"""

import argparse
import hashlib
import os
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import BadZipFile, ZipFile

from vibe_engineering.api.kit import MANUAL, PUBLIC_HELP, kit_help
from vibe_engineering.solver.r05 import check_solver
from vibe_engineering.solver.step_mesh import check_gmsh

ROOT = Path(__file__).resolve().parents[1]
TITLE = "Vibe-Engineering-开源个人版V1文档"
ARCHIVE = "Vibe-Engineering-Personal-V1.zip"
EXPECTED = "2f6b5d0e6d7f47ff6486dd7e61c54279c6e4667708295ce097c9900d09356616"
# personal-v1 发布附件中实际提供给工作台的文件，含第三方声明和数据分片。
PAYLOAD = "4358fc43d832c26155ce38444a38c673b9340ebef97f0f1b795e59af362ad495"
# 公开离线包独立校验编辑器和客户使用说明。
PUBLIC_PAYLOAD = "4fd83543abe4ca21f7492d2e44cdf54bf6f217381abf58f8ebd5dd76c92c7f1f"


def digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def verify_kit(folder: Path) -> None:
    help_page = kit_help(folder)
    for entry in (folder / "SolidCraft/embed.js", help_page):
        if not entry.is_file() or entry.resolve() != entry or not entry.stat().st_size:
            raise ValueError("缺少 SolidCraft 或手册，请使用 personal-v1 完整发布包。")
    entries = [help_page, *(folder / "SolidCraft").rglob("*")]
    fingerprint = hashlib.sha256()
    for entry in sorted(entries, key=lambda p: p.relative_to(folder).as_posix()):
        if entry.is_symlink() or entry.resolve() != entry:
            raise ValueError("编辑器包含链接，未加载。")
        if entry.is_dir() or entry.name == ".DS_Store":
            continue
        if not entry.is_file() or entry.stat().st_size > 128 * 1024**2:
            raise ValueError("编辑器文件异常。")
        fingerprint.update(entry.relative_to(folder).as_posix().encode() + b"\0")
        fingerprint.update(bytes.fromhex(digest(entry)))
    expected = PUBLIC_PAYLOAD if help_page.name == PUBLIC_HELP else PAYLOAD
    if fingerprint.hexdigest() != expected:
        raise ValueError("编辑器或手册与已核验的发布附件不一致，未加载。")


def unpack(archive: Path, check: bool) -> Path:
    # 使用同一文件句柄校验和读取。只装载产品依赖，不导入原型源码。
    target = archive.parent / "personal" / TITLE
    with archive.open("rb") as source:
        if hashlib.file_digest(source, "sha256").hexdigest() != EXPECTED:
            raise ValueError("离线包摘要不符，请重新下载 personal-v1 发布附件。")
        if check:
            return target
        source.seek(0)
        target.parent.mkdir(exist_ok=True)
        with TemporaryDirectory(dir=target.parent) as temp, ZipFile(source) as bundle:
            for item in bundle.infolist():
                if item.filename == f"{TITLE}/{MANUAL}" or item.filename.startswith(
                    f"{TITLE}/SolidCraft/"
                ):
                    bundle.extract(item, temp)
            staged = Path(temp) / TITLE
            verify_kit(staged)
            if target.exists():
                raise ValueError("已有同名目录，未覆盖。请先检查原目录。")
            staged.rename(target)
    return target


def locate_kit(explicit: Path | None, roots: list[Path], check: bool) -> Path | None:
    if explicit is not None:
        verify_kit(explicit)
        return explicit
    for root in roots:
        for folder in (root / "personal" / TITLE, root / TITLE, root):
            if folder != root and not folder.exists():
                continue
            if folder == root and not (root / "SolidCraft").exists():
                continue
            verify_kit(folder)
            return folder
        if (root / ARCHIVE).is_file():
            return unpack(root / ARCHIVE, check)
    return None


@dataclass
class Tools:
    kit: Path | None = None
    gmsh: Path | None = None
    ccx: Path | None = None
    unavailable: tuple[str, ...] = ()


def tools(
    args: argparse.Namespace, root: Path = ROOT, platform: str = sys.platform
) -> Tools:
    roots = [args.tools] if args.tools else [root / "kit", root.parent / "ve-tools"]
    result = Tools()
    try:
        result.kit = locate_kit(args.personal_kit, roots, args.check)
    except (OSError, ValueError, BadZipFile) as error:
        print(f"SolidCraft 未接入。{error}")
        result.unavailable += ("kit",)
    for key, label, name, check in [
        ("gmsh", "Gmsh", "gmsh", check_gmsh),
        ("ccx", "CalculiX", "ccx.exe", check_solver),
    ]:
        if platform != "win32":
            continue
        candidate = getattr(args, key) or next(
            (r / name for r in roots if (r / name).exists()), None
        )
        if candidate is not None:
            try:
                check(candidate)
                setattr(result, key, candidate)
            except (OSError, ValueError) as error:
                print(f"{label} 未接入。{error}")
                result.unavailable += (key,)
    return result


def prepare_frontend(frontend: Path) -> None:
    from desktop_guard import distribution

    node = shutil.which("node")
    npm = shutil.which("npm.cmd" if os.name == "nt" else "npm")
    if not node or not npm:
        raise ValueError("需要 Node.js 24 或更高版本和 npm。请安装后重新打开。")
    major = subprocess.check_output(
        [node, "-p", "process.versions.node.split('.')[0]"], text=True, timeout=12
    )
    if int(major) < 24:
        raise ValueError("当前 Node.js 版本过低，请安装 24 或更高版本。")
    lock = (
        digest(frontend / "package-lock.json")
        + digest(frontend / "package.json")
        + major.strip()
    )
    modules = frontend / "node_modules"
    installed = modules / ".ve-installed"
    ready = (
        installed.is_file()
        and installed.read_text() == lock
        and (modules / "vite/bin/vite.js").is_file()
    )
    web = frontend / "dist"
    fingerprint = hashlib.sha256(lock.encode())
    for folder in ["src", "public", "index.html", "tsconfig.json", "vite.config.ts"]:
        path = frontend / folder
        for entry in sorted(path.rglob("*")) if path.is_dir() else [path]:
            if entry.is_file():
                fingerprint.update(entry.relative_to(frontend).as_posix().encode())
                fingerprint.update(digest(entry).encode())
    stamp = web / ".ve-build"
    built = (
        stamp.is_file()
        and (web / "index.html").is_file()
        and stamp.read_text() == fingerprint.hexdigest()
    )
    if ready and built:
        return
    with distribution(web, updating=True):
        if not ready:
            print("正在准备前端依赖…", flush=True)
            subprocess.run(
                [npm, "ci", "--no-audit", "--no-fund"], cwd=frontend, check=True
            )
            installed.write_text(lock)
        if not built:
            print("正在构建桌面工作台…", flush=True)
            subprocess.run([npm, "run", "build"], cwd=frontend, check=True)
            stamp.write_text(fingerprint.hexdigest())


def arguments(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Vibe Engineering CE · 启动本机窗口")
    parser.add_argument(
        "--workspace", type=Path, default=ROOT / "workspace" / "preview"
    )
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--tools", type=Path, help="独立的工具根目录")
    parser.add_argument("--agent-home", type=Path)
    parser.add_argument(
        "--personal-kit", type=Path, default=os.getenv("VE_PERSONAL_KIT")
    )
    parser.add_argument("--ccx", type=Path, default=os.getenv("VE_V1_CCX"))
    parser.add_argument(
        "--gmsh-env", dest="gmsh", type=Path, default=os.getenv("VE_V1_GMSH")
    )
    parser.add_argument(
        "--check", action="store_true", help="只读预检，不创建工作区或启动窗口"
    )
    opts = parser.parse_args(argv)
    if not 1 <= opts.port <= 65535:
        parser.error("端口需为 1 到 65535。")
    for key, value in vars(opts).items():
        if isinstance(value, Path):
            setattr(opts, key, value.expanduser().absolute())
    if opts.agent_home and opts.agent_home.resolve().is_relative_to(
        opts.workspace.resolve()
    ):
        parser.error("助手目录须独立于工作区。")
    return opts


def mac_args(args: argparse.Namespace, found: Tools) -> list[str]:
    result = ["--guided", "--workspace", str(args.workspace), "--port", str(args.port)]
    for key, path in [("--agent-home", args.agent_home), ("--personal-kit", found.kit)]:
        if path:
            result.extend([key, str(path)])
    for key in found.unavailable:
        result.extend(["--unavailable", key])
    return result


def main() -> None:
    from contextlib import ExitStack

    from desktop_guard import distribution, mac_active, preparing

    args = arguments(sys.argv[1:])
    # Finder 不加载用户的交互式 shell 初始化文件。
    if sys.platform == "darwin":
        os.environ["PATH"] = os.pathsep.join(
            [
                os.environ.get("PATH", ""),
                str(Path.home() / ".npm-global/bin"),
                str(Path.home() / ".local/bin"),
                "/usr/local/bin",
                "/opt/homebrew/bin",
            ]
        )
    if args.check:
        found = tools(args)
        print("工作区", args.workspace)
        print("SolidCraft", found.kit or "未接入，完整离线包可放在仓库 kit 目录")
        for label, path in [("Gmsh", found.gmsh), ("CalculiX", found.ccx)]:
            print(
                label, path or ("未接入" if os.name == "nt" else "此适配器需要 Windows")
            )
        print(
            "Codex",
            "发现 CLI，登录与项目连接请在窗口内检测"
            if shutil.which("codex")
            else "未找到 CLI，请在工作台查看配置说明",
        )
        return
    if sys.platform not in ("darwin", "win32"):
        raise ValueError("当前平台请按 README 使用浏览器启动。")
    with ExitStack() as service:
        with preparing():
            # 重连时仅核对原配置。避免新版本先覆盖运行中的 dist 或解压替换工具。
            active = sys.platform == "darwin" and mac_active(args.workspace)
            found = tools(
                argparse.Namespace(**{**vars(args), "check": True}) if active else args
            )
            if not active:
                try:
                    prepare_frontend(ROOT / "frontend")
                except (subprocess.SubprocessError, OSError) as exc:
                    raise ValueError(
                        "准备前端失败，请检查 Node.js、npm、网络及写入权限后重试。"
                    ) from exc
            if sys.platform == "darwin":
                code = subprocess.call(
                    [
                        sys.executable,
                        "-I",
                        "-B",
                        str(ROOT / "scripts/start_macos.py"),
                        *mac_args(args, found),
                    ],
                    env={**os.environ, "VE_DESKTOP_LAUNCH": "1"},
                    cwd=ROOT,
                )
                if code and active:
                    raise ValueError(
                        "无法恢复原工作台。请核对原配置，先保存工程并从菜单栏退出后再更新。"
                    )
                raise SystemExit(code)
            service.enter_context(distribution(ROOT / "frontend/dist"))
        from desktop_windows import run

        run(args, found)
