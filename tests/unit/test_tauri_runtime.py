"""第 09、10 章 AC-070、074，运行时构建的隔离回归，不下载或运行外部工具。"""

import json
import sys
from importlib import import_module
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest


@pytest.fixture
def runtime(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "scripts"))
    return import_module("tauri_runtime")


def fixture_files(folder: Path, names: list[str]) -> None:
    for name in names:
        file = folder / name
        file.parent.mkdir(exist_ok=True, parents=True)
        file.write_bytes(b"test")


def test_portable_windows_only_keeps_runtime(
    runtime: ModuleType, tmp_path: Path
) -> None:
    src, dest = tmp_path / "uv", tmp_path / "新 目录"
    fixture_files(
        src,
        [
            "python.exe",
            "python312.dll",
            "vcruntime140.dll",
            "BUILD",
            "LICENSE.txt",
            "DLLs/_sqlite3.pyd",
            "DLLs/sqlite3.dll",
            "DLLs/_testcapi.pyd",
            "Lib/os.py",
            "Lib/site-packages/private.py",
            "Scripts/pip.exe",
            "Lib/ensurepip/__init__.py",
        ],
    )
    exe, site = runtime.interpreter(src, dest, True)
    assert exe == dest / "python.exe"
    assert site == dest / "Lib/site-packages"
    assert not site.exists()
    assert {x.relative_to(dest).as_posix() for x in dest.rglob("*") if x.is_file()} == {
        "python.exe",
        "python312.dll",
        "vcruntime140.dll",
        "BUILD",
        "LICENSE.txt",
        "DLLs/_sqlite3.pyd",
        "DLLs/sqlite3.dll",
        "Lib/os.py",
        "python312._pth",
    }
    assert (dest / "python312._pth").read_text().splitlines() == [
        "Lib",
        "DLLs",
        "Lib/site-packages",
    ]


def test_mac_skips_development_paths(runtime: ModuleType, tmp_path: Path) -> None:
    src, dest = tmp_path / "临时 构建", tmp_path / "应用"
    config = "lib/python3.12/_sysconfigdata__darwin_darwin.py"
    fixture_files(
        src,
        [
            "bin/python3.12",
            "BUILD",
            "lib/python3.12/LICENSE.txt",
            "lib/libpython3.12.dylib",
            "lib/python3.12/__pycache__/site.pyc",
            config,
        ],
    )
    prefix = json.dumps(str(src), ensure_ascii=False)
    (src / config).write_text(f"build_time_vars = {{'prefix': {prefix}}}", "utf-8")
    exe, site = runtime.interpreter(src, dest, False)
    assert exe == dest / "bin/python3.12"
    assert site == dest / "lib/python3.12/site-packages"
    assert (dest / "lib/python3.12/LICENSE.txt").exists()
    assert not (dest / "lib/libpython3.12.dylib").exists()
    assert not list(dest.rglob("*.pyc"))
    assert prefix not in (dest / config).read_text("utf-8")
    assert prefix in (src / config).read_text("utf-8")


@pytest.mark.parametrize("notice", ["COPYING", "licenses/LICENSE.md"])
def test_keep_native_modules_without_build_scripts(
    runtime: ModuleType, tmp_path: Path, notice: str
) -> None:
    src, dest = tmp_path / "wheels", tmp_path / "site"
    info = "reader-1.0.dist-info/"
    files = [
        "reader/read.py",
        "reader/_parse.pyd",
        "reader/parse.dll",
        "reader/lib.dylib",
        "reader/_parse.so",
        info + "METADATA",
        info + notice,
    ]
    discard = [
        "bin/read",
        "Scripts/read.exe",
        "reader/tool.h",
        "reader/.agents/demo.md",
    ]
    fixture_files(src, files + discard)
    record = info + "RECORD"
    (src / record).write_text("".join(f"{name},,\n" for name in files + discard))
    runtime.copy_wheels(src, dest)
    assert all((dest / name).exists() for name in files)
    assert not any((dest / name).exists() for name in discard)
    assert (dest / record).read_text() == "".join(f"{name},,\n" for name in files)
    (src / (info + notice)).unlink()
    with pytest.raises(ValueError, match="许可"):
        runtime.copy_wheels(src, tmp_path / "bad")


