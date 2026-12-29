"""AC-073、074。仅用合成文本检查离线构建清单，不生成密钥或执行升级。"""

import base64
import json
import subprocess
import sys
from importlib import import_module
from pathlib import Path
from types import ModuleType

import pytest

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"
BASE = "https://example.invalid/releases/v2.1.0"
MAC = "darwin-aarch64"
WIN = "windows-x86_64"


@pytest.fixture
def updates(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    monkeypatch.syspath_prepend(str(SCRIPTS))
    return import_module("tauri_updates")


def asset(path: Path, version: str = "") -> str:
    path.parent.mkdir(exist_ok=True)
    path.write_bytes(b"fixture")
    meta = f"\tversion:{version}" if version else ""
    envelope = (
        f"untrusted comment: synthetic fixture\ndGVzdA==\n"
        f"trusted comment: timestamp:0\tfile:{path.name}{meta}\ndGVzdA==\n"
    )
    text = base64.b64encode(envelope.encode()).decode()
    path.with_name(path.name + ".sig").write_text(text + "\n", "ascii")
    return text


def test_cli_aggregates_sibling_signatures_and_preserves_previous(
    tmp_path: Path,
) -> None:
    mac = tmp_path / "macos" / "Vibe CE.app.tar.gz"
    win = tmp_path / "nsis" / "CE-setup.exe"
    a, b = asset(mac, "2.1.0"), asset(win, "2.1.0")
    args = [
        sys.executable,
        "-I",
        "-B",
        str(SCRIPTS / "tauri_updates.py"),
        "--version",
        "v2.1.0",
        "--base-url",
        BASE + "/",
        "--asset",
        MAC,
        str(mac),
        "--asset",
        WIN,
        str(win),
    ]
    subprocess.run(args, check=True, cwd=tmp_path, timeout=10)
    result = tmp_path / "latest.json"
    original = result.read_bytes()
    assert json.loads(original) == {
        "version": "2.1.0",
        "platforms": {
            MAC: {"url": BASE + "/Vibe%20CE.app.tar.gz", "signature": a},
            WIN: {"url": BASE + "/CE-setup.exe", "signature": b},
        },
    }
    win.with_suffix(".exe.sig").unlink()
    assert subprocess.run(args, check=False, cwd=tmp_path, timeout=10).returncode != 0
    assert result.read_bytes() == original


@pytest.mark.parametrize(
    "version", ["1", "1.0", "01.0.0", "v1.0.0-x.01", "1.0.0+", "1.0.0\n"]
)
def test_bad_version(updates: ModuleType, version: str) -> None:
    with pytest.raises(ValueError, match="SemVer"):
        updates.manifest(version, BASE, [])


@pytest.mark.parametrize(
    "url",
    [
        "file:///tmp",
        "http://example.invalid",
        "https:///missing",
        "https://example.invalid?a=b",
        "https://example.invalid#fragment",
        "https://example.invalid:99999/",
        "https://u@example.invalid",
        "https://a.invalid\\other",
        "https://a.invalid/\n",
    ],
)
def test_reject_unsafe_urls(updates: ModuleType, url: str) -> None:
    with pytest.raises(ValueError) as exc:
        updates.manifest("1.2.3", url, [])
    assert "至少一个平台" not in str(exc.value)


def test_mixed_releases_and_duplicates(updates: ModuleType, tmp_path: Path) -> None:
    mac = tmp_path / "mac.app.tar.gz"
    copy = tmp_path / "another" / mac.name
    win = tmp_path / "CE.msi"
    asset(mac)
    asset(copy)
    asset(win, "2.1.0-rc.1+ci.1")
    item = updates.manifest("2.1.0-rc.1+ci.1", BASE, [(WIN, win)])
    assert item["platforms"][WIN]["url"] == BASE + "/CE.msi"
    for assets in (
        [],
        [(MAC, win)],
        [(WIN, mac)],
        [("linux-x86_64", mac)],
        [("darwin-aarch", mac)],
        [(MAC, mac), (MAC, copy)],
        [(MAC, mac), ("darwin-x86_64", copy)],
        [(WIN, win)],  # Windows 的附件版本与目标版本不符。
    ):
        with pytest.raises(ValueError):
            updates.manifest("2.1.0", BASE, assets)
    mac.write_bytes(b"")
    with pytest.raises(ValueError, match="非空"):
        updates.manifest("2.1.0", BASE, [(MAC, mac)])


def test_signature_must_be_cli_envelope(updates: ModuleType, tmp_path: Path) -> None:
    mac = tmp_path / "desktop.app.tar.gz"
    asset(mac)
    with pytest.raises(ValueError, match="版本"):
        updates.manifest("1.0.0", BASE, [(MAC, mac)])
    signature = mac.with_suffix(".gz.sig")
    for payload in (
        b"",
        b"other.sig",
        b"x" * 8193,
        b"\xff",
        base64.b64encode(b"unrelated"),
    ):
        signature.write_bytes(payload)
        with pytest.raises(ValueError, match=r"\.sig"):
            updates.manifest("1.0.0", BASE, [(MAC, mac)])
