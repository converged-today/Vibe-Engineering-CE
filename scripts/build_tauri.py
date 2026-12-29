"""第 09、10 章。隔离构建 Tauri 2 安装包，不读取用户工程、求解器或 CAD 附件。"""

import argparse
import base64
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))

import tauri_runtime
from frontend_build import checked_assets

ROOT = Path(__file__).resolve().parents[1]
TAURI = ROOT / "src-tauri"
FRONTEND = ROOT / "frontend"
APP = "Vibe Engineering CE"
WIN = "x86_64-pc-windows-msvc"


def run(
    args: list[str],
    cwd: Path,
    *,
    timeout: float | None = None,
    signing: dict[str, str] | None = None,
) -> None:
    print("正在执行", " ".join(args[:4]), flush=True)
    subprocess.run(
        args,
        cwd=cwd,
        check=True,
        timeout=timeout,
        env={**os.environ, **(signing or {})},
    )


def copy(source: Path, dest: Path) -> None:
    tauri_runtime.regular(source)
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy(source, dest)


def stage(web: Path, output: Path) -> None:
    # 只装配声明的 Web 资产、Python 模块和授权声明。尤其不能递归打包整个仓库。
    index = (web / "index.html").read_bytes()
    files = checked_assets(index, lambda key: (web / key).read_bytes())
    for name in [*files, "index.html", "frontend-licenses.md", "Lucide-LICENSE.txt"]:
        copy(web / name, output / "web" / name)
    source = ROOT / "backend/vibe_engineering"
    for module in [*source.rglob("*.py"), source / "agent/codex.json"]:
        if any(
            p.startswith(".") or p == "__pycache__"
            for p in module.relative_to(source).parts
        ):
            continue
        copy(module, output / module.relative_to(ROOT))
    for entry in ["tauri_service.py", "desktop_guard.py", "desktop_launch.py"]:
        copy(ROOT / "scripts" / entry, output / "scripts" / entry)
    copy(ROOT / "LICENSE", output / "LICENSE")


def resources(web: Path, cache: Path, target: str) -> None:
    python = tauri_runtime.build(cache, target)
    dest = TAURI / "runtime"
    if dest.is_symlink() or dest.is_junction():
        raise ValueError("Tauri 资源目录不能是链接。")
    with TemporaryDirectory(dir=TAURI / ".build") as temp:
        folder = Path(temp) / "runtime"
        stage(web, folder)
        shutil.copytree(python, folder / "python")
        # 子进程也用 -I -m 读取 PDF。以独立解释器的正式包目录承载后端。
        site = (
            "Lib/site-packages"
            if (python / "python.exe").is_file()
            else "lib/python3.12/site-packages"
        )
        (folder / "backend/vibe_engineering").rename(
            folder / "python" / site / "vibe_engineering"
        )
        (folder / "backend").rmdir()
        if dest.exists():
            if (
                any(dest.iterdir())
                and not (dest / "python" / tauri_runtime.MANIFEST).is_file()
            ):
                raise ValueError("资源目录中有未识别的文件，请先核对。")
            dest.rename(Path(temp) / "previous")
        try:
            folder.rename(dest)
        except OSError:
            if (Path(temp) / "previous").exists():
                (Path(temp) / "previous").rename(dest)
            raise


