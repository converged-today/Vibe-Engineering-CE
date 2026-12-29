"""第 05、09 章 AC-040、042、070。独立进程、临时工程，不使用开发者工具目录。"""

import json
import os
import socket
import subprocess
import sys
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from http.client import HTTPConnection
from importlib import import_module
from pathlib import Path
from typing import Any

import pytest
from vibe_engineering.api.desktop import Launch, exclusive

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"
type Process = subprocess.Popen[bytes]


@contextmanager
def child(root: Path, *extra: str) -> Iterator[Process]:
    web = root / "界面 资源"
    web.mkdir(exist_ok=True)
    (web / "index.html").write_bytes(b"offline-workbench")
    (root / "tools").mkdir(exist_ok=True)
    args = [
        sys.executable,
        "-I",
        "-B",
        str(SCRIPTS / "tauri_service.py"),
        "--workspace",
        str(root / "我的 工程"),
        "--agent-home",
        str(root / "本机 助手"),
        "--web-dist",
        str(web),
        *extra,
    ]
    env = {k: v for k, v in os.environ.items() if not k.startswith("VE_")}
    with subprocess.Popen(
        args,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        cwd=root,
        env=env,
    ) as process:
        timeout = threading.Timer(35, process.kill)
        timeout.start()
        try:
            yield process
        finally:
            timeout.cancel()
            if process.stdin:
                process.stdin.close()
            process.wait(timeout=10)


def read(process: Process, query: bytes | None = None) -> dict[str, Any]:
    assert process.stdout and process.stdin
    if query:
        process.stdin.write(query + b"\n")
        process.stdin.flush()
    line = process.stdout.readline()
    assert line.endswith(b"\n")
    reply = json.loads(line.decode("utf-8"))
    assert isinstance(reply, dict)
    assert reply.keys().isdisjoint({"lease", "signature", "workspace"})
    return reply


def test_pipe_status_http_and_release(tmp_path: Path) -> None:
    # 工具异常只降低可用能力。诊断不会污染给 Tauri 的管道或泄漏工作区。
    tools = tmp_path / "tools"
    tools.mkdir()
    (tools / "Vibe-Engineering-Personal-V1.zip").write_bytes(b"incomplete")
    (tmp_path / "desktop_launch.py").write_bytes(b"raise RuntimeError()")
    with child(tmp_path) as process:
        ready = read(process)
        assert set(ready) == {"ready", "port"} and ready["ready"] is True
        port = ready["port"]
        assert 0 < port <= 65535
        http = HTTPConnection("127.0.0.1", port, timeout=5)
        try:
            http.request("GET", "/")
            assert http.getresponse().read() == b"offline-workbench"
            http.request("GET", "/api/personal/capabilities")
            data = json.loads(http.getresponse().read())
            assert data["desktop"] and data["unavailable"] == ["kit"]
            assert data["features"]["assistant"]["available"]
            assert not data["features"]["kit"]["available"]
            http.request("GET", "/", headers={"Origin": "https://example.invalid"})
            assert http.getresponse().status == 403
        finally:
            http.close()
        for raw in (
            b"not-json",
            b'{"op":"identify"}',
            b'{"op":"quit","extra":true}',
            b'{"op":"status","op":"quit"}',
        ):
            assert set(read(process, raw)) == {"error"}
        status = read(process, b'{"op":"status"}')
        assert not status["active"] and not status["configured"]
        assert status["running"] == status["queued"] == status["writing"] == 0
        with child(tmp_path) as other:
            assert "已有桌面服务" in read(other)["error"]
            assert other.wait(timeout=5) == 1
        assert read(process, b'{"op":"quit"}') == {"closed": True}
        assert process.wait(timeout=5) == 0
        assert process.stdout and process.stdout.read() == b""
    with child(tmp_path) as reopened:
        assert read(reopened)["ready"]
        assert reopened.stdin
        reopened.stdin.close()
        assert reopened.wait(timeout=5) == 0


def test_quit_and_eof_wait_for_inflight_writes(tmp_path: Path) -> None:
    with child(tmp_path) as process:
        port = read(process)["port"]
        # 只提交一半的无效请求，保持应用写锁直到传完第二个字节。
        with socket.create_connection(("127.0.0.1", port), timeout=5) as client:
            client.sendall(
                b"PUT /api/personal/session HTTP/1.1\r\nHost: 127.0.0.1\r\n"
                b"Content-Length: 2\r\nContent-Type: application/json\r\n\r\n{"
            )
            deadline = time.monotonic() + 5
            while not (state := read(process, b'{"op":"status"}'))["writing"]:
                assert time.monotonic() < deadline
                time.sleep(0.02)
            assert state["active"]
            assert "error" in read(process, b'{"op":"quit"}')
            assert process.stdin
            process.stdin.close()
            with pytest.raises(subprocess.TimeoutExpired):
                process.wait(timeout=0.4)
            client.sendall(b"}")
            assert client.recv(4096).startswith(b"HTTP/1.1 422")
        assert process.wait(timeout=5) == 0


def test_invalid_configuration_and_port_never_attach(tmp_path: Path) -> None:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        sock.listen()
        for extra in [
            ("--port", str(sock.getsockname()[1])),
            ("--agent-home", str(tmp_path / "我的 工程" / "assistant")),
            ("--workspace", str(tmp_path / "界面 资源")),
            ("--web-dist", str(tmp_path / "no-web")),
        ]:
            with child(tmp_path, *extra) as process:
                ready = read(process)
                assert set(ready) == {"error"} and str(tmp_path) not in ready["error"]
                assert process.wait(timeout=5) == 1
    assert not (tmp_path / "我的 工程").exists()


@pytest.mark.skipif(sys.platform != "darwin", reason="旧 Mac 桌面服务")
def test_mac_existing_lock_cannot_be_replaced(tmp_path: Path) -> None:
    launch = Launch((tmp_path / "我的 工程").resolve(), tmp_path, 0)
    with exclusive(launch.control.with_suffix(".lock")), child(tmp_path) as process:
        assert "已有桌面服务" in read(process)["error"]
        assert process.wait(timeout=5) == 1


def test_edge_fallback_refuses_duplicate_workspace(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.syspath_prepend(str(SCRIPTS))
    edge = import_module("desktop_windows")
    args = import_module("argparse").Namespace(workspace=tmp_path / "我的 工程")
    monkeypatch.setattr(edge, "workbench", lambda *_: pytest.fail("不应启动 Edge"))
    with child(tmp_path) as process:
        assert read(process)["ready"]
        with pytest.raises(ValueError, match="已有桌面服务"):
            edge.run(args, None)
