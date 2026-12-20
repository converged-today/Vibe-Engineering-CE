"""本机服务入口。"""

import argparse
from pathlib import Path

import uvicorn

from .app import create_app


def serve(
    workspace: Path,
    *,
    port: int,
    modal_archive: Path | None = None,
    design_base: Path | None = None,
    web_dist: Path | None = None,
) -> None:
    uvicorn.run(
        create_app(
            workspace,
            modal_archive=modal_archive,
            design_base=design_base,
            web_dist=web_dist,
        ),
        host="127.0.0.1",
        port=port,
        proxy_headers=False,
        server_header=False,
    )


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Vibe Engineering CE · 前端盖合成工作区"
    )
    parser.add_argument("--workspace", type=Path, default=Path("workspace"))
    parser.add_argument(
        "--modal-archive",
        type=Path,
        metavar="DIR",
        help="只读的 R04、R05 模态对比包目录",
    )
    parser.add_argument(
        "--design-base",
        type=Path,
        help="启用公开端盖设计与复算，指定本机工具所在的 VibeCAE 根目录",
    )
    parser.add_argument("--web-dist", type=Path, help="指定已构建工作台的独立静态目录")
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    if not 0 < args.port <= 65535:
        parser.error("端口应为 1 到 65535。")
    if args.design_base and (
        args.modal_archive is None or args.workspace == Path("workspace")
    ):
        parser.error("本机设计模式需要 --modal-archive 及独立的 --workspace")
    if args.web_dist and not (args.web_dist / "index.html").is_file():
        parser.error("请指定包含 index.html 的工作台构建目录")
    if args.design_base or args.web_dist:
        serve(
            args.workspace,
            port=args.port,
            modal_archive=args.modal_archive,
            design_base=args.design_base,
            web_dist=args.web_dist,
        )
    else:
        serve(args.workspace, port=args.port, modal_archive=args.modal_archive)


if __name__ == "__main__":
    main()
