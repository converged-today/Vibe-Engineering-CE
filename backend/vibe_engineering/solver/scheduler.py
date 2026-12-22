"""工作区内按预算领取已登记任务。预算是申请量，不代表系统实测占用。"""

import logging
import math
import shutil
import tempfile
from collections import deque
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from functools import partial
from pathlib import Path
from threading import Lock, Timer, current_thread
from typing import Literal, NamedTuple
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field

from .desktop_budget import DesktopBudget
from .job_usage import Measurements, Reading, Tracker, observe

MAX_RUNNING = 8
MAX_CPU_THREADS = 1024
MAX_MEMORY_MIB = 1048576
MAX_RESERVE_DISK_MIB = 1048576
_MAX_BYPASSES = 2
type DispatchKey = tuple[Path, str, bytes]


class Resources(BaseModel):
    model_config = ConfigDict(frozen=True, strict=True, extra="forbid")
    cpu_threads: int = Field(default=1, ge=1)
    memory_mib: int = Field(default=2048, ge=1)
    disk_mib: int = Field(default=0, ge=0)
    uses_temp: bool = False


_DEFAULT_RESOURCES = Resources()


class PendingJob(BaseModel):
    model_config = ConfigDict(frozen=True, strict=True)
    job_id: str = Field(pattern=r"^job-[0-9a-f]{32}$")
    ticket_id: str = Field(pattern=r"^ticket-[0-9a-f]{32}$")
    cpu_threads: int
    memory_mib: int
    disk_mib: int
    reason: str = ""

    @classmethod
    def describe(
        cls, key: DispatchKey, need: Resources, reason: str = ""
    ) -> "PendingJob":
        return cls(
            job_id=key[0].name,
            ticket_id=key[1],
            cpu_threads=need.cpu_threads,
            memory_mib=need.memory_mib,
            disk_mib=need.disk_mib,
            reason=reason,
        )


class _Budget(BaseModel):
    model_config = ConfigDict(frozen=True, strict=True)
    max_running: int = Field(ge=1, le=MAX_RUNNING)
    paused: bool
    cpu_threads: int = Field(default=8, ge=1, le=MAX_CPU_THREADS)
    memory_mib: int = Field(default=16384, ge=1, le=MAX_MEMORY_MIB)
    reserve_disk_mib: int = Field(default=0, ge=0, le=MAX_RESERVE_DISK_MIB)


class StaleSettings(ValueError):
    pass


class SchedulerState(_Budget):
    revision: str = Field(exclude=True, default="")
    measurements: Measurements | None = Field(
        default=None, exclude_if=lambda v: v is None
    )
    running: int
    queued: int
    used_cpu_threads: int = 0
    used_memory_mib: int = 0
    pending: list[PendingJob] = Field(default_factory=list)


@dataclass(eq=False, slots=True)
class _Task:
    execute: Callable[[], None]
    abandon: Callable[[], None]
    key: DispatchKey | None
    resources: Resources
    bypasses: int = 0
    slot: str = field(default_factory=lambda: uuid4().hex)
    waiting: str = ""


class _Decision(NamedTuple):
    reason: str = ""
    temporary: bool = False
    retry_disk: bool = False
    free_mib: int | None = None


def _disk_free_mib(folder: Path) -> int:
    return shutil.disk_usage(folder).free // (1024 * 1024)


