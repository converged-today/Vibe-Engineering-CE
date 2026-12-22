"""第 08、09 章。仅隔离工作区与合成文件，计数断言排除逐块反复扫描。"""

import os
from collections.abc import Iterator
from contextlib import contextmanager
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from typing import IO
from unittest.mock import patch

import pytest
import test_portable as p
from vibe_engineering.workspace import blob_chunks as blocks
from vibe_engineering.workspace import portable

SIZE = blocks.BLOCK_BYTES
DATA = b"a" * SIZE + b"b" * SIZE + b"tail"
DIGEST = sha256(DATA).hexdigest()
URL = p.BLOBS + DIGEST
ACCEPT = {"X-VE-Accept-Manifest": "1"}


def scope(root: Path) -> dict[str, str]:
    return {
        "X-VE-Workspace": sha256(
            os.fsencode(os.path.normcase(root.resolve()))
        ).hexdigest()
    }


def test_manifest_negotiation_out_of_order_reads_and_legacy(tmp_path: Path) -> None:
    with p._client(tmp_path) as http:
        h = scope(tmp_path)
        p._put(http, DATA)
        tiny = p._put(http, b"tiny")
        before = p._files(tmp_path)
        assert http.get(URL).content == DATA
        assert http.get(p.BLOBS + tiny, headers=h | ACCEPT).content == b"tiny"
        response = http.get(URL, headers=h | ACCEPT)
        assert response.headers["X-VE-Blob-Manifest"] == "1"
        plan = response.json()
        hashes = [p._sha(DATA[i : i + SIZE]) for i in range(0, len(DATA), SIZE)]
        assert plan == {
            "sha256": DIGEST,
            "snapshot": plan["snapshot"],
            "chunk_size": SIZE,
            "size": len(DATA),
            "chunk_sha256": hashes,
        }
        selected = h | {"X-VE-Blob-Snapshot": plan["snapshot"]}
        for i in (2, 0, 1, 2):
            part = http.get(f"{URL}/chunks/{i}", headers=selected)
            assert part.status_code == 200
            assert part.content == DATA[i * SIZE : (i + 1) * SIZE]
            assert part.headers["X-VE-Chunk-Index"] == str(i)
            assert part.headers["X-VE-Blob-SHA256"] == DIGEST
            assert part.headers["X-VE-Blob-Snapshot"] == plan["snapshot"]
            assert part.headers["X-VE-Chunk-SHA256"] == hashes[i]
        assert (
            http.get(p.BLOBS + tiny + "/chunks/0", headers=selected).status_code == 409
        )
        assert http.get(URL + "/chunks/0", headers=h).status_code == 422
        for path in ("-1", "3", "001", "10000000000", "0?path=other"):
            assert (
                http.get(URL + "/chunks/" + path, headers=selected).status_code == 422
            )
        assert (
            http.get(URL + "/chunks", headers=h | {"Range": "bytes=1-4"}).status_code
            == 422
        )
        assert (
            http.get(
                URL + "/chunks", headers=h | {"X-VE-Workspace": "other"}
            ).status_code
            == 409
        )
        assert (
            http.get(
                URL + "/chunks/0", headers={"X-VE-Blob-Snapshot": plan["snapshot"]}
            ).status_code
            == 409
        )
        assert p._files(tmp_path) == before
    with p._client(tmp_path) as restarted:
        assert restarted.get(URL + "/chunks/1", headers=selected).status_code == 409


@pytest.mark.parametrize(
    "damage", ["replaced", "changed", "missing", "oversized", "empty"]
)
def test_no_partial_success_after_change_or_loss(tmp_path: Path, damage: str) -> None:
    with p._client(tmp_path) as http:
        h = scope(tmp_path)
        assert http.get(URL + "/chunks", headers=h).status_code == 404
        assert not list(tmp_path.iterdir())
        p._put(http, DATA)
        manifest = http.get(URL + "/chunks", headers=h).json()
        selected = h | {"X-VE-Blob-Snapshot": manifest["snapshot"]}
        file = portable.BlobStore(tmp_path).objects / DIGEST
        assert http.get(URL + "/chunks/0", headers=selected).status_code == 200
        code = 409
        if damage == "replaced":
            replacement = tmp_path / "replacement"
            replacement.write_bytes(DATA)
            replacement.replace(file)
        elif damage == "changed":
            file.write_bytes(b"X" + DATA[1:])
        elif damage == "missing":
            file.unlink()
            code = 404
        elif damage == "oversized":
            with file.open("r+b") as out:
                out.truncate(portable.MAX_BLOB_BYTES + 1)
            code = 413
        else:
            file.write_bytes(b"")
        failed = http.get(URL + "/chunks/1", headers=selected)
        assert failed.status_code == code
        assert str(tmp_path) not in failed.text
        assert http.get(URL + "/chunks", headers=h).status_code == (
            200 if damage == "replaced" else code
        )


def test_only_one_full_scan_and_then_exact_chunks(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = portable.BlobStore(tmp_path)
    store.put(DIGEST, BytesIO(DATA))
    chunks = blocks.BlobChunks(store)
    original = chunks._open
    reads: list[tuple[int, int]] = []

    @contextmanager
    def tracked(digest: str, stamp: blocks.Stamp) -> Iterator[IO[bytes]]:
        with original(digest, stamp) as handle:
            read = handle.read

            def counted(count: int) -> bytes:
                reads.append((handle.tell(), count))
                return read(count)

            with patch.object(handle, "read", counted):
                yield handle

    monkeypatch.setattr(chunks, "_open", tracked)
    manifest = chunks.manifest(DIGEST)
    assert manifest
    assert reads == [(0, SIZE), (SIZE, SIZE), (2 * SIZE, 4)]
    reads.clear()
    for i in [2, 1, 0]:
        chunks.read(DIGEST, manifest.snapshot, i)
    assert reads == [(2 * SIZE, 4), (SIZE, SIZE), (0, SIZE)]
    monkeypatch.setattr(blocks, "MAX_SNAPSHOTS", 1)
    chunks.manifest(DIGEST)
    with pytest.raises(blocks.SnapshotExpired):
        chunks.read(DIGEST, manifest.snapshot, 0)


def test_chunk_hash_rechecked_even_if_file_attributes_appear_unchanged(
    tmp_path: Path,
) -> None:
    store = portable.BlobStore(tmp_path)
    store.put(DIGEST, BytesIO(DATA))
    chunks = blocks.BlobChunks(store)
    manifest = chunks.manifest(DIGEST)
    assert manifest
    (store.objects / DIGEST).write_bytes(b"Z" + DATA[1:])
    with (
        patch.object(blocks, "_stamp", return_value=manifest.stamp),
        pytest.raises(portable.CorruptBlob),
    ):
        chunks.read(DIGEST, manifest.snapshot, 0)
