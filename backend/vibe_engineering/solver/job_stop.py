"""只允许当前队列对自己仍在等待的原进程发出一次停止请求。"""

import ctypes
import signal
import subprocess
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path
from threading import Lock
from typing import Protocol

from .job_summary import JobStatus


class Ticket(Protocol):
    job_id: str
    ticket_id: str
    request_id: str
    input_sha256: str
    run_id: str | None
    pid: int | None
    status: JobStatus
    exit_code: int | None
    finished_at: str | None
    message: str
    stop_requested_at: str | None
    can_stop: bool

    def identity(self) -> bytes: ...


def _eligible(ticket: Ticket) -> bool:
    return (
        ticket.status == "running"
        and ticket.exit_code is None
        and not ticket.finished_at
        and not ticket.stop_requested_at
        and not getattr(ticket, "report_plan_sha256", None)
    )


@dataclass
class ManagedStart:
    controller: "Controller"
    ticket: Ticket
    folder: Path
    frozen: Path
    started: Callable[[int], None]
    persist: Callable[[], None]
    group: bool = False
    sent: bool = False

    def __call__(self, pid: int) -> None:
        self.started(pid)

    def was_stopped(self, code: int) -> bool:
        return self.sent and code == (0xC000013A if self.group else -signal.SIGTERM)

    def verify(self, actual: Path) -> None:
        from . import r05
        from .archive_files import read

        run = self.folder / "run"
        for path in (
            self.folder.parent,
            self.folder,
            run,
            self.frozen.parent,
            actual.parent.parent,
            actual.parent,
        ):
            r05.check_path(path, directory=True)
        if (
            self.folder.name != self.ticket.job_id
            or read(run / "started.json", 4096) != self.ticket.identity()
            or sha256(read(self.frozen, 8 * 1024**2)).hexdigest()
            != self.ticket.input_sha256
            or sha256(read(actual, 8 * 1024**2)).hexdigest()
            != getattr(self.ticket, "normalized_sha256", self.ticket.input_sha256)
        ):
            raise ValueError("原运行或冻结输入已变化。")


@dataclass
class _Active:
    start: ManagedStart
    process: subprocess.Popen[bytes]
    actual: Path

    def matches(self, ticket: Ticket) -> bool:
        return (
            _eligible(ticket)
            and ticket.identity() == self.start.ticket.identity()
            and self.process.pid == ticket.pid
            and self.process.pid > 0
            and self.process.poll() is None
        )

    def request(self) -> None:
        ticket = self.start.ticket
        if ticket.stop_requested_at:
            return
        self.start.verify(self.actual)
        message = ticket.message
        ticket.stop_requested_at = datetime.now(UTC).isoformat()
        ticket.message = "已登记停止请求，等待本次求解进程退出。"
        try:
            self.start.persist()
        except Exception:
            ticket.stop_requested_at = None
            ticket.message = message
            raise
        # 登记期间求解可能已完成。由等待线程核对真实退出码和输出。
        if self.process.poll() is not None:
            return
        try:
            if sys.platform == "win32":
                if (
                    not self.start.group
                    or not ctypes.windll.kernel32.GenerateConsoleCtrlEvent(
                        signal.CTRL_BREAK_EVENT, self.process.pid
                    )
                ):
                    raise OSError
            else:
                self.process.send_signal(signal.SIGTERM)
        except OSError:
            ticket.message = "停止请求未能送达，仍在等待原进程退出。"
            self.start.persist()
        else:
            # Popen.send_signal 可能在内部复查时发现进程已退出，随后直接返回。
            self.start.sent = self.process.returncode is None


class Controller:
    def __init__(self) -> None:
        self._lock = Lock()
        self._active: dict[str, _Active] = {}

    def describe(self, ticket: Ticket) -> None:
        with self._lock:
            active = self._active.get(ticket.run_id or "")
            ticket.can_stop = (
                active is not None
                and active.matches(ticket)
                and not active.start.ticket.stop_requested_at
            )

    def request(self, ticket: Ticket) -> None:
        with self._lock:
            if ticket.stop_requested_at:
                return
            active = self._active.get(ticket.run_id or "")
            if active is None or not active.matches(ticket):
                raise ValueError("当前服务没有可停止的原运行。")
            active.request()

    def wait(self, active: _Active, timeout: float | None) -> int:
        process = active.process
        with self._lock:
            active.start(process.pid)
            key = active.start.ticket.run_id
            if not key or key in self._active:
                raise ValueError
            self._active[key] = active
        begin = time.monotonic()
        # 回收与发送信号互斥，避免在检查和投递之间回收进程并复用其编号。
        try:
            while True:
                with self._lock:
                    if process.poll() is not None:
                        break
                    if timeout is not None and time.monotonic() - begin >= timeout:
                        del self._active[key]
                        raise subprocess.TimeoutExpired(process.args, timeout)
                time.sleep(0.05)
        finally:
            with self._lock:
                self._active.pop(key, None)
        return process.wait(timeout=timeout)


def creation_flags(started: Callable[[int], None]) -> int:
    if sys.platform == "win32" and isinstance(started, ManagedStart):
        if (
            not getattr(started.ticket, "report_plan_sha256", None)
            and ctypes.windll.kernel32.GetConsoleCP()
        ):
            started.group = True
            return subprocess.CREATE_NEW_PROCESS_GROUP
    return getattr(subprocess, "CREATE_NO_WINDOW", 0)


def wait(
    process: subprocess.Popen[bytes],
    started: Callable[[int], None],
    actual: Path,
    timeout: float | None = None,
) -> int:
    if (
        isinstance(started, ManagedStart)
        and not getattr(started.ticket, "report_plan_sha256", None)
        and (sys.platform != "win32" or started.group)
        and hasattr(process, "send_signal")
    ):
        return started.controller.wait(_Active(started, process, actual), timeout)
    started(process.pid)
    return process.wait() if timeout is None else process.wait(timeout=timeout)
