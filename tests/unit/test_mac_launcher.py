"""第 05、09 章。隔离目录验证双击入口、重用与后台宿主，不依赖图形会话。"""

import argparse
import os
import plistlib
import shlex
import shutil
import socket
import subprocess
import sys
import time
from importlib import import_module
from pathlib import Path
from types import ModuleType

import pytest
from vibe_engineering.api.desktop import Launch, quit_idle

ROOT = Path(__file__).resolve().parents[2]
COMMAND = ROOT / "Vibe Engineering.command"
TAURI_COMMAND = ROOT / "VibeEngineering-Tauri.command"
mac = pytest.mark.skipif(sys.platform != "darwin", reason="macOS 桌面入口")


@pytest.fixture
def launcher(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    monkeypatch.syspath_prepend(str(ROOT / "scripts"))
    return import_module("start_macos")


def _tauri_app(app: Path) -> None:
    contents = app / "Contents"
    for name in (
        "MacOS/vibe-engineering-ce",
        "Resources/runtime/python/bin/python3.12",
        "Resources/runtime/web/index.html",
        "Resources/runtime/scripts/tauri_service.py",
    ):
        file = contents / name
        file.parent.mkdir(parents=True, exist_ok=True)
        file.touch(mode=0o755)
    (contents / "Info.plist").write_bytes(
        plistlib.dumps({"CFBundleIdentifier": "org.vibeengineering.ce.desktop"})
    )


@mac
def test_tauri_window_entry(tmp_path: Path) -> None:
    folder = tmp_path.resolve() / "双击 窗口"
    folder.mkdir()
    entry = shutil.copy2(TAURI_COMMAND, folder)
    app = tmp_path / "Applications/Vibe Engineering CE.app"
    shortcut = folder / "Vibe Engineering Tauri.app"
    _tauri_app(app)
    # 仅记录启动路径，不连接测试机已打开的任何窗口。
    opener = folder / "open"
    opener.write_text('#!/bin/sh\nprintf "%s\\n" "$@" >> opened\n')
    opener.chmod(0o700)
    env = {"HOME": str(tmp_path), "PATH": str(folder) + ":/usr/bin:/bin"}

    def run(*args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["/bin/zsh", "-f", entry, *args],
            check=False,
            cwd=tmp_path,
            env=env,
            text=True,
            capture_output=True,
            timeout=10,
        )

    opened = folder / "opened"
    assert run("--check").stdout.strip() == str(app)
    assert run("--unknown").returncode == 2
    assert not opened.exists() and not shortcut.is_symlink()
    assert run().returncode == 0 and shortcut.samefile(app)
    assert run().returncode == 0
    shortcut.unlink()
    shortcut.write_text("用户文件")
    assert run().returncode == 0 and shortcut.read_text() == "用户文件"
    assert opened.read_text().splitlines() == [str(app)] * 3

    # 机器已有全局安装时，应优先打开全局安装，不能假定同名应用一定缺失。
    if Path("/Applications/Vibe Engineering CE.app").exists():
        return
    (app / "Contents/Info.plist").write_bytes(
        plistlib.dumps({"CFBundleIdentifier": "org.vibeengineering.ce.workbench"})
    )
    assert run("--check").returncode == 1
    assert not (folder / "workspace").exists()
    (folder / "scripts").mkdir()
    (folder / "scripts/build_tauri.py").touch()
    for tool in ("cargo", "npm", "uv"):
        stub = folder / tool
        stub.write_text('#!/bin/sh\nprintf "%s\\n" "$@" > build-args\nexit 1\n')
        stub.chmod(0o700)
    assert run().returncode == 1
    assert (folder / "build-args").read_text().splitlines() == [
        "run",
        "--locked",
        "python",
        "-I",
        "-B",
        "scripts/build_tauri.py",
        "--app-only",
    ]
    assert opened.read_text().splitlines() == [str(app)] * 3
    local = folder / "src-tauri/target/release/bundle/macos" / app.name
    _tauri_app(local)
    shortcut.unlink()
    assert run().returncode == 0
    assert shortcut.samefile(local) and not shortcut.readlink().is_absolute()
    assert opened.read_text().splitlines()[-1] == str(local)


@mac
def test_command_is_locked_and_preserves_arguments(tmp_path: Path) -> None:
    folder = tmp_path.resolve() / "双击 入口"
    scripts = folder / "scripts"
    scripts.mkdir(parents=True)
    (scripts / "launch_desktop.py").touch()
    (folder / "uv.lock").touch()
    entry = shutil.copy2(COMMAND, folder)
    uv = folder / "uv"
    uv.write_text(
        '#!/bin/sh\nprintf "%s\\n" "$PWD" "$VE_DESKTOP_LAUNCH" "$@" > called\n'
    )
    uv.chmod(0o700)
    # 源码 zip 在某些平台解压时会丢失可执行位。原生应用通过 zsh 读取同级入口。
    subprocess.run(
        ["/bin/zsh", "-f", str(entry), "--workspace", "样机 A; echo bad"],
        cwd=tmp_path,
        env={**os.environ, "PATH": str(folder) + ":" + os.environ["PATH"]},
        check=True,
        timeout=10,
    )
    assert (folder / "called").read_text().splitlines() == [
        str(folder),
        "1",
        "run",
        "--locked",
        "python",
        "-I",
        "-B",
        "scripts/launch_desktop.py",
        "--workspace",
        "样机 A; echo bad",
    ]


def test_reject_unmanaged_app(tmp_path: Path, launcher: ModuleType) -> None:
    existing = tmp_path / launcher.APP
    existing.mkdir()
    marker = existing / "private"
    marker.write_bytes(b"original")
    with pytest.raises(ValueError, match="非本工具"):
        launcher.compile_app(tmp_path)
    assert marker.read_bytes() == b"original"


def test_exit_waits_for_native_drafts_before_flushing_session(tmp_path: Path) -> None:
    node = shutil.which("node")
    if not node:
        pytest.skip("缺少本机 Node")
    # 直接检查 Swift 传给 WKWebView 的退出逻辑，不需要启动窗口或原生建模内核。
    swift = (ROOT / "scripts/MacWorkbench.swift").read_text(encoding="utf-8")
    body = swift.split("func saveAndQuit()", 1)[1].split('"""', 2)[1]
    script = """
    import assert from 'node:assert/strict'
    import {readFileSync} from 'node:fs'
    const save = new (async()=>{}).constructor('window','document','workspace',readFileSync(0,'utf8'))
    for (const mode of ['ok','reject','failed','switched','dialog']) {
      const log=[], doc={body:{},querySelector:()=>mode==='dialog'}
      const v={
        s:{nodes:[{id:'part1'},{id:'other'},{id:'part2'}]},
        session:{workspace:'local',flush:async()=>{log.push('session');return true}},
        hasCAD:id=>id.startsWith('part'),
        flushCAD:async id=>{
          assert.equal(doc.body.inert,true)
          await Promise.resolve()
          log.push(id)
          if(mode==='reject')throw Error('write failed')
          if(mode==='switched')v.s={}
          return mode!=='failed'
        }
      }
      const result=await save({VE:v},doc,'local')
      assert.equal(result,{ok:'saved',reject:'cad',failed:'cad',switched:'dirty',dialog:'dirty'}[mode])
      assert.deepEqual(log,mode==='ok'?['part1','part2','session']:mode==='dialog'?[]:['part1'])
    }
    """
    subprocess.run(
        [node, "--input-type=module", "-e", script],
        cwd=tmp_path,
        input=body,
        encoding="utf-8",
        check=True,
        timeout=10,
    )


@mac
def test_background_launcher_reuses_matching_host_only(
    tmp_path: Path, launcher: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path.resolve() / "本机 窗口"
    scripts = root / "scripts"
    scripts.mkdir(parents=True)
    source = Path(shutil.copy2(launcher.SOURCE, scripts))
    entry = shutil.copy2(ROOT / "scripts/start_macos.py", scripts)
    shutil.copy2(ROOT / "scripts/desktop_guard.py", scripts)
    web = root / "dist"
    web.mkdir()
    (web / "index.html").write_text("test")
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    launch = Launch(root / "独立 项目", web, port)
    # 真实服务和独立 Python 宿主，临时管道客户替代图形窗口。
    client = root / "client.py"
    client.write_text(
        """import json, os, sys, time
from pathlib import Path
lock = int(sys.argv[-1])
print('status', flush=True)
assert json.loads(input())['writing'] == 0
for _ in range(500):
    if os.pread(lock, 1, 0) == b'+':
        Path('focused').touch()
        break
    time.sleep(.05)
print('quit', flush=True)
assert json.loads(input()) == {'closed': True}
Path('closed').touch()
"""
    )

    def fake_swiftc(args: list[str], check: bool) -> None:
        binary = Path(args[-1])
        binary.write_text(
            f'#!/bin/sh\nexec {shlex.quote(sys.executable)} -I -B client.py "$@"\n'
        )
        binary.chmod(0o700)

    with monkeypatch.context() as patch:
        patch.setattr(launcher, "SOURCE", source)
        patch.setattr(subprocess, "run", fake_swiftc)
        app = launcher.compile_app(root)
        first = app.stat().st_ino
        assert launcher.compile_app(root).stat().st_ino == first
        source.write_text("// test")
        assert launcher.compile_app(root).stat().st_ino != first

    def start(*extra: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [
                sys.executable,
                "-I",
                "-B",
                str(entry),
                "--workspace",
                str(launch.workspace),
                "--port",
                str(port),
                "--web-dist",
                str(web),
                *extra,
            ],
            env={**os.environ, "VE_DESKTOP_LAUNCH": "1"},
            cwd=root,
            check=False,
            capture_output=True,
            text=True,
            timeout=30,
        )

    try:
        opening = start()
        assert opening.returncode == 0, opening.stderr
        assert "已启动独立工作台" in opening.stdout
        assert "默认打开 workspace/preview（端口 8765）" in opening.stdout
        assert "继续用原命令启动" in opening.stdout
        mismatch = start("--port", str(port - 1))
        assert mismatch.returncode != 0 and "身份已变化" in mismatch.stderr
        assert not (root / "focused").exists()
        reused = start()
        assert reused.returncode == 0 and "现有窗口" in reused.stdout
        assert "继续用原命令启动" in reused.stdout
        end = time.monotonic() + 6
        while not (root / "closed").exists() or launch.control.exists():
            assert time.monotonic() < end
            time.sleep(0.05)
        assert (root / "focused").exists()
        app.write_bytes(b"altered")
        with pytest.raises(ValueError, match="非本工具"):
            launcher.compile_app(root)
    finally:
        if launch.control.is_socket():
            quit_idle(launch)
        for suffix in (".window", ".log", ".lock"):
            launch.control.with_suffix(suffix).unlink(missing_ok=True)


@mac
def test_distribution_cannot_be_rebuilt_under_an_active_service(
    tmp_path: Path, launcher: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    guard = import_module("desktop_guard")
    startup = import_module("desktop_launch")
    private = tmp_path / "locks"
    private.mkdir()
    monkeypatch.setattr(guard, "_directory", lambda: private)
    monkeypatch.setattr(startup.shutil, "which", lambda name: name)
    monkeypatch.setattr(subprocess, "check_output", lambda *args, **kwargs: "24\n")
    invoked = []
    monkeypatch.setattr(subprocess, "run", lambda *args, **kwargs: invoked.append(args))
    frontend = tmp_path / "前 端"
    web = frontend / "dist"
    web.mkdir(parents=True)
    (frontend / "package-lock.json").write_text("v2")
    (frontend / "package.json").write_text("{}")
    (web / "index.html").write_text("v1")
    with guard.distribution(web) as lease:
        child = subprocess.Popen(
            [sys.executable, "-I", "-B", "-c", "input()"],
            stdin=subprocess.PIPE,
            pass_fds=(lease,),
        )
    # 窗口宿主离开后，独立服务仍持有同一版构建的只读租约。
    with child:
        with guard.distribution(web):
            pass
        with pytest.raises(ValueError, match="退出原工作台"):
            startup.prepare_frontend(frontend)
        assert not invoked and (web / "index.html").read_text() == "v1"
        child.communicate(b"\n", timeout=5)
    with (
        guard.distribution(web, updating=True),
        pytest.raises(ValueError, match="更新"),
        guard.distribution(web),
    ):
        pytest.fail("更新过程中不允许服务进入")
    with guard.distribution(web, updating=True):
        pass


@mac
def test_main_reconnect_skips_install_and_unpack(
    tmp_path: Path, launcher: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    guard = import_module("desktop_guard")
    startup = import_module("desktop_launch")
    private = tmp_path / "locks"
    private.mkdir()
    monkeypatch.setattr(guard, "_directory", lambda: private)
    monkeypatch.setattr(
        sys, "argv", ["launch_desktop.py", "--workspace", str(tmp_path)]
    )
    monkeypatch.setattr(startup, "prepare_frontend", lambda _: pytest.fail("重复安装"))
    requests: list[list[str]] = []
    monkeypatch.setenv("PATH", os.environ["PATH"])

    def examine(args: argparse.Namespace) -> object:
        assert args.check is True
        return startup.Tools()

    def record(argv: list[str], **kwargs: object) -> int:
        requests.append(argv)
        return 0

    monkeypatch.setattr(startup, "tools", examine)
    monkeypatch.setattr(subprocess, "call", record)
    launch = Launch(tmp_path.resolve(), tmp_path, 8765)
    lock = launch.control.with_suffix(".lock")
    try:
        with launcher.exclusive(lock):
            with pytest.raises(SystemExit) as sent:
                startup.main()
            assert sent.value.code == 0 and len(requests) == 1
            assert str(tmp_path) in requests[0]
            monkeypatch.setattr(subprocess, "call", lambda *a, **kw: 1)
            with pytest.raises(ValueError, match="原配置"):
                startup.main()
    finally:
        lock.unlink(missing_ok=True)


@mac
def test_serialized_setup_releases_after_error(
    tmp_path: Path, launcher: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    guard = import_module("desktop_guard")
    monkeypatch.setattr(guard, "_directory", lambda: tmp_path)
    with (
        guard.preparing(),
        pytest.raises(BlockingIOError),
        guard._lock("desktop-setup"),
    ):
        pytest.fail("另一个安装进程不应取得独占锁")
    with pytest.raises(BlockingIOError, match="模拟错误"), guard.preparing():
        raise BlockingIOError("模拟错误")
    with guard.preparing():
        pass
