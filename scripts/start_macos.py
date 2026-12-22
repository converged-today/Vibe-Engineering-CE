"""第 05 章。启动或重连私有本机服务，打开原生 macOS 工作台。"""

import json
import plistlib
import subprocess
import sys
import time
from pathlib import Path
from tempfile import TemporaryDirectory

from vibe_engineering.api.desktop import (
    Launch,
    arguments,
    exchange,
    exclusive,
    quit_idle,
)


def attach(launch: Launch, signature: str, args: list[str]) -> str:
    try:
        return str(exchange(launch, signature)["lease"])
    except (FileNotFoundError, ConnectionRefusedError):
        pass
    process = subprocess.Popen(
        [sys.executable, "-I", "-B", "-m", "vibe_engineering.api.desktop", *args],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )
    for _ in range(300):
        if process.poll() is not None:
            break
        try:
            return str(exchange(launch, signature)["lease"])
        except (FileNotFoundError, ConnectionRefusedError):
            time.sleep(0.1)
    raise ValueError("无法启动独立服务，请核对端口、工具和工作区，勿重复启动。")


def compile_app(directory: Path) -> Path:
    contents = directory / "Vibe Engineering CE.app" / "Contents"
    binary = contents / "MacOS" / "VibeEngineering"
    binary.parent.mkdir(parents=True)
    with (contents / "Info.plist").open("xb") as plist:
        plistlib.dump(
            {
                "CFBundleIdentifier": "org.vibeengineering.ce.workbench",
                "CFBundleName": "Vibe Engineering CE",
                "CFBundleExecutable": binary.name,
                "CFBundlePackageType": "APPL",
                "CFBundleVersion": "1",
                "CFBundleShortVersionString": "1.0",
                "LSMinimumSystemVersion": "13.0",
                "NSHighResolutionCapable": True,
                "NSAppTransportSecurity": {"NSAllowsLocalNetworking": True},
            },
            plist,
        )
    subprocess.run(
        [
            "/usr/bin/swiftc",
            str(Path(__file__).with_name("MacWorkbench.swift")),
            "-o",
            str(binary),
        ],
        check=True,
    )
    return binary


def main() -> None:
    if sys.platform != "darwin":
        raise SystemExit("菜单栏模式仅支持 macOS。其他系统请按 README 启动本机服务。")
    if "--quit-idle" in sys.argv[1:]:
        sys.argv.remove("--quit-idle")
        quit_idle(arguments())
        print("已请求关闭当前工作区无窗口的空闲服务。")
        return
    probe = "--self-test" in sys.argv[1:]
    if probe and sys.argv[1:] != ["--self-test"]:
        raise SystemExit("自测只使用隔离工作区。")
    with TemporaryDirectory(prefix="ve-mac-ui-") as temp:
        root = Path(temp).resolve()
        if probe:
            import socket

            with socket.socket() as s:
                s.bind(("127.0.0.1", 0))
                port = s.getsockname()[1]
            sys.argv[1:] = ["--workspace", str(root / "隔离工程"), "--port", str(port)]
        launch = arguments()
        signature = launch.signature()
        with exclusive(launch.control.with_suffix(".window")) as lock:
            binary = compile_app(root)
            lease = attach(launch, signature, sys.argv[1:])
            try:
                with subprocess.Popen(
                    [
                        str(binary),
                        str(launch.port),
                        launch.key,
                        "test" if probe else "normal",
                    ],
                    start_new_session=True,
                    pass_fds=(lock,),
                    stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE,
                    text=True,
                    encoding="utf-8",
                    bufsize=1,
                ) as ui:
                    assert ui.stdout and ui.stdin
                    for line in ui.stdout:
                        op = line.strip()
                        if op not in ("status", "quit"):
                            continue
                        try:
                            message = exchange(launch, signature, op, lease)
                            # 不把连接凭据传给网页。
                            for k in ("lease", "signature"):
                                message.pop(k, None)
                        except (ValueError, OSError):
                            message = {
                                "error": "无法核对原本机服务。请保留草稿并检查服务状态。"
                            }
                        ui.stdin.write(json.dumps(message) + "\n")
                        ui.stdin.flush()
                    if ui.wait():
                        raise SystemExit("菜单栏窗口已异常关闭，原服务不自动终止。")
                if probe:
                    print(
                        "PASS · macOS 菜单栏、工作台加载、收起重开、弹窗保护、保存及退出"
                    )
            finally:
                if probe:
                    try:
                        exchange(launch, signature, "quit", lease)
                    except (ValueError, OSError):
                        pass


if __name__ == "__main__":
    try:
        main()
    except BlockingIOError:
        raise SystemExit("该工作区已有菜单栏窗口，请从菜单栏恢复。") from None
    except (ValueError, OSError) as exc:
        raise SystemExit(str(exc)) from None
