"""AC-074。仅在内存中构造合成索引，不要求本机拥有 Git 仓库或已安装依赖。"""

import importlib.util
import json
import sys
from email.message import Message
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace
from zipfile import ZIP_DEFLATED, ZipFile

import pytest

type Files = dict[str, tuple[str, bytes]]
_script = Path(__file__).resolve().parents[2] / "scripts/release_audit.py"
_spec = importlib.util.spec_from_file_location("release_audit", _script)
assert _spec and _spec.loader
audit = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(audit)
_SAMPLE = "examples/personal-v1/example.step"


@pytest.fixture
def files(monkeypatch: pytest.MonkeyPatch) -> Files:
    manifest = {
        "license": "AGPL-3.0-only",
        "dependencies": {"test-package": "^1"},
        "devDependencies": {},
    }
    lock = {
        "": manifest,
        "node_modules/test-package": {
            "version": "1.0.0",
            "license": "MIT",
            "resolved": "https://registry.npmjs.org/test-package/-/test-package-1.0.0.tgz",
            "integrity": "sha512-" + "a" * 86 + "==",
        },
    }
    sample = b"synthetic"
    catalog = f"{_SAMPLE}:{sha256(sample).hexdigest()}\n".encode()
    monkeypatch.setattr(audit, "_MODELS", sha256(catalog).hexdigest())
    bodies = {
        "LICENSE": b"GNU AFFERO GENERAL PUBLIC LICENSE",
        "README.md": b"documentation",
        "frontend/public/Lucide-LICENSE.txt": b"ISC License",
        "frontend/package.json": json.dumps(manifest).encode(),
        "frontend/package-lock.json": json.dumps({"packages": lock}).encode(),
        "pyproject.toml": b"""
[project]
name = "example"
license = "AGPL-3.0-only"
dependencies = ["dependency>=1"]
[dependency-groups]
dev = []
[build-system]
requires = ["builder==2"]
""",
        "uv.lock": b"""
[[package]]
name = "dependency"
version = "1.0"
source = { registry = "https://pypi.org/simple" }
sdist = { url = "https://files.pythonhosted.org/pkg", hash = "sha256:"""
        + b"b" * 64
        + b'" }',
        _SAMPLE: sample,
    }
    return {name: ("100644", blob) for name, blob in bodies.items()}


