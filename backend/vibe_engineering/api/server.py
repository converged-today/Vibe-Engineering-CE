"""本机服务入口。"""

import argparse
from pathlib import Path

import uvicorn

from .app import create_app


def serve(
    workspace: Path,
    *,
    port: int,
    agent_home: Path | None = None,
    modal_archive: Path | None = None,
    design_base: Path | None = None,
    web_dist: Path | None = None,
    personal_kit: Path | None = None,
    solver: Path | None = None,
    deck: Path | None = None,
    gmsh: Path | None = None,
) -> None:
    uvicorn.run(
        create_app(
            workspace,
            agent_home=agent_home,
            modal_archive=modal_archive,
            design_base=design_base,
            web_dist=web_dist,
            personal_kit=personal_kit,
            solver=solver,
            deck=deck,
            gmsh=gmsh,
        ),
        host="127.0.0.1",
        port=port,
        proxy_headers=False,
        server_header=False,
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="Vibe Engineering · 开源个人版 V1")
    parser.add_argument("--workspace", type=Path, default=Path("workspace"))
    parser.add_argument(
        "--gmsh-env", type=Path, help="本机已核验的 Gmsh Python 环境根目录"
    )
    parser.add_argument("--ccx", type=Path, help="本机 CalculiX 2.24 可执行文件")
    parser.add_argument(
        "--modal-deck", type=Path, help="公开前端盖 R05 八孔模态冻结输入"
    )
    parser.add_argument(
        "--personal-kit",
        type=Path,
        help="V1 文档解压目录，提供 SolidCraft 编辑器及开发手册",
    )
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
    parser.add_argument(
        "--agent-home", type=Path, help="独立的本机插件、授权配置与工程记忆目录"
    )
    args = parser.parse_args()
    if args.gmsh_env and not args.gmsh_env.is_dir():
        parser.error("找不到 Gmsh 环境目录")
    if args.modal_deck and not args.ccx:
        parser.error("--modal-deck 需要 --ccx")
    if any(p and not p.is_file() for p in (args.ccx, args.modal_deck)):
        parser.error("找不到求解程序或冻结输入")
    if not 0 < args.port <= 65535:
        parser.error("端口应为 1 到 65535。")
    if args.design_base and (
        args.modal_archive is None or args.workspace == Path("workspace")
    ):
        parser.error("本机设计模式需要 --modal-archive 及独立的 --workspace")
    if args.web_dist and not (args.web_dist / "index.html").is_file():
        parser.error("请指定包含 index.html 的工作台构建目录")
    if args.personal_kit and not all(
        (args.personal_kit / name).is_file()
        for name in ("SolidCraft/embed.js", "02-开发文档.html")
    ):
        parser.error("请指定完整的 personal-v1 目录")
    if (
        args.agent_home
        or args.design_base
        or args.web_dist
        or args.personal_kit
        or args.ccx
        or args.gmsh_env
    ):
        serve(
            args.workspace,
            port=args.port,
            modal_archive=args.modal_archive,
            design_base=args.design_base,
            web_dist=args.web_dist,
            **({"agent_home": args.agent_home} if args.agent_home else {}),
            **({"personal_kit": args.personal_kit} if args.personal_kit else {}),
            **({"gmsh": args.gmsh_env} if args.gmsh_env else {}),
            **({"solver": args.ccx, "deck": args.modal_deck} if args.ccx else {}),
        )
    else:
        serve(args.workspace, port=args.port, modal_archive=args.modal_archive)


if __name__ == "__main__":
    main()
