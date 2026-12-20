"""AC-071 · VER-08/09。两处隔离的本机目录，真实文件 IO，合成 CAD 字节。"""

import json
import os
import stat
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from random import Random
from typing import Any
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from vibe_engineering.api.personal import personal_router
from vibe_engineering.api.portable import portable_router
from vibe_engineering.workspace import portable
from vibe_engineering.workspace.project_files import MAX_BODY_BYTES

BASE = "/api/personal"
BLOBS = BASE + "/blobs/"
EXPORT = BASE + "/portable/export"
IMPORT = BASE + "/portable/import"
SESSION = BASE + "/session"
RECOVERY = BASE + "/recovery"
JSON = {"content-type": "application/json; charset=utf-8"}


def _client(root: Path) -> TestClient:
    app = FastAPI()
    app.include_router(portable_router(root))
    app.include_router(personal_router(root))
    return TestClient(app)


def _sha(data: bytes) -> str:
    return sha256(data).hexdigest()


def _put(client: TestClient, data: bytes) -> str:
    digest = _sha(data)
    response = client.put(BLOBS + digest, content=data)
    assert response.status_code == 200, response.text
    assert response.json() == {"sha256": digest, "size": len(data)}
    return digest


def _state() -> dict[str, Any]:
    # shell.js / work.js exportState 后的最小状态。
    return {
        "nodes": [{"id": "engine", "name": "总成"}, {"id": "block"}],
        "mode": "只读",
        "enabled": {"SolidCraft": False, "CalculiX": False, "CLI": False},
        "lib": {
            "extConfig": {},
            "plugEvents": [],
            "req": {"req1": {"list": [{"mode": "下限"}]}},
        },
        "runs": [{"id": "ENG-502", "input": {"geometry": {"pid": "block"}}}],
        "cadVersions": [{"rev": "V8", "ref": {"text": "内嵌小文档"}}],
        "jobsConfig": {"cpu": 8, "max": 2},
    }


def _session() -> dict[str, Any]:
    return {
        "expected_revision": 0,
        "state": {
            "index": "ice",
            "catalog": [["p", "原工程"]],
            "systems": [["ice", "p", "原系统", "ICE", "model"]],
            "states": {"ice": _state()},
        },
    }


def _files(root: Path) -> dict[str, str]:
    root = portable.BlobStore(root).data.parent
    return {
        str(path.relative_to(root)): _sha(path.read_bytes())
        for path in root.rglob("*")
        if path.is_file()
    }


def _json(data: object) -> bytes:
    return json.dumps(data, separators=(",", ":"), ensure_ascii=False).encode()


def _zip(parts: dict[str, bytes], *, method: int = ZIP_STORED) -> bytes:
    buffer = BytesIO()
    with ZipFile(buffer, "w", compression=method) as archive:
        for name, data in parts.items():
            archive.writestr(name, data)
    return buffer.getvalue()


def _parts(state: bytes, files: dict[str, bytes]) -> dict[str, bytes]:
    return {
        "state.json": state,
        **{"blobs/" + digest: data for digest, data in files.items()},
        "manifest.json": _json(
            {
                "format": "VE-P1",
                "version": 1,
                "state_sha256": _sha(state),
                "blobs": {k: len(files[k]) for k in sorted(files)},
            }
        ),
    }


