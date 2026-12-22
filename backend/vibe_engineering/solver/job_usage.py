"""只对当前执行线程持有且尚未回收的原始子进程采样。"""

import ctypes
import subprocess
import sys
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from functools import cache
from time import monotonic

from pydantic import BaseModel, ConfigDict

_POPEN = subprocess.Popen
type Reading = tuple[int, int]  # 常驻字节数和线程总数
type Receiver = Callable[[Reading | None], None]
_receiver = ContextVar[Receiver | None]("task_usage", default=None)


class Measurements(BaseModel):
    model_config = ConfigDict(frozen=True, strict=True)
    sampled: int
    rss_mib: int | None
    threads: int | None
    peak_rss_mib: int
    pressure: bool


@contextmanager
def observe(callback: Receiver) -> Iterator[None]:
    token = _receiver.set(callback)
    try:
        yield
    finally:
        _receiver.reset(token)


class _TaskInfo(ctypes.Structure):
    # Darwin sys/proc_info.h  PROC_PIDTASKINFO
    _fields_ = [
        ("virtual", ctypes.c_uint64),
        ("resident", ctypes.c_uint64),
        ("times", ctypes.c_uint64 * 4),
        ("counters", ctypes.c_int32 * 9),
        ("threads", ctypes.c_int32),
        ("running", ctypes.c_int32),
        ("priority", ctypes.c_int32),
    ]


@cache
def _pidinfo() -> Callable[..., int]:
    read = ctypes.CDLL("/usr/lib/libproc.dylib").proc_pidinfo
    read.argtypes = [
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_uint64,
        ctypes.c_void_p,
        ctypes.c_int,
    ]
    read.restype = ctypes.c_int
    return read


def _sample(process: subprocess.Popen[bytes]) -> Reading | None:
    if sys.platform != "darwin" or type(process) is not _POPEN:
        return None
    try:
        data = _TaskInfo()
        size = ctypes.sizeof(data)
        if (
            _pidinfo()(process.pid, 4, 0, ctypes.byref(data), size) == size
            and data.resident
            and data.threads > 0
        ):
            return data.resident, data.threads
    except (OSError, AttributeError, ctypes.ArgumentError):
        pass
    return None


class Monitor:
    def __init__(self) -> None:
        self.callback = _receiver.get() if sys.platform == "darwin" else None
        self.at = 0.0

    def check(self, process: subprocess.Popen[bytes]) -> None:
        if self.callback and monotonic() >= self.at:
            self.at = monotonic() + 1
            self.callback(_sample(process))

    def clear(self) -> None:
        if self.callback:
            self.callback(None)


class Tracker:
    """同一秒只计一次超量，取样断档或回落后重新计时。由调度锁保护。"""

    def __init__(self) -> None:
        self.samples: dict[object, tuple[float, Reading]] = {}
        self.peak = 0
        self.last = 0.0
        self.since: float | None = None
        self.pressure = False

    def _sum(self, now: float) -> tuple[int, int, int]:
        fresh = [r for at, r in self.samples.values() if now - at < 2]
        return len(fresh), sum(r[0] for r in fresh), sum(r[1] for r in fresh)

    def record(self, task: object, value: Reading | None, memory_mib: int) -> bool:
        now = monotonic()
        if value:
            self.samples[task] = (now, value)
        else:
            self.samples.pop(task, None)
        _, rss, _ = self._sum(now)
        self.peak = max(rss, self.peak)
        if rss <= memory_mib * 2**20:
            self.since = None
            return False
        if self.since is None or now - self.last >= 2:
            self.since = now
        self.last = now
        return now - self.since >= 2

    def state(self) -> Measurements | None:
        if not self.peak:
            return None
        count, rss, threads = self._sum(monotonic())
        return Measurements(
            sampled=count,
            rss_mib=(rss + 1048575) // 1048576 if count else None,
            threads=threads if count else None,
            peak_rss_mib=(self.peak + 1048575) // 1048576,
            pressure=self.pressure,
        )
