"""AC-071 · VE-P1 离线传递。只读源包，在全新目录登记独立工程。"""

import argparse
import json
import os
import secrets
import sqlite3
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from hashlib import sha256
from pathlib import Path
from shutil import disk_usage
from struct import error as StructError
from tempfile import TemporaryDirectory
from typing import IO, NoReturn
from zipfile import BadZipFile, LargeZipFile, ZipFile

# 源码树和 Windows 可携带解释器均可在 -I 模式执行，不依赖当前目录或 PYTHONPATH。
if __name__ == "__main__":
    scripts = Path(__file__).resolve().parent
    sys.path[:0] = [str(scripts.parent / "backend"), str(scripts)]

from device_restore_identity import Signals, compare, observe, validate
from device_restore_state import Row, checkpoint, inspect_state, require
from vibe_engineering.workspace import portable_zip
from vibe_engineering.workspace.portable import (
    CHUNK_SIZE,
    MAX_PACKAGE_BYTES,
    BlobStore,
    CorruptBlob,
    Invalid,
    MissingBlob,
    checked_digest,
)
from vibe_engineering.workspace.project import Conflict, MissingCheckpoint, ProjectStore
from vibe_engineering.workspace.project_files import (
    entry,
    publish_path,
    sync_directory,
    write_file,
)
from vibe_engineering.workspace.project_state import decode

_ARCHIVE = "project.zip"
_MANIFEST = "manifest.json"
_MAX_RECORD = 512 * 1024


def _bytes(value: object) -> bytes:
    return (
        json.dumps(value, sort_keys=True, allow_nan=False, ensure_ascii=False, indent=2)
        + "\n"
    ).encode()


def _digest(data: bytes) -> str:
    return sha256(data).hexdigest()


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


def _fingerprint(path: Path, output: IO[bytes] | None = None) -> Row:
    info = entry(path)
    if not info or not 0 < info.st_size <= MAX_PACKAGE_BYTES:
        raise Invalid("备份缺失、为空或超过 1 GiB。")
    size, digest = 0, sha256()
    with path.open("rb") as stream:
        while block := stream.read(CHUNK_SIZE):
            size += len(block)
            require(size <= info.st_size, "备份在读取期间发生变化。")
            digest.update(block)
            if output is not None and output.write(block) != len(block):
                raise OSError
    require(size == info.st_size, "备份在读取期间发生变化。")
    return {"archive_bytes": size, "archive_sha256": digest.hexdigest()}


def _read_record(path: Path, pin: str | None = None) -> tuple[bytes, Row]:
    info = entry(path)
    if not info or not 0 < info.st_size <= _MAX_RECORD:
        raise Invalid("核验单或回执缺失、为空或过大。")
    with path.open("rb") as stream:
        raw = stream.read(_MAX_RECORD + 1)
    require(len(raw) == info.st_size)
    if pin is not None:
        require(_digest(raw) == checked_digest(pin), "与独立留存的文件摘要不符。")
    value = decode(raw)
    if not isinstance(value, dict):
        raise Invalid("核验单或回执结构无效。")
    checksum = value.pop("record_sha256", None)
    require(_digest(_bytes(value)) == checksum, "核验单或回执校验失败。")
    return raw, value


def _record(value: Row) -> bytes:
    return _bytes({**value, "record_sha256": _digest(_bytes(value))})


def _inspect(path: Path, workspace: Path | None = None) -> tuple[Row, Row]:
    with path.open("rb") as stream:
        if workspace is None:
            # 与 export_package 使用同一只读预检，禁止先用通用 ZIP 读取不可信目录。
            state, _ = portable_zip._verify(stream, None)
        else:
            state = portable_zip.import_package(BlobStore(workspace), stream)
        with ZipFile(stream) as package:
            summary = inspect_state(state, package)
    # 不能发送一个即使 CAD 完好也无法登记或保存的工作台。
    checkpoint(state, "0" * 64, summary["state_sha256"])
    return state, summary


def _manifest(summary: Row, challenge: str, source: Signals) -> bytes:
    return _record(
        {
            "format": "VE-P1-transfer/1",
            "challenge": challenge,
            "source": source,
            "summary": summary,
        }
    )


def pack(source: Path, bundle: Path) -> Row:
    _new(bundle)
    with _staging(bundle.parent, ".ve-send-") as temp:
        out = temp / "transfer"
        out.mkdir()
        copy = out / _ARCHIVE
        require(
            disk_usage(out).free >= source.lstat().st_size, "传递目录可用空间不足。"
        )
        with copy.open("xb") as stream:
            fingerprint = _fingerprint(source, stream)
            stream.flush()
            os.fsync(stream.fileno())
        _, details = _inspect(copy)
        require(
            _fingerprint(copy) == fingerprint == _fingerprint(source),
            "原件与传递副本不符。",
        )
        summary = {**fingerprint, **details}
        challenge = secrets.token_hex(32)
        body = _manifest(summary, challenge, observe(challenge))
        write_file(out / _MANIFEST, body)
        require(_read_record(out / _MANIFEST)[0] == body)
        sync_directory(out)
        _publish(out, bundle)
    return {
        "manifest_sha256": _digest(body),
        "summary": summary,
        "source_unchanged": True,
    }


