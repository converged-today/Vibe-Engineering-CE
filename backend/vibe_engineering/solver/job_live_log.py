"""AC-042。只读当前服务持有的输出，采集时间取自本机，不能用作求解时间。"""

import os
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path
from threading import Lock
from typing import Literal

from . import job_log, r05

WINDOW_SECONDS = 60


class RecentError(job_log.ErrorNotice):
    first_seen_at: datetime
    last_seen_at: datetime


class LivePage(job_log.Page):
    live: Literal[True] = True
    stage: Literal["solve"] = "solve"
    observed_at: datetime
    segment: int
    window_seconds: int = WINDOW_SECONDS
    recent_errors: list[RecentError]


class _Index(job_log.Index):
    def __init__(self) -> None:
        super().__init__()
        self.recent: dict[bytes, RecentError] = {}
        self.now = datetime.now(UTC)

    def observe(self, data: bytes, now: datetime) -> None:
        self.now = now
        self.recent = {
            key: item
            for key, item in self.recent.items()
            if 0 <= (now - item.first_seen_at).total_seconds() < WINDOW_SECONDS
        }
        self.append(data)

    def error(self, signature: bytes, raw: bytes) -> None:
        super().error(signature, raw)
        notice = self.recent.get(signature)
        if notice is not None:
            notice.count += 1
            notice.last_line = self.total
            notice.last_offset = self.offset
            notice.last_seen_at = self.now
        elif len(self.recent) < job_log.NOTICE_LIMIT:
            self.recent[signature] = RecentError(
                line=self.total,
                offset=self.offset,
                text=job_log._display(raw),
                page=(self.total - 1) // job_log.PAGE_SIZE + 1,
                count=1,
                last_line=self.total,
                last_offset=self.offset,
                first_seen_at=self.now,
                last_seen_at=self.now,
            )


class LiveLog:
    """索引随原进程释放，重复查询只解析新增完整行，轮换不移动求解器的写指针。"""

    def __init__(self, actual: Path, descriptor: int) -> None:
        self.path = actual.with_name("ccx.log")
        self.original = os.fstat(descriptor)
        self.limit = (8 if actual.name == "R05.inp" else 4) * 1024**2
        self._lock = Lock()
        self._index = _Index()
        self._seen = 0
        self._digest = sha256(b"").digest()
        self._invalidated = False

    def _snapshot(self) -> bytes:
        if self._invalidated:
            raise ValueError
        try:
            return self._read_original()
        except (ValueError, FileNotFoundError):
            # 已观测到换件、断档、截断或前缀改写后，即使同名文件恢复也不能接回原运行。
            self._invalidated = True
            raise

    def _read_original(self) -> bytes:
        # 使用独立读句柄，允许快照之后继续追加，不接收外部替换的同名文件。
        info = r05.check_path(self.path)
        if (
            not os.path.samestat(info, self.original)
            or not self._seen <= info.st_size <= self.limit
        ):
            raise ValueError
        with self.path.open("rb") as stream:
            if not os.path.samestat(info, os.fstat(stream.fileno())):
                raise ValueError
            raw = stream.read(info.st_size)
        current = r05.check_path(self.path)
        if (
            len(raw) != info.st_size
            or not os.path.samestat(info, current)
            or not info.st_size <= current.st_size <= self.limit
            or sha256(memoryview(raw)[: self._seen]).digest() != self._digest
        ):
            raise ValueError
        self._seen = len(raw)
        self._digest = sha256(raw).digest()
        # 不展示半行，避免半个 UTF-8 字符或被分次写入的凭据绕开遮蔽。
        return raw[: raw.rfind(b"\n") + 1]

    def matches_archive(self, digest: str) -> bool:
        # 终态归档也必须来自原始输出句柄，并保留实时阶段已经采集的所有字节。
        with self._lock:
            try:
                self._snapshot()
            except (OSError, ValueError):
                return False
            return self._digest.hex() == digest

    def page(
        self, ticket: job_log.Identity, run_id: str, number: int | None
    ) -> LivePage:
        with self._lock:
            data = self._snapshot()
            now = datetime.now(UTC)
            self._index.observe(data, now)
            page = self._index.page(
                ticket, run_id, sha256(data).hexdigest(), data, number
            )
            return LivePage(
                **page.model_dump(),
                observed_at=now,
                segment=max(0, page.page - 1) // job_log.PAGES_PER_SEGMENT + 1,
                recent_errors=[
                    item.model_copy() for item in self._index.recent.values()
                ],
            )
