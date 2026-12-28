"""第 07 章。仅从服务启动环境选择本机 Codex，浏览器不能传路径或参数。"""

import os
import secrets
import sys
from base64 import b64encode
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .registry import PluginRegistry
from .runtime import Runtime

ID = "ce.codex.bracket"
WINDOWS = os.name == "nt"
ADAPTER = Path(__file__).with_name("codex_bracket.py")
type Data = dict[str, Any]


@dataclass(frozen=True)
class Environment:
    command: tuple[str, ...]
    stamp: tuple[tuple[int, ...], ...]


def _stamp(path: Path) -> tuple[int, ...]:
    stat = path.stat()
    return stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns


def discover(workspace: Path, root: Path) -> Environment | None:
    # Only absolute locations in the service PATH. Ignore shell wrappers, the
    # current directory and anything inside a project or plugin import.
    blocked = (workspace.resolve(), root.resolve())
    cwd = Path.cwd().resolve()
    dirs = [
        Path(d)
        for d in os.environ.get("PATH", "").split(os.pathsep)
        if d and Path(d).is_absolute()
    ]

    def locate(*names: str) -> Path | None:
        for folder in dirs:
            for name in names:
                candidate = folder / name
                if not candidate.is_file() or not os.access(candidate, os.X_OK):
                    continue
                path = candidate.resolve(strict=True)
                if (
                    folder.resolve() == cwd
                    or path.parent == cwd
                    or any(
                        p.is_relative_to(b)
                        for b in blocked
                        for p in (folder.resolve(), path)
                    )
                ):
                    continue
                return path
        return None

    cli = (
        locate("codex.exe", "node_modules/@openai/codex/bin/codex.js")
        if WINDOWS
        else locate("codex")
    )
    if cli is None:
        return None
    home = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex")
    if not home.is_absolute() or any(home.resolve().is_relative_to(b) for b in blocked):
        raise ValueError
    args = [
        sys.executable,
        "-I",
        "-B",
        "-S",
        "-X",
        "utf8",
        str(ADAPTER),
        str(cli),
        str(home.resolve()),
    ]
    files = [ADAPTER, cli]
    if cli.suffix.lower() == ".js":
        if cli.name != "codex.js":
            raise ValueError
        node = locate("node.exe" if WINDOWS else "node")
        if not node:
            raise ValueError
        args.append(str(node))
        files.append(node)
    elif WINDOWS and cli.suffix.lower() != ".exe":
        raise ValueError
    return Environment(tuple(args), tuple(map(_stamp, files)))


class Builtin:
    def __init__(
        self, registry: PluginRegistry, workspace: Path, configured: bool, custom: bool
    ):
        self.source: Data = {
            "kind": "directory",
            "name": "ce-codex",
            "files": [
                {
                    "name": "manifest.json",
                    "data": b64encode(
                        ADAPTER.with_name("codex.json").read_bytes()
                    ).decode(),
                }
            ],
        }
        meta = registry.preview(self.source)
        self.digest: str = meta["digest"]
        self.manifest: Data = meta["manifest"]
        self.root = registry.root
        self.workspace = workspace
        self.salt = secrets.token_hex(32)
        self.runtime = Runtime({})
        self.environment = None
        self.state = "error"
        self.message = "本机命令配置无效，请核对后重启服务。"
        if not configured:
            return
        if custom:
            self.state = "configured"
            self.message = "已保留本机自定义 Codex 配置，请在插件中测试连接。"
            return
        try:
            self.environment = discover(workspace, registry.root)
            if self.environment is None:
                self.state = "missing"
                self.message = "未找到 Codex CLI。安装后请重新启动本机服务。"
                return
            self.runtime = Runtime({ID: list(self.environment.command)})
        except (ValueError, OSError, RuntimeError):
            self.message = (
                "无法核对本机 Codex、Node.js 或登录目录，请检查安装后重启服务。"
            )
            return
        self.state = "available"
        self.message = "已检测到本机 Codex CLI 并确认登录。"

    def verify(self) -> None:
        if self.state != "available":
            raise ValueError(self.message)
        try:
            if self.environment == discover(self.workspace, self.root):
                return
        except (OSError, RuntimeError, ValueError):
            pass
        raise ValueError("Codex 环境已变化，请重启本机服务后重新检测。")