def _bundle(
    bundle: Path, workspace: Path | None = None, pin: str | None = None
) -> tuple[Row, Row, str]:
    require(
        entry(bundle, directory=True)
        and {p.name for p in bundle.iterdir()} == {_MANIFEST, _ARCHIVE},
        "传递目录只允许 project.zip 和 manifest.json。",
    )
    body, record = _read_record(bundle / _MANIFEST, pin)
    challenge = checked_digest(record["challenge"])
    sender = validate(record["source"])
    archive = bundle / _ARCHIVE
    before = _fingerprint(archive)
    require(before.items() <= record["summary"].items(), "传递 ZIP 长度或摘要不符。")
    if workspace is not None:
        # VE-P1 不压缩。ZIP 字节数可用作随包内容所需磁盘空间的预估。
        require(
            disk_usage(workspace.parent).free >= before["archive_bytes"],
            "接收工作区可用空间不足。",
        )
    state, details = _inspect(archive, workspace)
    require(
        body == _manifest({**before, **details}, challenge, sender),
        "核验单格式、版本或工程内容不符。",
    )
    require(
        before == _fingerprint(archive) and body == _read_record(bundle / _MANIFEST)[0],
        "核验期间传递文件发生变化。",
    )
    return state, record, _digest(body)


def _receipt(
    manifest: Row, manifest_hash: str, receiver: Signals, project_hash: str, body: bytes
) -> bytes:
    session = decode(body)
    if not isinstance(session, dict):
        raise Invalid("无法回读工作台。")
    system = session["states"][session["index"]]
    require(
        system["mode"] == "只读"
        and not system["jobs"]
        and system["paused"] is True
        and not any(system["enabled"].values())
        and not any(
            system[field] for field in ("messages", "convos", "chatDraft", "memory")
        )
    )
    return _record(
        {
            "format": "VE-P1-receipt/1",
            "manifest_sha256": manifest_hash,
            "summary": manifest["summary"],
            "receiver": receiver,
            "project_manifest_sha256": project_hash,
            "revision": 1,
            "checkpoint_sha256": _digest(body),
            "bundle_unchanged": True,
            "restored": {
                "projects": len(session["catalog"]),
                "systems": len(session["systems"]),
                "jobs": len(system["jobs"]),
                "queue_paused": system["paused"],
                "enabled_plugins": sum(system["enabled"].values()),
                "conversations": len(system["convos"]),
                "mode": system["mode"],
                "active": system["active"],
            },
            "physical_verified": False,
            "physical_status": compare(manifest["source"], receiver),
        }
    )


def _reopen(workspace: Path, expected: bytes, project_hash: str, files: Row) -> None:
    project = ProjectStore(workspace)
    require(_digest(project.manifest.read_bytes()) == project_hash)
    require(project.read() == (1, expected) == project.read(1), "工程保存点回读不符。")
    recovery = project.recovery()
    checkpoints, pending = recovery["checkpoints"], recovery["pending"]
    require(
        not recovery["damaged"]
        and isinstance(checkpoints, list)
        and len(checkpoints) == 1
        and isinstance(pending, dict)
        and not any(pending.values()),
        "工程存在损坏或未发布内容。",
    )
    require(
        {p.name for p in workspace.iterdir()} == {"project.vibe", "data"}
        and {p.name for p in project.files.data.iterdir()}
        == {"objects", "staging", "cad", "project.sqlite"},
        "发现额外文件或运行目录。",
    )
    cad = BlobStore(workspace)
    require({p.name for p in cad.objects.iterdir()} == files.keys())
    for fingerprint, spec in files.items():
        require(cad.verify(fingerprint) == spec["bytes"], "CAD 回读长度不符。")


