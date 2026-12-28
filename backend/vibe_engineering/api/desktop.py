"""macOS 菜单栏与独立本机服务。桌面控制仅走同一用户的私有 Unix 套接字。"""

import argparse
import asyncio
import contextlib
import hashlib
import json
import logging
import os
import socket
import sqlite3
import stat
import subprocess
import sys
import time
from collections.abc import Iterator
from dataclasses import dataclass
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import uvicorn
from starlette.types import ASGIApp, Receive, Scope, Send

from vibe_engineering.solver.desktop_budget import DesktopBudget
from vibe_engineering.solver.job_catalog import registrations
from vibe_engineering.solver.scheduler import LocalScheduler

from .app import create_app

type Data = dict[str, Any]


def private_directory(path: Path) -> Path:
    path.mkdir(mode=0o700, exist_ok=True)
    entry = path.lstat()
    if (
        not stat.S_ISDIR(entry.st_mode)
        or entry.st_uid != os.getuid()
        or entry.st_mode & 0o077
        or path.resolve() != path
    ):
        raise ValueError("桌面控制目录必须属于当前用户且仅本人可读写。")
    return path


@contextlib.contextmanager
def exclusive(path: Path) -> Iterator[int]:
    import fcntl

    with os.fdopen(
        os.open(path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600), "r+b"
    ) as f:
        info = os.fstat(f.fileno())
        if (
            info.st_uid != os.getuid()
            or info.st_nlink != 1
            or not stat.S_ISREG(info.st_mode)
        ):
            raise ValueError("桌面锁文件异常。")
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield f.fileno()


@dataclass(frozen=True)
class Launch:
    workspace: Path
    dist: Path
    port: int
    solver: Path | None = None
    gmsh: Path | None = None
    deck: Path | None = None
    kit: Path | None = None
    agent_home: Path | None = None
    guided: bool = False
    unavailable: tuple[str, ...] = ()

    @property
    def directory(self) -> Path:
        return private_directory(Path("/private/tmp") / f"ve-ce-{os.getuid()}")

    @property
    def key(self) -> str:
        return hashlib.sha256(os.fsencode(self.workspace)).hexdigest()

    @property
    def control(self) -> Path:
        return self.directory / (self.key[:40] + ".sock")

    def signature(self) -> str:
        # 依工作区、解释器、启动配置、构建与工具摘要重连，跨版拒绝接管。
        files = sorted(self.dist.rglob("*"))
        files.extend(sorted(Path(__file__).resolve().parents[1].rglob("*.py")))
        files.extend(p for p in (self.solver, self.deck) if p is not None)
        if self.gmsh:
            files.append(self.gmsh / "pyvenv.cfg")
        if self.kit:
            files.append(self.kit / "SolidCraft/embed.js")
        h = hashlib.sha256(repr((self, sys.executable, sys.version)).encode())
        for path in files:
            h.update(os.fsencode(path))
            h.update(b"\0")
            if path.is_file():
                with path.open("rb") as stream:
                    h.update(hashlib.file_digest(stream, "sha256").digest())
            else:
                h.update(b"missing")
        return h.hexdigest()


class Gate:
    """所有检查都在 uvicorn 的事件循环执行，退出核对后拒绝新写入。"""

    def __init__(self, app: ASGIApp, scheduler: LocalScheduler | None):
        self.app = app
        self.scheduler = scheduler
        self.closing = False
        self.writes = 0

    def close_if_idle(self) -> bool:
        if self.writes or self.closing:
            return False
        if self.scheduler:
            state = self.scheduler.state()
            if state.queued or state.running:
                return False
        self.closing = True
        return True

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope["method"] in ("GET", "HEAD", "OPTIONS"):
            return await self.app(scope, receive, send)
        if self.closing:
            from starlette.responses import Response

            return await Response(status_code=503)(scope, receive, send)
        self.writes += 1
        try:
            await self.app(scope, receive, send)
        finally:
            self.writes -= 1


