"""离线验收包的白名单、校验和解压回归。合成测试不启动包内 Python。"""

import base64
import json
import stat
import sys
from hashlib import sha256
from importlib import import_module
from importlib.metadata import FileHash, PackagePath
from pathlib import Path
from types import ModuleType, SimpleNamespace
from zipfile import ZipFile

import pytest


@pytest.fixture
def kit(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "scripts"))
    return import_module("build_acceptance_kit")


@pytest.fixture
def archive(kit: ModuleType, tmp_path: Path) -> Path:
    path = tmp_path / "验收.zip"
    kit.write_archive(path, dict.fromkeys(kit.REQUIRED, b"fixture"), {})
    return path


def test_check_then_extract_once(
    kit: ModuleType, archive: Path, tmp_path: Path
) -> None:
    result = kit.verify(archive)
    assert list(tmp_path.iterdir()) == [archive]
    assert result["sha256"] == sha256(archive.read_bytes()).hexdigest()
    target = tmp_path / "新 目录"
    with pytest.raises(ValueError, match="整包"):
        kit.verify(archive, expected="0" * 64, extract=target)
    assert not target.exists()
    assert kit.verify(archive, expected=result["sha256"], extract=target) == result
    manifest = json.loads((target / kit.MANIFEST).read_bytes())
    assert set(manifest["files"]) == kit.REQUIRED
    assert (target / kit.SAMPLE).read_bytes() == b"fixture"
    with pytest.raises(FileExistsError):
        kit.verify(archive, extract=target)


@pytest.mark.parametrize(
    "name",
    [
        "../other",
        r"..\outside",
        "C:/absolute",
        "/absolute",
        "a/NUL.py",
        "a/file:stream",
        "a/./b",
        "runtime/PYTHON.EXE",
        "not-in-manifest",
    ],
)
def test_abnormal_zip_never_extracted(
    kit: ModuleType, archive: Path, tmp_path: Path, name: str
) -> None:
    with ZipFile(archive, "a") as z:
        z.writestr(name, "extra")
    target = tmp_path / "rejected"
    with pytest.raises(ValueError):
        kit.verify(archive, extract=target)
    assert not target.exists()


def test_even_valid_zip_crc_cannot_replace_file(
    kit: ModuleType, archive: Path, tmp_path: Path
) -> None:
    tampered = tmp_path / "edited.zip"
    with ZipFile(archive) as source, ZipFile(tampered, "x") as dest:
        for name in source.namelist():
            dest.writestr(name, b"changed" if name == kit.SAMPLE else source.read(name))
    with pytest.raises(ValueError, match="文件摘要"):
        kit.verify(tampered, extract=tmp_path / "never")
    assert not (tmp_path / "never").exists()


def test_application_limits_scope_and_excludes_local_paths(
    kit: ModuleType, tmp_path: Path
) -> None:
    assets = ["frontend/dist/assets/index-ok.js", "frontend/dist/assets/index-ok.css"]
    wanted = (
        {
            name
            for name in kit.REQUIRED
            if not name.startswith("runtime/") and name not in ("START.md", kit.SAMPLE)
        }
        | set(assets)
        | {"scripts/device_restore_state.py", "frontend/src/v1/mesh.ts"}
    )
    unwanted = {
        "backend/vibe_engineering/__pycache__/stale.py",
        "workspace/flow.sqlite3",
        "frontend/dist/index.html.map",
        "frontend/dist/assets/index-old.js",
        "frontend/dist/SolidCraft/embed.js",
        "scripts/power_loss.py",
        "frontend/src/v1/.env",
        "venv/pyvenv.cfg",
        "docs/notes.md",
    }
    for name in wanted | unwanted:
        path = tmp_path / name
        path.parent.mkdir(exist_ok=True, parents=True)
        path.write_bytes(b"fixture")
    dist = tmp_path / "frontend/dist"
    (dist / "index.html").write_bytes(
        b'<script src="/assets/index-ok.js"></script><link href="/assets/index-ok.css">'
    )
    assert kit.application(tmp_path, dist).keys() == wanted
    (tmp_path / "scripts/device_restore.py").write_bytes(rb"C:\Users\example\private")
    with pytest.raises(ValueError, match="本机目录"):
        kit.application(tmp_path, dist)


def test_bad_sample_and_runtime_rejected(kit: ModuleType, tmp_path: Path) -> None:
    file = tmp_path / "unexpected"
    file.write_bytes(b"not a trusted runtime")
    with pytest.raises(ValueError, match="CPython"):
        kit.runtime(file)
    with pytest.raises(ValueError, match="便携包"):
        kit.sample_bytes(file)
    with pytest.raises(ValueError, match="验收资料不全"):
        kit.write_archive(tmp_path / "incomplete.zip", {}, {})
    with pytest.raises(ValueError, match="新的验收包路径"):
        kit.build(file, file, tmp_path, file)
    assert file.read_bytes() == b"not a trusted runtime"


