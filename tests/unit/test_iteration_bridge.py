"""M3 单件改型进程边界。使用临时文件和模拟子进程，不启动编辑器或求解器。"""

import json
import subprocess
from hashlib import sha256
from pathlib import Path
from unittest.mock import Mock

import pytest
from vibe_engineering.cad.bridge import Bridge
from vibe_engineering.core.errors import Refused


def save(path: Path, data: bytes = b"test") -> Path:
    path.parent.mkdir(exist_ok=True, parents=True)
    path.write_bytes(data)
    return path


@pytest.fixture
def bridge(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Bridge:
    base = tmp_path / "工具和输入"
    node = save(base / "node/node.exe")
    monkeypatch.setattr(
        "shutil.which", lambda name: str(node) if name == "node" else None
    )
    machine = Bridge(base)
    for name in ("m3_solidcraft.mjs", "m3_native_check.py", "m3_surface.py"):
        save(base / "Vibe-Engineering-CE/scripts" / name)
    editor = base / "outputs/Vibe-Engineering-开源个人版V1文档/SolidCraft"
    save(editor / "build.json")
    save(editor / "embed.js")
    save(base / "Vibe-CAE/build/gmsh-local/Scripts/python.exe")
    save(base / "R04.native.json", b"original")
    return machine


def write_outputs(
    argv: list[str], **options: object
) -> subprocess.CompletedProcess[str]:
    out = Path(argv[-1])
    match Path(argv[1]).name:
        case "m3_solidcraft.mjs":
            out.mkdir()
            save(out / "editor.html")
            save(out / "native.json")
            for rev in ("R04", "R05"):
                save(out / f"{rev}.step")
                save(out / f"{rev}.png")
                save(
                    out / f"{rev}.native.json",
                    b"original" if rev == "R04" else b"derived",
                )
        case "m3_native_check.py":
            save(out, b'{"solidcraft_verified":true}')
        case "m3_surface.py":
            save(
                out, json.dumps({"revision": argv[7], "step_sha256": argv[5]}).encode()
            )
        case _:
            pytest.fail("调用了非预期工具")
    return subprocess.CompletedProcess(argv, 0)


@pytest.fixture
def run(monkeypatch: pytest.MonkeyPatch) -> Mock:
    stub = Mock(side_effect=write_outputs)
    monkeypatch.setattr(subprocess, "run", stub)
    return stub


def test_staged_edit_calls_fixed_tools_in_order(
    bridge: Bridge, run: Mock, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("shutil.which", lambda _: "untrusted.cmd")
    for name in ("PYTHONPATH", "NODE_OPTIONS", "CCX_EXECUTABLE"):
        monkeypatch.setenv(name, "ignored")
    source = bridge.base / "R04.native.json"
    out = bridge.base / "新草稿 & 5 mm"
    bridge.edit(source, out, 5)
    first, second = run.call_args_list
    assert first.args[0] == [
        str(bridge.base / "node/node.exe"),
        str(bridge.scripts / "m3_solidcraft.mjs"),
        "--editor",
        str(bridge.editor),
        "--source",
        str(source),
        "--rib-mm",
        "5",
        "--out",
        str(out),
    ]
    assert second.args[0] == [
        str(bridge.gmsh),
        str(bridge.scripts / "m3_native_check.py"),
        "--native",
        str(out),
        "--out",
        str(out / "geometry.json"),
    ]
    for call in (first, second):
        opts = call.kwargs
        assert opts["cwd"] == bridge.base / "Vibe-Engineering-CE"
        assert opts["shell"] is False and opts["timeout"] > 0
        assert opts["encoding"] == "utf-8" and opts["stdin"] == subprocess.DEVNULL
        assert opts["env"]["PYTHONUTF8"] == "1"
        assert not {"PYTHONPATH", "NODE_OPTIONS", "CCX_EXECUTABLE"}.intersection(
            opts["env"]
        )
    assert source.read_bytes() == b"original"
    assert (out / "geometry.json").is_file()


@pytest.mark.parametrize("node", [None, "node.exe", "node.cmd", "other.exe"])
def test_reject_untrusted_node(
    node: str | None, bridge: Bridge, run: Mock, monkeypatch: pytest.MonkeyPatch
) -> None:
    if node and node != "node.exe":
        node = str(save(bridge.base / node))
    monkeypatch.setattr("shutil.which", lambda _: node)
    with pytest.raises(Refused, match="Node"):
        Bridge(bridge.base).edit(
            bridge.base / "R04.native.json", bridge.base / "draft", 5
        )
    run.assert_not_called()


def test_invalid_edit_or_missing_dependency_never_starts(
    bridge: Bridge, run: Mock
) -> None:
    source = bridge.base / "R04.native.json"
    out = bridge.base / "draft"
    for item, destination, rib in (
        (source, out, 4),
        (source, out, True),
        (save(bridge.base / "R05.native.json"), out, 5),
        (source, bridge.base.parent / "escape", 5),
        (source, bridge.base, 5),
    ):
        with pytest.raises(Refused):
            bridge.edit(item, destination, rib)
    bridge.gmsh.write_bytes(b"")
    with pytest.raises(Refused, match="Gmsh"):
        bridge.edit(source, out, 5)
    run.assert_not_called()
    assert not out.exists()


@pytest.mark.parametrize(
    "location",
    [
        "Vibe-Engineering-CE/workspace",
        "Vibe-Engineering-CE/frontend/dist",
        "Vibe-CAE/workspace",
        "outputs/M0-20261219-R04/native",
    ],
)
def test_forbid_editing_inside_protected_directories(
    bridge: Bridge, run: Mock, location: str
) -> None:
    folder = bridge.base / location
    folder.mkdir(parents=True)
    with pytest.raises(Refused):
        bridge.edit(bridge.base / "R04.native.json", folder / "new", 5)
    run.assert_not_called()


@pytest.mark.parametrize(
    ("error", "message"),
    [
        (subprocess.TimeoutExpired("private", 240), "超时"),
        (OSError("private"), "无法启动"),
        (subprocess.CompletedProcess([], 3, stderr="private"), "退出码 3"),
    ],
)
def test_edit_failure_stops_before_gmsh(
    bridge: Bridge, run: Mock, error: object, message: str
) -> None:
    run.side_effect = [error]
    with pytest.raises(Refused, match="SolidCraft") as caught:
        bridge.edit(bridge.base / "R04.native.json", bridge.base / "draft", 5)
    assert message in str(caught.value) and "private" not in str(caught.value)
    run.assert_called_once()


@pytest.mark.parametrize(
    "unexpected", ["R04.native.json", "extra.txt", "geometry.json"]
)
def test_refuse_changed_copy_or_extra_file(
    bridge: Bridge, run: Mock, unexpected: str
) -> None:
    def changed(argv: list[str], **options: object) -> subprocess.CompletedProcess[str]:
        finished = write_outputs(argv, **options)
        save(Path(argv[-1]) / unexpected, b"unexpected")
        return finished

    run.side_effect = changed
    with pytest.raises(Refused):
        bridge.edit(bridge.base / "R04.native.json", bridge.base / "draft", 5)
    run.assert_called_once()


@pytest.mark.parametrize("rev", ["R04", "R05"])
def test_surface_bound_to_step(bridge: Bridge, run: Mock, rev: str) -> None:
    step = save(bridge.base / f"{rev}.step")
    digest = sha256(step.read_bytes()).hexdigest()
    out = bridge.base / "表面.json"
    bridge.surface(step, digest, rev, out)
    assert run.call_args.args[0] == [
        str(bridge.gmsh),
        str(bridge.scripts / "m3_surface.py"),
        "--step",
        str(step),
        "--sha256",
        digest,
        "--revision",
        rev,
        "--out",
        str(out),
    ]
    for sha, version in (
        (digest, rev),
        (digest, "R06"),
        ("0" * 64, rev),
        ("--help", rev),
    ):
        with pytest.raises(Refused):
            bridge.surface(
                step, sha, version, out if sha == digest else out.with_name("new.json")
            )
    run.assert_called_once()


def test_surface_refuses_wrong_revision_in_output(bridge: Bridge, run: Mock) -> None:
    step = save(bridge.base / "R04.step")
    digest = sha256(step.read_bytes()).hexdigest()
    out = bridge.base / "surface.json"

    def mismatched(
        argv: list[str], **options: object
    ) -> subprocess.CompletedProcess[str]:
        return write_outputs([*argv[:7], "R05", *argv[8:]], **options)

    run.side_effect = mismatched
    with pytest.raises(Refused, match="表面记录"):
        bridge.surface(step, digest, "R04", out)
