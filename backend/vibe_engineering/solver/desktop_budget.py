"""同一登录用户的桌面服务按任务占用本机预算。没有依据时不回收其他服务的名额。"""

import logging
import os
import sqlite3
from contextlib import closing
from pathlib import Path
from typing import TYPE_CHECKING
from uuid import uuid4

if TYPE_CHECKING:
    from .scheduler import Resources, _Budget


class DesktopBudget:
    """表里只有随机凭据与资源数量，不持有工程标识、命令、路径或进程号。"""

    def __init__(self, file: Path):
        self.file = file
        self.owner = uuid4().hex
        if file.is_symlink() or (
            file.exists() and (not file.is_file() or file.stat().st_nlink != 1)
        ):
            raise ValueError("本机调度目录异常。")
        with closing(sqlite3.connect(file, timeout=2)) as db:
            db.execute("""CREATE TABLE IF NOT EXISTS active (
                owner TEXT NOT NULL, slot TEXT PRIMARY KEY,
                threads INTEGER NOT NULL, memory INTEGER NOT NULL, disk INTEGER NOT NULL,
                max_running INTEGER NOT NULL, max_threads INTEGER NOT NULL,
                max_memory INTEGER NOT NULL, reserve INTEGER NOT NULL,
                pressure INTEGER NOT NULL
            ) STRICT""")
        self.identity = file.stat()

    def _connect(self, timeout: float = 0.25) -> sqlite3.Connection:
        if (
            not os.path.samestat(self.file.lstat(), self.identity)
            or self.file.is_symlink()
        ):
            raise ValueError
        return sqlite3.connect(
            self.file.as_uri() + "?mode=rw", uri=True, timeout=timeout
        )

    @staticmethod
    def _limits(b: "_Budget", pressure: bool) -> tuple[int, ...]:
        return (
            b.max_running,
            b.cpu_threads,
            b.memory_mib,
            b.reserve_disk_mib,
            int(pressure),
        )

    def claim(
        self, slot: str, need: "Resources", b: "_Budget", free: int | None
    ) -> str:
        try:
            with closing(self._connect()) as db, db:
                db.execute("BEGIN IMMEDIATE")
                records = db.execute(
                    """SELECT threads,memory,disk,max_running,max_threads,max_memory,reserve,pressure FROM active"""
                ).fetchall()
                if any(r[7] for r in records):
                    return "其他桌面作业内存超量，等待核对。"
                if len(records) >= min([b.max_running, *(r[3] for r in records)]):
                    return "同机桌面服务已达到同时运行上限。"
                cpu = (
                    need.cpu_threads
                    + sum(r[0] for r in records)
                    - min([b.cpu_threads, *(r[4] for r in records)])
                )
                memory = (
                    need.memory_mib
                    + sum(r[1] for r in records)
                    - min([b.memory_mib, *(r[5] for r in records)])
                )
                if cpu > 0:
                    return f"同机桌面服务尚缺 {cpu} 个线程。"
                if memory > 0:
                    return f"同机桌面服务尚缺 {memory} MiB 内存。"
                reserve = max([b.reserve_disk_mib, *(r[6] for r in records)])
                required = reserve + sum(r[2] for r in records) + need.disk_mib
                if required and (free is None or free < required):
                    return "同机桌面服务预留的工作盘空间不足。"
                db.execute(
                    "INSERT INTO active VALUES (?,?,?,?,?,?,?,?,?,?)",
                    (
                        self.owner,
                        slot,
                        need.cpu_threads,
                        need.memory_mib,
                        need.disk_mib,
                        *self._limits(b, False),
                    ),
                )
            return ""
        except (sqlite3.Error, OSError, ValueError, TypeError, OverflowError):
            return "无法核实本机桌面服务预算，等待复查。"

    def update(self, b: "_Budget", pressure: bool) -> None:
        try:
            with closing(self._connect()) as db, db:
                db.execute(
                    """UPDATE active SET max_running=?,max_threads=?,max_memory=?,reserve=?,pressure=? WHERE owner=?""",
                    (*self._limits(b, pressure), self.owner),
                )
        except (sqlite3.Error, OSError, ValueError) as exc:
            raise ValueError("无法核对桌面服务的预算，原设置未变。") from exc

    def release(self, slot: str) -> None:
        # SQLite 的 busy handler 在归还时持续重试，避免读写竞争导致永久占位。
        try:
            with closing(self._connect(timeout=5)) as db, db:
                if (
                    db.execute(
                        "DELETE FROM active WHERE owner=? AND slot=?",
                        (self.owner, slot),
                    ).rowcount
                    != 1
                ):
                    raise ValueError
        except (sqlite3.Error, OSError, ValueError):
            logging.getLogger(__name__).warning(
                "未能确认桌面作业资源已释放，请复核本机服务。"
            )
