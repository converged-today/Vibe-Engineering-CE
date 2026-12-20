"""VE-P1 单系统 ZIP。固定条目和无压缩存储，包内路径永远不用于文件系统操作。"""

import re
import struct
from hashlib import sha256
from pathlib import Path
from typing import IO, Any
from zipfile import ZIP_STORED, ZipFile, ZipInfo

from . import portable
from .portable import BlobStore, Invalid, TooLarge
from .portable_state import encode, parse
from .project_files import MAX_BODY_BYTES

_END = struct.Struct("<4s4H2IH")
_MAX_MANIFEST = 128 * 1024
_STATE = "state.json"
_MANIFEST = "manifest.json"


def _manifest(state: bytes, sizes: dict[str, int]) -> bytes:
    # 清单是已核对的状态、引用集合与长度的唯一编码，无可选元数据。
    return encode(
        {
            "format": "VE-P1",
            "version": 1,
            "state_sha256": sha256(state).hexdigest(),
            "blobs": dict(sorted(sizes.items())),
        }
    )


def _directory(stream: IO[bytes]) -> tuple[int, int]:
    # ZipFile 构造器会把整个中央目录读入内存，要先限制物理长度和条目数。
    length = stream.seek(0, 2)
    if length > portable.MAX_PACKAGE_BYTES:
        raise TooLarge("便携包超过大小限制。")
    if length < _END.size + 20:
        raise Invalid("便携包不完整。")
    stream.seek(-(_END.size + 20), 2)
    locator = stream.read(20)
    sig, disk, start, items, count, size, offset, comment = _END.unpack(
        stream.read(_END.size)
    )
    if (
        sig != b"PK\x05\x06"
        or locator.startswith(b"PK\x06\x07")
        or disk
        or start
        or items != count
        or count < 2
        or comment
        or offset + size + _END.size != length
    ):
        raise Invalid("便携包目录不完整或格式不支持。")
    # 每条中央目录固定 46 字节，最长文件名为 blobs/ 加 64 位摘要。
    if count > portable.MAX_BLOBS + 2 or size > count * (46 + 70):
        raise TooLarge("便携包条目数量或目录大小超过限制。")
    return count, offset


def _entries(
    stream: IO[bytes], archive: ZipFile, count: int, offset: int
) -> dict[str, int]:
    seen: set[str] = set()
    sizes: dict[str, int] = {}
    cursor = 0
    for info in archive.infolist():
        name = info.orig_filename
        if name in seen:
            raise Invalid("便携包包含重复条目。")
        seen.add(name)
        if name == _STATE:
            limit = MAX_BODY_BYTES
        elif name == _MANIFEST:
            limit = _MAX_MANIFEST
        elif re.fullmatch("blobs/[0-9a-f]{64}", name):
            limit = portable.MAX_BLOB_BYTES
            sizes[name[6:]] = info.file_size
        else:
            raise Invalid("便携包包含不允许的路径或额外文件。")
        if info.file_size > limit:
            raise TooLarge("便携包中的文件超过大小限制。")
        if (
            info.filename != name
            or not info.file_size
            or info.compress_type != ZIP_STORED
            or info.compress_size != info.file_size
            or info.flag_bits
            or info.volume
            or info.reserved
            or info.comment
            or info.extra
            or info.external_attr != 0o600 << 16
            or info.header_offset != cursor
        ):
            raise Invalid("便携包条目类型、长度或属性异常。")
        # 逐字节比对本地头和中央目录，拒绝重叠、夹带数据或另一套路径。
        stream.seek(cursor)
        header = info.FileHeader()
        if stream.read(len(header)) != header:
            raise Invalid("便携包文件头与目录不符。")
        cursor += len(header) + info.file_size
    if count != len(seen) or cursor != offset or not {_STATE, _MANIFEST} <= seen:
        raise Invalid("便携包清单、系统数据或文件数量不符。")
    return sizes


def _verify(
    stream: IO[bytes], directory: Path | None
) -> tuple[dict[str, Any], dict[str, int]]:
    count, offset = _directory(stream)
    with ZipFile(stream) as archive:
        sizes = _entries(stream, archive, count, offset)
        data = archive.read(_STATE)
        if archive.read(_MANIFEST) != _manifest(data, sizes):
            raise Invalid("便携包版本、清单或系统摘要不符。")
        state, references = parse(data)
        if references != sizes.keys():
            raise Invalid("CAD 文件与系统引用不一致，存在缺失或多余条目。")
        for digest, size in sizes.items():
            with archive.open("blobs/" + digest) as source:
                if directory is None:
                    actual = portable.transfer(source, None, digest)
                else:
                    actual = portable.stage(source, directory, digest)
                if actual != size:
                    raise Invalid("CAD 文件长度不符。")
        return state, sizes


def export_package(store: BlobStore, data: bytes, stream: IO[bytes]) -> int:
    state, references = parse(data, envelope=True)
    encoded = encode(state)
    sizes: dict[str, int] = {}
    with ZipFile(stream, "w", compression=ZIP_STORED) as archive:
        archive.writestr(ZipInfo(_STATE), encoded)
        for digest in sorted(references):
            with archive.open(ZipInfo("blobs/" + digest), "w") as target:
                sizes[digest] = store.read(digest, target)
            if stream.tell() > portable.MAX_PACKAGE_BYTES:
                raise TooLarge("便携包超过大小限制。")
        archive.writestr(ZipInfo(_MANIFEST), _manifest(encoded, sizes))
    _verify(stream, None)
    return stream.seek(0, 2)


def import_package(store: BlobStore, stream: IO[bytes]) -> dict[str, Any]:
    with store.staging() as directory:
        state, sizes = _verify(stream, directory)
        store.publish(directory, sizes)
        return state
