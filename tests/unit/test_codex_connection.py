"""第 07 章 AC-063–067。独立工程、合成 npm 链接和离线适配器，无真实外发。"""

import json
import os
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Event
from uuid import uuid4

import pytest
from test_agent_api import Data, Workbench, _project
from vibe_engineering.agent import codex
from vibe_engineering.agent.host import Host, Plugin

# A synthetic Node interpreter (Python) handles the resolved codex.js, with no
# shell or inherited credentials. The capture is entirely in the test tempdir.
_FAKE = """
import json, os, sys
from pathlib import Path
assert 'API_SECRET' not in os.environ and 'NODE_OPTIONS' not in os.environ
folder=Path(os.environ['CODEX_HOME'])
assert Path.cwd()!=folder
with (folder/'operations').open('a') as log:
    log.write(sys.argv[1]+'\\n')
if sys.argv[1:]==['--version']:
    print('codex-cli 0.180.0')
elif sys.argv[1:]==['login','status']:
    print('DO-NOT-EXPOSE',file=sys.stderr)
    sys.exit(1 if (folder/'signed-out').exists() else 0)
elif sys.argv[1]=='exec':
    assert '--ephemeral' in sys.argv and '--ignore-user-config' in sys.argv
    assert sys.argv[sys.argv.index('--sandbox')+1]=='read-only'
    prompt=sys.stdin.buffer.read().decode()
    assert prompt.endswith('解释刚度') and 'modal' not in prompt
    schema=json.loads(Path(sys.argv[sys.argv.index('--output-schema')+1]).read_bytes())
    data=dict.fromkeys(schema['required'],0)
    data.update(intent='advice',note='合成回复')
    Path(sys.argv[sys.argv.index('--output-last-message')+1]).write_text(json.dumps(data))
else:
    raise AssertionError
"""


def _blank(root: Path) -> Workbench:
    bench = Workbench.__new__(Workbench)
    bench.root = root
    bench.home = root / "agent"
    bench.start()
    bench.save(_project(), 0)
    return bench


