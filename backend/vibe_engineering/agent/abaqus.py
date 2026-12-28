"""Abaqus 2026 LE 本机连接。仅允许已配置的程序和当前系统目录中的结果副本。"""

import json
import os
import re
import shutil
import subprocess
import tempfile
from hashlib import file_digest
from pathlib import Path
from threading import Lock
from typing import TYPE_CHECKING, Any

from ..tools.engineering import inspect_with_digest
from ..tools.script_inventory import checked_directory
from .script_reviews import review_store

if TYPE_CHECKING:
    from .host import Context

type Data = dict[str, Any]
NAME = re.compile(r"[\w() -][\w.() -]{0,122}\.odb", re.IGNORECASE)
RELEASE = "Abaqus Learning Edition 2026"
WINDOWS = os.name == "nt"
MAX_SIZE = 512 * 1024**2


def sha(path: Path) -> str:
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def launcher(root: Path) -> Path:
    config = root / "abaqus.json"
    if config.is_symlink() or not config.is_file() or config.stat().st_size > 8192:
        raise ValueError("请在本机助手目录配置 abaqus.json。")
    data = json.loads(config.read_text(encoding="utf-8-sig"))
    if (
        not isinstance(data, dict)
        or set(data) != {"launcher", "sha256"}
        or not isinstance(data["launcher"], str)
        or not isinstance(data["sha256"], str)
    ):
        raise ValueError("请核对 Abaqus 启动配置。")
    exe = Path(data["launcher"])
    if (
        not exe.is_absolute()
        or exe.name.lower() != "smalauncherle.exe"
        or str(exe).startswith("\\\\")
        or exe.resolve() != exe
        or not exe.is_file()
        or sha(exe) != data["sha256"].lower()
    ):
        raise ValueError("Abaqus 启动器路径或文件摘要已变化，请重新核验。")
    return exe


def probe(exe: Path) -> None:
    worker = Path(__file__).resolve().parents[1] / "tools" / "odb_probe.py"
    with tempfile.TemporaryDirectory(prefix="ve-abq-test-") as temp:
        for args in (["information=release"], ["python", str(worker)]):
            result = subprocess.run(
                [str(exe), *args],
                cwd=temp,
                stdin=subprocess.DEVNULL,
                capture_output=True,
                timeout=20,
                check=True,
            )
            if (
                args[0] == "information=release"
                and RELEASE.encode() not in result.stdout.splitlines()
            ):
                raise ValueError("未检测到 Abaqus 2026 学习版。")
        if (Path(temp) / "odb.ready").read_bytes() != b"ok":
            raise ValueError("未能载入 Abaqus odbAccess。")


def valid_file(file: Path) -> bool:
    return bool(
        NAME.fullmatch(file.name)
        and not file.is_symlink()
        and not file.is_junction()
        and file.is_file()
        and file.stat().st_nlink == 1
        and 0 < file.stat().st_size <= MAX_SIZE
    )


def open_copy(exe: Path, file: Path, digest: str, folder: Path) -> None:
    # CAE 的环境文件与工作目录隔离。每次只打开一份新副本，保留用户另存的文件。
    view = Path(
        tempfile.mkdtemp(prefix="view-", dir=checked_directory(folder / "abaqus-views"))
    )
    dest = view / "result.odb"
    shutil.copyfile(file, dest)
    if sha(dest) != digest:
        raise ValueError("结果文件已变更，请重新读取。")
    script = Path(__file__).resolve().parents[1] / "tools" / "odb_view.py"
    shutil.copyfile(script, view / "odb_view.py")
    subprocess.Popen(
        [str(exe), "cae", "script=odb_view.py"],
        cwd=view,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


class Abaqus:
    def __init__(self, root: Path):
        self.root = root
        self.ready = False
        self.message = "尚未配置 Abaqus 2026 学习版。"
        self.lock = Lock()
        self.readings: dict[str, tuple[str, str]] = {}
        if (root / "abaqus.json").exists():
            self.test()

    def test(self) -> None:
        self.ready = False
        self.readings.clear()
        if not WINDOWS:
            self.message = "当前连接需要 Windows。"
            return
        try:
            probe(launcher(self.root))
        except (OSError, subprocess.SubprocessError, ValueError, RecursionError):
            self.message = "本机检测未通过。请检查启动器、配置文件摘要与 odbAccess。"
        else:
            self.ready = True
            self.message = "已验证 Abaqus 2026 学习版启动器和 odbAccess。"

    def handle(self, ctx: "Context", op: str, data: Data) -> Data:
        if not self.lock.acquire(blocking=False):
            raise ValueError("本机 Abaqus 正在检查，请稍后重试。")
        try:
            if op == "abaqus-check":
                self.test()
            status = {
                "ready": self.ready,
                "message": self.message,
                "files": [],
                "folder": "",
            }
            if op in {"abaqus-list", "abaqus-check"}:
                if not self.ready or not any(
                    r[0] == ctx.system and len(r) >= 7 and r[6] == "user"
                    for r in ctx.state["systems"]
                ):
                    return status
                folder = checked_directory(review_store(self.root, ctx).folder / "odb")
                files = sorted(p.name for p in folder.iterdir() if valid_file(p))
                return dict(status, folder=str(folder), files=files)
            if not self.ready or op not in {"abaqus-read", "abaqus-open"}:
                raise ValueError("请先测试本机 Abaqus 连接。")
            store = review_store(self.root, ctx)
            folder = checked_directory(store.folder / "odb")
            name = data["name"]
            if (
                not isinstance(name, str)
                or not NAME.fullmatch(name)
                or not valid_file(folder / name)
            ):
                raise ValueError("请从当前系统选择有效的 ODB 文件。")
            file = folder / name
            exe = launcher(self.root)
            if op == "abaqus-open":
                digest = data["digest"]
                if (
                    data["confirmed"] is not True
                    or not isinstance(digest, str)
                    or not re.fullmatch("[a-f0-9]{64}", digest)
                    or self.readings.get(ctx.key) != (name, digest)
                    or sha(file) != digest
                ):
                    raise ValueError("请重新读取并确认当前 ODB 版本。")
                open_copy(exe, file, digest, store.folder)
                return {"launched": True}
            self.readings.pop(ctx.key, None)
            fact, digest = inspect_with_digest(file, exe)
            store.update([fact], collect=False)
            if fact.status != "completed":
                raise ValueError("ODB 读取失败，请核对版本、文件完整性与末帧 U 输出。")
            self.readings[ctx.key] = (name, digest)
            detail = fact.detail.removesuffix(f" 文件 SHA-256 {digest}")
            return {"name": name, "detail": detail, "digest": digest}
        finally:
            self.lock.release()