def test_two_workspaces_and_verified_large_history(tmp_path: Path) -> None:
    src, dst = tmp_path / "源 工程", tmp_path / "全新 目录"
    payload = Random(71).randbytes(8 * 1024 * 1024 + 127)
    preview = b"data:image/png;base64," + b"QUJD" * 50000
    historical = _json({"name": "历史气缸体", "features": list(range(80000))})
    with _client(src) as one:
        doc, shot, old = (_put(one, f) for f in (payload, preview, historical))
        _put(one, b"unreferenced")
        # 先写 CAD 不阻断首次工程保存，也不改变未引用工程对象数。
        assert one.get(SESSION).json() == {"revision": 0, "state": None}
        assert one.put(SESSION, json=_session()).json() == {"revision": 1}
        recovery = one.get(RECOVERY).json()
        assert recovery["pending"] == {"staged": 0, "unreferenced": 0}
        state, snap = _state(), _state()
        ref = {"blob_sha256": doc}
        state["nodes"][1]["scDraft"] = ref
        state["trials"] = {
            "V8-T3": {"records": [{"ref": ref, "preview": {"blob_sha256": shot}}]}
        }
        snap["cadVersions"].append({"ref": {"blob_sha256": old}})
        state["snaps"] = [{"id": "snap-1", "data": snap}]
        response = one.post(EXPORT, json={"state": state})
        assert response.status_code == 200
        assert response.headers["content-type"] == "application/zip"
        assert "attachment" in response.headers["content-disposition"]
        package = response.content
        assert int(response.headers["content-length"]) == len(package)
        with ZipFile(BytesIO(package)) as archive:
            expected = _parts(
                _json(state), {doc: payload, shot: preview, old: historical}
            )
            assert len(archive.namelist()) == len(expected)
            assert {name: archive.read(name) for name in archive.namelist()} == expected
        assert one.get(RECOVERY).json() == recovery
        print("AC-071", len(payload), doc, len(package), _sha(package))

    with _client(dst) as two:
        assert two.get(BLOBS + doc).status_code == 404
        assert not dst.exists()
        response = two.post(IMPORT, content=package)
        assert response.status_code == 200
        assert response.json() == {"state": state}
        assert two.get(SESSION).json() == {"revision": 0, "state": None}
        assert two.put(SESSION, json=_session()).json() == {"revision": 1}
        original = _files(dst)
        files = portable.BlobStore(dst).objects
        assert {item.name for item in files.iterdir()} == {doc, shot, old}
        stamps = {item.name: item.stat().st_mtime_ns for item in files.iterdir()}
    with _client(dst) as reopened:
        for data in (payload, preview, historical):
            reply = reopened.get(BLOBS + _sha(data))
            assert reply.headers["content-type"] == "application/octet-stream"
            assert reply.content == data
        assert reopened.post(IMPORT, content=package).json() == {"state": state}
        assert reopened.get(SESSION).json() == {
            "revision": 1,
            "state": _session()["state"],
        }
        assert _files(dst) == original
        assert {
            item.name: item.stat().st_mtime_ns for item in files.iterdir()
        } == stamps
        assert reopened.get(RECOVERY).json()["pending"] == {
            "staged": 0,
            "unreferenced": 0,
        }


def test_empty_inventory_and_concurrent_deduplication(tmp_path: Path) -> None:
    base = tmp_path / "first"
    with _client(base) as client:
        package = client.post(EXPORT, json={"state": _state()})
        assert client.post(IMPORT, content=package.content).json() == {
            "state": _state()
        }
        assert not (base / "data").exists()
        data = b"1234567" * 20000
        with ThreadPoolExecutor(max_workers=5) as pool:
            assert set(pool.map(lambda _: _put(client, data), range(10))) == {
                _sha(data)
            }
        assert list((base / "data/cad/sha256").iterdir()) == [
            base / "data/cad/sha256" / _sha(data)
        ]
        assert client.get(BLOBS + _sha(data)).content == data
        assert not list(base.glob(".vibe-cad-*"))


@pytest.mark.parametrize("invalid", ["D" * 64, "b" * 63, "d" * 65, "g" * 64, "C:xyz"])
def test_bad_digest_is_never_a_path(tmp_path: Path, invalid: str) -> None:
    with _client(tmp_path) as client:
        assert client.get(BLOBS + invalid).status_code == 422
        assert client.put(BLOBS + invalid, content=b"value").status_code == 422
        state = _state() | {"history": [{"blob_sha256": invalid}]}
        assert client.post(EXPORT, json={"state": state}).status_code == 422
        assert not list(tmp_path.iterdir())


