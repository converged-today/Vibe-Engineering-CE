"""单系统便携包共用的 CAD 内容库。与工程保存点、回收统计和运行目录隔离。"""

import os
import re
from collections.abc import Iterator
from contextlib import contextmanager
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Lock
from typing import IO

from .project import ProjectStore
from .project_files import entry, publish_path, sync_directory

CHUNK_SIZE = 256 * 1024
MAX_BLOB_BYTES = 256 * 1024 * 1024
MAX_PACKAGE_BYTES = 1024 * 1024 * 1024
MAX_BLOBS = 1024
_publish_lock = Lock()


class Invalid(ValueError):
    """经过筛选的用户可见错误，不能带入外部路径或异常文本。"""


class TooLarge(Invalid):
    pass


class MissingBlob(Exception):
    pass


class CorruptBlob(Exception):
    pass


def checked_digest(value: object) -> str:
    if not isinstance(value, str) or not re.fullmatch("[0-9a-f]{64}", value):
        raise Invalid("CAD 引用必须是 64 位小写 SHA-256。")
    return value


def transfer(source: IO[bytes], target: IO[bytes] | None, digest: str) -> int:
    """限量流式复制，同时按实际读到的字节核对内容地址。"""
    size = 0
    fingerprint = sha256()
    while block := source.read(CHUNK_SIZE):
        size += len(block)
        if size > MAX_BLOB_BYTES:
            raise TooLarge("单个 CAD 文件超过限制。")
        fingerprint.update(block)
        if target and target.write(block) != len(block):
            raise OSError("CAD 文件未写完")
    if not size or fingerprint.hexdigest() != digest:
        raise Invalid(f"CAD 文件为空或摘要不符（{digest}）。")
    return size


def stage(source: IO[bytes], directory: Path, digest: str) -> int:
    path = directory / checked_digest(digest)
    with path.open("xb") as output:
        size = transfer(source, output, digest)
        output.flush()
        os.fsync(output.fileno())
    return size


def _verify(path: Path, digest: str, target: IO[bytes] | None = None) -> int:
    info = entry(path)
    if info is None:
        raise MissingBlob(digest)
    if not 0 < info.st_size <= MAX_BLOB_BYTES:
        raise CorruptBlob(digest)
    with path.open("rb") as source:
        try:
            size = transfer(source, target, digest)
        except Invalid as exc:
            raise CorruptBlob(digest) from exc
    if size != info.st_size:
        raise CorruptBlob(digest)
    return size


class BlobStore:
    def __init__(self, workspace: Path) -> None:
        self.project = ProjectStore(workspace)
        # 与 ProjectFiles 共用 Windows 长路径表示，但绝不写入其 staging / objects。
        self.data = self.project.files.staging.parent
        self.objects = self.data / "cad" / "sha256"

    def _check(self, *, create: bool = False) -> None:
        if create and not self.project._exists():
            # ProjectStore 以 data 存在判定已初始化。首次上传不得抢建空 data，
            # 否则下次打开会话会丢失旧库入口。这里不提交任何新修订。
            self.project._initialize(self.project._legacy())
        for folder in (self.data, self.objects.parent, self.objects):
            if entry(folder, directory=True) is None and create:
                folder.mkdir(exist_ok=True)
                entry(folder, directory=True)
                sync_directory(folder.parent)

    def read(self, digest: str, target: IO[bytes]) -> int:
        checked_digest(digest)
        self._check()
        return _verify(self.objects / digest, digest, target)

    def verify(self, digest: str) -> int:
        """校验已发布的 CAD 引用，返回实际字节数，不复制或创建内容。"""
        checked_digest(digest)
        self._check()
        return _verify(self.objects / digest, digest)

    @contextmanager
    def staging(self) -> Iterator[Path]:
        root = self.data.parent
        root.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(dir=root, prefix=".vibe-cad-") as temp:
            yield Path(temp)

    def publish(self, directory: Path, sizes: dict[str, int]) -> None:
        if not sizes:
            return
        for digest, size in sizes.items():
            if _verify(directory / checked_digest(digest), digest) != size:
                raise CorruptBlob(digest)
        with _publish_lock:
            self._check(create=True)
            # 先验证所有同名项，避免到最后一项才发现本地有损坏的目标。
            pending: list[str] = []
            for digest, size in sizes.items():
                try:
                    if _verify(self.objects / digest, digest) != size:
                        raise CorruptBlob(digest)
                except MissingBlob:
                    pending.append(digest)
            for digest in pending:
                source, target = directory / digest, self.objects / digest
                try:
                    # 即使另一个进程同时发布，也绝不覆盖已存在的对象。
                    if os.name == "nt":
                        publish_path(source, target)
                    else:
                        os.link(source, target)
                        source.unlink()
                except FileExistsError:
                    _verify(target, digest)
            sync_directory(self.objects)

    def put(self, digest: str, source: IO[bytes]) -> int:
        with self.staging() as directory:
            size = stage(source, directory, digest)
            self.publish(directory, {digest: size})
        return size
