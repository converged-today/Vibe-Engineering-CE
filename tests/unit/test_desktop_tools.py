"""第 05、07、09 章。首启只探测本机条件，不启动真实建模和求解。"""

import hashlib
import subprocess
import sys
from importlib import import_module
from pathlib import Path
from types import ModuleType
from typing import Any
from zipfile import ZipFile

import pytest
from fastapi.testclient import TestClient
from vibe_engineering.agent import codex_bracket
from vibe_engineering.api.app import create_app
from vibe_engineering.api.desktop import Launch


@pytest.fixture
def launcher(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "scripts"))
    for key in ("VE_V1_CCX", "VE_V1_GMSH", "VE_PERSONAL_KIT"):
        monkeypatch.delenv(key, raising=False)
    return import_module("desktop_launch")


def test_fresh_workspace_does_not_launch_tools(
    tmp_path: Path, launcher: ModuleType
) -> None:
    root = tmp_path.resolve()
    args = launcher.arguments(
        ["--workspace", str(root / "工程"), "--tools", str(root / "缺件")]
    )
    result = launcher.tools(args)
    assert not result.ccx and not result.gmsh and not result.kit
    assert not args.workspace.exists()
    mac = launcher.mac_args(args, result)
    assert "--guided" in mac and "--ccx" not in mac
    with pytest.raises(SystemExit):
        launcher.arguments(
            ["--workspace", str(root), "--agent-home", str(root / "agent")]
        )


def test_corrupt_tool_never_substituted(tmp_path: Path, launcher: ModuleType) -> None:
    root = tmp_path.resolve()
    (root / "ccx.exe").write_bytes(b"not a solver")
    (root / "gmsh").mkdir()
    (root / launcher.ARCHIVE).write_bytes(b"not an editor")
    args = launcher.arguments(["--check", "--tools", str(root)])
    result = launcher.tools(args, platform="win32")
    assert result.unavailable == ("kit", "gmsh", "ccx")
    assert not any([result.kit, result.ccx, result.gmsh])
    assert not (root / "personal").exists()
    with TestClient(
        create_app(
            root / "workspace",
            desktop=True,
            unavailable=(*result.unavailable, str(root)),
        ),
        base_url="http://localhost",
    ) as client:
        response = client.get("/api/personal/capabilities")
        catalog = response.json()
        assert catalog["desktop"] and catalog["unavailable"] == list(result.unavailable)
        assert str(root) not in response.text
        assert not any(
            catalog["features"][feature]["available"]
            for feature in ("kit", "mesh", "models")
        )


def test_public_kit_only_ships_customer_help(
    tmp_path: Path, launcher: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    builder = import_module("build_windows_offline")
    archive = tmp_path / "source.zip"
    with ZipFile(archive, "w") as z:
        z.writestr(launcher.TITLE + "/SolidCraft/embed.js", b"editor")
        z.writestr(launcher.TITLE + "/" + launcher.MANUAL, b"internal manual")
        z.writestr(launcher.TITLE + "/private.txt", b"private")
    public = (builder.ROOT / "scripts/offline_help.html").read_text("utf-8").strip()
    expected = {
        "SolidCraft/embed.js": b"editor",
        launcher.PUBLIC_HELP: (public + "\n").encode(),
    }
    digest = hashlib.sha256()
    for name, data in sorted(expected.items()):
        digest.update(name.encode() + b"\0" + hashlib.sha256(data).digest())
    for module in (builder, launcher):
        monkeypatch.setattr(module, "PUBLIC_PAYLOAD", digest.hexdigest())
    with ZipFile(archive) as z:
        files = builder.public_kit(z)
    assert files == expected
    folder = tmp_path.resolve() / "public"
    for name, data in files.items():
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        (folder / name).write_bytes(data)
    launcher.verify_kit(folder)
    assert not (folder / launcher.MANUAL).exists()
    with TestClient(
        create_app(tmp_path / "project", personal_kit=folder),
        base_url="http://localhost",
    ) as client:
        assert client.get("/" + launcher.MANUAL).content == files[launcher.PUBLIC_HELP]
    (folder / launcher.PUBLIC_HELP).write_text("edited", encoding="utf-8")
    with pytest.raises(ValueError, match="不一致"):
        launcher.verify_kit(folder)


def test_zip_verification_and_reopen(
    tmp_path: Path, launcher: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path.resolve()
    folder = root / "kit"
    folder.mkdir()
    zipfile = folder / launcher.ARCHIVE
    with ZipFile(zipfile, "w") as z:
        for item in ["SolidCraft/embed.js", launcher.MANUAL, "01-交互原型.html"]:
            z.writestr(launcher.TITLE + "/" + item, "synthetic")
    monkeypatch.setattr(
        launcher, "EXPECTED", hashlib.sha256(zipfile.read_bytes()).hexdigest()
    )
    expected = hashlib.sha256()
    for name in [launcher.MANUAL, "SolidCraft/embed.js"]:
        expected.update(name.encode() + b"\0")
        expected.update(hashlib.sha256(b"synthetic").digest())
    monkeypatch.setattr(launcher, "PAYLOAD", expected.hexdigest())
    args = launcher.arguments(["--check"])
    path = launcher.tools(args, root).kit
    assert path and not path.exists()
    args.check = False
    result = launcher.tools(args, root)
    assert result.kit == path and (path / "SolidCraft/embed.js").is_file()
    assert not (path / "01-交互原型.html").exists()
    assert launcher.tools(args, root) == result
    (path / "SolidCraft/embed.js").write_bytes(b"changed")
    assert launcher.tools(args, root).unavailable == ("kit",)
    (path / "SolidCraft/embed.js").write_bytes(b"synthetic")
    (path / launcher.MANUAL).unlink()
    assert launcher.tools(args, root).unavailable == ("kit",)
    assert not (path / launcher.MANUAL).exists()


def test_agent_identity_part_of_mac_reconnect(tmp_path: Path) -> None:
    args = (tmp_path / "project", tmp_path / "dist", 8765)
    a = Launch(*args, agent_home=tmp_path / "a", guided=True)
    b = Launch(*args, agent_home=tmp_path / "b", guided=True)
    assert a.signature() != b.signature()


@pytest.mark.parametrize(
    "address,accepted",
    [
        ("http://127.0.0.1:7777", True),
        ("http://localhost:8000/", True),
        ("http://example.invalid:8080", False),
    ],
)
def test_codex_mac_proxy_is_local_only(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, address: str, accepted: bool
) -> None:
    monkeypatch.setattr(sys, "platform", "darwin")
    for key in ("HTTPS_PROXY", "HTTP_PROXY"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setattr(codex_bracket, "getproxies", lambda: {"https": address})

    def probe(argv: list[str], **opts: Any) -> subprocess.CompletedProcess[bytes]:
        assert opts["env"].get("HTTPS_PROXY") == (address if accepted else None)
        return subprocess.CompletedProcess(argv, 0, stdout=b"codex-cli 1.2.3")

    monkeypatch.setattr(subprocess, "run", probe)
    result = codex_bracket.respond(
        {"schema": 1, "method": "probe"}, tmp_path / "cli", tmp_path
    )
    assert result["logged_in"]