def test_verify_existing_content_without_writing(tmp_path: Path) -> None:
    store = portable.BlobStore(tmp_path / "未初始化")
    content = b"cad" * 100000
    digest = _sha(content)
    with pytest.raises(portable.Invalid):
        store.verify("../" + digest)
    with pytest.raises(portable.MissingBlob):
        store.verify(digest)
    assert not list(tmp_path.iterdir())
    store.put(digest, BytesIO(content))
    before = _files(store.project.root)
    assert store.verify(digest) == len(content)
    assert _files(store.project.root) == before
    (store.objects / digest).write_bytes(content.upper())
    with pytest.raises(portable.CorruptBlob):
        store.verify(digest)
    other = _sha(b"other")
    (store.objects / other).mkdir()
    with pytest.raises(OSError):
        store.verify(other)


def test_reject_wrong_cad_directory_type(tmp_path: Path) -> None:
    with _client(tmp_path) as client:
        assert client.put(SESSION, json=_session()).status_code == 200
        (tmp_path / "data/cad").write_bytes(b"existing file")
        original = _files(tmp_path)
        data = b"cad"
        url = BLOBS + _sha(data)
        assert client.get(url).status_code == 503
        assert client.put(url, content=data).status_code == 503
        assert _files(tmp_path) == original


def test_blob_conflicts_and_local_corruption(tmp_path: Path) -> None:
    good, broken = b"abc", b"def"
    digest = _sha(good)
    url = BLOBS + digest
    state = _state() | {"preview": {"blob_sha256": digest}}
    with _client(tmp_path) as client:
        assert client.put(url, content=broken).status_code == 422
        assert client.put(BLOBS + _sha(b""), content=b"").status_code == 422
        assert client.post(EXPORT, json={"state": state}).status_code == 404
        assert not list(tmp_path.iterdir())
        _put(client, good)
        assert client.put(url, content=broken).status_code == 422
        assert client.get(url).content == good
        target = portable.BlobStore(tmp_path).objects / digest
        target.write_bytes(broken)
        assert client.get(url).status_code == 409
        assert client.put(url, content=good).status_code == 409
        assert client.post(EXPORT, json={"state": state}).status_code == 409
        other = _sha(b"new")
        state["old"] = {"blob_sha256": other}
        pack = _zip(_parts(_json(state), {other: b"new", digest: good}))
        before = _files(tmp_path)
        assert client.post(IMPORT, content=pack).status_code == 409
        assert _files(tmp_path) == before
        assert target.read_bytes() == broken


def test_malformed_archives_never_write_project(tmp_path: Path) -> None:
    # 即使 ZIP 的 CRC 与篡改后内容一致，也必须拒绝末项摘要不符。
    a, b = b"first-model", b"last-unique-model"
    first, last = _sha(a), _sha(b)
    state = _state() | {"history": [{"blob_sha256": first}, {"blob_sha256": last}]}
    raw = _json(state)
    files = {first: a, last: b}
    parts = _parts(raw, files)
    archive = _zip(parts)
    name = "blobs/" + last
    malformed = {
        "not-zip": b"not an archive",
        "truncated": archive[:-1],
        "trailing": archive + b"\x00",
        "prefix": b"hidden" + archive,
        "crc": archive.replace(b, b.upper(), 1),
        "digest": _zip(parts | {name: b.upper()}),
        "state": _zip(parts | {"state.json": raw + b" "}),
        "manifest": _zip(
            parts
            | {
                "manifest.json": parts["manifest.json"].replace(
                    b'"version":1', b'"version":2'
                )
            }
        ),
        "manifest-metadata": _zip(
            parts
            | {"manifest.json": parts["manifest.json"][:-1] + b',"command":"solver"}'}
        ),
        "missing": _zip(_parts(raw, {first: a})),
        "undeclared": _zip(_parts(_json(_state()), files)),
        "no-state": _zip({k: v for k, v in parts.items() if k != "state.json"}),
        "no-manifest": _zip({k: v for k, v in parts.items() if k != "manifest.json"}),
        "compression": _zip(parts, method=ZIP_DEFLATED),
        "local-header": archive.replace(b"state.json", b"../bad.txt", 1),
        "nul": archive.replace(b"state.json", b"state\x00json"),
    }
    for path in (
        "../escape",
        "C:/outside",
        r"..\escape",
        "/root",
        "a/../state.json",
        "state.JSON",
        "state.json:stream",
        "blobs/" + last.upper(),
        "extra.exe",
    ):
        malformed[path] = _zip(parts | {path: b"untrusted"})
    for kind in ("duplicate", "symlink", "directory", "comment"):
        buffer = BytesIO(archive)
        with ZipFile(buffer, "a") as modified:
            if kind == "duplicate":
                with pytest.warns(UserWarning, match="Duplicate"):
                    modified.writestr("state.json", raw)
            elif kind == "comment":
                modified.comment = b"hidden"
            else:
                attr = stat.S_IFLNK if kind == "symlink" else stat.S_IFDIR
                modified.getinfo(name).external_attr = (attr | 0o777) << 16
                # 写入一次以便 zipfile 更新中央目录。
                modified.comment = b""
        malformed[kind] = buffer.getvalue()

    root = tmp_path / "原目录"
    with _client(root) as client:
        assert client.put(SESSION, json=_session()).status_code == 200
        _put(client, b"existing-object")
        original = _files(root)
        for label, body in malformed.items():
            response = client.post(IMPORT, content=body)
            assert response.status_code in {422, 413}, label
            assert str(root) not in response.text
            assert _files(root) == original, label
            assert not list(root.glob(".vibe-cad-*"))
            assert not (tmp_path / "escape").exists()


