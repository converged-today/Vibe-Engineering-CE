"""VE-P1 受管资料。只验证归档字节和静态引用，不打开附件或访问原设备。"""

import re
from typing import Any
from zipfile import ZipFile

from vibe_engineering.workspace.portable import Invalid, checked_digest

type Row = dict[str, Any]

# 与 document-files.js 的登记格式一致，扩展名、内容类型与文件头分别核对。
_TYPES = {
    "pdf": ("pdf", "application/pdf"),
    "png": ("image", "image/png"),
    "jpg": ("image", "image/jpeg"),
    "jpeg": ("image", "image/jpeg"),
    "csv": ("csv", "text/csv"),
    "md": ("md", "text/markdown"),
    "txt": ("md", "text/plain"),
}
_MAGIC = {
    "application/pdf": b"%PDF-",
    "image/png": b"\x89PNG\r\n\x1a\n",
    "image/jpeg": b"\xff\xd8\xff",
}
_EXTERNAL = {
    "kind",
    "version",
    "attachmentKind",
    "mime",
    "filename",
    "bytes",
    "hash",
    "at",
    "versions",
    "body",
    "changes",
    "parent",
    "mismatch",
    "locatedName",
}


def _check(ok: object) -> None:
    if not ok:
        raise Invalid("请核对资料版本、固定报告引用及随包附件。")


def check_attachment(data: bytes, mime: str) -> None:
    if mime in _MAGIC:
        _check(data.startswith(_MAGIC[mime]))
    else:
        _check(
            mime in {"text/plain", "text/markdown", "text/csv"} and b"\0" not in data
        )
        data.decode("utf-8")


def _register(item: Row, archive: ZipFile, roles: dict[int, str]) -> None:
    name = item["filename"]
    _check(
        isinstance(name, str)
        and "." in name
        and not re.search(r"[<>\\/:\x00-\x1f]", name)
    )
    _check(
        _TYPES.get(name.rsplit(".", 1)[1].lower())
        == (item["attachmentKind"], item["mime"])
    )
    _check(
        item["kind"] in ("attachment", "external")
        and type(item["version"]) is int
        and item["version"] >= 1
    )
    _check(isinstance(item["at"], str) and item["at"].strip())
    digest = checked_digest(item["hash"])
    limit = (2 if item["mime"].startswith("text/") else 16) * 1024 * 1024
    _check(
        type(item["bytes"]) is int
        and 0 < item["bytes"] <= limit
        and archive.getinfo("blobs/" + digest).file_size == item["bytes"]
    )
    if item["kind"] == "external":
        # 只保留原身份，不能夹带路径、设备权限或可读取来源。下方另核对锁定副本。
        _check(
            item.keys() <= _EXTERNAL
            and not item.get("body")
            and not item.get("changes")
        )
        _check(not re.search(r"[<>\\/:\x00-\x1f]", item.get("locatedName", "")))
        return
    source = item["source"]
    _check(isinstance(source, dict) and source.keys() == {"blob_sha256"})
    _check(source["blob_sha256"] == digest)
    roles[id(source)] = "attachment:" + item["mime"]


def inspect_documents(
    docs: Row, archive: ZipFile, roles: dict[int, str], report_refs: set[int]
) -> None:
    revisions: dict[tuple[str, int], Row] = {}
    secured: set[tuple[str, int]] = set()
    for key, doc in docs.items():
        if doc.get("kind") not in ("attachment", "external"):
            continue
        _register(doc, archive, roles)
        revisions[key, doc["version"]] = doc
        versions = doc.get("versions", [])
        _check(isinstance(versions, list))
        for old in versions:
            _register(old, archive, roles)
            pair = (key, old["version"])
            _check(old["version"] < doc["version"] and pair not in revisions)
            revisions[pair] = old

    for doc in docs.values():
        for ref in doc.get("attachments", []):
            _check(type(ref["follow"]) is bool)
            if ref["follow"]:
                _check(docs[ref["id"]]["kind"] in ("attachment", "external"))
            else:
                _check(
                    type(ref["version"]) is int
                    and revisions[ref["id"], ref["version"]]["hash"] == ref["hash"]
                )
        origin = doc.get("origin")
        if isinstance(origin, dict) and "hash" in origin:
            _check(
                type(origin["version"]) is int
                and revisions[origin["id"], origin["version"]]["hash"] == origin["hash"]
            )
        if doc.get("locked") is not True or "evidence" not in doc:
            continue
        evidence = doc["evidence"]
        _check(evidence["template"] == "requirement-v1")
        report_refs.add(id(doc))
        for reading in evidence.get("readings", []):
            _check(isinstance(reading, dict))
            report_refs.add(id(reading))
        # 固定报告有独立原件，不允许跟随最新版。若原资料仍在，核对当时的版本。
        for item in evidence.get("attachments", []):
            _register(item, archive, roles)
            _check(
                item["kind"] == "attachment"
                and isinstance(item["id"], str)
                and item["id"].strip()
                and item.get("follow", False) is False
            )
            if item["id"] in docs:
                old = revisions[item["id"], item["version"]]
                _check(
                    all(
                        old[k] == item[k]
                        for k in ("hash", "filename", "bytes", "mime", "attachmentKind")
                    )
                )
                if old["kind"] == "external":
                    _check(item.get("fromExternal") is True)
                    secured.add((item["id"], item["version"]))
    if any(
        record["kind"] == "external" and pair not in secured
        for pair, record in revisions.items()
    ):
        raise Invalid("本工具只恢复自包含工程，请先将外链资料收存到固定报告。")