def test_reuse_only_complete_build(
    runtime: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(sys, "platform", "darwin")
    calls: list[tuple[Any, ...]] = []

    def uv(*args: Any) -> None:
        calls.append(args)
        if args[0] == "python":
            src = args[args.index("--install-dir") + 1] / (
                args[-1] + "-macos-aarch64-none"
            )
            fixture_files(
                src, ["bin/python3.12", "lib/python3.12/LICENSE.txt", "BUILD"]
            )
        if args[0] == "pip":
            dst = args[args.index("--target") + 1]
            fixture_files(dst, ["reader.dist-info/LICENSE", "reader.dist-info/RECORD"])

    monkeypatch.setattr(runtime, "uv", uv)
    monkeypatch.setattr(runtime, "smoke", lambda *args: None)
    target = runtime.build(tmp_path)
    assert runtime.build(tmp_path) == target
    assert len(calls) == 3
    assert {"--no-registry", "--no-bin"} <= set(calls[0])
    assert {"--no-default-groups", "--locked", "--no-emit-project"} <= set(calls[1])
    assert {"--require-hashes", "--only-binary"} <= set(calls[2])
    (target / "bin/python3.12").write_bytes(b"modified")
    with pytest.raises(ValueError, match="已被修改"):
        runtime.build(tmp_path)
    assert (target / "bin/python3.12").read_bytes() == b"modified"
    assert len(calls) == 3


def test_cross_windows_checks_target_without_running_windows(
    runtime: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(sys, "platform", "darwin")
    calls: list[tuple[Any, ...]] = []
    checked: list[Path] = []

    def uv(*args: Any) -> None:
        calls.append(args)
        if args[0] == "python":
            src = args[args.index("--install-dir") + 1] / args[-1]
            fixture_files(src, ["python.exe", "BUILD", "LICENSE.txt", "DLLs/_ssl.pyd"])

    def forbid(*args: object) -> None:
        pytest.fail("交叉构建不能运行 Windows 程序")

    monkeypatch.setattr(runtime, "uv", uv)
    monkeypatch.setattr(runtime, "smoke", forbid)
    monkeypatch.setattr(runtime, "check_win_core", checked.append)
    monkeypatch.setattr(
        runtime, "check_win_payload", lambda folder, site: checked.append(site)
    )
    target = runtime.build(tmp_path, target="windows-x86_64")
    assert (target / "python.exe").is_file()
    assert calls[0][-1].endswith("windows-x86_64-none")
    for args in calls[1:]:
        assert args[args.index("--python") + 1] == Path(sys.executable)
    assert (
        calls[-1][calls[-1].index("--python-platform") + 1] == "x86_64-pc-windows-msvc"
    )
    assert checked[1] == checked[0] / "Lib/site-packages"


def test_reject_wrong_core_or_incompatible_module(
    runtime: ModuleType, tmp_path: Path
) -> None:
    fixture_files(tmp_path, ["python.exe"])
    with pytest.raises(ValueError, match="CPython"):
        runtime.check_win_core(tmp_path)

    site = tmp_path / "Lib/site-packages"
    fixture_files(
        site,
        [
            "fastapi/__init__.py",
            "uvicorn/__init__.py",
            "pydantic_core/_pydantic_core.cp312-win_amd64.pyd",
            "pymupdf/_mupdf.pyd",
            "pymupdf/_extra.pyd",
            "pymupdf/mupdfcpp64.dll",
        ],
    )
    with pytest.raises(ValueError, match="x64"):
        runtime.check_win_payload(tmp_path, site)
