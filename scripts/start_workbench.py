"""查验 R04、R05 归档与前端构建，按需启动本机隔离预览。"""

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FRONTEND = ROOT / "frontend"
BUILD = "请在 CE 根目录执行 npm --prefix frontend run build 后重试。"


def check_build(frontend: Path) -> None:
    from frontend_build import checked_assets

    dist = frontend / "dist"
    index = dist / "index.html"
    if not index.is_file():
        raise ValueError(f"前端尚未构建。{BUILD}")

    def read_asset(name: str) -> bytes:
        path = dist / name
        if path.resolve(strict=True) != dist.resolve(strict=True) / name:
            raise ValueError("前端资源不允许路径重定向。")
        return path.read_bytes()

    try:
        checked_assets(index.read_bytes(), read_asset)
    except (OSError, ValueError) as error:
        raise ValueError(f"前端构建校验失败，{error} {BUILD}") from error
    inputs = [
        frontend / name
        for name in (
            "index.html",
            "package.json",
            "package-lock.json",
            "vite.config.ts",
            "tsconfig.json",
        )
    ]
    for folder in ("src", "public"):
        inputs.extend(path for path in (frontend / folder).rglob("*") if path.is_file())
    built = index.stat().st_mtime_ns
    if any(path.is_file() and path.stat().st_mtime_ns > built for path in inputs):
        raise ValueError(f"前端源码或配置比构建更新。{BUILD}")


def check_workspace(workspace: Path, archive: Path) -> None:
    default = (ROOT / "workspace").resolve()
    if workspace.is_relative_to(default) or default.is_relative_to(workspace):
        raise ValueError("预览请指定独立工作区，避开默认工程目录。")
    if archive.is_relative_to(workspace) or workspace.is_relative_to(archive):
        raise ValueError("工作区和只读对比包目录不能重叠。")
    if workspace.exists() and not workspace.is_dir():
        raise ValueError("工作区必须是目录。")


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--workspace", type=Path, required=True, help="独立的预览工作区"
    )
    parser.add_argument(
        "--modal-archive", type=Path, required=True, help="已生成的对比包目录"
    )
    parser.add_argument("--port", type=int, default=8769)
    parser.add_argument(
        "--check", action="store_true", help="只查验归档与构建，不启动服务"
    )
    args = parser.parse_args(argv)
    if not 0 < args.port <= 65535:
        parser.error("端口应为 1 到 65535。")
    if Path(sys.prefix).resolve() != (ROOT / ".venv").resolve():
        parser.error(r"请在 CE 根目录使用 .\.venv\Scripts\python.exe 运行本脚本。")

    from vibe_engineering.api.modal import ModalArchive
    from vibe_engineering.api.server import serve

    try:
        archive = args.modal_archive.absolute()
        report = json.loads(ModalArchive(archive).read(None))
        print(
            f"已核对 R04 运行 {report['r04']['run_id']} 和 R05 运行 {report['r05']['run_id']}。",
            flush=True,
        )
        workspace = args.workspace.resolve()
        check_workspace(workspace, archive.resolve())
        check_build(FRONTEND)
    except (ValueError, OSError) as exc:
        parser.exit(1, f"预览检查失败，{exc}\n")
    if args.check:
        print("构建与目录检查通过，未启动服务。")
        return
    serve(workspace, port=args.port, modal_archive=archive)


if __name__ == "__main__":
    main()
