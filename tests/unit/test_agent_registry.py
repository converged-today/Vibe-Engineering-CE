"""第 07 章 PL-01/02，AC-018/067。隔离目录、ZIP 与本机固定 Git 对象。"""

import base64
import json
import os
import shutil
import sqlite3
import stat
import zlib
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from hashlib import sha1, sha256
from io import BytesIO
from pathlib import Path
from unittest.mock import Mock
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

import pytest
from vibe_engineering.agent.plugin_sources import MAX_FILE
from vibe_engineering.agent.registry import Data, PluginRegistry

A, B = "a" * 64, "b" * 64
ID = "example.method"
LOCAL = {"kind": "directory", "path": "sample"}
SKILL: Data = {
    "schema": 1,
    "id": ID,
    "version": "1.0.0",
    "kind": "skill",
    "entry": "SKILL.md",
    "network": False,
    "permissions": [],
    "capabilities": ["read.method"],
    "inputs": [],
    "outputs": [],
}
FILES = {
    "manifest.json": json.dumps(SKILL).encode(),
    "SKILL.md": b"read only",
    "setup.py": b"raise AssertionError",
}


def _upload(files: dict[str, bytes]) -> Data:
    return {
        "kind": "directory",
        "name": "sample",
        "files": [
            {"name": k, "data": base64.b64encode(v).decode()} for k, v in files.items()
        ],
    }


def _zip(files: dict[str, bytes], link: bool = False) -> Data:
    stream = BytesIO()
    with ZipFile(stream, "w", compression=ZIP_DEFLATED) as archive:
        for k, v in files.items():
            # Windows 上 ZipInfo 构造器会先把反斜杠变成正斜杠。保留原始非法路径，
            # 确保导入器收到的确实是待验证的 ZIP 条目。
            info = ZipInfo(k)
            info.filename = k
            archive.writestr(info, v, compress_type=ZIP_DEFLATED)
        if link:
            info = ZipInfo("link")
            info.external_attr = (stat.S_IFLNK | 0o777) << 16
            archive.writestr(info, b"outside")
    return {
        "kind": "zip",
        "name": "plugin.zip",
        "data": base64.b64encode(stream.getvalue()).decode(),
    }


@pytest.fixture
def registry(tmp_path: Path) -> PluginRegistry:
    root = tmp_path / "private"
    folder = root / "imports" / "sample"
    folder.mkdir(parents=True)
    for name, raw in FILES.items():
        (folder / name).write_bytes(raw)
    return PluginRegistry(root)


@pytest.mark.parametrize("source", [LOCAL, _upload(FILES), _zip(FILES)])
def test_imports_are_immutable_inert_and_explicitly_enabled(
    registry: PluginRegistry, source: Data, monkeypatch: pytest.MonkeyPatch
) -> None:
    launch = Mock(side_effect=AssertionError("不能执行安装脚本"))
    monkeypatch.setattr("subprocess.Popen", launch)
    preview = registry.preview(source)
    digest = preview["digest"]
    assert preview["manifest"] == SKILL and preview["source"]["kind"] == source["kind"]
    assert preview["files"] == [
        {"name": k, "size": len(v), "sha256": sha256(v).hexdigest()}
        for k, v in sorted(FILES.items())
    ]
    assert registry.list(A) == []
    with pytest.raises(ValueError):
        registry.install(source, "0" * 64)
    installed = registry.install(source, digest)
    assert not installed["enabled"] and registry.install(source, digest) == installed
    with pytest.raises(ValueError):
        registry.require(A, ID, digest)
    assert registry.enable(A, ID, digest)["enabled"]
    (registry.root / "imports/sample/SKILL.md").write_bytes(b"changed")
    reopened = PluginRegistry(registry.root)
    assert reopened.require(A, ID, digest) == SKILL
    assert reopened.read_file(ID, digest, "SKILL.md") == b"read only"
    assert reopened.list(B) == [installed]
    with pytest.raises(ValueError):
        reopened.require(B, ID, digest)
    with pytest.raises(ValueError):
        reopened.read_file(ID, digest, "../SKILL.md")
    launch.assert_not_called()


def test_install_uses_confirmed_snapshot_and_upgrade_does_not_transfer_authority(
    registry: PluginRegistry,
) -> None:
    old = registry.preview(LOCAL)["digest"]
    registry.install(LOCAL, old)
    for scope in (A, B):
        registry.enable(scope, ID, old)
    new = SKILL | {
        "version": "1.1.0",
        "permissions": ["read.selectedInputs"],
        "network": True,
    }
    (registry.root / "imports/sample/manifest.json").write_text(json.dumps(new))
    with pytest.raises(ValueError):
        registry.install(LOCAL, old)
    update = registry.preview(LOCAL)
    assert update["previous_digest"] == old and update["network_changed"]
    assert update["changed_files"] == ["manifest.json"]
    assert (
        update["added_permissions"] == new["permissions"]
        and not update["removed_permissions"]
    )
    digest = update["digest"]
    registry.install(LOCAL, digest)
    with pytest.raises(ValueError):
        registry.require(A, ID, digest)
    assert registry.require(A, ID, old) == SKILL
    registry.enable(A, ID, digest)
    assert (
        registry.require(A, ID, digest) == new and registry.require(B, ID, old) == SKILL
    )
    with pytest.raises(ValueError):
        registry.require(A, ID, old)
    with pytest.raises(ValueError):
        registry.uninstall(ID, old)
    assert registry.disable(A, ID)["digest"] == digest
    with pytest.raises(ValueError):
        registry.require(A, ID, digest)
    assert registry.uninstall(ID, digest)["uninstalled"]
    assert registry.require(B, ID, old) == SKILL
    assert not registry.list(A)[0]["enabled"] and registry.list(B)[0]["enabled"]
    with pytest.raises(ValueError):
        registry.enable("bad scope", ID, old)