def restore(bundle: Path, workspace: Path, receipt: Path, pin: str | None) -> Row:
    require(
        bundle not in workspace.parents
        and bundle not in receipt.parents
        and receipt != workspace
        and receipt.suffix.lower() == ".json",
        "工作区和 JSON 回执须位于传递目录外，使用不同的新路径。",
    )
    _new(workspace)
    _new(receipt)
    with (
        _staging(workspace.parent, ".ve-restore-") as temp,
        _staging(receipt.parent, ".ve-return-") as returning,
    ):
        stage = temp / "project"
        state, manifest, manifest_hash = _bundle(bundle, stage, pin)
        project = ProjectStore(stage)
        # BlobStore 首次发布创建 UUID，首个保存点会将已校验的暂存入口移至根目录。
        project_hash = _digest((project.files.staging / "project.vibe").read_bytes())
        body = checkpoint(state, project_hash, manifest["summary"]["state_sha256"])
        require(project.save(0, body) == 1)
        files = manifest["summary"]["files"]
        _reopen(stage, body, project_hash, files)
        receiver = observe(manifest["challenge"])
        record = _receipt(manifest, manifest_hash, receiver, project_hash, body)
        pending = returning / "receipt.json"
        write_file(pending, record)
        require(_read_record(pending)[0] == record)
        _publish(stage, workspace)
        _reopen(workspace, body, project_hash, files)
        _publish(pending, receipt)
    return {
        "manifest_sha256": manifest_hash,
        "receipt_sha256": _digest(record),
        "revision": 1,
        "checkpoint_sha256": _digest(body),
        "summary": manifest["summary"],
        "physical_status": compare(manifest["source"], receiver),
    }


def verify(source: Path, bundle: Path, receipt: Path, pin: str | None) -> Row:
    archive = bundle / _ARCHIVE
    require(
        bundle not in receipt.parents and source != archive,
        "请使用独立保留的源 ZIP、传递目录与回执。",
    )
    state, manifest, manifest_hash = _bundle(bundle)
    require(
        _fingerprint(source).items() <= manifest["summary"].items()
        and not source.samefile(archive),
        "源端原件已变化，或与传递文件为同一文件。",
    )
    raw, result = _read_record(receipt, pin)
    project_hash = checked_digest(result["project_manifest_sha256"])
    receiver = validate(result["receiver"])
    body = checkpoint(state, project_hash, manifest["summary"]["state_sha256"])
    require(
        raw == _receipt(manifest, manifest_hash, receiver, project_hash, body),
        "回执与本次传递、工程内容、独立副本或设备摘要不符。",
    )
    status = compare(manifest["source"], receiver, observe(manifest["challenge"]))
    return {
        "manifest_sha256": manifest_hash,
        "receipt_sha256": _digest(raw),
        "checkpoint_sha256": _digest(body),
        "summary": manifest["summary"],
        "source_unchanged": True,
        "physical_status": status,
    }


class _Parser(argparse.ArgumentParser):
    def error(self, message: str) -> NoReturn:
        raise Invalid("命令参数无效，请参阅 --help。")


def _run() -> Row:
    parser = _Parser(description=__doc__, allow_abbrev=False)
    actions = parser.add_subparsers(dest="command", required=True)
    for name, help_text in (
        ("pack", "从原始 ZIP 创建传递目录"),
        ("restore", "在新工作区恢复并生成 JSON 回执"),
        ("verify", "在源机用留存原件复核回执"),
    ):
        action = actions.add_parser(name, help=help_text, allow_abbrev=False)
        action.add_argument("--bundle", type=Path, required=True)
        if name != "restore":
            action.add_argument("--source", type=Path, required=True)
        if name != "pack":
            action.add_argument("--receipt", type=Path, required=True)
        if name == "restore":
            action.add_argument("--workspace", type=Path, required=True)
            action.add_argument(
                "--manifest-sha256", help="源机另行留存的核验单文件摘要"
            )
        if name == "verify":
            action.add_argument("--receipt-sha256", help="接收机另行留存的回执文件摘要")
    args = parser.parse_args()
    bundle = _local(args.bundle)
    if args.command == "pack":
        return pack(_local(args.source), bundle)
    receipt = _local(args.receipt)
    if args.command == "restore":
        return restore(bundle, _local(args.workspace), receipt, args.manifest_sha256)
    return verify(_local(args.source), bundle, receipt, args.receipt_sha256)


def main() -> int:
    try:
        report = _run()
    except Invalid as exc:
        message = str(exc)
    except (BadZipFile, LargeZipFile, EOFError, StructError, NotImplementedError):
        message = "ZIP 结构或文件校验失败。"
    except (
        OSError,
        sqlite3.Error,
        MissingBlob,
        CorruptBlob,
        Conflict,
        MissingCheckpoint,
    ):
        message = "本机路径不安全、存储不可用或工程回读失败。"
    except (
        AttributeError,
        IndexError,
        KeyError,
        OverflowError,
        RecursionError,
        TypeError,
        ValueError,
    ):
        message = "工程结构、引用或核验记录无效。"
    else:
        print(
            json.dumps(
                {"ok": True, "physical_verified": False, **report}, ensure_ascii=False
            )
        )
        return 0
    print(
        json.dumps(
            {"ok": False, "physical_verified": False, "error": message},
            ensure_ascii=False,
        )
    )
    return 2


if __name__ == "__main__":
    sys.exit(main())