class Supervisor:
    def __init__(self, launch: Launch, gate: Gate, server: uvicorn.Server):
        self.gate, self.server = gate, server
        self.workspace = launch.workspace if launch.gmsh and launch.solver else None
        self.existing: set[str] = set()
        self.unreadable = False
        if self.workspace:
            try:
                self.existing = {
                    key
                    for key, status in self.mesh_attempts()
                    if status in {"running", "queued"}
                }
            except (OSError, ValueError, sqlite3.Error):
                self.unreadable = True
        self.target = (launch.key, launch.port)
        self.signature = launch.signature()
        self.lease = uuid4().hex
        self.read = (
            registrations(
                launch.workspace,
                launch.solver,
                deck=launch.deck,
                mesh=launch.gmsh is not None,
            )
            if launch.solver
            else None
        )
        self.checked = 0.0
        self.counts: dict[str, int] = {}

    def mesh_attempts(self) -> Iterator[tuple[str, str]]:
        from vibe_engineering.solver import mesh_plans

        if self.workspace and mesh_plans.folder(self.workspace).exists():
            with mesh_plans.store(self.workspace) as db:
                for plan in mesh_plans.plans(db):
                    for attempt in plan.attempts:
                        yield attempt.ticket_id, attempt.status

    def inspect(self) -> dict[str, int]:
        counts = {"failed": 0, "unknown": 0}
        if self.read:
            for job in self.read():
                status = job.ticket["status"]
                if status in ("failed", "incomplete"):
                    counts["failed"] += 1
                elif status == "unknown":
                    counts["unknown"] += 1
        for key, status in self.mesh_attempts():
            if status == "failed":
                counts["failed"] += 1
            elif status in {"running", "queued"} and (
                key in self.existing or self.unreadable
            ):
                counts["unknown"] += 1
        return counts

    async def command(self, msg: Data) -> Data:
        op = msg.get("op")
        # 重建后旧签名不可用于连接新窗口。仅允许本机显式退出已失去窗口的空闲服务。
        if op == "identify" and (msg.get("workspace"), msg.get("port")) == self.target:
            return {
                "workspace": self.target[0],
                "port": self.target[1],
                "signature": self.signature,
                "lease": self.lease,
            }
        if msg.get("signature") != self.signature or (
            op != "attach" and msg.get("lease") != self.lease
        ):
            return {"error": "工作区、工具或服务身份已变化，请用原配置核对。"}
        if op == "quit":
            if not self.gate.close_if_idle():
                return {"error": "仍有排队、运行或正在写入的任务，请先逐项核对。"}
            self.server.should_exit = True
            return {"closed": True}
        if (
            op not in {"attach", "status"}
            or not self.server.started
            or self.server.should_exit
        ):
            return {"error": "服务暂不可用。"}
        if time.monotonic() >= self.checked:
            try:
                self.counts = await asyncio.to_thread(self.inspect)
            except (OSError, ValueError, LookupError, TypeError, sqlite3.Error):
                self.counts = {"failed": -1, "unknown": -1}
            self.checked = time.monotonic() + 5
        state = self.gate.scheduler.state() if self.gate.scheduler else None
        return {
            "lease": self.lease,
            "signature": self.signature,
            "running": state.running if state else 0,
            "queued": state.queued if state else 0,
            "paused": state.paused if state else False,
            "pressure": bool(
                state and state.measurements and state.measurements.pressure
            ),
            "configured": state is not None,
            "writing": self.gate.writes,
            **self.counts,
        }

    async def connect(
        self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ) -> None:
        try:
            raw = await asyncio.wait_for(reader.readline(), timeout=3)
            msg = json.loads(raw)
            if isinstance(msg, dict):
                result = await self.command(msg)
                writer.write(json.dumps(result).encode() + b"\n")
                await writer.drain()
        except (ValueError, OSError, TimeoutError, RecursionError):
            pass
        finally:
            writer.close()


def exchange(
    launch: Launch, signature: str, op: str = "attach", lease: str = ""
) -> Data:
    with socket.socket(socket.AF_UNIX) as client:
        client.settimeout(8)
        client.connect(str(launch.control))
        msg: Data = {"op": op, "signature": signature, "lease": lease}
        if op == "identify":
            msg.update(workspace=launch.key, port=launch.port)
        client.sendall(json.dumps(msg).encode() + b"\n")
        with client.makefile("rb") as stream:
            response = json.loads(stream.readline(4096))
    if not isinstance(response, dict) or not response:
        raise ValueError("服务回执异常。")
    if "error" in response:
        raise ValueError(response["error"])
    if op == "identify":
        if (
            (response.get("workspace"), response.get("port"))
            != (launch.key, launch.port)
            or not response.get("lease")
            or not response.get("signature")
        ):
            raise ValueError("旧服务的工作区或端口不匹配。")
        return response
    if op != "quit" and (
        response.get("signature") != signature
        or not response.get("lease")
        or (lease and response["lease"] != lease)
    ):
        raise ValueError("本机服务已更换，不能继续原会话。")
    return response


