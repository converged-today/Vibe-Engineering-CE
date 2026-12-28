"""第 05 章。启动或重连私有本机服务，打开原生 macOS 工作台。"""

import hashlib
import json
import os
import plistlib
import socket
import stat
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

SOURCE = Path(__file__).resolve().with_name("MacWorkbench.swift")
APP = "Vibe Engineering CE.app"
IDENTIFIER = "org.vibeengineering.ce.workbench"
EXECUTABLE = Path("Contents/MacOS/VibeEngineering")
READY = "VE-MAC-READY "


def attach(launch: Launch, signature: str, args: list[str], build_lock: int) -> str:
    try:
        return str(exchange(launch, signature)["lease"])
    except (FileNotFoundError, ConnectionRefusedError):
        pass
    process = subprocess.Popen(
        [sys.executable, "-I", "-B", "-m", "vibe_engineering.api.desktop", *args],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        pass_fds=(build_lock,),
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


def focus(launch: Launch, signature: str) -> None:
    # 已持有窗口锁的 Swift 进程订阅该文件的写入事件。仅可请求前置，
    # 不根据保存的 PID 发信号，也不把服务凭据写入磁盘。
    for _ in range(100):
        try:
            exchange(launch, signature)
            break
        except (FileNotFoundError, ConnectionRefusedError):
            time.sleep(0.1)
    else:
        raise ValueError("当前工作区的窗口正在启动或连接已中断，请从菜单栏核对。")
    path = launch.control.with_suffix(".window")
    with os.fdopen(os.open(path, os.O_RDWR | os.O_NOFOLLOW), "r+b") as file:
        entry = os.fstat(file.fileno())
        if (
            not stat.S_ISREG(entry.st_mode)
            or entry.st_uid != os.getuid()
            or entry.st_nlink != 1
        ):
            raise ValueError("桌面锁文件异常。")
        os.pwrite(file.fileno(), b"+", 0)


def compile_app(directory: Path) -> Path:
    """缓存同版本 Swift 宿主。仅更新本工具生成的入口，不覆盖同名应用。"""
    directory = directory.resolve()
    app = directory / APP
    binary = app / EXECUTABLE
    plist = app / "Contents/Info.plist"
    source_hash = hashlib.sha256(SOURCE.read_bytes()).hexdigest()
    updating = app.exists() or app.is_symlink()
    if updating:
        invalid = f"目录内已有非本工具生成或不完整的 {APP}，请先核对并移开。"
        if (
            not binary.is_file()
            or not plist.is_file()
            or binary.resolve() != binary
            or plist.resolve() != plist
        ):
            raise ValueError(invalid)
        try:
            existing = plistlib.loads(plist.read_bytes())
        except (ValueError, plistlib.InvalidFileException) as exc:
            raise ValueError(invalid) from exc
        if (
            not isinstance(existing, dict)
            or existing.get("CFBundleIdentifier") != IDENTIFIER
            or existing.get("CFBundleExecutable") != binary.name
            or existing.get("VEBinarySHA256")
            != hashlib.sha256(binary.read_bytes()).hexdigest()
        ):
            raise ValueError(invalid)
        if existing.get("VESourceSHA256") == source_hash and os.access(binary, os.X_OK):
            return binary

    with TemporaryDirectory(prefix=".ve-window-", dir=directory) as temp:
        bundle = Path(temp) / APP
        compiled = bundle / EXECUTABLE
        compiled.parent.mkdir(parents=True)
        try:
            subprocess.run(
                ["/usr/bin/swiftc", str(SOURCE), "-o", str(compiled)], check=True
            )
        except subprocess.CalledProcessError as exc:
            raise ValueError(
                "未能编译 Mac 窗口。请用 xcode-select --install 安装或更新命令行工具。"
            ) from exc
        info = bundle / "Contents/Info.plist"
        info.write_bytes(
            plistlib.dumps(
                {
                    "CFBundleIdentifier": IDENTIFIER,
                    "CFBundleName": "Vibe Engineering CE",
                    "CFBundleExecutable": binary.name,
                    "CFBundlePackageType": "APPL",
                    "CFBundleVersion": "1",
                    "CFBundleShortVersionString": "1.0",
                    "LSMinimumSystemVersion": "13.0",
                    "NSHighResolutionCapable": True,
                    "NSAppTransportSecurity": {"NSAllowsLocalNetworking": True},
                    "VESourceSHA256": source_hash,
                    "VEBinarySHA256": hashlib.sha256(compiled.read_bytes()).hexdigest(),
                }
            )
        )
        if updating:
            compiled.replace(binary)
            info.replace(plist)
        else:
            bundle.rename(app)
    return binary


def check_reentry(directory: Path, binary: Path) -> None:
    # 无参数启动必须且只能执行应用同级的脚本。验证时不进入开发者的默认工程。
    script = directory / "Vibe Engineering.command"
    script.write_text("print -r -- 就绪 > ./opened\n", encoding="utf-8")
    subprocess.run([str(binary)], stdin=subprocess.DEVNULL, check=True, timeout=10)
    if (directory / "opened").read_text(encoding="utf-8").strip() != "就绪":
        raise ValueError("未能从隔离的应用目录重新启动。")


def announce(message: str) -> None:
    if os.environ.get("VE_DESKTOP_LAUNCH") == "host":
        hint = (
            f"退出后，双击同级的 {APP} 默认打开 workspace/preview（端口 8765）。"
            "如使用自定义工作区、端口或工具配置，请继续用原命令启动。"
        )
        print(READY + message + hint, flush=True)
    else:
        print(message, flush=True)


def detached(args: list[str]) -> None:
    """等到原生窗口和原服务首次握手，再让 .command 或 Finder 启动进程退出。"""
    host = subprocess.Popen(
        [sys.executable, "-I", "-B", str(Path(__file__).resolve()), *args],
        env={**os.environ, "VE_DESKTOP_LAUNCH": "host"},
        start_new_session=True,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    assert host.stdout
    with host.stdout:
        for line in host.stdout:
            if line.startswith(READY):
                print(line.removeprefix(READY).strip())
                return
            print(line, file=sys.stderr, end="")
    raise SystemExit(host.wait() or 1)


def window(launch: Launch, directory: Path, probe: bool) -> None:
    from desktop_guard import distribution

    with distribution(launch.dist) as build_lock:
        connect(launch, directory, probe, build_lock)


def connect(launch: Launch, directory: Path, probe: bool, build_lock: int) -> None:
    signature = launch.signature()
    owner = False
    try:
        with exclusive(launch.control.with_suffix(".window")) as lock:
            owner = True
            binary = compile_app(directory)
            if probe:
                check_reentry(directory, binary)
            lease = attach(launch, signature, sys.argv[1:], build_lock)
            try:
                with subprocess.Popen(
                    [
                        str(binary),
                        str(launch.port),
                        launch.key,
                        "test" if probe else "normal",
                        str(lock),
                    ],
                    start_new_session=True,
                    pass_fds=(lock,),
                    stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.DEVNULL
                    if os.environ.get("VE_DESKTOP_LAUNCH") == "host"
                    else None,
                    text=True,
                    encoding="utf-8",
                    bufsize=1,
                ) as ui:
                    assert ui.stdout and ui.stdin
                    announced = False
                    for line in ui.stdout:
                        op = line.strip()
                        if probe and op == "focus":
                            focus(launch, signature)
                            continue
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
                        if not probe and not announced:
                            announced = True
                            announce(
                                "已启动独立工作台，可关闭终端。"
                                if os.environ.get("VE_DESKTOP_LAUNCH") == "host"
                                else "已启动工作台。关闭窗口后可从菜单栏 VE 重开。"
                            )
                    if ui.wait():
                        raise SystemExit("菜单栏窗口已异常关闭，原服务不自动终止。")
                if probe:
                    print(
                        "PASS · macOS 独立入口、菜单栏、工作台加载、收起重开、弹窗保护、保存及退出"
                    )
            finally:
                if probe:
                    try:
                        exchange(launch, signature, "quit", lease)
                    except (ValueError, OSError):
                        pass
    except BlockingIOError:
        if owner or probe:
            raise
        focus(launch, signature)
        announce("已请求显示本工作区的现有窗口。")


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
    if not probe and os.environ.get("VE_DESKTOP_LAUNCH") == "1":
        detached(sys.argv[1:])
        return
    if not probe and os.environ.get("VE_DESKTOP_LAUNCH") == "host":
        window(arguments(), SOURCE.parents[1], False)
        return
    with TemporaryDirectory(prefix="ve-mac-ui-") as temp:
        root = Path(temp).resolve()
        if probe:
            root = root / "独立 启动"
            root.mkdir()
            with socket.socket() as sock:
                sock.bind(("127.0.0.1", 0))
                port = sock.getsockname()[1]
            sys.argv[1:] = ["--workspace", str(root / "隔离工程"), "--port", str(port)]
        window(arguments(), root, probe)


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    try:
        main()
    except (ValueError, OSError) as exc:
        raise SystemExit(str(exc)) from None
