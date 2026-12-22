"""当前队列持有的原进程可查阅运行日志。独立作业可登记一次停止请求。"""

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
from typing import TYPE_CHECKING, Literal, Protocol
from uuid import uuid4

from pydantic import BaseModel, Field

from .job_summary import JobStatus
from .job_usage import Monitor

if TYPE_CHECKING:
    from .job_live_log import LiveLog, LivePage

# 用户申请停止后的等待期，独立于执行器原有的最长运行时间保护。
STOP_GRACE_SECONDS = 10
type StopState = Literal["waiting", "timeout", "unsupported", "requested"]


class ForceFields(BaseModel):
    force_requested_at: str | None = Field(default=None, exclude_if=lambda v: v is None)
    # 以下两项仅在详情读取时按活句柄生成，不能从历史票据恢复控制权。
    stop_state: StopState | None = Field(default=None, exclude_if=lambda v: v is None)
    force_token: str | None = Field(default=None, exclude_if=lambda v: v is None)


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
    force_requested_at: str | None
    stop_state: StopState | None
    force_token: str | None
    can_stop: bool
    can_read_live_log: bool

    def identity(self) -> bytes: ...


def _running(ticket: Ticket) -> bool:
    return (
        ticket.status == "running"
        and ticket.exit_code is None
        and not ticket.finished_at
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
    forced: bool = False
    log: "LiveLog | None" = None

    def accepts_log(self, digest: str) -> bool:
        return self.log is None or self.log.matches_archive(digest)

    def __call__(self, pid: int) -> None:
        self.started(pid)

    def was_stopped(self, code: int) -> bool:
        if sys.platform != "win32" and self.forced and code == -signal.SIGKILL:
            return True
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
    sent_at: float | None = None
    force_token: str | None = None

    def matches(self, ticket: Ticket) -> bool:
        return (
            _running(ticket)
            and ticket.identity() == self.start.ticket.identity()
            and self.process.pid == ticket.pid
            and self.process.pid > 0
            and self.process.poll() is None
        )

    def stoppable(self, ticket: Ticket) -> bool:
        return (
            self.matches(ticket)
            and not getattr(self.start.ticket, "report_plan_sha256", None)
            and not self.start.ticket.stop_requested_at
            and (sys.platform != "win32" or self.start.group)
            and hasattr(self.process, "send_signal")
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
            if self.start.sent:
                self.sent_at = time.monotonic()

    def force_state(self, ticket: Ticket) -> StopState:
        original = self.start.ticket
        # POSIX 由等待线程独占子进程回收，与投递共用同一锁。改写 SIGCHLD 的
        # 宿主可能提前回收子进程，Windows 退出码也不能据此区分失败和终止。
        if (
            sys.platform == "win32"
            or not hasattr(signal, "SIGCHLD")
            or signal.getsignal(signal.SIGCHLD) != signal.SIG_DFL
            or not self.start.sent
            or self.sent_at is None
            or not ticket.stop_requested_at
            or original.stop_requested_at != ticket.stop_requested_at
            or getattr(original, "report_plan_sha256", None)
            or not callable(getattr(self.process, "kill", None))
            or not self.matches(ticket)
        ):
            return "unsupported"
        if original.force_requested_at or ticket.force_requested_at:
            return "requested"
        if time.monotonic() - self.sent_at < STOP_GRACE_SECONDS:
            return "waiting"
        return "timeout"

    def force(self, ticket: Ticket, token: str) -> None:
        original = self.start.ticket
        if (
            sys.platform == "win32"
            or not self.force_token
            or self.force_token != token
            or ticket.stop_requested_at != original.stop_requested_at
        ):
            raise ValueError
        if original.force_requested_at and ticket.identity() == original.identity():
            return
        if self.force_state(ticket) != "timeout":
            raise ValueError
        self.start.verify(self.actual)
        message = original.message
        original.force_requested_at = datetime.now(UTC).isoformat()
        original.message = "已登记强制终止请求，等待原进程退出。"
        try:
            self.start.persist()
        except Exception:
            original.force_requested_at = None
            original.message = message
            raise
        # 在登记与发信号之间也可能正常结束。只有原进程实际以 SIGKILL
        # 退出且本次投递成功时，等待线程才能据此登记用户取消。
        if not self.matches(ticket):
            return
        try:
            self.start.verify(self.actual)
            if signal.getsignal(signal.SIGCHLD) != signal.SIG_DFL or not self.matches(
                ticket
            ):
                raise ValueError
            self.process.kill()
            self.start.forced = self.process.returncode is None
        except (OSError, ValueError):
            original.message = "强制终止未能送达，仍在等待原进程退出。"
            self.start.persist()


class Controller:
    def __init__(self) -> None:
        self._lock = Lock()
        self._active: dict[str, _Active] = {}

    def describe(self, ticket: Ticket) -> None:
        with self._lock:
            active = self._active.get(ticket.run_id or "")
            ticket.stop_state = None
            ticket.force_token = None
            if ticket.stop_requested_at and _running(ticket):
                ticket.stop_state = (
                    active.force_state(ticket) if active else "unsupported"
                )
                if active and ticket.stop_state == "timeout":
                    active.force_token = active.force_token or "force-" + uuid4().hex
                    ticket.force_token = active.force_token
            ticket.can_stop = active is not None and active.stoppable(ticket)
            ticket.can_read_live_log = (
                active is not None
                and active.start.log is not None
                and active.matches(ticket)
            )

    def live_page(self, ticket: Ticket, run_id: str, number: int | None) -> "LivePage":
        with self._lock:
            active = self._active.get(run_id)
            if not active or not active.start.log or not active.matches(ticket):
                raise ValueError
        # 读取和统计大日志期间不占用队列控制锁，返回前复核进程仍归本次运行。
        active.start.verify(active.actual)
        page = active.start.log.page(ticket, run_id, number)
        with self._lock:
            if self._active.get(run_id) is not active or not active.matches(ticket):
                raise ValueError
        return page

    def request(self, ticket: Ticket) -> None:
        with self._lock:
            if ticket.stop_requested_at:
                return
            active = self._active.get(ticket.run_id or "")
            if (
                active
                and active.start.ticket.stop_requested_at
                and active.start.ticket.identity() == ticket.identity()
            ):
                return
            if active is None or not active.stoppable(ticket):
                raise ValueError("当前服务没有可停止的原运行。")
            active.request()

    def force(self, ticket: Ticket, token: str) -> None:
        with self._lock:
            active = self._active.get(ticket.run_id or "")
            if not active:
                raise ValueError
            active.force(ticket, token)

    def wait(self, active: _Active, timeout: float | None) -> int:
        process = active.process
        with self._lock:
            active.start(process.pid)
            key = active.start.ticket.run_id
            if not key or key in self._active:
                raise ValueError
            self._active[key] = active
        begin = time.monotonic()
        monitor = Monitor()
        # 回收与发送信号互斥，避免在检查和投递之间回收进程并复用其编号。
        try:
            while True:
                with self._lock:
                    if process.poll() is not None:
                        break
                    if timeout is not None and time.monotonic() - begin >= timeout:
                        del self._active[key]
                        raise subprocess.TimeoutExpired(process.args, timeout)
                    monitor.check(process)
                time.sleep(0.05)
        finally:
            monitor.clear()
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
    log_fd: int,
    timeout: float | None = None,
) -> int:
    if isinstance(started, ManagedStart) and hasattr(process, "poll"):
        from .job_live_log import LiveLog

        try:
            started.log = LiveLog(actual, log_fd)
        except OSError:
            started.log = None
        return started.controller.wait(_Active(started, process, actual), timeout)
    started(process.pid)
    return process.wait() if timeout is None else process.wait(timeout=timeout)