@pytest.fixture
def cli(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    if os.name == "nt":
        pytest.skip("POSIX npm 符号链接")
    bin = tmp_path / "npm bin"
    entry = tmp_path / "lib/node_modules/@openai/codex/bin/codex.js"
    entry.parent.mkdir(parents=True)
    entry.write_text(_FAKE, encoding="utf-8")
    entry.chmod(0o700)
    bin.mkdir()
    (bin / "codex").symlink_to(entry)
    (bin / "node").symlink_to(sys.executable)
    login = tmp_path / "独立登录"
    login.mkdir()
    monkeypatch.setenv("PATH", str(bin))
    monkeypatch.setenv("API_SECRET", "NEVER")
    monkeypatch.setenv("NODE_OPTIONS", "NEVER")
    monkeypatch.setenv("CODEX_HOME", str(login))
    return login


def _confirm(status: Data) -> Data:
    return {"confirmed": True, "fingerprint": status["fingerprint"]}


def test_connect_after_probe_only_and_reopen(tmp_path: Path, cli: Path) -> None:
    b = _blank(tmp_path)
    before = b.snapshot()
    status = b.post("codex-status")
    assert status["state"] == "available" and not status["tested"]
    assert b.post("list") == {"plugins": [], "activity": []}
    assert "DO-NOT-EXPOSE" not in str(status) and str(tmp_path) not in str(status)
    body = _confirm(status)
    rejected: list[Data] = [
        {"confirmed": 1},
        {"confirmed": False},
        {"path": "codex"},
        {"fingerprint": "guessed"},
    ]
    for bad in rejected:
        b.post("codex-connect", body | bad, error=409)
    b.post("codex-connect", body, second=True, error=409)
    assert (cli / "operations").read_text().splitlines() == ["--version", "login"]
    (item,) = b.post("codex-connect", body)["plugins"]
    assert (
        item["builtin_codex"] and item["enabled"] and item["tested"] and item["default"]
    )
    assert item["manifest"] == json.loads(
        (
            Path(__file__).resolve().parents[2] / "examples/agent/codex/manifest.json"
        ).read_bytes()
    )
    assert (cli / "operations").read_text().splitlines() == ["--version", "login"] * 2
    assert b.snapshot() == before
    assert not (b.home / "commands.json").exists() and not (b.home / "imports").exists()
    assert not b.post("list", second=True)["plugins"][0]["enabled"]
    ref = {"id": codex.ID, "digest": item["digest"]}
    ask = ref | {
        "request_id": str(uuid4()),
        "question": "解释刚度",
        "node_id": "modal",
        "case_id": "bare",
        "confirmed": True,
    }
    b.post("ask", ask | {"confirmed": False}, error=409)
    b.post("ask", ask, second=True, error=409)
    assert "合成回复" in b.post("ask", ask)["text"]
    b.post("ask", ask, error=409)
    b.start()
    status = b.post("codex-status")
    assert status["state"] == "available" and status["default"] and not status["tested"]
    fresh = ask | {"request_id": str(uuid4())}
    b.post("ask", fresh, error=409)
    b.post("codex-connect", body, error=409)
    b.post("codex-connect", _confirm(status))
    b.post("disable", ref)
    b.post("ask", fresh, error=409)
    assert (cli / "operations").read_text().splitlines().count("exec") == 1
    assert b.snapshot() == before


def test_unavailable_and_changed_environment(tmp_path: Path, cli: Path) -> None:
    entry = tmp_path / "npm bin/codex"
    b = _blank(tmp_path)
    status = b.post("codex-status")
    (cli / "signed-out").touch()
    signed = b.post("codex-status")
    assert signed["state"] == "signed-out" and "fingerprint" not in signed
    b.post("codex-connect", _confirm(status), error=409)
    assert not b.post("list")["plugins"]
    (cli / "signed-out").unlink()
    entry.write_text("raise RuntimeError('NEVER')")
    b.post("codex-connect", _confirm(status), error=409)
    assert b.post("codex-status")["state"] == "error"
    entry.with_name("node").unlink()
    b.start()
    assert b.post("codex-status")["state"] == "error"
    entry.unlink()
    b.start()
    assert b.post("codex-status")["state"] == "missing"


def test_custom_command_never_used_or_replaced(tmp_path: Path, cli: Path) -> None:
    b = _blank(tmp_path)
    b.home.mkdir(exist_ok=True)
    config = b.home / "commands.json"
    marker = cli / "ran"
    custom = [sys.executable, "-c", f"open({str(marker)!r},'w').close()"]
    for data, state in [
        (json.dumps({codex.ID: custom}), "configured"),
        ("{", "error"),
        (json.dumps({codex.ID: ["relative"]}), "error"),
    ]:
        config.write_text(data)
        b.start()
        status = b.post("codex-status")
        assert status["state"] == state and "fingerprint" not in status
        b.post("codex-connect", {"confirmed": True, "fingerprint": "f" * 64}, error=409)
        assert config.read_text() == data
        assert not marker.exists() and not (cli / "operations").exists()


def test_existing_default_wins_during_confirmation(
    tmp_path: Path, cli: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    b = Workbench(tmp_path)
    ref = b.connect("cli")
    config = (b.home / "commands.json").read_bytes()
    status = b.post("codex-status")
    entered, finish = Event(), Event()
    real = Host._probe

    def delayed(host: Host, plugin: Plugin, manifest: Data) -> Data:
        entered.set()
        assert finish.wait(5)
        return real(host, plugin, manifest)

    monkeypatch.setattr(Host, "_probe", delayed)
    with ThreadPoolExecutor(1) as pool:
        future = pool.submit(b.post, "codex-connect", _confirm(status), error=409)
        try:
            assert entered.wait(5)
            b.post("default", ref)
        finally:
            finish.set()
        future.result(timeout=5)
    (item,) = b.post("list")["plugins"]
    assert item["default"] and item["id"] == ref["id"] and "builtin_codex" not in item
    assert b.post("codex-status")["state"] == "configured"
    assert (b.home / "commands.json").read_bytes() == config


def test_never_probe_project_or_imported_program(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "root"
    work = tmp_path / "work"
    for directory in (root / "imports", work / "tools"):
        directory.mkdir(parents=True)
        for name in ["codex", "codex.exe"]:
            path = directory / name
            path.touch(mode=0o700)
        monkeypatch.setenv("PATH", str(directory))
        assert codex.discover(work, root) is None


def test_prior_confirmation_cannot_reopen_disabled_version(
    tmp_path: Path, cli: Path
) -> None:
    b = _blank(tmp_path)
    status = b.post("codex-status")
    b.post("codex-connect", _confirm(status))
    ref = {"id": codex.ID, "digest": status["digest"]}
    b.post("disable", ref)
    old = _confirm(b.post("codex-status"))
    b.post("codex-connect", old)
    b.post("disable", ref)
    b.post("codex-connect", old, error=409)
    assert not b.post("list")["plugins"][0]["enabled"]


def test_windows_exe_and_npm_entry_discovery_without_shell(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    folder = tmp_path / "tools"
    folder.mkdir()
    monkeypatch.setattr(codex, "WINDOWS", True)
    monkeypatch.setenv("PATH", str(folder))
    monkeypatch.setenv("CODEX_HOME", str(tmp_path / "login"))
    root = tmp_path / "agent"
    project = tmp_path / "work"
    (folder / "codex.cmd").touch(mode=0o700)
    assert codex.discover(project, root) is None
    exe = folder / "codex.exe"
    exe.touch(mode=0o700)
    info = codex.discover(project, root)
    assert info and info.command[-2] == str(exe.resolve())
    exe.unlink()
    js = folder / "node_modules/@openai/codex/bin/codex.js"
    js.parent.mkdir(parents=True)
    js.touch(mode=0o700)
    node = folder / "node.exe"
    node.touch(mode=0o700)
    info = codex.discover(project, root)
    assert (
        info
        and info.command[-3] == str(js.resolve())
        and info.command[-1] == str(node.resolve())
    )


def test_concurrent_change_cannot_overwrite_default(tmp_path: Path) -> None:
    from vibe_engineering.agent.journal import Journal

    a, b = Journal(tmp_path), Journal(tmp_path)
    a.select("scope", "manual", "a", "cli")
    with pytest.raises(ValueError):
        b.select("scope", codex.ID, "b", "cli", preserve=True)
    assert a.defaults("scope") == {("manual", "a")}
