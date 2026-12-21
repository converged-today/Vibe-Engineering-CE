"""本机作业归档的限长读取，拒绝链接和读取期间被替换的文件。"""

import os
from pathlib import Path

from . import r05


def read(path: Path, limit: int) -> bytes:
    info = r05.check_path(path)
    if not 0 < info.st_size <= limit:
        raise ValueError
    with path.open("rb") as stream:
        if not os.path.samestat(info, os.fstat(stream.fileno())):
            raise ValueError
        data = stream.read(limit + 1)
    if len(data) != info.st_size or not os.path.samestat(info, r05.check_path(path)):
        raise ValueError
    return data
