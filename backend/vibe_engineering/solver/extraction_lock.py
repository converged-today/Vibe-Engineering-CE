"""重提取期间独占的本机文件。进程退出后系统释放锁，保留领取证据。"""

import os
import sys
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from hashlib import sha256
from pathlib import Path
from typing import BinaryIO

from . import r05


def _lock(stream: BinaryIO) -> None:
    try:
        if sys.platform == "win32":
            import msvcrt

            # 锁定证据末尾以外的一个字节，关闭句柄时自动释放。
            stream.seek(64)
            msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
            stream.seek(0)
        else:
            import fcntl

            fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError as exc:
        raise ValueError("读取器可能仍在工作，暂不能确认中断。") from exc


@contextmanager
def hold(root: Path, attempt: str, *, recover: bool) -> Iterator[BinaryIO]:
    r05.check_path(root, directory=True)
    path = root / (attempt + ".lock")
    try:
        if recover and r05.check_path(path).st_size != 64:
            raise ValueError
        stream = path.open("r+b" if recover else "x+b")
    except (ValueError, OSError) as exc:
        raise ValueError("无法核实本机提取凭据，请保留原票据。") from exc

    cleanup = False
    try:
        with stream:
            _lock(stream)
            info = os.fstat(stream.fileno())
            try:
                if not os.path.samestat(info, r05.check_path(path)):
                    raise ValueError("本机提取凭据已变化。")
            except OSError as exc:
                # 另一请求可能已补记并清理该凭据。
                raise ValueError("请刷新原票据核对提取记录。") from exc
            try:
                yield stream
                cleanup = True
            finally:
                # 竞争失败时只有空文件。已写入的领取证据须保留至登记成功。
                if not recover and stream.tell() == 0:
                    cleanup = True
    finally:
        if cleanup:
            with suppress(OSError):
                if os.path.samestat(info, r05.check_path(path)):
                    path.unlink()


def seal(stream: BinaryIO, previous: bytes, claim: bytes) -> None:
    digest = sha256(previous).digest()
    stream.write(digest + sha256(digest + claim).digest())
    stream.flush()
    os.fsync(stream.fileno())


def verify(stream: BinaryIO, claim: bytes) -> bytes:
    data = stream.read(65)
    if len(data) != 64 or data[32:] != sha256(data[:32] + claim).digest():
        raise ValueError("本机提取凭据与当前领取票据不一致。")
    return data[:32]
