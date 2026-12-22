"""AC-071。临时工程离线传递，按修订回读附件及报告。"""

from copy import deepcopy
from hashlib import sha256
from pathlib import Path

import pytest
from test_device_restore import (
    ARCHIVE,
    BUNDLE,
    DEST,
    DOC,
    PACK,
    RESTORE,
    VERIFY,
    Row,
    _archive,
    _run,
    _session,
    _state,
)


def _file(name: str, kind: str, mime: str, data: bytes, version: int = 1) -> Row:
    digest = sha256(data).hexdigest()
    return {
        "kind": "attachment",
        "attachmentKind": kind,
        "mime": mime,
        "filename": name,
        "bytes": len(data),
        "source": {"blob_sha256": digest},
        "version": version,
        "at": "2026-12-18T00:00:00.000Z",
        "hash": digest,
    }


def _project() -> tuple[Row, dict[str, bytes]]:
    state = _state()
    old = b"force,N\nstatic,100"
    new = b"force,N\nstatic,150"
    previous = _file("data.csv", "csv", "text/csv", old)
    current = _file("data.csv", "csv", "text/csv", new, 2)
    docs = state["lib"]["docs"] = {
        "data": current | {"versions": [previous]},
        "draft": {
            "kind": "md",
            "version": 2,
            "attachments": [{"id": "data", "follow": True}],
            "origin": {"id": "data", "version": 1, "line": 2, "hash": previous["hash"]},
        },
        "report": {
            "kind": "md",
            "version": 1,
            "locked": True,
            "ref": "history",
            "evidence": {
                "template": "requirement-v1",
                "readings": [
                    {
                        "ref": "手动录入 · 记录一",
                        "src": {"kind": "手动录入", "ref": "记录一", "x": 100},
                    }
                ],
                "attachments": [previous | {"id": "data", "follow": False}],
            },
        },
    }
    for key in docs:
        state["nodes"].append(
            {"id": key, "name": key, "type": "doc", "parent": "engine"}
        )
    return state, {current["hash"]: new, previous["hash"]: old}


def test_current_history_snapshot_and_frozen_report_roundtrip(tmp_path: Path) -> None:
    state, files = _project()
    docs = state["lib"]["docs"]
    for i, (name, kind, mime, data) in enumerate(
        [
            ("manual.pdf", "pdf", "application/pdf", b"%PDF-1.7\n%%EOF\n"),
            ("image.PNG", "image", "image/png", b"\x89PNG\r\n\x1a\nIEND\xaeB`\x82"),
            ("photo.jpeg", "image", "image/jpeg", b"\xff\xd8\xff\xd9"),
            ("私有.md", "md", "text/markdown", b"private-marker"),
            ("note.txt", "md", "text/plain", b"private-note"),
        ]
    ):
        item = _file(name, kind, mime, data)
        key = f"file{i}"
        state["nodes"].append(
            {"id": key, "name": name, "type": "doc", "parent": "engine"}
        )
        docs[key] = item
        files[item["hash"]] = data
    state["snaps"] = [
        {
            "id": "previous",
            "data": deepcopy({k: v for k, v in state.items() if k != "snaps"}),
        }
    ]
    src = tmp_path / ARCHIVE
    _archive(src, state, files=files)
    summary = _run(tmp_path, *PACK)["summary"]
    report = docs["report"]["evidence"]["attachments"][0]
    assert summary["files"][report["hash"]] == {
        "role": "attachment",
        "bytes": report["bytes"],
        "references": 4,
    }
    assert summary["files"][docs["data"]["hash"]]["references"] == 2
    _run(tmp_path, *RESTORE)
    assert _run(tmp_path, *VERIFY)["summary"] == summary
    copy = _session(tmp_path / DEST, src)
    assert copy["lib"]["docs"] == copy["snaps"][0]["data"]["lib"]["docs"] == docs


@pytest.mark.parametrize(
    "fault",
    [
        "version",
        "name",
        "type",
        "hash",
        "size",
        "unknown",
        "extra",
        "ref",
        "script",
        "external",
        "follow",
        "missing",
        "origin",
        "ticket",
        "snapshot",
        "same-hash",
        "bad-text",
        "bad-image",
    ],
)
def test_damaged_or_unregistered_attachment_is_refused(
    tmp_path: Path, fault: str
) -> None:
    state, files = _project()
    docs = state["lib"]["docs"]
    current = docs["data"]
    report = docs["report"]
    evidence = report["evidence"]
    locked = evidence["attachments"][0]
    if fault == "version":
        locked["version"] = 2
    elif fault == "name":
        current["filename"] = "../data.csv"
    elif fault == "type":
        current["mime"] = "text/markdown"
    elif fault == "hash":
        current["hash"] = locked["hash"]
    elif fault == "size":
        locked["bytes"] = True
    elif fault == "unknown":
        state["lib"]["extra"] = current["source"]
    elif fault == "extra":
        current["source"]["extra"] = 1
    elif fault == "ref":
        state["nodes"][0]["ref"] = "history"
    elif fault == "script":
        evidence["readings"][0]["shell"] = "unsupported"
    elif fault == "external":
        current["kind"] = "external"
    elif fault == "follow":
        locked["follow"] = True
    elif fault == "missing":
        del files[locked["hash"]]
    elif fault == "origin":
        docs["draft"]["origin"]["hash"] = current["hash"]
    elif fault == "ticket":
        evidence["runs"] = [{"ticket_id": "local"}]
    elif fault == "snapshot":
        state["snaps"][0]["data"]["lib"]["unknown"] = locked["source"]
    else:
        del files[current["hash"]]
        data = {"same-hash": DOC, "bad-text": b"abc\0", "bad-image": b"wrong"}[fault]
        spec = (
            ("bad.png", "image", "image/png")
            if fault == "bad-image"
            else ("note.txt", "md", "text/plain")
        )
        current.update(_file(*spec, data, version=2))
        files[current["hash"]] = data
    src = tmp_path / ARCHIVE
    _archive(src, state, files=files)
    before = src.read_bytes()
    _run(tmp_path, *PACK, ok=False)
    assert before == src.read_bytes() and not (tmp_path / BUNDLE).exists()


@pytest.mark.parametrize(
    "fault", ["ok", "unlocked", "missing-copy", "path", "alias", "version"]
)
def test_external_metadata_requires_locked_copy(tmp_path: Path, fault: str) -> None:
    state, files = _project()
    docs = state["lib"]["docs"]
    source = docs["data"]
    report = docs["report"]
    attachments = report["evidence"]["attachments"]
    attachments.append(
        {k: v for k, v in source.items() if k != "versions"}
        | {"id": "data", "follow": False, "fromExternal": True}
    )
    source["kind"] = "external"
    del source["source"]
    if fault == "unlocked":
        report["locked"] = False
    elif fault == "missing-copy":
        attachments.pop()
        del files[source["hash"]]
    elif fault == "path":
        source["path"] = "private-marker"
    elif fault == "alias":
        source["source"] = attachments[-1]["source"]
    elif fault == "version":
        attachments[-1]["version"] = 1
    src = tmp_path / ARCHIVE
    _archive(src, state, files=files)
    _run(tmp_path, *PACK, ok=fault == "ok")
    if fault == "ok":
        _run(tmp_path, *RESTORE)
        restored = _session(tmp_path / DEST, src)["lib"]["docs"]
        assert restored == docs and "source" not in restored["data"]
