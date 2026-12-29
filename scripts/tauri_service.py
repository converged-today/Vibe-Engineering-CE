"""第 05、09 章。Tauri 启动的本机服务，私有管道仅供状态查询与空闲退出。"""

import argparse
import asyncio
import json
import os
import socket
import sqlite3
import sys
import threading
from concurrent.futures import CancelledError
from pathlib import Path
from typing import Any, BinaryIO

if __name__ == "__main__":
    # -I 启动时只从随应用发布的目录加载工程代码，绝不搜索当前工作区。
    runtime = Path(__file__).resolve().parents[1]
    sys.path[:0] = [str(runtime / "backend"), str(runtime / "scripts")]

import uvicorn
from desktop_guard import WorkspaceInUse, distribution, workspace_lock
from desktop_launch import tools
from vibe_engineering.api.app import create_app
from vibe_engineering.api.desktop import Gate, Launch, Supervisor, desktop_budget

type Data = dict[str, Any]


class StartupError(Exception):
    """只返回不含本机路径、服务凭据的引导提示。"""


def arguments(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(allow_abbrev=False)
    parser.add_argument("--workspace", required=True, type=Path)
    parser.add_argument("--web-dist", required=True, type=Path)
    parser.add_argument("--port", type=int, default=0)
    parser.add_argument("--tools", type=Path)
    parser.add_argument("--agent-home", type=Path)
    parser.add_argument(
        "--personal-kit", type=Path, default=os.getenv("VE_PERSONAL_KIT")
    )
    parser.add_argument("--ccx", type=Path, default=os.getenv("VE_V1_CCX"))
    parser.add_argument(
        "--gmsh-env", dest="gmsh", type=Path, default=os.getenv("VE_V1_GMSH")
    )
    args = parser.parse_args(argv)
    for key, value in vars(args).items():
        if isinstance(value, Path):
            setattr(args, key, value.expanduser().absolute())
    args.workspace = args.workspace.resolve()
    args.web_dist = args.web_dist.resolve()
    if not 0 <= args.port < 65536:
        raise StartupError("端口值无效，请使用自动分配或指定 1 至 65535。")
    if not (args.web_dist / "index.html").is_file():
        raise StartupError("找不到工作台界面，请检查安装是否完整。")
    if args.workspace.is_relative_to(args.web_dist):
        raise StartupError("工作区须在应用网页目录以外。")
    if args.agent_home and any(
        args.agent_home.resolve().is_relative_to(p)
        for p in (args.workspace, args.web_dist)
    ):
        raise StartupError("助手目录须独立于工作区和应用网页目录。")
    args.check = False
    user_tools = args.workspace.parent / "tools"
    if not args.tools and user_tools.is_dir():
        args.tools = user_tools
    return args


def respond(stream: BinaryIO, data: Data) -> None:
    stream.write(json.dumps(data, ensure_ascii=False).encode("utf-8") + b"\n")
    stream.flush()


def receive(loop: asyncio.AbstractEventLoop, inbox: asyncio.Queue[bytes]) -> None:
    # Windows stdin 管道不能用 add_reader。独立文件句柄避免关闭服务时
    # 有线程仍在持有解释器的标准输入锁。一次只预取一条消息。
    with os.fdopen(os.dup(sys.stdin.fileno()), "rb") as reader:
        while True:
            try:
                line = reader.readline(1025)
            except OSError:
                line = b""
            if not line.endswith(b"\n") or len(line) > 1024:
                line = b""
            try:
                asyncio.run_coroutine_threadsafe(inbox.put(line), loop).result()
            except (RuntimeError, CancelledError):
                return
            if not line:
                return


async def command(supervisor: Supervisor, raw: bytes) -> Data:
    # 仅允许单个 op，禁止附加命令、路径、凭据或重复键。
    try:
        request = json.loads(raw.decode("utf-8"), object_pairs_hook=list)
    except (ValueError, RecursionError):
        request = None
    if request not in ([("op", "status")], [("op", "quit")]):
        return {"error": "仅支持查询状态和请求退出。"}
    reply = await supervisor.command(
        {
            "op": request[0][1],
            "signature": supervisor.signature,
            "lease": supervisor.lease,
        }
    )
    if "error" in reply or reply.get("closed"):
        return reply
    status = {
        key: reply[key]
        for key in (
            "configured",
            "running",
            "queued",
            "writing",
            "paused",
            "pressure",
            "failed",
            "unknown",
        )
    }
    status["active"] = bool(status["running"] or status["queued"] or status["writing"])
    return status


async def control(supervisor: Supervisor, output: BinaryIO) -> None:
    queue: asyncio.Queue[bytes] = asyncio.Queue(1)
    threading.Thread(
        target=receive, args=(asyncio.get_running_loop(), queue), daemon=True
    ).start()
    try:
        respond(output, {"ready": True, "port": supervisor.target[1]})
        while line := await queue.get():
            result = await command(supervisor, line)
            respond(output, result)
            if result.get("closed"):
                return
    except OSError:
        pass
    # 宿主意外关闭或管道断开时，继续完成已提交的任务，不终止执行器。
    while not supervisor.server.should_exit:
        if supervisor.gate.close_if_idle():
            supervisor.server.should_exit = True
            return
        await asyncio.sleep(0.25)


async def serve(launch: Launch, listener: socket.socket, output: BinaryIO) -> None:
    app = create_app(
        launch.workspace,
        web_dist=launch.dist,
        solver=launch.solver,
        gmsh=launch.gmsh,
        personal_kit=launch.kit,
        agent_home=launch.agent_home,
        desktop=True,
        unavailable=launch.unavailable,
    )
    scheduler = app.state.scheduler
    if scheduler is not None and sys.platform == "darwin":
        scheduler.share_desktop_budget(desktop_budget(launch.directory))
    gate = Gate(app, scheduler)
    server = uvicorn.Server(
        uvicorn.Config(
            gate,
            host="127.0.0.1",
            port=launch.port,
            access_log=False,
            proxy_headers=False,
            server_header=False,
            log_config=None,
        )
    )
    supervisor = Supervisor(launch, gate, server)
    http = asyncio.create_task(server.serve(sockets=[listener]))
    while not server.started:
        if http.done():
            await http
            raise StartupError("本机服务未就绪，请检查安装与工作区。")
        await asyncio.sleep(0.02)
    pipe = asyncio.create_task(control(supervisor, output))
    try:
        await asyncio.wait((pipe, http), return_when=asyncio.FIRST_COMPLETED)
        if pipe.done():
            await pipe
        else:
            pipe.cancel()
    finally:
        server.should_exit = True
        await http


def run(args: argparse.Namespace, output: BinaryIO) -> None:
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
    with (
        workspace_lock(args.workspace),
        distribution(args.web_dist),
        socket.socket() as sock,
    ):
        if os.name == "nt":
            if not hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
                raise StartupError("当前系统不支持独占本机端口。")
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        try:
            sock.bind(("127.0.0.1", args.port))
        except OSError as exc:
            raise StartupError(
                "无法绑定本机端口。请检查端口占用或使用自动分配。"
            ) from exc
        found = tools(args)
        launch = Launch(
            args.workspace,
            args.web_dist,
            sock.getsockname()[1],
            solver=found.ccx,
            gmsh=found.gmsh,
            kit=found.kit,
            agent_home=args.agent_home,
            guided=True,
            unavailable=found.unavailable,
        )
        asyncio.run(serve(launch, sock, output))


def main(output: BinaryIO) -> int:
    try:
        run(arguments(sys.argv[1:]), output)
        return 0
    except (StartupError, WorkspaceInUse) as exc:
        message = str(exc)
    except ValueError:
        message = "请检查工作区、工具配置和应用文件是否完整。"
    except SystemExit:
        message = "桌面启动参数无效。"
    except (OSError, sqlite3.Error, RuntimeError, ImportError, KeyError):
        message = "本机服务未启动，请检查安装文件和数据目录权限。"
    respond(output, {"error": message})
    return 1


if __name__ == "__main__":
    os.umask(0o077)
    # 保留私有管道副本，将所有普通输出（包含工具探测和第三方库）转到 stderr。
    with os.fdopen(os.dup(sys.stdout.fileno()), "wb") as protocol:
        os.dup2(sys.stderr.fileno(), sys.stdout.fileno())
        raise SystemExit(main(protocol))
