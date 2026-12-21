"""第 07 章。一次请求一个受信本机进程。临时目录、精简环境不等同于 OS 沙箱。"""

import json
import math
import os
import signal
import subprocess
from collections.abc import Callable
from concurrent.futures import Future
from tempfile import TemporaryDirectory
from threading import Event, Thread
from time import monotonic
from typing import IO, Any

type Data = dict[str, Any]
_FRAME = 64 * 1024


class AdapterError(ValueError):
    """仅含宿主提供的说明，不透出参数、异常文本、标准错误或本机路径。"""


def _unique(pairs: list[tuple[str, Any]]) -> Data:
    result: Data = {}
    for name, value in pairs:
        if name in result:
            raise ValueError
        result[name] = value
    return result


def _check(value: object, depth: int = 0) -> None:
    if depth > 16 or isinstance(value, float) and not math.isfinite(value):
        raise ValueError
    if isinstance(value, dict):
        for key, child in value.items():
            if not isinstance(key, str):
                raise TypeError
            key.encode()
            _check(child, depth + 1)
    elif isinstance(value, list):
        for child in value:
            _check(child, depth + 1)
    elif isinstance(value, str):
        value.encode()
    elif value is not None and not isinstance(value, (int, float, bool)):
        raise AdapterError("适配器需要 JSON 对象。")


def decode(text: str) -> Data:
    data = json.loads(text, object_pairs_hook=_unique)
    if not isinstance(data, dict):
        raise AdapterError("消息须为 JSON 对象。")
    _check(data)
    return data


def encode(data: Data) -> bytes:
    _check(data)
    frame = (
        json.dumps(
            data, ensure_ascii=False, allow_nan=False, separators=(",", ":")
        ).encode()
        + b"\n"
    )
    if len(frame) > _FRAME:
        raise AdapterError("适配器请求超过大小上限。")
    return frame


class Channel:
    def __init__(
        self, sender: IO[bytes], receiver: IO[bytes], stop: Event, deadline: float
    ) -> None:
        self.sender = sender
        self.receiver = receiver
        self.stop = stop
        self.deadline = deadline

    def send(self, message: Data, *, last: bool = False) -> None:
        # 在 MCP 握手和清单核对期间撤权时，不得继续发送工具调用。
        if self.stop.is_set():
            raise AdapterError("本次适配器请求已取消。")
        if monotonic() >= self.deadline:
            raise AdapterError("适配器请求超时。")
        self.sender.write(encode(message))
        self.sender.flush()
        if last:
            self.sender.close()

    def read(self) -> Data:
        frame = self.receiver.readline(_FRAME + 1)
        if len(frame) > _FRAME:
            raise AdapterError("适配器响应超过大小上限。")
        if not frame.endswith(b"\n"):
            raise AdapterError("适配器未返回完整的消息。")
        return decode(frame.decode("utf-8"))


def _exchange(
    process: subprocess.Popen[bytes],
    talk: Callable[[Channel], Data],
    result: Future[Data],
    stop: Event,
    deadline: float,
) -> None:
    try:
        assert process.stdin and process.stdout
        with process.stdin, process.stdout:
            response = talk(Channel(process.stdin, process.stdout, stop, deadline))
            process.stdin.close()
            # 单次调用只接受协商过的响应，拒绝额外帧及非零退出。
            if process.stdout.read(1) or process.wait() != 0:
                raise AdapterError("适配器退出异常或返回了多余消息。")
        result.set_result(response)
    except AdapterError as exc:
        result.set_exception(exc)
    except (
        ValueError,
        TypeError,
        OSError,
        LookupError,
        AttributeError,
        ArithmeticError,
        RecursionError,
    ):
        result.set_exception(AdapterError("适配器消息无效或连接已断开。"))


def run(
    argv: tuple[str, ...],
    timeout_ms: int,
    stop: Event,
    talk: Callable[[Channel], Data],
) -> Data:
    # 单独的 I/O 线程处理可能阻塞的管道，写入、握手、工具查询和退出共用截止时间。
    deadline = monotonic() + timeout_ms / 1000
    with TemporaryDirectory(prefix="ve-agent-") as cwd:
        env = dict.fromkeys(("HOME", "USERPROFILE", "TMPDIR", "TEMP", "TMP"), cwd)
        env.update(LANG="C.UTF-8", PYTHONUTF8="1")
        if os.name == "nt":
            env["SystemRoot"] = os.environ["SystemRoot"]
        if stop.is_set():
            raise AdapterError("本次适配器请求已取消。")
        process = subprocess.Popen(
            argv,
            cwd=cwd,
            env=env,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            shell=False,
            close_fds=True,
            start_new_session=os.name == "posix",
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        result: Future[Data] = Future()
        worker = Thread(
            target=_exchange, args=(process, talk, result, stop, deadline), daemon=True
        )
        try:
            worker.start()
            while not stop.is_set():
                remaining = deadline - monotonic()
                if remaining <= 0:
                    raise AdapterError("适配器请求超时。")
                try:
                    return result.result(timeout=min(0.025, remaining))
                except TimeoutError:
                    continue
            raise AdapterError("本次适配器请求已取消。")
        finally:
            if process.returncode is None:
                try:
                    if os.name == "posix":
                        os.killpg(process.pid, signal.SIGKILL)
                    else:
                        process.kill()
                except ProcessLookupError:
                    pass
                process.wait(timeout=1)
            if worker.ident is not None:
                worker.join(timeout=0.5)
