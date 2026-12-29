"""AC-074。仅在内存中构造合成索引，不要求本机拥有 Git 仓库或已安装依赖。"""

import importlib.util
import json
import sys
import tarfile
from base64 import b64encode
from email.message import Message
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from types import ModuleType, SimpleNamespace
from zipfile import ZIP_DEFLATED, ZipFile

import pytest

type Files = dict[str, tuple[str, bytes]]
_script = Path(__file__).resolve().parents[2] / "scripts/release_audit.py"
_spec = importlib.util.spec_from_file_location("release_audit", _script)
assert _spec and _spec.loader
audit = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(audit)
_SAMPLE = "examples/personal-v1/example.step"


def crate(name: str, *, declared: str | None = None) -> bytes:
    out = BytesIO()
    manifest = f'[package]\nname = "{declared or name}"\nversion = "2.0.0"\nlicense = "MIT"\n'.encode()
    with tarfile.open(mode="w:gz", fileobj=out) as tar:
        member = tarfile.TarInfo(f"{name}-2.0.0/Cargo.toml")
        member.size = len(manifest)
        tar.addfile(member, BytesIO(manifest))
    return out.getvalue()


@pytest.fixture
def files(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Files:
    manifest = {
        "name": "example",
        "license": "AGPL-3.0-only",
        "dependencies": {},
        "devDependencies": {"@tauri-apps/cli": "2.0.0"},
    }
    lock = {
        "": manifest,
        "node_modules/@tauri-apps/cli": {
            "version": "2.0.0",
            "license": "MIT",
            "resolved": "https://registry.npmjs.org/@tauri-apps/cli/-/cli-2.0.0.tgz",
            "integrity": "sha512-" + "a" * 86 + "==",
        },
    }
    sample = b"synthetic"
    catalog = f"{_SAMPLE}:{sha256(sample).hexdigest()}\n".encode()
    monkeypatch.setattr(audit, "_MODELS", sha256(catalog).hexdigest())
    origins = json.dumps(
        {
            "samples": [
                {
                    "file": _SAMPLE,
                    "sha256": sha256(sample).hexdigest(),
                    "redistribution": None,
                }
            ],
            "assets": [],
        }
    ).encode()
    monkeypatch.setattr(audit, "_REGISTER_SHA", sha256(origins).hexdigest())
    monkeypatch.setenv("CARGO_HOME", str(tmp_path / "cargo"))
    cache = tmp_path / "cargo/registry/cache/index.crates.io-fixture"
    cache.mkdir(parents=True)
    cargo_lock = """version = 4
[[package]]
name = "example"
version = "0.1.0"
dependencies = ["tauri", "tauri-build"]
"""
    for name in ("tauri", "tauri-build"):
        archive = crate(name)
        (cache / f"{name}-2.0.0.crate").write_bytes(archive)
        cargo_lock += f"""[[package]]
name = "{name}"
version = "2.0.0"
source = "{audit._CRATES}"
checksum = "{sha256(archive).hexdigest()}"
"""
    icon = b"<svg/>"
    monkeypatch.setattr(audit, "_TAURI_ICON_SHA", sha256(icon).hexdigest())
    bodies = {
        **dict.fromkeys(audit._DESKTOP, b"code"),
        audit._TAURI_ICON: icon,
        audit._CARGO: cargo_lock.encode(),
        "src-tauri/Cargo.toml": b"""
[package]
name = "example"
version = "0.1.0"
license = "AGPL-3.0-only"
publish = false
[build-dependencies]
tauri-build = { version = "2" }
[dependencies]
tauri = "2"
""",
        "src-tauri/tauri.conf.json": json.dumps(
            {
                "app": {"security": {"capabilities": []}},
                "bundle": {
                    "resources": ["runtime/"],
                    "windows": {"nsis": {"installerHooks": "windows-hooks.nsh"}},
                },
            }
        ).encode(),
        audit.REGISTER: origins,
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
    assert result["missing_licenses"] == [
        "dependency",
        "builder",
        "tauri",
        "tauri-build",
    ]
    assert result["review"] == [
        "confirm-sample-redistribution",
        "missing-license-metadata",
    ]
    assert result["licenses"] == {"unknown": 4, "MIT": 1}
    assert result["dependencies_by_source"] == {
        "uv.lock": 1,
        "pyproject.toml": 1,
        "frontend/package-lock.json": 1,
        "src-tauri/Cargo.lock": 2,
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
    dep, builder, npm, tauri, build = result["dependencies"]
    assert dep["license_source"] == "importlib.metadata/License-Expression"
    assert dep["notice_count"] == 1 and dep["version"] == "1.0"
    assert builder["installation"] == "unlocked-build-requirement"
    assert "license" not in builder
    assert npm["license_source"] == "frontend/package-lock.json"
    assert tauri["license_source"] == build["license_source"] == "crate/Cargo.toml"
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
        "src-tauri/.build/local.py",
        "src-tauri/target/debug/build.rs",
        "src-tauri/.cargo/config.toml",
        "src-tauri/gen/schemas/capabilities.json",
        "src-tauri/runtime/entry.py",
        "src-tauri/icons/icon.ico",
        "src-tauri/src/extra.rs",
        "src-tauri/src/extra.js",
        "src-tauri/tests/extra.mjs",
        "src-tauri/extra.nsh",
        "VibeEngineering-Tauri-copy.command",
        "Vibe Engineering Tauri.app",
        "scripts/extra.rs",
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
        ("frontend/package-lock.json", b'"version": "2.0.0"', b'"version": "2.1.0"'),
        ("src-tauri/Cargo.toml", b"publish = false", b"publish = true"),
        ("src-tauri/Cargo.toml", b'tauri = "2"', b'tauri = "2.1"'),
        (
            "src-tauri/Cargo.toml",
            b'tauri = "2"',
            b'tauri = {version="2", path="local"}',
        ),
        (
            "src-tauri/Cargo.toml",
            b'version = "2" }',
            b'version = "2", registry="local" }',
        ),
        ("src-tauri/Cargo.toml", b"[dependencies]", b"[patch.crates-io]"),
        (audit._CARGO, b"version = 4", b"version = 3"),
        (audit._CARGO, b"registry+", b"git+"),
        (audit._CARGO, b"rust-lang", b"rust-lang-alt"),
        (audit._CARGO, b'checksum = "', b'checksum = "a'),
        (audit._CARGO, b"checksum = ", b"typo = "),
        (audit._CARGO, b"0.1.0", b"0.1.1"),
        (audit._CARGO, b'"tauri", "tauri-build"', b'"tauri", "tauri"'),
        (audit._CARGO, b'"tauri", "tauri-build"', b'"tauri", "missing"'),
        (audit._TAURI_ICON, b"svg", b"svg onload='unsafe'"),
        ("src-tauri/tauri.conf.json", b"runtime/", b"../workspace/"),
        ("src-tauri/tauri.conf.json", b"windows-hooks.nsh", b"../extra.nsh"),
        (
            "src-tauri/tauri.conf.json",
            b'"capabilities": []',
            b'"capabilities": ["all"]',
        ),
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


@pytest.mark.parametrize(
    "name", [audit._NSIS_HOOK, "src-tauri/tests/exit.mjs", "scripts/tauri_runtime.py"]
)
def test_desktop_release_requires_complete_sources(name: str, files: Files) -> None:
    del files[name]
    assert audit.audit(files)["blocked"] == [
        {"reasons": ["missing-release-files"], "missing": [name]}
    ]


def test_cargo_requires_complete_unambiguous_dependency_graph(files: Files) -> None:
    body = files[audit._CARGO][1]
    extra = body[body.rindex(b"[[package]]") :].replace(b"2.0.0", b"2.1.0")
    files[audit._CARGO] = ("100644", body + extra)
    assert not audit.audit(files)["ok"]
    body = body.replace(b'"tauri-build"]', b'"tauri-build 2.0.0"]')
    files[audit._CARGO] = ("100644", body + extra)
    assert not audit.audit(files)["ok"]  # 无引用的版本
    body = body.replace(
        b'name = "tauri"', b'name = "tauri"\ndependencies = ["tauri-build 2.1.0"]'
    )
    files[audit._CARGO] = ("100644", body + extra)
    assert audit.audit(files)["dependencies_by_source"][audit._CARGO] == 3
    files[audit._CARGO] = ("100644", body)
    assert not audit.audit(files)["ok"]


@pytest.mark.parametrize("fault", ["missing", "digest", "archive", "name", "symlink"])
def test_rust_license_requires_verified_cache(
    files: Files, tmp_path: Path, fault: str
) -> None:
    path = next(tmp_path.rglob("tauri-2.0.0.crate"))
    original = path.read_bytes()
    if fault == "missing":
        path.unlink()
    elif fault == "symlink":
        try:
            path.symlink_to(path.rename(tmp_path / "moved.crate"))
        except OSError as exc:
            if getattr(exc, "winerror", None) == 1314:
                pytest.skip("当前 Windows 用户没有创建符号链接的权限")
            raise
    elif fault == "digest":
        path.write_bytes(original + b"unexpected")
    else:
        data = b"invalid" if fault == "archive" else crate("tauri", declared="other")
        path.write_bytes(data)
        files[audit._CARGO] = (
            "100644",
            files[audit._CARGO][1].replace(
                sha256(original).hexdigest().encode(), sha256(data).hexdigest().encode()
            ),
        )
    assert audit.audit(files)["ok"]  # 默认审计不读取本机缓存
    result = audit.audit(files, installed=True)
    assert str(tmp_path) not in json.dumps(result)
    if fault == "missing":
        assert result["ok"] and "tauri" in result["missing_licenses"]
    else:
        assert result["blocked"] == [{"reasons": ["invalid-lock-or-notice"]}]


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
        assert report["ok"] and report["missing_licenses"] == [
            "dependency",
            "builder",
            "tauri",
            "tauri-build",
        ]
    elif fault:
        assert not report["ok"] and report["blocked"] == [
            {"reasons": ["invalid-wheel"]}
        ]
    else:
        assert report["ok"] and report["missing_licenses"] == [
            "builder",
            "tauri",
            "tauri-build",
        ]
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


@pytest.fixture
def source(monkeypatch: pytest.MonkeyPatch, files: Files) -> ModuleType:
    """仅用合成 STEP、手册、图、图标、许可与 Git，不读取仓库中的受限原件。"""
    monkeypatch.setitem(sys.modules, "release_audit", audit)
    spec = importlib.util.spec_from_file_location(
        "export_source", _script.with_name("export_source.py")
    )
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    def add(key: str, raw: bytes) -> None:
        files[key] = ("100644", raw)

    lock = files["uv.lock"][1]
    add("uv.lock", lock + lock.replace(b"dependency", b"builder").replace(b"1.0", b"2"))
    monkeypatch.setattr(audit, "_installed", lambda *_: {"license": "MIT"})
    add(audit._ICON, b"test mock site icon")
    monkeypatch.setattr(audit, "_ICON_SHA", sha256(files[audit._ICON][1]).hexdigest())
    png = b"test mock PNG source"
    add(
        audit.PREVIEWS,
        b'window.VE_ASSETS={"box":"data:image/png;base64,' + b64encode(png) + b'"};',
    )
    book = b"<html>example handbook</html>\n<!--\nthree.js authors Lucide Icons Cole Bemis\n-->"
    add(
        audit.CAE,
        b'const before=1\nconst handbook27="' + b64encode(book) + b'"\nconst after=2\n',
    )
    origin = "a" * 40
    sample_files = [_SAMPLE, audit._ICON, audit.PREVIEWS, audit.CAE]

    def record(key: str) -> dict[str, object]:
        body = book if key == audit.CAE else files[key][1]
        row: dict[str, object] = {
            "file": key,
            "sha256": sha256(body).hexdigest(),
            "redistribution": None,
            "first_commit": origin,
            "git_author": "A",
        }
        if key == audit.PREVIEWS:
            row["images"] = [{"name": "box", "sha256": sha256(png).hexdigest()}]
        return row

    registry = json.dumps(
        {"samples": [record(_SAMPLE)], "assets": [record(k) for k in sample_files[1:]]}
    ).encode()
    add(audit.REGISTER, registry)
    monkeypatch.setattr(audit, "_REGISTER_SHA", sha256(registry).hexdigest())
    original = files.copy()

    def git(*args: str) -> bytes:
        if args[0] == "log":
            return ("@" + origin + " A\n" + "\n".join(sample_files)).encode()
        assert args[:2] == ("cat-file", "blob")
        return original[args[2].removeprefix(origin + ":")][1]

    monkeypatch.setattr(audit, "_git", git)
    return module


def test_clean_export_is_reproducible_and_retains_notices(
    files: Files, source: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    original = files.copy()
    raw = source.build(files)
    assert raw == source.build(dict(reversed(files.items())))
    result = source.verify(raw, sha256(raw).hexdigest())
    assert result["removed_samples"] == 1 and result["dependencies"] == 5
    public = source._read(raw)
    assert _SAMPLE not in public and audit._ICON not in public
    assert public[audit.PREVIEWS][1] == source.EMPTY
    assert (
        public[audit.CAE][1]
        == b"const before=1\nconst handbook27=null\nconst after=2\n"
    )
    assert b"three.js authors" in public[source.NOTICE][1]
    assert files == original
    assert audit.audit(files, history=True, installed=True)["review"] == source.PENDING
    target = tmp_path / "中文 目录.zip"
    monkeypatch.setattr(audit, "index", lambda: files)
    monkeypatch.setattr(sys, "argv", ["export", "build", str(target)])
    assert source.main() == 0 and target.read_bytes() == raw
    assert source.main() == 2 and target.read_bytes() == raw
    monkeypatch.setattr(
        sys, "argv", ["export", "verify", str(target), "--sha256", result["sha256"]]
    )
    assert source.main() == 0


@pytest.mark.parametrize(
    "fault", ["self-issued", "book", "history", "copy", "encoded", "license", "leak"]
)
def test_export_rejects_missing_provenance_duplicates_and_unrelated_blockers(
    files: Files, source: ModuleType, monkeypatch: pytest.MonkeyPatch, fault: str
) -> None:
    if fault == "self-issued":
        files[audit.REGISTER] = (
            "100644",
            files[audit.REGISTER][1].replace(b"null", b'"MIT"'),
        )
    if fault == "book":
        files[audit.CAE] = (
            "100644",
            files[audit.CAE][1].replace(b"handbook27", b"handbook"),
        )
    if fault == "history":
        monkeypatch.setattr(audit, "_git", lambda *_: b"")
    if fault == "copy":
        files["docs/copied.md"] = ("100644", b"copy " + files[_SAMPLE][1])
    if fault == "encoded":
        files["frontend/src/demo.js"] = ("100644", b64encode(files[_SAMPLE][1]))
    if fault == "license":
        monkeypatch.setattr(audit, "_installed", lambda *_: {})
    if fault == "leak":
        files["scripts/local.py"] = ("100644", b"/ho" + b"me/private-marker")
    with pytest.raises(ValueError):
        source.build(files)


@pytest.mark.parametrize(
    "fault",
    [
        "sha",
        "sample",
        "traversal",
        "case",
        "link",
        "notice",
        "license",
        "zip",
        "handbook",
    ],
)
def test_clean_archive_verification_is_independent(
    files: Files, source: ModuleType, fault: str
) -> None:
    raw = source.build(files)
    body = source._read(raw)
    if fault == "sample":
        body[_SAMPLE] = files[_SAMPLE]
    if fault == "traversal":
        body["../README.md"] = body["README.md"]
    if fault == "case":
        body["scripts/Name.py"] = body["scripts/name.py"] = ("100644", b"ok")
    if fault == "link":
        body["README.md"] = ("120000", b"target")
    if fault == "notice":
        body[source.NOTICE] = ("100644", b"unknown")
    if fault == "license":
        report = json.loads(body[source.MANIFEST][1])
        report["dependencies"][0]["license"] = ""
        body[source.MANIFEST] = ("100644", json.dumps(report).encode())
    if fault == "handbook":
        body[audit.CAE] = files[audit.CAE]
    raw = source._zip(body) + (b"extra" if fault == "zip" else b"")
    with pytest.raises(ValueError):
        source.verify(raw, "0" * 64 if fault == "sha" else sha256(raw).hexdigest())


def test_skip_only_a_registered_omission_in_a_source_only_tree(
    files: Files,
    source: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    import sample_inputs

    clean = source._read(source.build(files))
    monkeypatch.setattr(sample_inputs, "ROOT", tmp_path)
    monkeypatch.setattr(sample_inputs, "REGISTER_SHA", audit._REGISTER_SHA)
    required = tmp_path / _SAMPLE
    public = tmp_path / source.MANIFEST
    registry = tmp_path / audit.REGISTER
    registry.parent.mkdir()
    registry.write_bytes(clean[audit.REGISTER][1])
    with pytest.raises(FileNotFoundError):
        sample_inputs.sample_file(required).read_bytes()
    public.write_bytes(clean[source.MANIFEST][1])
    with pytest.raises(pytest.skip.Exception, match="example.step"):
        sample_inputs.sample_file(required)
    with pytest.raises(FileNotFoundError):
        sample_inputs.sample_file(required.with_name("wrong.step")).read_bytes()
    manifest = json.loads(public.read_bytes())
    manifest["omitted_from"][_SAMPLE] = "0" * 64
    public.write_text(json.dumps(manifest))
    with pytest.raises(ValueError, match="剔除清单"):
        sample_inputs.sample_file(required)
    public.write_bytes(clean[source.MANIFEST][1])
    (tmp_path / ".git").mkdir()
    with pytest.raises(FileNotFoundError):
        sample_inputs.sample_file(required).read_bytes()
