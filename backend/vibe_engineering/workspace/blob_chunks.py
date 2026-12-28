"""只为经整件核验的内容生成短期分块清单。清单不保存文件句柄或原件正文。"""

import os
from collections import OrderedDict
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from hashlib import sha256
from threading import Lock
from typing import IO
from uuid import uuid4

from . import portable
from .project_files import entry

BLOCK_BYTES = 1024**2
MAX_SNAPSHOTS = 64
type Stamp = tuple[int, int, int, int, int]


class SnapshotExpired(Exception):
    pass


def _stamp(info: os.stat_result) -> Stamp:
    # Windows 的 lstat 与 fstat 对 ctime 的定义可能不同。两端都用创建时间，
    # 另查文件身份、修改时间、长度和每块内容摘要。
    change = getattr(info, "st_birthtime_ns", None) if os.name == "nt" else info.st_ctime_ns
    if not isinstance(change, int):
        raise SnapshotExpired
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, change


@dataclass(frozen=True)
class Manifest:
    sha256: str
    snapshot: str
    stamp: Stamp
    chunks: tuple[str, ...]

    def describe(self) -> dict[str, object]:
        return {
            "sha256": self.sha256,
            "snapshot": self.snapshot,
            "size": self.stamp[2],
            "chunk_size": BLOCK_BYTES,
            "chunk_sha256": self.chunks,
        }


class BlobChunks:
    def __init__(self, store: portable.BlobStore) -> None:
        self.store = store
        self._lock = Lock()
        self._manifests: OrderedDict[str, Manifest] = OrderedDict()

    def _identity(self, digest: str) -> Stamp:
        portable.checked_digest(digest)
        self.store._check()
        info = entry(self.store.objects / digest)
        if info is None:
            raise portable.MissingBlob(digest)
        if info.st_size > portable.MAX_BLOB_BYTES:
            raise portable.TooLarge("单件超出工作区文件大小限制。")
        if not info.st_size:
            raise portable.CorruptBlob(digest)
        return _stamp(info)

    @contextmanager
    def _open(self, digest: str, stamp: Stamp) -> Iterator[IO[bytes]]:
        path = self.store.objects / digest
        with path.open("rb") as handle:
            if _stamp(os.fstat(handle.fileno())) != stamp:
                raise SnapshotExpired
            yield handle
            if (
                _stamp(os.fstat(handle.fileno())) != stamp
                or self._identity(digest) != stamp
            ):
                raise SnapshotExpired

    def manifest(self, digest: str, *, large_only: bool = False) -> Manifest | None:
        stamp = self._identity(digest)
        if large_only and stamp[2] <= BLOCK_BYTES:
            return None
        hashes: list[str] = []
        overall = sha256()
        with self._open(digest, stamp) as handle:
            for offset in range(0, stamp[2], BLOCK_BYTES):
                count = min(BLOCK_BYTES, stamp[2] - offset)
                block = handle.read(count)
                if len(block) != count:
                    raise portable.CorruptBlob(digest)
                overall.update(block)
                hashes.append(sha256(block).hexdigest())
        if overall.hexdigest() != digest:
            raise portable.CorruptBlob(digest)
        result = Manifest(digest, uuid4().hex, stamp, tuple(hashes))
        with self._lock:
            self._manifests[result.snapshot] = result
            while len(self._manifests) > MAX_SNAPSHOTS:
                self._manifests.popitem(last=False)
        return result

    def read(self, digest: str, snapshot: str, index: int) -> tuple[bytes, str]:
        portable.checked_digest(digest)
        with self._lock:
            saved = self._manifests.get(snapshot)
            if saved is None or saved.sha256 != digest:
                raise SnapshotExpired
            self._manifests.move_to_end(snapshot)
        if type(index) is not int or not 0 <= index < len(saved.chunks):
            raise portable.Invalid("文件分块序号超出范围。")
        if self._identity(digest) != saved.stamp:
            raise SnapshotExpired
        offset = index * BLOCK_BYTES
        count = min(BLOCK_BYTES, saved.stamp[2] - offset)
        with self._open(digest, saved.stamp) as handle:
            handle.seek(offset)
            block = handle.read(count)
        expected = saved.chunks[index]
        if len(block) != count or sha256(block).hexdigest() != expected:
            raise portable.CorruptBlob(digest)
        return block, expected
