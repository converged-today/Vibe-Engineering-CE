"""由服务持有 Windows 作业句柄，虚拟环境启动器与真正的 Python 进程可能不同。"""

import ctypes
import os
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from uuid import uuid4

MEMORY_BYTES = 1024**3
_JOB_OBJECT_EXTENDED_LIMIT_INFORMATION = 9
_JOB_OBJECT_LIMIT_ACTIVE_PROCESS = 0x8
_JOB_OBJECT_LIMIT_PROCESS_MEMORY = 0x100
_JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x2000
_JOB_OBJECT_ASSIGN_PROCESS = 1


class _Limits(ctypes.Structure):
    # JOBOBJECT_EXTENDED_LIMIT_INFORMATION，含 BasicLimitInformation 和 IO_COUNTERS。
    _fields_ = [
        ("time_limits", ctypes.c_int64 * 2),
        ("flags", ctypes.c_uint32),
        ("working_set", ctypes.c_size_t * 2),
        ("processes", ctypes.c_uint32),
        ("affinity", ctypes.c_size_t),
        ("priority", ctypes.c_uint32),
        ("scheduling", ctypes.c_uint32),
        ("counters", ctypes.c_uint64 * 6),
        ("memory", ctypes.c_size_t),
        ("job_and_peak_limits", ctypes.c_size_t * 3),
    ]


@contextmanager
def worker_job() -> Iterator[str]:
    if sys.platform != "win32":
        raise OSError("该版本仅支持已核验的 Windows Gmsh 环境。")
    name = "Local\\VE-Step-" + uuid4().hex
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateJobObjectW.restype = ctypes.c_void_p
    handle = ctypes.c_void_p(kernel.CreateJobObjectW(None, name))
    if not handle:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        limits = _Limits()
        limits.flags = (
            _JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
            | _JOB_OBJECT_LIMIT_ACTIVE_PROCESS
            | _JOB_OBJECT_LIMIT_PROCESS_MEMORY
        )
        limits.processes = 1
        limits.memory = MEMORY_BYTES
        if not kernel.SetInformationJobObject(
            handle,
            _JOB_OBJECT_EXTENDED_LIMIT_INFORMATION,
            ctypes.byref(limits),
            ctypes.sizeof(limits),
        ):
            raise ctypes.WinError(ctypes.get_last_error())
        yield name
    finally:
        kernel.CloseHandle(handle)


def restrict_worker() -> None:
    if sys.platform != "win32":
        raise OSError("该版本仅支持已核验的 Windows Gmsh 环境。")
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenJobObjectW.restype = ctypes.c_void_p
    handle = ctypes.c_void_p(
        kernel.OpenJobObjectW(
            _JOB_OBJECT_ASSIGN_PROCESS, False, os.environ["VE_STEP_JOB"]
        )
    )
    if not handle:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        if not kernel.AssignProcessToJobObject(handle, ctypes.c_void_p(-1)):
            raise ctypes.WinError(ctypes.get_last_error())
    finally:
        # 仅服务端保留句柄。超时、取消或服务退出时一并终止真正的工作进程。
        kernel.CloseHandle(handle)