class LocalScheduler:
    """降低预算与暂停只影响尚未领取的任务。等待任务不占执行线程。"""

    def __init__(
        self,
        max_running: int = 1,
        paused: bool = False,
        *,
        cpu_threads: int = 8,
        memory_mib: int = 16384,
        reserve_disk_mib: int = 0,
        disk_free_mib: Callable[[Path], int] | None = None,
        disk_recheck_seconds: float = 2.0,
        desktop: DesktopBudget | None = None,
    ):
        self._budget = _Budget(
            max_running=max_running,
            paused=paused,
            cpu_threads=cpu_threads,
            memory_mib=memory_mib,
            reserve_disk_mib=reserve_disk_mib,
        )
        if not math.isfinite(disk_recheck_seconds) or disk_recheck_seconds <= 0:
            raise ValueError("磁盘复查间隔必须为正数。")
        self._desktop = desktop
        self._probe = disk_free_mib or _disk_free_mib
        self._recheck = disk_recheck_seconds
        self._timer: Timer | None = None
        self._lock = Lock()
        self._pending: deque[_Task] = deque()
        self._running: set[_Task] = set()
        self._workers = 0
        self._revision = uuid4().hex
        self._usage = Tracker()
        self._closed = False
        self._pool = ThreadPoolExecutor(
            max_workers=MAX_RUNNING, thread_name_prefix="ve-job"
        )

    def _decision(self, task: _Task) -> _Decision:
        budget, need = self._budget, task.resources
        limits = []
        if need.cpu_threads > budget.cpu_threads:
            limits.append(f"至少需要 {need.cpu_threads} 个线程")
        if need.memory_mib > budget.memory_mib:
            limits.append(f"至少需要 {need.memory_mib} MiB 内存")
        if limits:
            return _Decision("超过上限，" + "，".join(limits) + "。请调整实算调度。")
        if budget.paused:
            return _Decision("已暂停派发。")
        # 每次领取前重新探测。保守地扣除工作区内已领取任务的全部磁盘申请量。
        available = None
        if task.key is not None and (
            self._desktop or need.disk_mib or budget.reserve_disk_mib or need.uses_temp
        ):
            try:
                paths = [task.key[0]]
                if need.uses_temp:
                    paths.append(Path(tempfile.gettempdir()))
                free = [self._probe(path) for path in paths]
                if any(type(value) is not int or value < 0 for value in free):
                    raise ValueError
                available = min(free)
            except Exception:  # noqa: BLE001
                # 探测器的异常可能包含本机路径，不能透传到 API。
                return _Decision("无法核实工作盘可用空间，等待复查。", retry_disk=True)
            required = need.disk_mib + budget.reserve_disk_mib
            occupied = sum(t.resources.disk_mib for t in self._running)
            short = required + occupied - available
            if short > 0:
                return _Decision(
                    f"工作盘空间不足，尚缺 {short} MiB。",
                    temporary=available >= required,
                    retry_disk=True,
                )
        cpu = (
            sum(t.resources.cpu_threads for t in self._running)
            + need.cpu_threads
            - budget.cpu_threads
        )
        memory = (
            sum(t.resources.memory_mib for t in self._running)
            + need.memory_mib
            - budget.memory_mib
        )
        if cpu > 0 or memory > 0:
            shortage = []
            if cpu > 0:
                shortage.append(f"尚缺 {cpu} 个线程")
            if memory > 0:
                shortage.append(f"尚缺 {memory} MiB 内存")
            return _Decision("，".join(shortage) + "。", temporary=True)
        if len(self._running) >= budget.max_running:
            return _Decision("已达到同时运行数上限。")
        return _Decision(free_mib=available)

    def _decisions(self) -> Iterator[tuple[_Task, _Decision]]:
        # 只有后面的任务实际获得资源才算一次跳过。查询和定时复查均不改变顺序。
        reserved = False
        for task in self._pending:
            decision = self._decision(task)
            if reserved and not decision.reason:
                decision = _Decision("已为等待较久的作业保留资源。")
            yield task, decision
            if decision.temporary and task.bypasses >= _MAX_BYPASSES:
                reserved = True

    def _state(self) -> SchedulerState:
        pending = [
            PendingJob.describe(t.key, t.resources, decision.reason or t.waiting)
            for t, decision in self._decisions()
            if t.key is not None
        ]
        return SchedulerState(
            **self._budget.model_dump(),
            revision=self._revision,
            measurements=self._usage.state(),
            running=len(self._running),
            queued=len(self._pending),
            pending=pending,
            used_cpu_threads=sum(t.resources.cpu_threads for t in self._running),
            used_memory_mib=sum(t.resources.memory_mib for t in self._running),
        )

    def share_desktop_budget(self, budget: DesktopBudget) -> None:
        with self._lock:
            if self._running or self._pending or self._desktop:
                raise RuntimeError("只允许在服务启动时接入共享调度。")
            self._desktop = budget

    def state(self) -> SchedulerState:
        with self._lock:
            return self._state()

    def configure(
        self,
        *,
        max_running: int | None = None,
        paused: bool | None = None,
        cpu_threads: int | None = None,
        memory_mib: int | None = None,
        reserve_disk_mib: int | None = None,
        expected: str | None = None,
    ) -> SchedulerState:
        with self._lock:
            if self._closed:
                raise RuntimeError("调度器已关闭。")
            self._check(expected)
            prior = self._budget
            proposed = _Budget(
                max_running=prior.max_running if max_running is None else max_running,
                paused=prior.paused if paused is None else paused,
                cpu_threads=prior.cpu_threads if cpu_threads is None else cpu_threads,
                memory_mib=prior.memory_mib if memory_mib is None else memory_mib,
                reserve_disk_mib=prior.reserve_disk_mib
                if reserve_disk_mib is None
                else reserve_disk_mib,
            )
            if proposed != prior:
                if self._desktop and self._running:
                    try:
                        self._desktop.update(
                            proposed, proposed.paused and self._usage.pressure
                        )
                    except ValueError as exc:
                        raise StaleSettings(str(exc)) from exc
                self._budget = proposed
                self._revision = uuid4().hex
                self._usage.since = None
                if not self._budget.paused:
                    self._usage.pressure = False
                self._dispatch()
            return self._state()

    def _check(self, expected: str | None) -> None:
        if expected is not None and expected != self._revision:
            raise StaleSettings("调度设置或队列顺序已变化，请重新核对。")

    def _record(self, task: _Task, reading: Reading | None) -> None:
        with self._lock:
            if (
                self._usage.record(task, reading, self._budget.memory_mib)
                and not self._budget.paused
            ):
                self._budget = self._budget.model_copy(update={"paused": True})
                self._usage.pressure = True
                if self._desktop:
                    try:
                        self._desktop.update(self._budget, True)
                    except ValueError:
                        logging.getLogger(__name__).warning(
                            "暂停派发，无法同步桌面服务内存告警。"
                        )
                self._revision = uuid4().hex
                self._dispatch()
                logging.getLogger(__name__).warning(
                    "受管进程常驻内存持续超过预算，已暂停新派发。"
                )

    def submit(
        self,
        execute: Callable[[], None],
        *,
        abandon: Callable[[], None],
        key: DispatchKey | None = None,
        resources: Resources = _DEFAULT_RESOURCES,
    ) -> None:
        if not isinstance(resources, Resources):
            raise TypeError("缺少作业资源申请。")
        if key is None and (resources.disk_mib or resources.uses_temp):
            raise ValueError("磁盘预算需要作业目录。")
        if key is not None:
            PendingJob.describe(key, resources)
        with self._lock:
            if self._closed:
                raise RuntimeError("调度器已关闭。")
            self._pending.append(_Task(execute, abandon, key, resources))
            try:
                self._dispatch()
            except RuntimeError:
                self._pending.pop()
                raise

    def prioritize(
        self,
        *,
        job_id: str,
        ticket_id: str,
        action: Literal["top", "up"],
        expected: str | None = None,
    ) -> SchedulerState:
        with self._lock:
            self._check(expected)
            if action not in ("top", "up"):
                raise ValueError("只支持置顶或上移。")
            for index, task in enumerate(self._pending):
                if task.key and task.key[0].name == job_id and task.key[1] == ticket_id:
                    if index:
                        del self._pending[index]
                        self._pending.insert(0 if action == "top" else index - 1, task)
                    self._revision = uuid4().hex
                    self._dispatch()
                    return self._state()
            raise ValueError("未找到匹配的等待票据，作业可能已领取。")

    def withdraw_batch(self, keys: set[DispatchKey]) -> bool:
        """只撤销仍完整排在当前调度器里的指定一组任务。领取和撤销不能交错。"""
        with self._lock:
            selected = [t for t in self._pending if t.key in keys]
            if (
                not keys
                or len(selected) != len(keys)
                or {t.key for t in selected} != keys
            ):
                return False
            self._pending = deque(t for t in self._pending if t.key not in keys)
            self._dispatch()
            return True

    def withdraw(self, key: DispatchKey) -> Literal["withdrawn", "claimed", "unknown"]:
        """与领取共用一把锁。仅调用方可将撤销写回已锁定的原票据。"""
        with self._lock:
            if any(t.key and t.key[:2] == key[:2] for t in self._running):
                return "claimed"
            for index, task in enumerate(self._pending):
                if task.key == key:
                    del self._pending[index]
                    self._dispatch()
                    return "withdrawn"
            return "unknown"

    def _retry_disk(self) -> None:
        with self._lock:
            if self._timer is current_thread():
                self._timer = None
                self._dispatch()

    def _dispatch(self) -> None:
        if self._closed or self._budget.paused or not self._pending:
            if self._timer:
                self._timer.cancel()
                self._timer = None
            return
        target = min(self._budget.max_running, len(self._running) + len(self._pending))
        while self._workers < target:
            self._pool.submit(self._consume)
            self._workers += 1

    def _claim(self) -> _Task | None:
        if self._budget.paused or len(self._running) >= self._budget.max_running:
            return None
        skipped = []
        for task, decision in self._decisions():
            task.waiting = ""
            if not decision.reason and self._desktop:
                task.waiting = self._desktop.claim(
                    task.slot, task.resources, self._budget, decision.free_mib
                )
                if task.waiting:
                    decision = _Decision(task.waiting, temporary=True, retry_disk=True)
            if decision.retry_disk and not self._timer:
                self._timer = Timer(self._recheck, self._retry_disk)
                self._timer.daemon = True
                self._timer.start()
            if decision.temporary:
                skipped.append(task)
            if not decision.reason:
                self._pending.remove(task)
                self._running.add(task)
                for prior in skipped:
                    prior.bypasses += 1
                return task
        return None

    def _consume(self) -> None:
        while True:
            with self._lock:
                task = self._claim()
                if task is None:
                    self._workers -= 1
                    return
            try:
                with observe(partial(self._record, task)):
                    task.execute()
            except Exception:
                task.abandon()
                logging.getLogger(__name__).exception("本机作业执行异常，未重复派发。")
            finally:
                with self._lock:
                    if self._desktop:
                        self._desktop.release(task.slot)
                    self._running.remove(task)
                    self._usage.samples.pop(task, None)
                    # 释放大任务可能同时满足多个小任务的预算。
                    self._dispatch()

    def shutdown(self, wait: bool = False) -> None:
        with self._lock:
            self._closed = True
            self._budget = self._budget.model_copy(update={"paused": True})
            pending, self._pending = self._pending, deque()
            self._dispatch()
        # 提交时先持有队列锁。离开调度锁后才能回到各队列释放执行标记。
        for task in pending:
            task.abandon()
        self._pool.shutdown(wait=wait)
