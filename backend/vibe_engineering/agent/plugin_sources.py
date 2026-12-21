"""第 07 章。安装源只读快照，包内路径不用于解压、加载模块或执行命令。"""

import base64
import os
import re
import shutil
import stat
import subprocess
import unicodedata
import zlib
from hashlib import sha1, sha256
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any
from zipfile import ZIP_DEFLATED, ZIP_STORED, BadZipFile, ZipFile

MAX_FILE = 512 * 1024
MAX_TOTAL = 2 * 1024**2
MAX_FILES = 64
_BAD = re.compile(r'[<>:"\\|?*\x00-\x1f\x7f]')
_DEVICE = re.compile(r"con|prn|aux|nul|(?:com|lpt)[0-9¹²³]", re.IGNORECASE)
_COMMIT = re.compile(r"[a-f0-9]{40}")
type Files = dict[str, bytes]
type Source = dict[str, Any]


def safe_name(value: object, *, single: bool = False) -> str:
    if not isinstance(value, str) or not 0 < len(value) <= 240:
        raise ValueError("插件文件名无效。")
    parts = value.split("/")
    if len(parts) > (1 if single else 8) or any(
        not part
        or part.startswith(".")
        or part != part.strip()
        or part.endswith(".")
        or _BAD.search(part)
        or _DEVICE.fullmatch(part.split(".")[0].rstrip())
        or not part.isprintable()
        or len(part.encode()) > 200
        for part in parts
    ):
        raise ValueError("插件路径必须是导入区内的普通相对路径。")
    return value


def _key(name: str) -> str:
    return unicodedata.normalize("NFC", name).casefold()


class _Files:
    def __init__(self) -> None:
        self.data: Files = {}
        self.seen: dict[str, str] = {}
        self.size = 0

    def add(self, name: str, data: bytes | None) -> None:
        parts = safe_name(name).split("/")
        for i in range(1, len(parts) + 1):
            sub = "/".join(parts[:i])
            key = _key(sub)
            if self.seen.setdefault(key, sub) != sub or sub in self.data:
                raise ValueError("插件文件路径重复或冲突。")
        if len(self.seen) > MAX_FILES * 2:
            raise ValueError("插件目录过多。")
        if data is not None:
            self.size += len(data)
            if (
                len(data) > MAX_FILE
                or self.size > MAX_TOTAL
                or len(self.data) >= MAX_FILES
            ):
                raise ValueError("插件文件数量或大小超过限制。")
            if any(key.startswith(_key(name) + "/") for key in self.seen):
                raise ValueError("文件和目录同名。")
            self.data[name] = data


