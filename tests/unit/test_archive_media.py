"""第 08 章 AC-072。只在临时目录移动合成附件，断开归档目录不接触实际设备。"""

from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from test_project_objects import _state
from vibe_engineering.api.app import create_app
from vibe_engineering.workspace.archive_media import ArchiveMedia
from vibe_engineering.workspace.portable import BlobStore
from vibe_engineering.workspace.project import ResyncRequired
from vibe_engineering.workspace.project_state import encode_state

URL = "/api/personal/archive-media/"
SESSION = "/api/personal/session"
OLD, NEW = b"version 1", b"version 2"
type Row = dict[str, Any]


def _doc(data: bytes, version: int) -> Row:
    digest = sha256(data).hexdigest()
    return {
        "kind": "attachment",
        "version": version,
        "filename": "同名.txt",
        "attachmentKind": "md",
        "mime": "text/plain",
        "bytes": len(data),
        "hash": digest,
        "at": "2026-01-01T00:00:00Z",
        "source": {"blob_sha256": digest},
    }


def _setup(tmp_path: Path) -> tuple[BlobStore, str, Path, Path]:
    blobs = BlobStore(tmp_path / "project")
    old, new = _doc(OLD, 1), _doc(NEW, 2)
    blobs.put(old["hash"], BytesIO(OLD))
    blobs.put(new["hash"], BytesIO(NEW))
    state = _state()
    docs = {
        "doc": old,
        "link": {**new, "kind": "external"},
        "misc": {"body": "不可作为附件登记", "source": old["source"]},
    }
    del docs["link"]["source"]
    state["states"]["a"]["lib"] = {"docs": docs}
    blobs.project.save(0, encode_state(state), "initial")
    docs["doc"] = {**new, "versions": [old]}
    docs["report"] = {
        "kind": "md",
        "locked": True,
        "evidence": {
            "attachments": [{**old, "id": "doc", "follow": False}],
            "runs": [{"id": "never-run"}],
        },
    }
    blobs.project.save(1, encode_state(state), "new")
    project_id = blobs.project.snapshot()[2]
    assert project_id
    return blobs, project_id, blobs.objects / old["hash"], blobs.objects / new["hash"]


def test_archive_offline_wrong_file_reconnect_preserves_original(
    tmp_path: Path,
) -> None:
    blobs, project, old, new = _setup(tmp_path)
    before = blobs.project.snapshot(), blobs.project.recovery()
    offline = tmp_path / "offline"
    blobs.objects.rename(offline)
    app = create_app(blobs.project.root, agent_home=tmp_path / "agent")
    with TestClient(app, base_url="http://localhost") as client:
        session = client.get(SESSION)
        assert session.headers["X-VE-CAD-Damaged"] == "1"
        headers = {
            "X-VE-Workspace": session.headers["X-VE-Workspace"],
            "X-VE-Project-Id": project,
            "Content-Type": "application/octet-stream",
        }

        def manifest() -> list[Row]:
            res = client.get(URL + "2", headers=headers)
            assert res.status_code == 200, res.text
            assert str(tmp_path) not in res.text and "never-run" not in res.text
            return list(res.json()["records"])

        rows = manifest()
        assert [r["role"] for r in rows] == ["document", "version", "report"]
        assert all(r["status"] == "disconnected" for r in rows)
        assert len({r["record_sha256"] for r in rows}) == 3
        assert rows[2]["sha256"] == rows[1]["sha256"] == old.name
        path = URL + "2/" + rows[2]["record_sha256"]
        assert client.put(path, content=OLD, headers=headers).status_code == 409
        assert not blobs.objects.exists()
        archived = tmp_path / "同名.txt"
        (offline / old.name).rename(archived)
        offline.rename(blobs.objects)
        assert [r["status"] for r in manifest()] == ["available", "offline", "offline"]
        assert client.put(path, content=NEW, headers=headers).status_code == 422
        assert not old.exists()
        assert (
            client.put(
                URL + "1/" + rows[2]["record_sha256"], content=OLD, headers=headers
            ).status_code
            == 409
        )
        assert not old.exists()
        for _ in range(2):
            result = client.put(path, content=archived.read_bytes(), headers=headers)
            assert result.status_code == 200, result.text
            assert result.json() == {
                **rows[2],
                "project_id": project,
                "revision": 2,
                "status": "available",
            }
            assert (
                old.read_bytes() == archived.read_bytes() == OLD
                and new.read_bytes() == NEW
            )
        assert all(r["status"] == "available" for r in manifest())
        assert "X-VE-CAD-Damaged" not in client.get(SESSION).headers
        assert "X-VE-CAD-Damaged" not in client.get("/api/personal/recovery/1").headers
    assert not (blobs.project.root / "jobs").exists()
    assert (blobs.project.snapshot(), blobs.project.recovery()) == before


