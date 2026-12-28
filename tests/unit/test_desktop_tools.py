"""第 05、07、09 章。首启只探测本机条件，不启动真实建模和求解。"""

import hashlib
import sys
from importlib import import_module
from pathlib import Path
from types import ModuleType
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

    def probe(argv, **opts):
        assert opts["env"].get("HTTPS_PROXY") == (address if accepted else None)
        return codex_bracket.subprocess.CompletedProcess(
            argv, 0, stdout=b"codex-cli 1.2.3"
        )

    monkeypatch.setattr(codex_bracket.subprocess, "run", probe)
    result = codex_bracket.respond(
        {"schema": 1, "method": "probe"}, tmp_path / "cli", tmp_path
    )
    assert result["logged_in"]