def _decode(value: object, limit: int) -> bytes:
    if not isinstance(value, str) or len(value) > 4 * ((limit + 2) // 3):
        raise ValueError("插件编码大小不正确。")
    raw = base64.b64decode(value, validate=True)
    if len(raw) > limit or base64.b64encode(raw).decode() != value:
        raise ValueError("请使用标准 Base64 编码。")
    return raw


def _zip(raw: bytes, files: _Files) -> None:
    # ZipFile 会一次性构造中央目录。预先限制目录长度和条目数量。
    if (
        len(raw) < 22
        or raw[-22:-18] != b"PK\x05\x06"
        or raw[-2:] != b"\0\0"
        or not raw.startswith(b"PK\x03\x04")
        or raw[-42:-38] == b"PK\x06\x07"
        or int.from_bytes(raw[-12:-10], "little") > 2 * MAX_FILES
        or int.from_bytes(raw[-10:-6], "little") > 128 * 1024
    ):
        raise ValueError("ZIP 目录无效或过大。")
    with ZipFile(BytesIO(raw)) as archive:
        seen: set[str] = set()
        for info in archive.infolist():
            name = info.orig_filename.removesuffix("/")
            kind = stat.S_IFMT(info.external_attr >> 16)
            if (
                info.orig_filename != info.filename
                or name in seen
                or kind not in (0, stat.S_IFDIR if info.is_dir() else stat.S_IFREG)
                or info.external_attr & 0x400
                or info.file_size > MAX_FILE
                or info.compress_type not in (ZIP_STORED, ZIP_DEFLATED)
                or info.flag_bits & ~0x80E
                or (info.is_dir() and info.file_size)
            ):
                raise ValueError("ZIP 文件属性、路径或大小不支持。")
            seen.add(name)
            with archive.open(info) as stream:
                data = stream.read(MAX_FILE + 1)
            if len(data) != info.file_size:
                raise ValueError("ZIP 文件不完整。")
            files.add(name, None if info.is_dir() else data)


def check(path: Path, *, directory: bool = False) -> os.stat_result:
    item = path.lstat()
    if getattr(item, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT or (
        not stat.S_ISDIR(item.st_mode)
        if directory
        else (not stat.S_ISREG(item.st_mode) or item.st_nlink != 1)
    ):
        raise ValueError("插件源或存储包含链接或特殊文件。")
    return item


def _read(path: Path, limit: int) -> bytes:
    info = check(path)
    if info.st_size > limit:
        raise ValueError("插件文件超过大小限制。")
    with path.open("rb") as stream:
        if not os.path.samestat(info, os.fstat(stream.fileno())):
            raise ValueError("读取时插件文件已变化。")
        data = stream.read(limit + 1)
    if len(data) != info.st_size or not os.path.samestat(info, check(path)):
        raise ValueError("读取时插件文件已变化。")
    return data


def _directory(folder: Path, files: _Files, prefix: str = "") -> None:
    before = check(folder, directory=True)
    for file in folder.iterdir():
        name = prefix + file.name
        if stat.S_ISDIR(file.lstat().st_mode):
            files.add(name, None)
            _directory(file, files, name + "/")
        else:
            files.add(name, _read(file, MAX_FILE))
    if not os.path.samestat(before, check(folder, directory=True)):
        raise ValueError("插件目录已变化。")


def _objects(source: Path, target: Path) -> None:
    # 仅将本地对象库的普通对象及 pack/idx 复制到隔离目录。绝不加载仓库配置、
    # hooks、工作树、alternates 或远端，也不使用插件提供的 Git 命令。
    check(source, directory=True)
    target.mkdir()
    budget = 32 * 1024**2
    count = 0
    for sub in source.iterdir():
        if sub.name == "info":
            continue
        if not re.fullmatch(r"pack|[a-f0-9]{2}", sub.name):
            raise ValueError("Git 对象库目录异常。")
        check(sub, directory=True)
        (target / sub.name).mkdir()
        for path in sub.iterdir():
            count += 1
            if count > 2048:
                raise ValueError("请使用小型插件仓库或导入 ZIP。")
            if sub.name == "pack":
                if not re.fullmatch(r"pack-[a-f0-9]{40}\.(?:pack|idx)", path.name):
                    continue
            elif not re.fullmatch("[0-9a-f]{38}", path.name):
                raise ValueError("Git 对象名无效。")
            data = _read(path, budget)
            budget -= len(data)
            (target / sub.name / path.name).write_bytes(data)


def _git(folder: Path, commit: str, files: _Files) -> None:
    executable = shutil.which("git")
    if not executable or not isinstance(commit, str) or not _COMMIT.fullmatch(commit):
        raise ValueError("需要本机 Git 和完整的 40 位提交号。")
    git = folder / ".git"
    check(git, directory=True)
    with TemporaryDirectory(prefix="ve-plugin-") as temp:
        repo = Path(temp)
        (repo / "refs").mkdir()
        (repo / "HEAD").write_text("ref: refs/heads/main\n", encoding="ascii")
        _objects(git / "objects", repo / "objects")
        env = {k: os.environ[k] for k in ("SystemRoot", "WINDIR") if k in os.environ}
        env.update(
            GIT_CONFIG_NOSYSTEM="1",
            GIT_CONFIG_GLOBAL=os.devnull,
            GIT_ALLOW_PROTOCOL="",
            GIT_NO_REPLACE_OBJECTS="1",
        )

        def objects(ids: list[str], kind: str) -> list[bytes]:
            if not ids:
                return []
            if len(ids) > 128 or any(not _COMMIT.fullmatch(oid) for oid in ids):
                raise ValueError("Git 对象清单异常。")

            def query(mode: str) -> bytes:
                result = subprocess.run(
                    [executable, "--git-dir=.", "cat-file", mode],
                    input=("\n".join(ids) + "\n").encode(),
                    cwd=repo,
                    env=env,
                    capture_output=True,
                    timeout=5,
                    check=True,
                )
                return result.stdout

            headers = query("--batch-check").splitlines()
            if len(headers) != len(ids):
                raise ValueError("Git 快照不完整。")
            sizes = []
            for oid, line in zip(ids, headers, strict=True):
                if not line.startswith(f"{oid} {kind} ".encode()):
                    raise ValueError("请核对 Git 提交和对象。")
                sizes.append(int(line.split()[-1]))
            if min(sizes) < 0 or max(sizes) > MAX_FILE or sum(sizes) > MAX_TOTAL:
                raise ValueError("Git 插件快照过大。")
            stream = BytesIO(query("--batch"))
            values = []
            for oid, line, size in zip(ids, headers, sizes, strict=True):
                if stream.readline() != line + b"\n":
                    raise ValueError("Git 对象头不一致。")
                data = stream.read(size)
                digest = sha1(
                    f"{kind} {size}\0".encode() + data, usedforsecurity=False
                ).hexdigest()
                if digest != oid or stream.read(1) != b"\n":
                    raise ValueError("Git 对象摘要不一致。")
                values.append(data)
            return values

        [revision] = objects([commit], "commit")
        tree = revision.split(b"\n", 1)[0]
        if not tree.startswith(b"tree "):
            raise ValueError("Git 提交不完整。")
        trees = [("", tree[5:].decode("ascii"))]
        blobs: dict[str, str] = {}
        while trees:
            pending, trees = trees, []
            data = objects([oid for _, oid in pending], "tree")
            for (base, _), raw in zip(pending, data, strict=True):
                start = 0
                while start < len(raw):
                    end = raw.index(b"\0", start)
                    mode, name = raw[start:end].split(b" ", 1)
                    key = base + safe_name(name.decode(), single=True)
                    oid = raw[end + 1 : end + 21].hex()
                    start = end + 21
                    if mode == b"40000":
                        files.add(key, None)
                        trees.append((key + "/", oid))
                    elif mode in (b"100644", b"100755") and key not in blobs:
                        blobs[key] = oid
                    else:
                        raise ValueError("Git 快照含链接、子模块或重复路径。")
                    if len(blobs) > MAX_FILES or len(trees) > 128:
                        raise ValueError("Git 快照文件过多。")
        for path_name, raw in zip(
            blobs, objects(list(blobs.values()), "blob"), strict=True
        ):
            files.add(path_name, raw)


def snapshot(root: Path, source: Source) -> tuple[Source, Files]:
    if type(source) is not dict:
        raise ValueError("请提供插件来源。")
    files = _Files()
    kind = source.get("kind")
    keys = source.keys()
    try:
        if kind == "zip" and keys == {"kind", "name", "data"}:
            raw = _decode(source["data"], MAX_TOTAL)
            origin = {
                "kind": kind,
                "name": safe_name(source["name"], single=True),
                "sha256": sha256(raw).hexdigest(),
            }
            _zip(raw, files)
        elif kind == "directory" and keys == {"kind", "name", "files"}:
            origin = {
                "kind": kind,
                "name": safe_name(source["name"], single=True),
                "uploaded": True,
            }
            entries = source["files"]
            if type(entries) is not list or len(entries) > MAX_FILES:
                raise ValueError("插件文件清单无效。")
            for entry in entries:
                if type(entry) is not dict or entry.keys() != {"name", "data"}:
                    raise ValueError("插件文件必须包含名称与数据。")
                files.add(entry["name"], _decode(entry["data"], MAX_FILE))
        elif (kind == "directory" and keys == {"kind", "path"}) or (
            kind == "git" and keys == {"kind", "path", "commit"}
        ):
            name = safe_name(source["path"])
            folder = root / "imports"
            check(root, directory=True)
            check(folder, directory=True)
            for part in name.split("/"):
                folder = folder / part
                check(folder, directory=True)
            origin = {"kind": kind, "name": name}
            if kind == "directory":
                _directory(folder, files)
            else:
                origin["commit"] = source["commit"]
                _git(folder, source["commit"], files)
        else:
            raise ValueError("不支持的插件来源或额外字段。")
    except (
        OSError,
        subprocess.SubprocessError,
        BadZipFile,
        RuntimeError,
        UnicodeError,
        zlib.error,
        EOFError,
        NotImplementedError,
    ) as exc:
        raise ValueError(
            "无法读取插件源，请核对本机导入区、完整提交号或 ZIP 文件。"
        ) from exc
    return origin, files.data