def test_invalid_scope_and_damaged_destination(tmp_path: Path) -> None:
    blobs, project, old, _ = _setup(tmp_path)
    old.write_bytes(NEW)
    app = create_app(blobs.project.root, agent_home=tmp_path / "agent")
    with TestClient(app, base_url="http://localhost") as client:
        session = client.get(SESSION)
        headers = {
            "X-VE-Workspace": session.headers["X-VE-Workspace"],
            "X-VE-Project-Id": project,
            "Content-Type": "application/octet-stream",
        }
        row = client.get(URL + "1", headers=headers).json()["records"][0]
        assert row["status"] == "damaged"
        path = URL + "1/" + row["record_sha256"]
        for key in ("X-VE-Project-Id", "X-VE-Workspace"):
            for wrong in (
                {**headers, key: "other"},
                {k: v for k, v in headers.items() if k != key},
            ):
                assert client.get(URL + "1", headers=wrong).status_code == 409
                assert client.put(path, content=OLD, headers=wrong).status_code == 409
        assert (
            client.put(
                path + "?path=anything", headers=headers, content=OLD
            ).status_code
            == 422
        )
        assert (
            client.put(
                path,
                headers={**headers, "Content-Type": "application/json"},
                json={"path": "anything"},
            ).status_code
            == 415
        )
        assert client.put(path, headers=headers, content=OLD).status_code == 409
        assert old.read_bytes() == NEW
        assert client.get(SESSION).headers["X-VE-CAD-Damaged"] == "1"


def test_reconnect_old_revision_concurrent(tmp_path: Path) -> None:
    blobs, project, old, new = _setup(tmp_path)
    media = ArchiveMedia(blobs.project.root)
    old.rename(tmp_path / "saved")
    before = blobs.project.snapshot()
    record = media.manifest(project, 1, 0)["records"][0]["record_sha256"]
    with ThreadPoolExecutor(2) as pool:
        results = [
            pool.submit(media.relocate, project, 1, record, BytesIO(OLD))
            for _ in range(2)
        ]
    assert all(result.result()["status"] == "available" for result in results)
    assert (
        old.read_bytes() == OLD
        and new.read_bytes() == NEW
        and blobs.project.snapshot() == before
    )


def test_stale_project_after_staging(tmp_path: Path) -> None:
    blobs, project, old, _ = _setup(tmp_path)
    media = ArchiveMedia(blobs.project.root)
    old.rename(tmp_path / "saved")
    record = media.manifest(project, 1, 0)["records"][0]["record_sha256"]
    replacement = BlobStore(tmp_path / "other")
    replacement.project.save(0, encode_state(_state()), "empty")

    class Swapped(BytesIO):
        def read(self, size: int | None = -1) -> bytes:
            if not self.tell():
                blobs.data.rename(tmp_path / "original")
                replacement.data.rename(blobs.data)
            return super().read(size)

    with pytest.raises(ResyncRequired):
        media.relocate(project, 1, record, Swapped(OLD))
    assert (
        not old.exists()
        and not (tmp_path / "original" / "cad" / "sha256" / old.name).exists()
    )


def test_page_filters_invalid_metadata_and_unregistered_files(tmp_path: Path) -> None:
    blobs, project, old, _ = _setup(tmp_path)
    state = _state()
    doc = _doc(OLD, 1)
    docs = {f"copy{i}": doc for i in range(21)}
    docs.update(
        path={**doc, "filename": "../同名.txt"},
        wrong={**doc, "source": {"blob_sha256": "b" * 64}},
        external={**doc, "kind": "external"},
        report={"locked": False, "evidence": {"attachments": [{**doc, "id": "copy1"}]}},
        badtype={**doc, "version": True},
    )
    state["states"]["a"]["lib"] = {"docs": docs}
    blobs.project.save(2, encode_state(state), "copies")
    media = ArchiveMedia(blobs.project.root)
    first = media.manifest(project, 3, 0)
    last = media.manifest(project, 3, 20)
    assert first["has_more"] and len(first["records"]) == 20
    assert not last["has_more"] and len(last["records"]) == 1
    rows = first["records"] + last["records"]
    assert len({row["record_sha256"] for row in rows}) == 21
    assert all(
        row["sha256"] == old.name and row["document_id"].startswith("copy")
        for row in rows
    )


def test_linked_file_rejected_even_with_matching_digest(tmp_path: Path) -> None:
    blobs, project, old, _ = _setup(tmp_path)
    linked = tmp_path / "outside"
    linked.hardlink_to(old)
    media = ArchiveMedia(blobs.project.root)
    row = media.manifest(project, 1, 0)["records"][0]
    assert row["status"] == "damaged"
    with pytest.raises(OSError):
        media.relocate(project, 1, row["record_sha256"], BytesIO(OLD))
    assert linked.read_bytes() == old.read_bytes() == OLD
    assert old.samefile(linked)