@pytest.mark.parametrize(
    "dirty",
    [
        {"mode": "执行"},
        {"enabled": {"CLI": True}},
        {"enabled": {"MCP": 0}},
        {"jobs": [{"status": "queued"}]},
        {"request": "submit"},
        {"messages": [{"text": "private"}]},
        {"chatDraft": "private"},
        {"memory": "private"},
        {"memory": "自动"},
        {"enabled": True},
        {"cae": {"nodes": [{"id": "numerics", "v": {"memory": "private"}}]}},
        {"ceData": {"appliedParts": [{"memory": "private"}]}},
        {"cae": {"nodes": [{"id": "numerics", "v": {"enabled": {"CLI": True}}}]}},
        {"lib": {"extConfig": {"CLI": {"allowed": True}}}},
        {"nested": [{"allowed": True}]},
        {"plugin": {"api_key": "credential"}},
        {"plugin": {"accessToken": "credential"}},
        {"config": {"executablePath": r"C:\Users\local\solver.exe"}},
        {"permissions": ["run"]},
        {"ticket_id": "live-ticket"},
        {"__proto__": {"allowed": True}},
        {"constructor": {"prototype": {}}},
        {"history": [{"ref": {"key": "sc123abc"}}]},
        {"preview": {"key": "shot123abc"}},
        {"scDraft": {"key": "untrusted", "name": "local"}},
        {"ref": {"blob_sha256": "0" * 64, "text": "ambiguous"}},
        {"ref": {"blob_sha256": None}},
        {"nodes": [{"id": "engine"}, {"id": "engine"}]},
        {"nodes": [{"id": "engine"}, {"id": "<script>"}]},
        {"states": {}},
        {"cadVersions": "bad"},
    ],
)
def test_untrusted_snapshot_even_with_valid_manifest(
    tmp_path: Path, dirty: dict[str, Any]
) -> None:
    doc = b"new document"
    state = _state() | {
        "snaps": [{"data": _state() | dirty}],
        "ref": {"blob_sha256": _sha(doc)},
    }
    pack = _zip(_parts(_json(state), {_sha(doc): doc}))
    with _client(tmp_path) as client:
        assert client.post(EXPORT, json={"state": state}).status_code == 422
        assert client.post(IMPORT, content=pack).status_code == 422
        assert not list(tmp_path.iterdir())


def test_cae_memory_management_round_trip(tmp_path: Path) -> None:
    # cae.js 中 MUMPS 的内存设置与 Agent 的个人记忆同名。
    nodes = [
        {"id": "numerics", "disabled": False, "v": {"memory": mode, "solver": "MUMPS"}}
        for mode in ("自动", "内存内", "磁盘辅助", "仅估算内存")
    ]
    source = _state() | {
        "cae": {"modal": {"template": {"nodes": nodes}}},
        "ceData": {
            "configs": {"V8-T1": {"nodes": nodes}},
            "appliedParts": [row["v"] for row in nodes],
        },
    }
    state = source | {"snaps": [{"data": source}]}
    with _client(tmp_path) as client:
        exported = client.post(EXPORT, json={"state": state})
        assert exported.status_code == 200
        assert client.post(IMPORT, content=exported.content).json() == {"state": state}
        for key, value in (("memory", "自动"), ("enabled", {"CLI": True})):
            dirty = state | {key: value}
            assert client.post(EXPORT, json={"state": dirty}).status_code == 422
            pack = _zip(_parts(_json(dirty), {}))
            assert client.post(IMPORT, content=pack).status_code == 422