def quit_idle(launch: Launch) -> None:
    # 锁必须贯穿两次往返，防止新窗口在核对后接入。
    with exclusive(launch.control.with_suffix(".window")):
        original = exchange(launch, "", "identify")
        if exchange(launch, original["signature"], "quit", original["lease"]) != {
            "closed": True
        }:
            raise ValueError("未能确认旧服务退出。")


def desktop_budget(directory: Path) -> DesktopBudget:
    # 服务异常离线后不能靠 PID 或超时归还预算。系统重启才保证原进程已经退出。
    boot = UUID(
        subprocess.check_output(
            ["/usr/sbin/sysctl", "-n", "kern.bootsessionuuid"], text=True, timeout=3
        ).strip()
    )
    return DesktopBudget(directory / f"budget-{boot.hex}.sqlite3")


async def run(launch: Launch) -> None:
    control = launch.control
    with exclusive(control.with_suffix(".lock")):
        if control.is_socket():
            control.unlink()
        app = create_app(
            launch.workspace,
            web_dist=launch.dist,
            solver=launch.solver,
            gmsh=launch.gmsh,
            deck=launch.deck,
            personal_kit=launch.kit,
            agent_home=launch.agent_home,
            desktop=launch.guided,
            unavailable=launch.unavailable,
        )
        if app.state.scheduler is not None:
            app.state.scheduler.share_desktop_budget(desktop_budget(launch.directory))
        gate = Gate(app, app.state.scheduler)
        server = uvicorn.Server(
            uvicorn.Config(
                gate,
                host="127.0.0.1",
                port=launch.port,
                access_log=False,
                server_header=False,
                proxy_headers=False,
                log_config=None,
            )
        )
        supervisor = Supervisor(launch, gate, server)
        http = asyncio.create_task(server.serve())
        try:
            while not server.started and not http.done():
                await asyncio.sleep(0.05)
            if not http.done():
                async with await asyncio.start_unix_server(
                    supervisor.connect, path=control, limit=1024
                ):
                    await http
            else:
                await http
        finally:
            server.should_exit = True
            control.unlink(missing_ok=True)


def arguments() -> Launch:
    parser = argparse.ArgumentParser(
        description="Vibe Engineering CE · Mac 菜单栏工作台"
    )
    parser.add_argument("--workspace", required=True, type=Path)
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument(
        "--web-dist",
        type=Path,
        default=Path(__file__).resolve().parents[3] / "frontend/dist",
    )
    parser.add_argument("--ccx", type=Path)
    parser.add_argument("--gmsh-env", type=Path)
    parser.add_argument("--modal-deck", type=Path)
    parser.add_argument("--personal-kit", type=Path)
    parser.add_argument("--agent-home", type=Path)
    parser.add_argument("--guided", action="store_true")
    parser.add_argument("--unavailable", action="append", choices=["kit", "gmsh", "ccx"])
    a = parser.parse_args()
    if not 0 < a.port < 65536 or not (a.web_dist / "index.html").is_file():
        parser.error("请先构建前端，并指定有效的本机端口。")
    if a.modal_deck and not a.ccx:
        parser.error("--modal-deck 需要 --ccx")
    if a.personal_kit and not all(
        (a.personal_kit / name).is_file()
        for name in ("SolidCraft/embed.js", "02-开发文档.html")
    ):
        parser.error("请指定完整的 personal-v1 目录。")
    return Launch(
        a.workspace.resolve(),
        a.web_dist.resolve(),
        a.port,
        a.ccx and a.ccx.resolve(),
        a.gmsh_env and a.gmsh_env.resolve(),
        a.modal_deck and a.modal_deck.resolve(),
        a.personal_kit and a.personal_kit.resolve(),
        a.agent_home and a.agent_home.resolve(),
        a.guided,
        tuple(a.unavailable or ()),
    )


def diagnostic_log(path: Path) -> RotatingFileHandler:
    if path.is_symlink() or (
        path.exists() and (not path.is_file() or path.stat().st_nlink != 1)
    ):
        raise ValueError("桌面日志不可用。")
    return RotatingFileHandler(
        path, maxBytes=1024 * 1024, backupCount=3, encoding="utf-8"
    )


if __name__ == "__main__":
    os.umask(0o077)
    config = arguments()
    logging.basicConfig(
        level=logging.WARNING,
        handlers=[diagnostic_log(config.control.with_suffix(".log"))],
    )
    asyncio.run(run(config))
