"""在本机启动公开端盖设计与分析工作台。只检查现有依赖，不安装或执行计算。"""

import argparse
import json
import sys
from pathlib import Path

from m3_doctor import doctor
from start_workbench import check_build, check_workspace

ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT.parent
OUT = BASE / "outputs" / "Vibe-Engineering-CE"
BUNDLE = OUT / "Design-Iteration"
CONDITIONS = OUT / "Fixed-Conditions"
ARCHIVE = OUT / "M0-20261219-Rztnykz9i-Rc5fj00ri-design"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument(
        "--conditions", action="store_true", help="双工况工作区，默认 8772"
    )
    modes.add_argument(
        "--merged", action="store_true", help="已合入演练副本，默认 8773"
    )
    parser.add_argument("--port", type=int)
    parser.add_argument("--workspace", type=Path)
    parser.add_argument("--frontend", type=Path, help="含 dist 的前端目录")
    parser.add_argument(
        "--check", action="store_true", help="只检查本机依赖、基线和构建"
    )
    args = parser.parse_args()
    double = args.conditions or args.merged
    if args.port is None:
        args.port = 8773 if args.merged else 8772 if double else 8771
    if args.workspace is None:
        args.workspace = (CONDITIONS if double else BUNDLE) / (
            "merged" if args.merged else "work"
        )
    if args.frontend is None:
        current = CONDITIONS / "frontend"
        args.frontend = (
            current
            if double or (current / "dist/index.html").is_file()
            else BUNDLE / "frontend"
        )
    if Path(sys.prefix).resolve() != (ROOT / ".venv").resolve():
        parser.error(r"请在 CE 根目录用 .\.venv\Scripts\python.exe 运行。")
    if not 1 <= args.port <= 65535:
        parser.error("端口应为 1 到 65535。")
    from vibe_engineering.api.modal import ModalArchive
    from vibe_engineering.api.server import serve

    try:
        workspace = args.workspace.resolve()
        frontend = args.frontend.resolve()
        check_workspace(workspace, ARCHIVE)
        if double and not all(
            (workspace / name).is_file()
            for name in ("PUBLIC-FIXTURE", "validation.json")
        ):
            raise ValueError("缺少双工况演练记录，请检查工作区路径。")
        if args.merged:
            from m4_review_report import report

            report(workspace, "P0001", 25)
            if (
                json.loads((workspace / "validation.json").read_bytes())["head"]
                == "R04"
            ):
                raise ValueError("指定工作区没有已合入的演练主线。")
        if not workspace.is_relative_to(BASE) or workspace.is_relative_to(frontend):
            raise ValueError("设计模式需在本机 VibeCAE 下指定独立工作区。")
        check_build(frontend)
        build = frontend / "dist"
        if (ROOT / "frontend/src").is_dir() and any(
            file.is_file()
            and file.stat().st_mtime_ns > (build / "index.html").stat().st_mtime_ns
            for file in (ROOT / "frontend/src").rglob("*")
        ):
            raise ValueError("工作台源码有更新，请先构建并指定对应前端目录。")
        health = doctor(BASE)
        if not health["ok"]:
            missing = "、".join(c["name"] for c in health["checks"] if not c["ok"])
            raise ValueError(
                f"需要检查 {missing}。请用 scripts/m3_doctor.py 查看详情。"
            )
        r04 = json.loads(ModalArchive(ARCHIVE).read(None))["r04"]
        print(f"本机环境与构建已核对，R04 基线运行 {r04['run_id']}。", flush=True)
    except (OSError, KeyError, ValueError) as exc:
        parser.error(str(exc))
    if args.check:
        return
    serve(
        workspace,
        port=args.port,
        modal_archive=ARCHIVE,
        design_base=BASE,
        web_dist=build,
    )


if __name__ == "__main__":
    main()
