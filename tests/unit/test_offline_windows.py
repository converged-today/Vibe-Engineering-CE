"""第 09、10 章 AC-070/074。合成离线介质，系统安装和提升权限全部隔离。"""

import hashlib
import subprocess
from importlib import import_module
from pathlib import Path
from types import ModuleType
from typing import Any
from unittest.mock import Mock
from zipfile import ZipFile

import pytest


@pytest.fixture
def offline(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "scripts"))
    return import_module("offline_windows")


def media(root: Path, name: str = "tool/bin.exe") -> dict[str, Any]:
    path = root / "tool.zip"
    with ZipFile(path, "x") as archive:
        archive.writestr(name, b"sample")
        # Windows 的 ZipFile 写入时会规范化反斜杠，清单须记录归档中的真实名称。
        name = archive.namelist()[0]
    return {
        "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        "files": {name: hashlib.sha256(b"sample").hexdigest()},
    }


def test_prepare_reuse_and_repair(offline: ModuleType, tmp_path: Path) -> None:
    cache = tmp_path / "客户 工具"
    spec = media(tmp_path)
    args = tmp_path, cache, "tool", spec
    assert offline.provision(*args, True) is None
    assert not cache.exists()
    first = offline.provision(*args, False)
    (tmp_path / "tool.zip").rename(tmp_path / "saved")
    assert offline.provision(*args, False) == first
    (tmp_path / "saved").rename(tmp_path / "tool.zip")
    (first / "tool/bin.exe").write_bytes(b"broken")
    second = offline.provision(*args, False)
    assert first != second
    assert (first / "tool/bin.exe").read_bytes() == b"broken"
    assert (second / "tool/bin.exe").read_bytes() == b"sample"
    assert offline.provision(*args, False) == second


@pytest.mark.parametrize(
    "name", ["../escape", "C:/escape", r"..\escape", "/escape", "a:b"]
)
def test_reject_paths(offline: ModuleType, tmp_path: Path, name: str) -> None:
    spec = media(tmp_path, name)
    cache = tmp_path / "tools"
    with pytest.raises(ValueError, match="文件名"):
        offline.provision(tmp_path, cache, "tool", spec, False)
    assert not list(cache.iterdir())


def test_bad_archive_never_published(offline: ModuleType, tmp_path: Path) -> None:
    spec = media(tmp_path)
    (tmp_path / "tool.zip").write_bytes(b"truncated")
    with pytest.raises(ValueError, match="损坏"):
        offline.provision(tmp_path, tmp_path / "tools", "tool", spec, False)
    assert not list((tmp_path / "tools").iterdir())


def test_installer_plan(
    offline: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # 唯一实际调用是 mock。缺少 WebView2，VC++ 已存在，退出安装器后重新检测。
    path = tmp_path / offline.WEB
    path.write_bytes(b"installer")
    flags = ["/silent", "/install"]
    monkeypatch.setitem(offline.SYSTEM, offline.WEB, (offline.digest(path), flags))
    run = Mock(return_value=subprocess.CompletedProcess([], 0))
    monkeypatch.setattr(subprocess, "run", run)
    monkeypatch.setattr(
        offline, "installed", Mock(side_effect=[False, True, False, True, True])
    )
    offline.prerequisites(tmp_path, True)
    run.assert_not_called()
    offline.prerequisites(tmp_path, False)
    run.assert_called_once_with([path, *flags], cwd=tmp_path, check=False)


def test_installer_integrity_and_reboot(
    offline: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    path = tmp_path / offline.VC
    path.write_bytes(b"not official")
    monkeypatch.setattr(offline, "installed", lambda name: name != offline.VC)
    run = Mock(return_value=subprocess.CompletedProcess([], 3010))
    monkeypatch.setattr(subprocess, "run", run)
    with pytest.raises(ValueError, match="校验失败"):
        offline.prerequisites(tmp_path, False)
    run.assert_not_called()
    monkeypatch.setitem(
        offline.SYSTEM,
        offline.VC,
        (offline.digest(path), offline.SYSTEM[offline.VC][1]),
    )
    with pytest.raises(ValueError, match="重启"):
        offline.prerequisites(tmp_path, False)
    assert run.call_args.args[0][1:] == ["/install", "/quiet", "/norestart"]
    run.return_value = subprocess.CompletedProcess([], 1603)
    with pytest.raises(ValueError, match="1603"):
        offline.prerequisites(tmp_path, False)
    run.return_value = subprocess.CompletedProcess([], 0)
    with pytest.raises(ValueError, match="安装后未就绪"):
        offline.prerequisites(tmp_path, False)


def test_existing_abaqus_configuration_is_preserved(
    offline: ModuleType, tmp_path: Path
) -> None:
    config = tmp_path / "abaqus.json"
    config.write_bytes(b"custom settings")
    offline.detect_abaqus(tmp_path, False)
    assert config.read_bytes() == b"custom settings"


def test_skip_incompatible_tool(offline: ModuleType, tmp_path: Path) -> None:
    old = tmp_path / "old.exe"
    old.write_bytes(b"old")
    good = tmp_path / "verified.exe"
    good.write_bytes(b"compatible")

    def verify(path: Path) -> None:
        offline.checked(path, offline.digest(good))

    assert offline.local([old, tmp_path / "missing", good], verify) == good
    assert offline.local([old], verify) is None
    assert old.read_bytes() == b"old"


def test_gmsh_relocation(offline: ModuleType, tmp_path: Path) -> None:
    spec = media(tmp_path, "gmsh/Lib/gmsh.dll")
    (tmp_path / "tool.zip").rename(tmp_path / "gmsh.zip")
    for root in ("甲", "乙 空格"):
        cache = tmp_path / root
        folder = offline.provision(tmp_path, cache, "gmsh", spec, False)
        config = (folder / "gmsh/pyvenv.cfg").read_bytes()
        assert config.startswith(f"home = {folder / 'python-nuget/tools'}\n".encode())
        assert b"\r" not in config
        assert offline.provision(tmp_path, cache, "gmsh", spec, False) == folder
