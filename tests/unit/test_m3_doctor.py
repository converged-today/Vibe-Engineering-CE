"""临时依赖、版本和原件检查。测试不启动任何外部程序。"""

import json
import subprocess
from hashlib import sha256
from importlib import import_module
from pathlib import Path
from types import ModuleType
from typing import Any
from unittest.mock import Mock

import pytest


@pytest.fixture
def doctor(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "scripts"))
    module = import_module("m3_doctor")
    monkeypatch.setattr(module.shutil, "which", lambda name: None)
    monkeypatch.setattr(
        module.subprocess, "run", Mock(side_effect=AssertionError("禁止执行"))
    )
    return module


def _put(path: Path, data: bytes | dict[str, Any]) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    raw = data if isinstance(data, bytes) else json.dumps(data).encode()
    path.write_bytes(raw)
    return sha256(raw).hexdigest()


def _state(folder: Path) -> dict[Path, tuple[int, bytes]]:
    return {
        p: (p.stat().st_mtime_ns, p.read_bytes() if p.is_file() else b"")
        for p in folder.rglob("*")
    }


def test_pins_match_runtime(doctor: ModuleType) -> None:
    modal, cad = import_module("m0_modal"), import_module("m3_native_check")
    assert (doctor.BACKEND_SHA, doctor.CCX_SHA) == (modal.BACKEND_SHA, modal.CCX_SHA)
    assert (doctor.NATIVE_SHA, doctor.STEP_SHA) == (cad.NATIVE["R04"], cad.STEP["R04"])
    assert (doctor.EMBED_SHA, doctor.DATA_SHA) == (cad.EMBED, cad.DATA)


def test_cli_missing_base_lists_all_without_creating_files(
    tmp_path: Path, doctor: ModuleType, capsys: pytest.CaptureFixture[str]
) -> None:
    base = tmp_path / "空 目录"
    assert doctor.main(["--base", str(base)]) == 1
    stdout, stderr = capsys.readouterr()
    doc = json.loads(stdout)
    assert not stderr and not doc["ok"] and "未通过" in doc["summary"]
    assert doc["failed"] == len(doc["checks"]) == 14
    assert all(c["detail"] and c["path"] and not c["ok"] for c in doc["checks"])
    assert not base.exists()


def test_cli_corrupt_hashes_and_malformed_config_are_independent(
    tmp_path: Path, doctor: ModuleType
) -> None:
    raw = tmp_path / "outputs/Vibe-Engineering-CE" / doctor.R04 / "native"
    _put(raw / "R04.native.json", b"wrong")
    _put(tmp_path / ".local/CalculiX/2.24/ccx.exe", b"wrong executable")
    _put(tmp_path / "Vibe-Engineering-CE/frontend/package-lock.json", b"{")
    _put(tmp_path / "Vibe-Engineering-CE/uv.lock", b"not a lockfile")
    before = _state(tmp_path)
    checks = {c["id"]: c for c in doctor.doctor(tmp_path)["checks"]}
    for key in ("ccx", "native"):
        assert not checks[key]["ok"] and "摘要不符" in checks[key]["detail"]
    assert not checks["ce"]["ok"] and not checks["frontend"]["ok"]
    assert before == _state(tmp_path)