def test_bad_json_and_request_headers(tmp_path: Path) -> None:
    raw = _json(_state())
    with _client(tmp_path) as client:
        for data in (
            b"[]",
            b"{}",
            b"\xff",
            b'{"state":' + raw + b"}",
            raw[:-1] + b',"nodes":[]}',
            raw[:-1] + b',"x":NaN}',
            raw[:-1] + b',"x":1e999}',
            raw[:-1] + rb',"x":"\ud800"}',
            raw[:-1] + b',"x":' + b"[" * 66 + b"]" * 66 + b"}",
        ):
            body = b'{"state":' + data + b"}"
            assert client.post(EXPORT, content=body, headers=JSON).status_code == 422
            assert (
                client.post(IMPORT, content=_zip(_parts(data, {}))).status_code == 422
            )
        assert (
            client.post(EXPORT, json={"state": _state(), "other": 0}).status_code == 422
        )
        assert client.post(EXPORT, content=raw).status_code == 415
        assert (
            client.post(
                IMPORT, content=b"x", headers={"Content-Encoding": "gzip"}
            ).status_code
            == 415
        )
        for length in ("-1", "bad", "999"):
            assert (
                client.post(
                    IMPORT, content=b"x", headers={"Content-Length": length}
                ).status_code
                == 400
            )
        assert not list(tmp_path.iterdir())


def test_limits_before_publication(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    one, two = b"a" * 65, b"b" * 63
    state = _state() | {"history": [{"blob_sha256": _sha(x)} for x in (one, two)]}
    pack = _zip(_parts(_json(state), {_sha(one): one, _sha(two): two}))
    with _client(tmp_path) as client:
        assert (
            client.post(
                EXPORT, headers=JSON, content=b" " * (MAX_BODY_BYTES + 1)
            ).status_code
            == 413
        )
        with monkeypatch.context() as patch:
            patch.setattr(portable, "MAX_BLOB_BYTES", 64)
            assert client.put(BLOBS + _sha(one), content=one).status_code == 413
            assert (
                client.put(
                    BLOBS + _sha(one), content=iter([one[:50], one[50:]])
                ).status_code
                == 413
            )
            assert client.post(IMPORT, content=pack).status_code == 413
        with monkeypatch.context() as patch:
            patch.setattr(portable, "MAX_BLOBS", 1)
            assert client.post(EXPORT, json={"state": state}).status_code == 413
            assert client.post(IMPORT, content=pack).status_code == 413
        assert not list(tmp_path.iterdir())
        _put(client, one)
        _put(client, two)
        original = _files(tmp_path)
        monkeypatch.setattr(portable, "MAX_PACKAGE_BYTES", len(pack) - 1)
        assert client.post(IMPORT, content=pack).status_code == 413
        assert client.post(EXPORT, json={"state": state}).status_code == 413
        assert _files(tmp_path) == original


def test_disk_failure_does_not_publish(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def disk_full(fd: int) -> None:
        raise OSError("secret absolute path")

    with _client(tmp_path) as client:
        assert client.put(SESSION, json=_session()).status_code == 200
        data = b"content"
        state = _state() | {"blob_sha256": _sha(data)}
        pack = _zip(_parts(_json(state), {_sha(data): data}))
        original = _files(tmp_path)
        monkeypatch.setattr(os, "fsync", disk_full)
        for response in (
            client.put(BLOBS + _sha(data), content=data),
            client.post(IMPORT, content=pack),
        ):
            assert response.status_code == 503
            assert "secret" not in response.text
        assert _files(tmp_path) == original
        assert not list(tmp_path.glob(".vibe-cad-*"))
