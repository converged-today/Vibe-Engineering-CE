"""AC-040/042 服务保留、重连、关闭互锁和日志轮换。只用临时工作区。"""

import asyncio
import json
import logging
import socket
import sqlite3
import subprocess
import sys
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor, wait
from contextlib import closing
from pathlib import Path
from threading import Event
from typing import Literal
from unittest.mock import Mock
from uuid import uuid4

import pytest
from starlette.responses import Response
from starlette.types import Message, Receive, Scope, Send
from vibe_engineering.api.desktop import (
    Gate,
    Launch,
    Supervisor,
    diagnostic_log,
    exchange,
    exclusive,
    private_directory,
    quit_idle,
)
from vibe_engineering.solver import mesh_plans
from vibe_engineering.solver.desktop_budget import DesktopBudget
from vibe_engineering.solver.scheduler import LocalScheduler, Resources, _Budget


def test_step_attempts_count_failures_and_only_inherited_unknowns(
    tmp_path: Path,
) -> None:
    launch = Launch(
        tmp_path,
        tmp_path / "web",
        8765,
        solver=tmp_path / "ccx",
        gmsh=tmp_path / "gmsh",
    )
    project = str(uuid4())

    def register(
        status: Literal["failed", "queued", "running", "canceled"],
    ) -> mesh_plans.Plan:
        plan_id = str(uuid4())
        spec = mesh_plans.Spec(
            plan_id=plan_id,
            project_id=project,
            catalog="C",
            system_id="S",
            node_id="part",
            revision=1,
            source_revision="V1",
            source_sha256="a" * 64,
            source_mesh_id="b" * 64,
            scope_sha256="c" * 64,
            targets=[
                mesh_plans.Requirement(
                    target="static", size_mm=1.0, order=1, fineness=1
                )
            ],
        )
        attempt = mesh_plans.Attempt(
            mesh_id=next(iter(spec.groups)),
            request_id=plan_id,
            checkpoint=1,
            status=status,
        )
        if status in ("running", "failed"):
            attempt.started_at = attempt.submitted_at
        if status in ("failed", "canceled"):
            attempt.finished_at = attempt.submitted_at
        plan = mesh_plans.Plan(spec=spec, attempts=[attempt])
        with mesh_plans.store(tmp_path, write=True) as db:
            mesh_plans.save(db, plan)
        return plan

    register("failed")
    register("canceled")
    register("queued")
    register("running")
    gate = Gate(Response(), None)
    supervisor = Supervisor(launch, gate, Mock())
    assert supervisor.inspect() == {"failed": 1, "unknown": 2}
    # 同一次服务新领取的准备任务由调度器计数，不重复计入待核实。
    register("queued")
    current = register("running")
    assert supervisor.inspect() == {"failed": 1, "unknown": 2}
    current.attempts[0].status = "failed"
    current.attempts[0].finished_at = current.attempts[0].submitted_at
    with mesh_plans.store(tmp_path, write=True) as db:
        mesh_plans.save(db, current)
    assert supervisor.inspect() == {"failed": 2, "unknown": 2}
    assert Supervisor(launch, gate, Mock()).inspect() == {"failed": 2, "unknown": 3}


