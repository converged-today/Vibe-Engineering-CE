"""第 08 章 AC-072。按保存点定位受管资料，只允许补回原内容地址。"""

import json
import re
from collections.abc import Iterator
from hashlib import sha256
from itertools import islice
from pathlib import Path
from typing import IO, Any

from .portable import BlobStore, CorruptBlob, Invalid, MissingBlob, stage
from .project import ResyncRequired
from .project_files import entry
from .project_state import decode

MAX_ATTACHMENT = 16 * 1024 * 1024
PAGE_SIZE = 20
type Row = dict[str, Any]

# 与 document-files.js 登记类型一致。外链本身从未收存，不得据其补写内容库。
_TYPES = {
    "pdf": ("pdf", "application/pdf"),
    "png": ("image", "image/png"),
    "jpg": ("image", "image/jpeg"),
    "jpeg": ("image", "image/jpeg"),
    "csv": ("csv", "text/csv"),
    "md": ("md", "text/markdown"),
    "txt": ("md", "text/plain"),
}


def _slot(doc: Row) -> Iterator[tuple[str, int, Row]]:
    if doc.get("kind") in ("attachment", "external"):
        yield "document", 0, doc
        rows = doc.get("versions")
        role = "version"
    elif doc.get("locked") is True and isinstance(doc.get("evidence"), dict):
        rows = doc["evidence"].get("attachments")
        role = "report"
    else:
        return
    if isinstance(rows, list):
        for index, item in enumerate(rows):
            if isinstance(item, dict):
                yield role, index, item


def _name(value: object) -> bool:
    return (
        isinstance(value, str)
        and 0 < len(value) <= 1024
        and bool(value.strip())
        and not re.search(r"[<>\\/:\x00-\x1f]", value)
    )


def _valid(item: Row) -> bool:
    name, digest = item.get("filename"), item.get("hash")
    return (
        item.get("kind") == "attachment"
        and isinstance(name, str)
        and _name(name)
        and "." in name
        and _TYPES.get(name.rsplit(".", 1)[1].lower())
        == (item.get("attachmentKind"), item.get("mime"))
        and isinstance(digest, str)
        and bool(re.fullmatch("[0-9a-f]{64}", digest))
        and item.get("source") == {"blob_sha256": digest}
        and type(item.get("version")) is int
        and 1 <= item["version"] < 2**53
        and type(item.get("bytes")) is int
        and 0
        < item["bytes"]
        <= (2 * 1024 * 1024 if item["mime"].startswith("text/") else MAX_ATTACHMENT)
    )


def _records(project_id: str, revision: int, body: bytes) -> Iterator[Row]:
    state = decode(body)
    if not isinstance(state, dict) or not isinstance(state.get("states"), dict):
        raise ResyncRequired
    checkpoint = sha256(body).hexdigest()
    for system_id, system in state["states"].items():
        lib = system.get("lib") if isinstance(system, dict) else None
        docs = lib.get("docs") if isinstance(lib, dict) else None
        if not _name(system_id) or not isinstance(docs, dict):
            continue
        for doc_id, doc in docs.items():
            if not _name(doc_id) or not isinstance(doc, dict):
                continue
            for role, index, item in _slot(doc):
                if not _valid(item):
                    continue
                source = item.get("id") if role == "report" else doc_id
                if not _name(source) or item.get("follow", False) is not False:
                    continue
                # 保存点原文已绑定完整条目。位置还区分同名、同版本及同摘要的不同引用。
                key = [project_id, revision, checkpoint, system_id, doc_id, role, index]
                yield {
                    "record_sha256": sha256(json.dumps(key).encode()).hexdigest(),
                    "system_id": system_id,
                    "document_id": doc_id,
                    "source_id": source,
                    "role": role,
                    "filename": item["filename"],
                    "version": item["version"],
                    "bytes": item["bytes"],
                    "sha256": item["hash"],
                }


class ArchiveMedia:
    def __init__(self, workspace: Path):
        self.blobs = BlobStore(workspace)

    def _status(self, row: Row) -> str:
        try:
            self.blobs._check()
            if entry(self.blobs.objects, directory=True) is None:
                # 整个内容目录离线时不在原挂载位置新建目录。
                return "disconnected"
            info = entry(self.blobs.objects / row["sha256"])
            if info and info.st_size != row["bytes"]:
                return "damaged"
            size = self.blobs.verify(row["sha256"])
            return "available" if size == row["bytes"] else "damaged"
        except MissingBlob:
            return "offline"
        except (CorruptBlob, OSError):
            return "damaged"

    def manifest(self, project_id: str, revision: int, offset: int) -> Row:
        with self.blobs.project._open(expected_id=project_id) as project:
            body = project.read(revision)
        records = _records(project_id, revision, body)
        page = list(islice(records, offset, offset + PAGE_SIZE))
        seen: dict[tuple[str, int], str] = {}
        for row in page:
            key = (row["sha256"], row["bytes"])
            if key not in seen:
                seen[key] = self._status(row)
            row["status"] = seen[key]
        return {
            "project_id": project_id,
            "revision": revision,
            "offset": offset,
            "has_more": next(records, None) is not None,
            "records": page,
        }

    def relocate(
        self, project_id: str, revision: int, record: str, source: IO[bytes]
    ) -> Row:
        # 读取已核验的原保存点，不追随当前查看、同名文件或较新修订。
        with self.blobs.project._open(expected_id=project_id) as project:
            body = project.read(revision)
        rows = _records(project_id, revision, body)
        row = next((r for r in rows if r["record_sha256"] == record), None)
        if not row:
            raise ResyncRequired
        digest = row["sha256"]
        with self.blobs.staging() as directory:
            if stage(source, directory, digest) != row["bytes"]:
                raise Invalid("文件长度不符。")
            with self.blobs.project._open(expected_id=project_id) as project:
                self.blobs._check()
                if (
                    project.read(revision) != body
                    or entry(self.blobs.objects, directory=True) is None
                ):
                    raise ResyncRequired
                # 在内容库发布锁内核对已存在的原件，拒绝损坏且不覆盖。
                self.blobs.publish(directory, {digest: row["bytes"]})
                if self._status(row) != "available":
                    raise CorruptBlob(digest)
        return {
            "project_id": project_id,
            "revision": revision,
            **row,
            "status": "available",
        }