def test_internal_pdf_payload_is_pinned(
    kit: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    lock = b"""
[[package]]
name = "vibe-engineering-ce"
dependencies = [{name = "pymupdf"}]
[[package]]
name = "pymupdf"
version = "1.28.2"
"""
    notice = "pymupdf-1.28.2.dist-info/COPYING"
    dll = "pymupdf/mupdfcpp64.dll"
    data = {notice: kit.PDF_LICENSE.encode(), dll: b"fixture"}
    dist = SimpleNamespace(
        version="1.28.2",
        metadata={"License": kit.PDF_LICENSE},
        files=[],
        locate_file=lambda path: tmp_path / path,
    )
    for path, content in (data | {"pymupdf/unrelated.dll": b"skip"}).items():
        item = PackagePath(path)
        item.dist = dist
        item.size = len(content)
        digest = base64.urlsafe_b64encode(sha256(content).digest()).decode().strip("=")
        item.hash = FileHash("sha256=" + digest)
        target = tmp_path / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content)
        dist.files.append(item)
    monkeypatch.setattr(kit, "distribution", lambda name: dist)
    with pytest.raises(ValueError, match="Windows wheel"):
        kit.dependencies({"uv.lock": lock})
    hashes = {name: sha256(content).hexdigest() for name, content in data.items()}
    monkeypatch.setattr(
        kit,
        "PDF_FILES_SHA",
        sha256(json.dumps(hashes, sort_keys=True).encode()).hexdigest(),
    )
    files = {"uv.lock": lock}
    assert kit.dependencies(files)["pymupdf"]["license"] == kit.PDF_LICENSE
    assert files == {"uv.lock": lock} | {
        "runtime/Lib/site-packages/" + k: v for k, v in data.items()
    }
    (tmp_path / dll).write_bytes(b"changed")
    with pytest.raises(ValueError, match="安装记录"):
        kit.dependencies({"uv.lock": lock})
    dist.metadata["License"] = "MIT"
    with pytest.raises(ValueError, match="双许可声明"):
        kit.dependencies({"uv.lock": lock})


def test_do_not_launch_without_trusted_digest(
    kit: ModuleType, archive: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    target = tmp_path / "unsafe"
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "kit",
            "check",
            "--archive",
            str(archive),
            "--extract",
            str(target),
            "--smoke",
        ],
    )
    monkeypatch.setattr(kit, "smoke", lambda _: pytest.fail("启动了未核实的 Python"))
    with pytest.raises(SystemExit) as exc:
        kit.main()
    assert exc.value.code == 2 and not target.exists()


def test_opt_in_editor_must_match_every_byte(
    kit: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "V1"
    (root / "SolidCraft").mkdir(parents=True)
    data = {
        kit.MANUAL: b"user guide",
        "SolidCraft/NOTICE": b"fixture notices",
        "SolidCraft/LICENSE-BRAND": b"fixture licence",
        "SolidCraft/embed.js": b"test",
    }
    for name, content in data.items():
        (root / name).write_bytes(content)
    (root / "other.txt").write_bytes(b"private")
    digest = {n: sha256(b).hexdigest() for n, b in data.items()}
    monkeypatch.setattr(
        kit,
        "PERSONAL_SHA",
        sha256(json.dumps(digest, sort_keys=True).encode()).hexdigest(),
    )
    editor = kit.personal_files(root)
    assert editor == {"personal-v1/" + n: b for n, b in data.items()}
    archive = tmp_path / "local.zip"
    kit.write_archive(archive, dict.fromkeys(kit.REQUIRED, b"fixture") | editor, {})
    dest = tmp_path / "含手册"
    kit.verify(archive, extract=dest)
    assert (dest / "personal-v1" / kit.MANUAL).read_bytes() == data[kit.MANUAL]
    (root / "SolidCraft/NOTICE").write_bytes(b"changed notices")
    with pytest.raises(ValueError, match="锁定版本"):
        kit.personal_files(root)


@pytest.mark.parametrize(
    ("mode", "links", "flags"),
    [
        (stat.S_IFREG, 2, 0),
        (stat.S_IFLNK, 1, 0),
        (stat.S_IFDIR, 1, stat.FILE_ATTRIBUTE_REPARSE_POINT),
    ],
)
def test_reject_link_attributes_before_reading(
    kit: ModuleType, mode: int, links: int, flags: int
) -> None:
    # 无需宿主允许创建链接即可覆盖 Windows 重解析目录和链接的判断。
    info = SimpleNamespace(st_mode=mode, st_nlink=links, st_file_attributes=flags)
    entry = SimpleNamespace(name="NOTICE", lstat=lambda: info)
    with pytest.raises(ValueError, match="链接"):
        kit.check_entry(entry)


def test_transfer_keeps_only_verified_original_pair(
    kit: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    transfer = tmp_path / "transfer"
    transfer.mkdir()
    payload = b"synthetic sample"
    manifest = b"fixture"
    (transfer / "project.zip").write_bytes(payload)
    (transfer / "manifest.json").write_bytes(manifest)
    # 单独验证设备脚本已核实清单后，构建器仍拒绝错配样本及核验后的替换。
    restore = import_module("device_restore")
    monkeypatch.setattr(
        restore, "_bundle", lambda _: ({}, {}, sha256(manifest).hexdigest())
    )
    assert kit.transfer_files(transfer, payload) == {
        "transfer/project.zip": payload,
        "transfer/manifest.json": manifest,
    }
    notes = kit.instructions(True, True).decode()
    assert "跳过 pack" in notes and "device_restore.py pack" not in notes
    assert r"--bundle .\transfer" in notes and r"--personal-kit .\personal-v1" in notes
    quick = kit.instructions(False, False).decode()
    assert (
        "device_restore.py pack" in quick
        and r"--personal-kit .\personal-v1" not in quick
    )
    with pytest.raises(ValueError, match="传递包"):
        kit.transfer_files(transfer, payload + b"other")
    (transfer / "manifest.json").write_bytes(b"new")
    with pytest.raises(ValueError, match="传递包"):
        kit.transfer_files(transfer, payload)
