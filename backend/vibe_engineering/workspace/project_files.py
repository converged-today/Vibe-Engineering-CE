"""第 08 章的同卷暂存和内容寻址文件。写入者由工程数据库的保留锁串行化。"""

import os
import re
import sqlite3
import stat
import sys
from collections.abc import Iterator
from contextlib import closing, contextmanager
from hashlib import sha256
from pathlib import Path
from typing import Literal

MAX_BODY_BYTES = 1024 * 1024
# 每次传输仍限制为 1 MiB。保存点可以包含多次按系统提交的内容。
MAX_CHECKPOINT_BYTES = 16 * MAX_BODY_BYTES

if sys.platform == "win32":
    import ctypes
    from ctypes import wintypes

    _move_file = ctypes.WinDLL("kernel32", use_last_error=True).MoveFileExW
    _move_file.argtypes = (wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD)
    _move_file.restype = wintypes.BOOL
    _MOVEFILE_WRITE_THROUGH = 0x8


def entry(
    path: Path, *, directory: bool = False, rollback_journal: bool = False
) -> os.stat_result | None:
    """只允许逐级检查过的本机目录和无其他链接的普通文件。"""
    try:
        info = path.lstat()
        # macOS 上并发提交删除 SQLite 回滚日志时，lstat 偶尔仍返回已解除链接的文件。
        # 仅对这个瞬态复查一次。替换后的条目仍须完整通过下方检查。
        if rollback_journal and stat.S_ISREG(info.st_mode) and info.st_nlink == 0:
            info = path.lstat()
    except FileNotFoundError:
        return None
    if (
        (getattr(info, "st_file_attributes", 0) or 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
        or (directory and not stat.S_ISDIR(info.st_mode))
        or (not directory and (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1))
    ):
        raise OSError("工程路径异常")
    return info


@contextmanager
def transaction(
    path: Path, *, mode: Literal["ro", "rw", "rwc", "query"] = "ro"
) -> Iterator[sqlite3.Connection]:
    # 仅在私有初始化目录允许 SQLite 建库。已有入口决不能重建空库。
    for suffix in ("", "-wal", "-shm"):
        entry(path.with_name(path.name + suffix))
    journal = entry(path.with_name(path.name + "-journal"), rollback_journal=True)
    # 未提交的脏页可能已写入主库。仅在存在回滚日志时允许 SQLite 自动恢复，
    # 工程查询仍禁止写 SQL。旧版源库始终以 mode=ro 打开。
    access = mode
    if mode == "query":
        access = "rw" if journal else "ro"
    # SQLite 会把 file://%3F/ 的问号当成主机名。保留本地扩展盘符前缀，
    # 将它编码到空主机后的路径中，以便在未启用全局长路径时仍能打开日志。
    local = str(path)
    if sys.platform == "win32" and re.match(r"^\\\\\?\\[A-Za-z]:\\", local):
        uri = "file:////%3F/" + Path(local[4:]).as_uri().removeprefix("file:///")
    else:
        uri = path.as_uri()
    with closing(sqlite3.connect(f"{uri}?mode={access}", uri=True)) as db, db:
        db.execute("PRAGMA trusted_schema=OFF")
        if mode in {"ro", "query"}:
            db.execute("PRAGMA query_only=ON")
            db.execute("BEGIN")
        else:
            db.execute("PRAGMA synchronous=FULL")
            db.execute("BEGIN IMMEDIATE")
        yield db


def sync_directory(path: Path) -> None:
    if sys.platform != "win32":
        fd = os.open(path, os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


def publish_path(source: Path, target: Path) -> None:
    """同卷改名。Windows 请求写穿，其他平台由调用方同步目录。"""
    if sys.platform == "win32":
        # 不允许跨卷复制和覆盖已有目标。
        if not _move_file(str(source), str(target), _MOVEFILE_WRITE_THROUGH):
            raise ctypes.WinError(ctypes.get_last_error())
    else:
        source.rename(target)


def write_file(path: Path, body: bytes) -> str:
    digest = sha256()
    with path.open("xb") as stream:
        for offset in range(0, len(body), 65536):
            block = body[offset : offset + 65536]
            if stream.write(block) != len(block):
                raise OSError("工程文件未写完")
            digest.update(block)
        stream.flush()
        os.fsync(stream.fileno())
    return digest.hexdigest()


def _verify(path: Path, fingerprint: str, size: int) -> bytes:
    info = entry(path)
    if info is None or not 0 < size <= MAX_CHECKPOINT_BYTES or info.st_size != size:
        raise OSError("工程对象缺失或长度不符")
    content = path.read_bytes()
    if sha256(content).hexdigest() != fingerprint:
        raise OSError("工程对象指纹不符")
    return content


class ProjectFiles:
    def __init__(self, data: Path) -> None:
        self.data = data
        self.database = data / "project.sqlite"
        # 绝对路径加上完整指纹后可能超过 Windows 的 MAX_PATH。
        if sys.platform == "win32" and not data.drive.startswith("\\\\"):
            data = Path("\\\\?\\" + str(data))
        self.staging = data / "staging"
        self.objects = data / "objects" / "sha256"

    def check(self) -> None:
        if entry(self.data, directory=True) is None:
            raise OSError("工程目录缺失")
        # 暂存目录丢失不影响读取。对象目录丢失时仍须逐条报告受损保存点。
        for folder in (self.staging, self.objects.parent, self.objects):
            entry(folder, directory=True)

    def location(self, fingerprint: str) -> Path:
        if not re.fullmatch("[0-9a-f]{64}", fingerprint):
            raise OSError("工程指纹无效")
        bucket = self.objects / fingerprint[:2]
        entry(bucket, directory=True)
        return bucket / fingerprint[2:]

    def read(self, fingerprint: str, size: int) -> bytes:
        return _verify(self.location(fingerprint), fingerprint, size)

    def publish(self, body: bytes) -> str:
        fingerprint = sha256(body).hexdigest()
        target = self.location(fingerprint)
        if entry(target) is not None:
            # 也覆盖上次已发布、尚未登记就退出的情况。不能覆盖同名坏对象。
            _verify(target, fingerprint, len(body))
            sync_directory(target.parent)
            return fingerprint

        # 仅在持有写锁、当前保存点已通过校验后补建，GET 不修复现场。
        for folder in (self.staging, self.objects.parent, self.objects):
            if entry(folder, directory=True) is None:
                folder.mkdir()
                sync_directory(folder.parent)
        staged = self.staging / f"session-{fingerprint}.part"
        if entry(staged) is not None:
            # 仅在重试相同内容且取得写锁后回收该次中断的片段。
            staged.unlink()
        if write_file(staged, body) != fingerprint:
            raise OSError("暂存写入不完整")
        _verify(staged, fingerprint, len(body))
        target.parent.mkdir(exist_ok=True)
        sync_directory(self.objects)
        publish_path(staged, target)
        sync_directory(target.parent)
        sync_directory(self.staging)
        _verify(target, fingerprint, len(body))
        return fingerprint

    def pending(self, referenced: set[str]) -> dict[str, int]:
        """只读统计延迟回收项，不将文件发现当作提交记录，也不在 GET 清理。"""
        staged = 0
        if entry(self.staging, directory=True) is not None:
            staged = sum(
                1
                for path in self.staging.iterdir()
                if re.fullmatch(r"session-[0-9a-f]{64}\.part", path.name)
            )
        unused = 0
        if entry(self.objects, directory=True) is None:
            return {"staged": staged, "unreferenced": unused}
        for folder in self.objects.iterdir():
            if not re.fullmatch("[0-9a-f]{2}", folder.name):
                continue
            if entry(folder, directory=True) is not None:
                unused += sum(
                    1
                    for path in folder.iterdir()
                    if re.fullmatch("[0-9a-f]{62}", path.name)
                    and folder.name + path.name not in referenced
                )
        return {"staged": staged, "unreferenced": unused}
