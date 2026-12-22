"""离线恢复与升级共用的独立路径、同卷暂存和发布检查。"""

import os
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

from device_restore_state import require
from vibe_engineering.workspace.project_files import entry, publish_path, sync_directory


def _local(path: Path) -> Path:
    path = path.absolute()
    if os.name == "nt":
        require(
            not path.drive.startswith("\\\\")
            and all(
                ":" not in p
                and not p.endswith((" ", "."))
                and not Path(p).is_reserved()
                for p in path.parts[1:]
                if p != ".."
            ),
            "只接受本机普通路径。",
        )
    # 不使用 resolve() 跟随未知链接。允许在命令行中用 .. 指向已有父目录。
    path = Path(os.path.abspath(path))
    for parent in reversed(path.parents):
        require(entry(parent, directory=True) is not None, "父目录不存在或不安全。")
    return path


def _new(path: Path) -> None:
    require(not os.path.lexists(path), "输出路径已存在，请使用新路径。")
    for parent in path.parents:
        for marker in ("project.vibe", "personal.sqlite3", "data/project.sqlite"):
            require(not os.path.lexists(parent / marker), "禁止写入已有工程目录。")


@contextmanager
def _staging(parent: Path, prefix: str) -> Iterator[Path]:
    # Windows 删除失败副本时也必须能遍历含完整摘要的深层路径。
    # 只给 TemporaryDirectory 长路径表示，ProjectStore 仍使用普通绝对路径生成 SQLite URI。
    folder = Path("\\\\?\\" + str(parent)) if os.name == "nt" else parent
    with TemporaryDirectory(dir=folder, prefix=prefix) as temp:
        yield parent / Path(temp).name


def _publish(source: Path, target: Path) -> None:
    _new(target)
    if os.name != "nt" and source.is_file():
        os.link(source, target)
        source.unlink()
    else:
        publish_path(source, target)
    sync_directory(target.parent)