def test_concurrent_install_is_idempotent_and_corrupt_file_blocks_reads(
    registry: PluginRegistry,
) -> None:
    digest = registry.preview(LOCAL)["digest"]
    with ThreadPoolExecutor(max_workers=4) as pool:
        installed = list(pool.map(lambda _: registry.install(LOCAL, digest), range(4)))
    assert registry.list(A) == [installed[0]] and installed.count(installed[0]) == 4
    registry.enable(A, ID, digest)
    with closing(sqlite3.connect(registry.path)) as db, db:
        db.execute("UPDATE files SET data=? WHERE name='setup.py'", (b"changed",))
    with pytest.raises(ValueError):
        registry.require(A, ID, digest)
    with pytest.raises(ValueError):
        registry.read_file(ID, digest, "SKILL.md")
    registry.disable(A, ID)
    assert registry.uninstall(ID, digest)["uninstalled"]


def test_identical_upload_is_not_proof_of_local_directory_origin(
    registry: PluginRegistry,
) -> None:
    upload = registry.preview(_upload(FILES))
    local = registry.preview(LOCAL)
    assert upload["files"] == local["files"]
    assert upload["source"]["uploaded"] and not local["source"].get("uploaded")
    with pytest.raises(ValueError):
        registry.install(LOCAL, upload["digest"])


def _repo(root: Path, mode: str = "100644") -> Data:
    # 手工搭建隔离的松散对象测试仓库。无需 checkout、用户身份或远端。
    git = root / "imports/repo/.git"

    def add(kind: str, data: bytes) -> str:
        raw = f"{kind} {len(data)}\0".encode() + data
        oid = sha1(raw, usedforsecurity=False).hexdigest()
        path = git / "objects" / oid[:2] / oid[2:]
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(zlib.compress(raw))
        return oid

    entries = b"".join(
        f"{mode} {k}\0".encode() + bytes.fromhex(add("blob", v))
        for k, v in sorted(FILES.items())
    )
    tree = add("tree", entries)
    commit = add("commit", f"tree {tree}\n\nsynthetic\n".encode())
    (git / "config").write_text("invalid config never loaded")
    (git.parent / "SKILL.md").write_bytes(b"modified working tree")
    return {"kind": "git", "path": "repo", "commit": commit}


@pytest.mark.skipif(not shutil.which("git"), reason="未配置本机 Git")
def test_local_git_reads_fixed_commit_without_loading_config_or_worktree(
    registry: PluginRegistry,
) -> None:
    source = _repo(registry.root)
    preview = registry.preview(source)
    assert preview["source"] == {
        "kind": "git",
        "name": "repo",
        "commit": source["commit"],
    }
    digest = preview["digest"]
    registry.install(source, digest)
    assert registry.read_file(ID, digest, "SKILL.md") == b"read only"
    for bad in ("HEAD", "main", "-c", "0" * 40):
        with pytest.raises(ValueError):
            registry.preview(source | {"commit": bad})
    with pytest.raises(ValueError):
        registry.preview(_repo(registry.root, "120000"))


@pytest.mark.parametrize(
    "bad",
    [
        "../example",
        "a/../example",
        "C:/bad",
        "/bad",
        "x\\a",
        "CON.txt",
        "name:stream",
        "trailing.",
        "a//b",
        "./a",
        ".git/config",
    ],
)
def test_reject_unsafe_paths_for_every_import(
    registry: PluginRegistry, bad: str
) -> None:
    for source in (
        LOCAL | {"path": bad},
        _upload(FILES | {bad: b"x"}),
        _zip(FILES | {bad: b"x"}),
    ):
        with pytest.raises(ValueError):
            registry.preview(source)


@pytest.mark.parametrize(
    "change",
    [
        {"schema": True},
        {"version": "latest"},
        {"network": 1},
        {"id": "../id"},
        {"entry": "missing.md"},
        {"permissions": ["x", "x"]},
        {"kind": "shell"},
        {"command": ["echo"]},
        {"inputs": [{"name": "x"}]},
        {"tools": [{"name": "test", "unit": "1", "command": "echo"}]},
        {"timeout_ms": 0},
    ],
)
def test_manifest_is_strict(registry: PluginRegistry, change: Data) -> None:
    source = _upload(FILES | {"manifest.json": json.dumps(SKILL | change).encode()})
    with pytest.raises(ValueError):
        registry.preview(source)


def test_reject_resource_overflow_duplicate_keys_and_links(
    registry: PluginRegistry,
) -> None:
    duplicate = b'{"schema":1,' + FILES["manifest.json"][1:]
    invalid = [
        _zip(FILES, link=True),
        _zip(FILES | {"large": b"x" * (MAX_FILE + 1)}),
        _zip(FILES | {"SKILL.md/read": b"x"}),
        _upload(FILES | {"manifest.json": duplicate}),
        _upload(FILES | {"skill.md": b"other"}),
        _upload(FILES | {str(i): b"x" for i in range(64)}),
        _upload(FILES | {str(i): b"x" * MAX_FILE for i in range(5)}),
        _zip(FILES) | {"data": "not base64"},
        LOCAL | {"command": "install"},
    ]
    for source in invalid:
        with pytest.raises(ValueError):
            registry.preview(source)
    outside = registry.root.parent / "other"
    outside.write_bytes(b"private")
    item = registry.root / "imports/sample/bad"
    os.link(outside, item)
    with pytest.raises(ValueError):
        registry.preview(LOCAL)
    item.unlink()
    if os.name != "nt":
        item.symlink_to(outside)
        with pytest.raises(ValueError):
            registry.preview(LOCAL)
    assert registry.list(A) == []
