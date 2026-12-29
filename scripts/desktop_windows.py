"""Windows 专用应用窗口，浏览器配置与日常浏览隔离，仅绑定本机地址。"""

import argparse
import asyncio
import hashlib
import os
import socket
from pathlib import Path
from typing import TYPE_CHECKING

import uvicorn
from vibe_engineering.api.app import create_app
from vibe_engineering.api.desktop import Gate

if TYPE_CHECKING:
    from desktop_launch import Tools


def edge() -> Path:
    for name in ("PROGRAMFILES(X86)", "PROGRAMFILES", "LOCALAPPDATA"):
        base = os.environ.get(name)
        if base and Path(base).is_absolute():
            exe = Path(base) / "Microsoft/Edge/Application/msedge.exe"
            if exe.is_file():
                return exe
    raise ValueError("未找到 Microsoft Edge。请安装后重试，或按 README 启动本机网页。")


async def workbench(args: argparse.Namespace, found: "Tools") -> None:
    browser = edge()
    key = hashlib.sha256(
        os.fsencode(os.path.normcase(args.workspace.resolve()))
    ).hexdigest()[:24]
    profile = Path(os.environ["LOCALAPPDATA"]) / "Vibe Engineering CE" / "Windows" / key
    profile.mkdir(parents=True, exist_ok=True)
    with socket.socket() as listener:
        if not hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            raise ValueError("当前系统不支持独占本地端口。")
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        try:
            listener.bind(("127.0.0.1", args.port))
        except OSError as exc:
            raise ValueError(
                "该端口已占用。请先检查已打开的工作台，或指定其他 --port。"
            ) from exc
        app = create_app(
            args.workspace,
            agent_home=args.agent_home,
            personal_kit=found.kit,
            solver=found.ccx,
            gmsh=found.gmsh,
            desktop=True,
            unavailable=found.unavailable,
        )
        gate = Gate(app, app.state.scheduler)
        server = uvicorn.Server(
            uvicorn.Config(
                gate,
                host="127.0.0.1",
                port=args.port,
                access_log=False,
                server_header=False,
                proxy_headers=False,
            )
        )
        task = asyncio.create_task(server.serve(sockets=[listener]))
        try:
            while not server.started:
                if task.done():
                    await task
                    raise ValueError("本机服务未就绪，请检查工具和工作区。")
                await asyncio.sleep(0.05)
            browser_process = await asyncio.create_subprocess_exec(
                str(browser),
                f"--user-data-dir={profile}",
                "--no-first-run",
                "--disable-background-mode",
                f"--app=http://127.0.0.1:{args.port}/",
            )
            print(
                "工作台已启动。使用期间请保留此服务窗口，关闭工作台后会等待活动作业完成。"
            )
            while browser_process.returncode is None and not task.done():
                await asyncio.sleep(0.5)
            while not task.done() and not gate.close_if_idle():
                await asyncio.sleep(0.5)
            if browser_process.returncode:
                raise ValueError("Edge 应用窗口异常退出，请检查浏览器和工作区。")
        finally:
            server.should_exit = True
            await task


def run(args: argparse.Namespace, found: "Tools") -> None:
    from desktop_guard import workspace_lock

    with workspace_lock(args.workspace):
        asyncio.run(workbench(args, found))