def test_public_report_does_not_substitute_another_file(
    tmp_path: Path, doctor: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    revisions = {}
    for name in ("R04", "R05"):
        revisions[name] = {
            "native_sha256": _put(tmp_path / f"{name}.native.json", {"name": name}),
            "step_sha256": _put(tmp_path / f"{name}.step", name.encode()),
        }
    geo = {
        "native_report_sha256": _put(
            tmp_path / "native.json", {"revisions": revisions}
        ),
        "revisions": revisions,
    }
    monkeypatch.setattr(doctor, "GEOMETRY_SHA", _put(tmp_path / "geometry.json", geo))
    assert doctor._public(tmp_path)["sha256"] == doctor.GEOMETRY_SHA
    _put(tmp_path / "R04.step", b"R05")
    with pytest.raises(ValueError, match="R04.step"):
        doctor._public(tmp_path)


def test_review_checks_run_and_output_bytes(
    tmp_path: Path, doctor: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    run = "Rztnykz9i"
    job = tmp_path / "jobs/J1"
    deck = b"test input"
    inp = _put(tmp_path / "source/R04.inp", deck)
    submission = "jobs/J1/work/v001/.submission/model.inp"
    for name in ("input/R04.inp", "work/v001/R04.inp", f"run/{run}/R04.inp"):
        _put(job / name, deck)
    _put(tmp_path / submission, deck)
    review = {
        "revision": "R04",
        "source_sha256": {"R04.inp": inp},
        "submission_path": submission,
        "precheck_sha256": _put(tmp_path / "precheck.json", {}),
    }
    ref = _put(tmp_path / "review.json", review)
    monkeypatch.setattr(doctor, "REVIEW_SHA", ref)
    ticket = {"run_id": run, "idempotency_key": ref}
    _put(tmp_path / "ticket.json", {"ticket": ticket})
    _put(tmp_path / "jobs/queue/tickets/Q1.json", ticket)
    _put(tmp_path / "raw.json", {"run_id": run})
    _put(job / "job.json", {"id": "J1"})
    _put(job / "review/confirm-001.json", {"synthetic": True})
    _put(
        tmp_path / "confirmation.json",
        {"review_sha256": ref, "confirmation": {"synthetic": True}},
    )
    field = "results/mode.vtu"
    result = {
        "run_id": run,
        "job_id": "J1",
        "ticket_id": "Q1",
        "review_sha256": ref,
        "sha256": {field: _put(job / field, b"test field")},
    }
    monkeypatch.setattr(doctor, "RESULT_SHA", _put(tmp_path / "result.json", result))
    assert doctor._review(tmp_path)["run_id"] == run
    _put(job / field, b"other run")
    with pytest.raises(ValueError, match="mode.vtu"):
        doctor._review(tmp_path)
    _put(tmp_path / "result.json", {**result, "run_id": "other"})
    with pytest.raises(ValueError, match="result.json"):
        doctor._review(tmp_path)


def test_archive_requires_pinned_manifest(
    tmp_path: Path, doctor: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "manifest.json"
    digest = _put(tmp_path / "R04.json", b"old")
    monkeypatch.setattr(
        doctor, "MANIFEST_SHA", _put(path, {"sha256": {"R04.json": digest}})
    )
    assert doctor._archive(tmp_path)["sha256"] == doctor.MANIFEST_SHA
    new = _put(tmp_path / "R04.json", b"new")
    _put(path, {"sha256": {"R04.json": new}})
    with pytest.raises(ValueError, match="manifest.json"):
        doctor._archive(tmp_path)


def test_editor_checks_compiled_data_and_build(
    tmp_path: Path, doctor: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    build = tmp_path / "build.json"
    _put(build, {"version": "0.64.0-4eaee762965508a4"})
    monkeypatch.setattr(doctor, "EMBED_SHA", _put(tmp_path / "embed.js", b"embed"))
    _put(tmp_path / "data/b.js", b"2")
    _put(tmp_path / "data/a.js", b"1")
    monkeypatch.setattr(doctor, "DATA_SHA", sha256(b"a.js1b.js2").hexdigest())
    assert doctor._editor(tmp_path)["chunks"] == 2
    _put(tmp_path / "data/a.js", b"3")
    with pytest.raises(ValueError, match="模块"):
        doctor._editor(tmp_path)
    _put(build, {"version": "wrong"})
    with pytest.raises(ValueError, match="编译版"):
        doctor._editor(tmp_path)


def test_baseline_normalizes_only_crlf(
    tmp_path: Path, doctor: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "vibecae/__init__.py"
    _put(path, b"raise AssertionError\r\n")
    reference = sha256(b"__init__.py" + sha256(b"raise AssertionError\n").digest())
    monkeypatch.setattr(doctor, "BACKEND_SHA", reference.hexdigest())
    assert doctor._backend(tmp_path)["files"] == 1
    _put(path, b"raise RuntimeError\n")
    with pytest.raises(ValueError, match="参考源码"):
        doctor._backend(tmp_path)


def test_gmsh_checks_version_module_and_dll(
    tmp_path: Path, doctor: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    site = tmp_path / "Lib/site-packages"
    _put(tmp_path / "Scripts/python.exe", b"MZ")
    _put(tmp_path / "pyvenv.cfg", b"version_info = 3.12.10\nhome = C:/Python312\n")
    _put(site / "gmsh.py", b"raise AssertionError")
    meta = site / "gmsh-4.15.2.dist-info/METADATA"
    _put(meta, b"Name: gmsh\nVersion: 4.15.2\n")
    binary = doctor._binary

    def local(path: Path) -> None:
        if path != Path("C:/Python312/python.exe"):
            binary(path)

    monkeypatch.setattr(doctor, "_binary", local)
    with pytest.raises(FileNotFoundError):
        doctor._gmsh(tmp_path)
    _put(tmp_path / "Lib/gmsh-4.15.dll", b"MZ")
    assert doctor._gmsh(tmp_path)["packages"]["gmsh"] == "4.15.2"
    _put(meta, b"Name: gmsh\nVersion: 4.14.1\n")
    with pytest.raises(ValueError, match="4.14.1"):
        doctor._gmsh(tmp_path)


def test_browser_uses_bridge_cache_and_required_revision(
    tmp_path: Path, doctor: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    # 沙箱的 pytest 临时目录本身可能接近 MAX_PATH，测试副本使用 Windows 扩展长度路径。
    cache = (
        Path("\\\\?\\" + str(tmp_path)) if tmp_path.drive.endswith(":") else tmp_path
    )
    monkeypatch.setenv("LOCALAPPDATA", str(cache))
    monkeypatch.setenv("PLAYWRIGHT_BROWSERS_PATH", str(tmp_path / "ignored"))
    config = tmp_path / "node_modules/playwright-core/browsers.json"
    shell = {
        "name": "chromium-headless-shell",
        "revision": "1255",
        "browserVersion": "159",
    }
    _put(config, {"browsers": [shell]})
    exe = (
        cache
        / "ms-playwright/chromium_headless_shell-1255/chrome-headless-shell-win64/chrome-headless-shell.exe"
    )
    _put(exe, b"MZ")
    assert doctor._browser(tmp_path)["path"] == str(exe)
    _put(config, {"browsers": [{**shell, "revision": "1256"}]})
    with pytest.raises(FileNotFoundError):
        doctor._browser(tmp_path)


def test_ce_rejects_editable_install_pointing_to_other_checkout(
    tmp_path: Path, doctor: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    folder = tmp_path / ".venv"
    deps = ("fastapi", "pydantic", "pydantic-core", "uvicorn", "pytest", "httpx2")
    _put(
        tmp_path / "uv.lock",
        "".join(
            f'[[package]]\nname = "{name}"\nversion = "1"\n' for name in deps
        ).encode(),
    )
    python = Mock(return_value={})
    monkeypatch.setattr(doctor, "_python", python)
    _put(
        folder / "Lib/site-packages/vibe_engineering_ce.pth",
        str(tmp_path / "other").encode(),
    )
    with pytest.raises(ValueError, match="其他后端"):
        doctor._ce(folder)
    assert python.call_args.args[1] == dict.fromkeys(deps, "1")


def test_frontend_requires_installed_versions_from_lock(
    tmp_path: Path, doctor: ModuleType
) -> None:
    manifest = {"dependencies": {"react": "^19"}, "devDependencies": {"vite": "^8"}}
    _put(tmp_path / "package.json", manifest)
    packages: dict[str, Any] = {"": manifest}
    for name in (
        "react",
        "vite",
        "typescript",
        "playwright",
        "playwright-core",
        "@playwright/test",
    ):
        key = "node_modules/" + name
        packages[key] = {"version": "1"}
        _put(tmp_path / key / "package.json", {"name": name, "version": "1"})
    _put(tmp_path / "package-lock.json", {"packages": packages})
    for entry in (
        "@playwright/test/index.js",
        "playwright/index.js",
        "vite/bin/vite.js",
        "typescript/bin/tsc",
    ):
        _put(tmp_path / "node_modules" / entry, b"throw Error()")
    assert doctor._frontend(tmp_path)["packages"]["vite"] == "1"
    _put(tmp_path / "node_modules/vite/package.json", {"name": "vite", "version": "2"})
    with pytest.raises(ValueError, match="锁文件"):
        doctor._frontend(tmp_path)


@pytest.mark.parametrize("version", ["v24.15.0", "v23.12.0", "invalid"])
def test_node_only_requests_version(
    tmp_path: Path, doctor: ModuleType, monkeypatch: pytest.MonkeyPatch, version: str
) -> None:
    node = tmp_path / "node.exe"
    _put(node, b"MZ")
    monkeypatch.setenv("NODE_OPTIONS", "--require=bad")
    run = Mock(return_value=subprocess.CompletedProcess([], 0, version))
    monkeypatch.setattr(doctor.subprocess, "run", run)
    if version.startswith("v24."):
        assert doctor._node(node)["version"] == version
    else:
        with pytest.raises(ValueError, match="Node.js"):
            doctor._node(node)
    run.assert_called_once()
    assert run.call_args.args == ([str(node), "--version"],)
    assert "NODE_OPTIONS" not in run.call_args.kwargs["env"]
