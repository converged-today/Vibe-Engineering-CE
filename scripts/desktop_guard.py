"""保护源码桌面入口的共享依赖、工具解压和正在使用的前端构建。"""

import hashlib
import os
import stat
import sys
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path


def _directory() -> Path:
    if sys.platform == "win32":
        path = Path(os.environ["LOCALAPPDATA"]) / "Vibe Engineering CE" / "Locks"
        path.mkdir(parents=True, exist_ok=True)
        return path
    from vibe_engineering.api.desktop import private_directory

    root = Path("/private/tmp") if sys.platform == "darwin" else Path("/tmp").resolve()
    return private_directory(root / f"ve-ce-{os.getuid()}")


@contextmanager
def _lock(name: str, *, shared: bool = False) -> Iterator[int]:
    path = _directory() / name
    if path.is_symlink():
        raise ValueError("桌面启动锁不可用。")
    flags = os.O_CREAT | os.O_RDWR | getattr(os, "O_NOFOLLOW", 0)
    with os.fdopen(os.open(path, flags, 0o600), "r+b") as stream:
        fd = stream.fileno()
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise ValueError("桌面启动锁异常。")
        if sys.platform == "win32":
            import msvcrt

            # Windows 字节范围锁。运行实例各占一个位置，写入方需取得全段。
            slots = 256
            for offset in range(slots if shared else 1):
                os.lseek(fd, offset, os.SEEK_SET)
                try:
                    msvcrt.locking(fd, msvcrt.LK_NBLCK, 1 if shared else slots)
                except PermissionError:
                    continue
                break
            else:
                raise BlockingIOError
        else:
            import fcntl

            mode = fcntl.LOCK_SH if shared else fcntl.LOCK_EX
            fcntl.flock(fd, mode | fcntl.LOCK_NB)
        # 不显式解锁。Mac 独立服务会继承只读租约，最后一个进程关闭后才释放。
        yield fd


class WorkspaceInUse(ValueError):
    """旧桌面入口与 Tauri 不能同时接管工作区。"""


@contextmanager
def workspace_lock(workspace: Path) -> Iterator[None]:
    """同一用户只能为同一工程启动一个独立服务。兼容已有 Mac 入口。"""
    workspace = workspace.resolve()
    if sys.platform == "darwin":
        from vibe_engineering.api.desktop import Launch, exclusive

        lock = exclusive(Launch(workspace, Path(), 0).control.with_suffix(".lock"))
    else:
        key = hashlib.sha256(os.fsencode(os.path.normcase(workspace))).hexdigest()
        lock = _lock("workspace-" + key)
    acquired = False
    try:
        with lock:
            acquired = True
            yield
    except BlockingIOError as exc:
        if acquired:
            raise
        raise WorkspaceInUse(
            "此工作区已有桌面服务。请先从托盘或菜单栏打开原窗口，保存并退出后再重试。"
        ) from exc


@contextmanager
def preparing() -> Iterator[None]:
    """同时双击时等前一个初始化完成。不同源码目录也可能共用同一工具目录。"""
    until = time.monotonic() + 120
    waiting = False
    while True:
        acquired = False
        try:
            with _lock("desktop-setup"):
                acquired = True
                yield
                return
        except BlockingIOError as exc:
            if acquired:
                raise
            if not waiting:
                print("正在等待另一次启动完成准备…", flush=True)
                waiting = True
            if time.monotonic() >= until:
                raise ValueError("另一次启动仍在准备，请稍后重试。") from exc
            time.sleep(0.2)


@contextmanager
def distribution(web: Path, *, updating: bool = False) -> Iterator[int]:
    key = hashlib.sha256(os.fsencode(os.path.normcase(web.resolve()))).hexdigest()
    acquired = False
    try:
        with _lock("dist-" + key, shared=not updating) as fd:
            acquired = True
            yield fd
    except BlockingIOError as exc:
        if acquired:
            raise
        raise ValueError(
            "工作台仍在使用当前构建。请先保存并退出原工作台，再重新启动。"
            if updating
            else "工作台正在更新，请稍后重试。"
        ) from exc


def mac_active(workspace: Path) -> bool:
    """只用原工作区的互斥锁判断有无窗口或服务。重连仍须核对完整签名。"""
    from vibe_engineering.api.desktop import Launch, exclusive

    control = Launch(workspace.resolve(), Path(), 0).control
    for suffix in (".window", ".lock"):
        path = control.with_suffix(suffix)
        if path.exists():
            try:
                with exclusive(path):
                    pass
            except BlockingIOError:
                return True
    return False