def build(args: argparse.Namespace) -> None:
    # 只有发布打包命令需要更新私钥。npm、uv 和安装包自检都不继承它。
    signing = {
        key: os.environ.pop(key)
        for key in ("TAURI_SIGNING_PRIVATE_KEY", "TAURI_SIGNING_PRIVATE_KEY_PASSWORD")
        if key in os.environ
    }
    os.environ.pop("VE_UPDATER_PUBKEY", None)
    os.environ["PATH"] = os.pathsep.join(
        [os.environ.get("PATH", ""), str(Path.home() / ".cargo/bin")]
    )
    if sys.platform not in {"darwin", "win32"}:
        raise ValueError("请在 Mac 或 Windows 上构建桌面安装包。")
    windows = sys.platform == "win32" or args.target == tauri_runtime.WINDOWS
    cross = sys.platform == "darwin" and windows
    npm = shutil.which("npm.cmd" if os.name == "nt" else "npm")
    if not npm or not shutil.which("cargo"):
        raise ValueError("请先安装 Node.js 24+、npm 及 Rust stable。")
    cli = FRONTEND / "node_modules/@tauri-apps/cli/tauri.js"
    if not cli.is_file() or args.install:
        run([npm, "ci", "--no-audit", "--no-fund"], FRONTEND)
    tauri = ["node", str(cli)]
    run([*tauri, "icon", "icon.svg", "-o", "icons"], TAURI)
    build_dir = TAURI / ".build"
    build_dir.mkdir(exist_ok=True)
    with TemporaryDirectory(dir=build_dir) as temp:
        web = Path(temp) / "web"
        run([npm, "run", "build", "--", "--outDir", str(web)], FRONTEND)
        cache = args.runtime_cache or build_dir / ("win" if windows else "mac")
        resources(web, cache, args.target)
    if args.prepare:
        return
    bundles = "nsis" if windows else "app" if args.app_only else "app,dmg"
    os.environ["CI"] = "true"  # DMG 打包不请求控制用户的 Finder
    command = [*tauri, "build", "--ci", "--bundles", bundles]
    if cross:
        if not shutil.which("cargo-xwin"):
            raise ValueError("Mac 交叉打包请安装 cargo-xwin、LLVM、LLD 和 NSIS。")
        command.extend(["--runner", "cargo-xwin", "--target", WIN])
    if args.update_key:
        pubkey = args.update_key.read_text("utf-8").strip()
        if not signing.get("TAURI_SIGNING_PRIVATE_KEY"):
            raise ValueError("签名更新构建须在本机提供 TAURI_SIGNING_PRIVATE_KEY。")
        if (
            not pubkey
            or "untrusted comment: minisign public key"
            not in base64.b64decode(pubkey, validate=True).decode()
        ):
            raise ValueError("请提供 Tauri signer 的 .pub 公钥。")
        os.environ["VE_UPDATER_PUBKEY"] = pubkey
        config = {
            "bundle": {"createUpdaterArtifacts": True},
            "plugins": {"updater": {"pubkey": pubkey, "requireSignedVersion": True}},
        }
        command.extend(["--config", json.dumps(config)])
    if not windows:
        # 开发包也需封装资源签名。发布者可显式提供自己的 Developer ID。
        os.environ.setdefault("APPLE_SIGNING_IDENTITY", "-")
    if cross:
        os.environ.setdefault("XWIN_ARCH", "x86_64")
    command.extend(["--", "--locked"])
    run(command, TAURI, signing=signing if args.update_key else None)
    release = TAURI / "target"
    if cross:
        release /= WIN
    root = release / "release/bundle"
    app = root / f"macos/{APP}.app"
    if not cross:
        exe = (
            release / "release/vibe-engineering-ce.exe"
            if windows
            else app / "Contents/MacOS/vibe-engineering-ce"
        )
        run([str(exe), "--self-test"], TAURI, timeout=200)
    if not windows:
        run(["codesign", "--verify", "--deep", "--strict", str(app)], TAURI)
    print("安装包目录", root)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--prepare", action="store_true", help="只组装离线运行环境和网页"
    )
    parser.add_argument(
        "--install", action="store_true", help="根据前端锁文件重装 npm 依赖"
    )
    parser.add_argument(
        "--app-only", action="store_true", help="macOS 只生成应用，不制作磁盘镜像"
    )
    parser.add_argument("--runtime-cache", type=Path, help="隔离的 Python 运行时缓存")
    parser.add_argument(
        "--target", choices=["native", tauri_runtime.WINDOWS], default="native"
    )
    parser.add_argument("--update-key", type=Path, help="Tauri 更新签名公钥文件")
    try:
        build(parser.parse_args())
    except (ValueError, OSError, subprocess.SubprocessError) as error:
        raise SystemExit(f"桌面构建失败。{error}") from None


if __name__ == "__main__":
    main()