def test_manifest_is_deterministic_and_strict_requires_review(
    files: Files, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    result = audit.audit(files)
    assert result["ok"] and result["tracked"] == len(files)
    assert result["sample_count"] == 1
    assert result["missing_licenses"] == ["dependency", "builder"]
    assert result["review"] == [
        "confirm-sample-redistribution",
        "missing-license-metadata",
    ]
    assert result["licenses"] == {"unknown": 2, "MIT": 1}
    assert result["dependencies_by_source"] == {
        "uv.lock": 1,
        "pyproject.toml": 1,
        "frontend/package-lock.json": 1,
    }
    assert [item["file"] for item in result["files"]] == sorted(files)
    assert audit.audit(dict(reversed(files.items()))) == result
    monkeypatch.setattr(audit, "index", lambda: files)
    monkeypatch.setattr(sys, "argv", ["audit", "--strict", "--summary"])
    assert audit.main() == 2
    summary = json.loads(capsys.readouterr().out)
    assert not summary["ok"] and summary["review"] == result["review"]
    assert "files" not in summary and "dependencies" not in summary
    assert summary["manifest_sha256"] == result["manifest_sha256"]


def test_license_from_exact_distribution_only(
    files: Files, monkeypatch: pytest.MonkeyPatch
) -> None:
    msg = Message()
    msg["License-Expression"] = "MIT"
    msg["License-File"] = "LICENSE"
    dist = SimpleNamespace(version="1.0", metadata=msg)
    monkeypatch.setattr(
        audit.metadata.Distribution, "discover", lambda **kwargs: [dist]
    )
    result = audit.audit(files, installed=True)
    dep, builder, npm = result["dependencies"]
    assert dep["license_source"] == "importlib.metadata/License-Expression"
    assert dep["notice_count"] == 1 and dep["version"] == "1.0"
    assert builder["installation"] == "unlocked-build-requirement"
    assert "license" not in builder
    assert npm["license_source"] == "frontend/package-lock.json"
    assert result["missing_licenses"] == ["builder"]
    dist.version = "2"
    assert audit.audit(files, installed=True)["missing_licenses"] == [
        "dependency",
        "builder",
    ]


@pytest.mark.parametrize(
    "name",
    [
        "workspace/project.vibe",
        "backend/.env.local",
        "frontend/public/SolidCraft/embed.js",
        "tests/logs/private.json",
        "docs/archive.zip",
        "scripts/checkpoint.sqlite",
        "examples/private.step",
        "backend/api/credentials.toml",
        "docs/01-交互原型.html",
        "frontend/原型源码/view.js",
        "tests/local.json",
        "tests/workspace/private.py",
        "docs/Us" + "ers/private-marker/path.md",
    ],
)
def test_unexpected_path_not_in_output(name: str, files: Files) -> None:
    files[name] = ("100644", b"private-marker")
    result = audit.audit(files)
    assert not result["ok"] and result["blocked"][0]["reasons"] == ["unexpected-path"]
    report = json.dumps(result, ensure_ascii=False)
    assert name not in report and "private-marker" not in report


@pytest.mark.parametrize(
    "body",
    [
        b"/Us" + b"ers/private-marker",
        b"/ho" + b"me/private-marker",
        b"C:" + rb"\Users\private-marker",
        b"token" + b"=" + b"'private-marker'",
        b"bearer" + b" private-marker",
        b"ghp_" + b"private-marker" * 3,
        b"\x00private-marker",
        b"\xffprivate-marker",
        b"version https://git-lfs.github.com/spec/v1\nprivate-marker",
    ],
)
def test_reject_sensitive_or_unreadable_contents_without_echo(
    body: bytes, files: Files
) -> None:
    files["scripts/demo.py"] = ("100644", body)
    result = audit.audit(files)
    assert not result["ok"] and "private-marker" not in json.dumps(result)


@pytest.mark.parametrize(
    ("name", "before", "after"),
    [
        ("frontend/public/Lucide-LICENSE.txt", b"ISC", b"unknown"),
        ("uv.lock", b"pypi.org", b"local.test"),
        ("uv.lock", b"sha256:", b"sha256:x"),
        ("frontend/package-lock.json", b"registry.npmjs.org", b"local.test"),
        ("frontend/package-lock.json", b"a" * 86, b"aaa"),
        ("frontend/package-lock.json", b'"MIT"', b'{"unexpected":true}'),
        (_SAMPLE, b"synthetic", b"different"),
    ],
)
def test_modified_locks_notices_and_samples_are_blocked(
    name: str, before: bytes, after: bytes, files: Files
) -> None:
    files[name] = ("100644", files[name][1].replace(before, after))
    assert not audit.audit(files)["ok"]
    del files[name]
    assert not audit.audit(files)["ok"]


@pytest.mark.parametrize("fault", ["", "link", "merge", "too-big", "truncated"])
def test_index_reads_only_cached_blobs(
    monkeypatch: pytest.MonkeyPatch, fault: str
) -> None:
    oid = b"c" * 40
    body = b"one\nline"

    def git(*args: str, stdin: bytes = b"") -> bytes:
        if args == ("ls-files", "--cached", "--stage", "--full-name", "-z"):
            mode = b"120000" if fault == "link" else b"100644"
            stage = b"2" if fault == "merge" else b"0"
            return b" ".join([mode, oid, stage]) + b"\tdocs/missing.md\0"
        assert stdin == oid + b"\n"
        header = (
            oid
            + b" blob "
            + (b"20000000" if fault == "too-big" else str(len(body)).encode())
            + b"\n"
        )
        if args == ("cat-file", "--batch-check"):
            return header
        assert args == ("cat-file", "--batch") and fault in ("", "truncated")
        return header + body + (b"" if fault else b"\n")

    monkeypatch.setattr(audit, "_git", git)
    if fault:
        with pytest.raises(ValueError):
            audit.index()
    else:
        assert audit.index() == {"docs/missing.md": ("100644", body)}


@pytest.mark.parametrize(
    "fault",
    [
        "",
        "changed",
        "size",
        "other",
        "name",
        "version",
        "dup",
        "nested",
        "oversized",
        "invalid",
        "link",
        "conflict",
    ],
)
def test_only_verified_locked_wheel_metadata(
    files: Files, tmp_path: Path, fault: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    name = "dependency-1.0-py3-none-any.whl"
    path = tmp_path / name
    entry = "dependency-1.0.dist-info/METADATA"
    text = "Metadata-Version: 2.4\nName: Dependency\nVersion: 1.0\nLicense-Expression: MIT\nLicense-File: LICENSE\n"
    if fault == "name":
        text = text.replace("Dependency", "Other")
    if fault == "version":
        text = text.replace("1.0", "2.0")
    if fault == "dup":
        text += "License-Expression: ISC\n"
    if fault == "oversized":
        text += "\n" + "a" * 1024**2
    if fault == "nested":
        entry = "../" + entry
    with ZipFile(path, "w", compression=ZIP_DEFLATED) as wheel:
        wheel.writestr(entry, text)
        wheel.writestr("dependency/__init__.py", "raise RuntimeError()")
    if fault == "invalid":
        path.write_bytes(b"not-a-wheel")
    digest = sha256(path.read_bytes()).hexdigest()
    size = path.stat().st_size + (fault == "size")
    lock = f'\nwheels = [{{ url = "https://files.pythonhosted.org/{name}", hash = "sha256:{digest}", size = {size} }}]\n'
    files["uv.lock"] = ("100644", files["uv.lock"][1] + lock.encode())
    if fault == "changed":
        path.write_bytes(b"z" * size)
    if fault == "other":
        path.rename(tmp_path / "different-1.0-py3-none-any.whl")
    if fault == "link":
        (tmp_path / "alias").hardlink_to(path)
    if fault == "conflict":
        monkeypatch.setattr(audit, "_installed", lambda *_: {"license": "ISC"})
    # 未锁定的构建工具和旁路归档都不能充当证据。
    (tmp_path / "builder-2-py3-none-any.whl").write_bytes(b"opaque")
    before = {p.name for p in tmp_path.iterdir()}
    report = audit.audit(files, wheels=tmp_path, installed=fault == "conflict")
    assert before == {p.name for p in tmp_path.iterdir()}
    assert str(tmp_path) not in json.dumps(report)
    if fault == "other":
        assert report["ok"] and report["missing_licenses"] == ["dependency", "builder"]
    elif fault:
        assert not report["ok"] and report["blocked"] == [
            {"reasons": ["invalid-wheel"]}
        ]
    else:
        assert report["ok"] and report["missing_licenses"] == ["builder"]
        dep = report["dependencies"][0]
        assert dep["license"] == "MIT" and dep["notice_count"] == 1
        assert dep["license_source"] == "wheel/METADATA/License-Expression"
        assert dep["wheels"] == [{"name": name, "hash": "sha256:" + digest}]


def test_build_backend_pinned_in_release_group(files: Files) -> None:
    mode, body = files["uv.lock"]
    builder = body.replace(b"dependency", b"builder").replace(b"1.0", b"2")
    files["uv.lock"] = (mode, body + builder)
    report = audit.audit(files)
    assert report["ok"]
    assert report["dependencies"][1]["build_requirement"]
    assert report["dependencies_by_source"]["uv.lock"] == 2
    files["uv.lock"] = (mode, body + builder.replace(b'"2"', b'"3"'))
    assert not audit.audit(files)["ok"]