def test_budget_release_waits_for_transient_lock_and_checks_ownership(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    path = tmp_path / "budget.sqlite3"
    mine, other = DesktopBudget(path), DesktopBudget(path)
    budget = _Budget(max_running=3, paused=False)
    for service, slot in ((mine, "first"), (mine, "second"), (other, "third")):
        assert service.claim(slot, Resources(), budget, None) == ""

    deleting = Event()
    original = mine._connect

    def connect(timeout: float = 0.25) -> sqlite3.Connection:
        db = original(timeout)
        db.set_trace_callback(
            lambda sql: deleting.set() if sql.startswith("DELETE") else None
        )
        return db

    monkeypatch.setattr(mine, "_connect", connect)
    with (
        ThreadPoolExecutor(max_workers=1) as pool,
        closing(sqlite3.connect(path)) as db,
    ):
        db.execute("BEGIN IMMEDIATE")
        try:
            result = pool.submit(mine.release, "first")
            assert deleting.wait(3)
            # 超过普通申请时的 250 ms，归还应继续等待而非放弃该名额。
            assert not wait([result], timeout=0.35).done
        finally:
            db.rollback()
        result.result(timeout=3)
        assert set(db.execute("SELECT owner,slot FROM active")) == {
            (mine.owner, "second"),
            (other.owner, "third"),
        }
        assert other.claim("first", Resources(), budget, None) == ""
        mine.release("first")
        assert set(db.execute("SELECT owner,slot FROM active")) == {
            (other.owner, "first"),
            (mine.owner, "second"),
            (other.owner, "third"),
        }


def test_gate_blocks_during_writes_and_queued_tasks() -> None:
    replies: list[int] = []

    async def send(message: Message) -> None:
        if message["type"] == "http.response.start":
            replies.append(message["status"])

    async def receive() -> Message:
        return {"type": "http.disconnect"}

    async def app(scope: Scope, receive: Receive, send: Send) -> None:
        if scope["method"] == "POST":
            assert not gate.close_if_idle()
        await Response()(scope, receive, send)

    queue = LocalScheduler(paused=True)
    gate = Gate(app, queue)

    def request(method: str) -> None:
        asyncio.run(gate({"type": "http", "method": method}, receive, send))

    try:
        request("POST")
        queue.submit(lambda: None, abandon=lambda: None)
        assert not gate.close_if_idle()
    finally:
        queue.shutdown(wait=True)
    assert gate.close_if_idle() and not gate.close_if_idle()
    request("PATCH")
    request("GET")
    assert replies == [200, 503, 200]


def test_diagnostic_log_is_bounded(tmp_path: Path) -> None:
    path = tmp_path / "host.log"
    with closing(diagnostic_log(path)) as stream:
        assert stream.maxBytes == 1024 * 1024 and stream.backupCount == 3
        stream.maxBytes = 60
        for n in range(8):
            stream.emit(
                logging.LogRecord("test", logging.ERROR, "", 1, str(n) * 40, (), None)
            )
    assert len(list(tmp_path.glob("host.log*"))) == 4
    assert (
        path.read_text().strip() == "7" * 40
        and (tmp_path / "host.log.3").read_text().strip() == "4" * 40
    )


mac = pytest.mark.skipif(sys.platform != "darwin", reason="macOS 桌面服务")


@mac
def test_desktop_lock_is_private_and_single_owner(tmp_path: Path) -> None:
    folder = private_directory(tmp_path.resolve() / "private")
    with (
        exclusive(folder / "window"),
        pytest.raises(BlockingIOError),
        exclusive(folder / "window"),
    ):
        pytest.fail("重复接管")
    folder.chmod(0o755)
    with pytest.raises(ValueError):
        private_directory(folder)


@mac
def test_reopen_without_restarting_and_reject_stale_control(tmp_path: Path) -> None:
    root = tmp_path.resolve()
    web = root / "web"
    web.mkdir()
    (web / "index.html").write_text("test")
    asset = web / "app.js"
    asset.write_text("1")
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    launch = Launch(root / "隔离 工程", web, port)
    signature = launch.signature()
    args = [
        sys.executable,
        "-I",
        "-B",
        "-m",
        "vibe_engineering.api.desktop",
        "--workspace",
        str(launch.workspace),
        "--web-dist",
        str(web),
        "--port",
        str(port),
    ]
    process = subprocess.Popen(args, stdin=subprocess.DEVNULL, start_new_session=True)
    try:
        deadline = time.monotonic() + 25
        while not launch.control.is_socket():
            assert process.poll() is None and time.monotonic() < deadline
            time.sleep(0.05)
        first = exchange(launch, signature)
        second = exchange(launch, signature)
        assert first == second and not first["configured"]
        lease = first["lease"]
        with pytest.raises(ValueError, match="身份"):
            exchange(launch, signature, "quit", "stale")
        asset.write_text("2")
        with pytest.raises(ValueError, match="身份"):
            exchange(launch, launch.signature())
        assert exchange(launch, signature, "status", lease) == first
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        url = f"http://127.0.0.1:{port}/api/personal/capabilities"
        with opener.open(url, timeout=4) as response:
            assert response.headers["X-VE-Workspace"] == launch.key
            assert not json.load(response)["features"]["scheduler"]["available"]
        with (
            exclusive(launch.control.with_suffix(".window")),
            pytest.raises(BlockingIOError),
        ):
            quit_idle(launch)
        with pytest.raises(ValueError, match="身份"):
            quit_idle(Launch(launch.workspace, web, port + 1))
        quit_idle(launch)
        assert process.wait(10) == 0 and not launch.control.exists()
    finally:
        if process.poll() is None:
            process.terminate()
            process.wait(10)
        for suffix in (".lock", ".log", ".window"):
            launch.control.with_suffix(suffix).unlink(missing_ok=True)
