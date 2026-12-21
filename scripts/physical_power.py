"""AC-016 / VER-05 专用物理试验机。只等待、核对证据及回放，永不控制电源。"""

import argparse
import json
import platform
import re
import sqlite3
import subprocess
import sys
import time
from datetime import UTC, datetime
from hashlib import file_digest
from pathlib import Path
from typing import Never
from uuid import UUID, uuid4
from xml.etree.ElementTree import ParseError

# 既支持离线嵌入式 -I，也支持从源码根以外的目录运行。只加载随包存储实现。
SCRIPTS = Path(__file__).resolve().parent
sys.path[:0] = [str(SCRIPTS), str(SCRIPTS.parent / "backend")]

import physical_power_store as storage
import physical_power_windows as windows
from physical_power_store import STAGES, Trial, digest
from physical_power_windows import Record, require, timestamp
from vibe_engineering.workspace import (
    project,
    project_events,
    project_files,
    project_objects,
    project_state,
)

FORMAT = "vibe-ce-physical-power-1"
PREFIX = "vibe-power-"
ERRORS = (
    OSError,
    ValueError,
    TypeError,
    KeyError,
    sqlite3.Error,
    project.Conflict,
    project.MissingCheckpoint,
    AttributeError,
    RecursionError,
    OverflowError,
    ParseError,
    subprocess.SubprocessError,
)


def utc() -> str:
    return datetime.now(UTC).isoformat()


def environment() -> Record:
    modules = (
        storage,
        windows,
        project,
        project_events,
        project_objects,
        project_files,
        project_state,
    )
    paths = [Path(__file__)]
    for module in modules:
        if not module.__file__:
            raise ValueError("无法校验存储源码")
        paths.append(Path(module.__file__))
    return {
        "system": platform.system(),
        "version": platform.version(),
        "python": platform.python_version(),
        "sqlite": sqlite3.sqlite_version,
        "source_sha256": {p.name: digest(p.read_bytes()) for p in paths},
    }


def label(value: str) -> str:
    require(
        re.fullmatch(r"[\w-]{1,48}", value), "请输入 1 至 48 位执行人、见证人或设备代号"
    )
    return value


def check_path(path: Path) -> Path:
    require(
        path.is_absolute() and path.parent != path, "需要已有的本地绝对目录，不能用盘根"
    )
    windows.fixed_drive(path)
    for folder in (*reversed(path.parents), path):
        require(
            folder.name != ".."
            and ":" not in folder.name
            and not folder.name.endswith((" ", "."))
            and not folder.is_reserved(),
            "拒绝路径别名或回退",
        )
        local = windows.local_path(folder)
        require(project_files.entry(local, directory=True), "目录不存在")
        for marker in ("project.vibe", "personal.sqlite3"):
            require(project_files.entry(local / marker) is None, "拒绝在已有工程中操作")
    location = windows.local_path(path)
    require(location.resolve(strict=True) == location, "路径不是独立本地目录")
    return location


def folder_id(root: Path) -> str:
    ids = []
    for path in (root, root / "project"):
        info = project_files.entry(path, directory=True)
        if not info or not info.st_ino:
            raise ValueError("无法核验目录身份")
        ids.append((str(path).casefold(), info.st_dev, info.st_ino))
    return digest(json.dumps(ids).encode())


def record(path: Path, value: Record) -> str:
    data = (
        json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2) + "\n"
    ).encode()
    fingerprint = project_files.write_file(path, data)
    project_files.sync_directory(path.parent)
    require(path.read_bytes() == data, "审计文件回读失败")
    return fingerprint


def read_record(path: Path) -> tuple[Record, str]:
    info = project_files.entry(path)
    require(info and 0 < info.st_size <= 65536, f"{path.name} 缺失或长度不符")
    raw = path.read_bytes()
    obj = project_state.decode(raw)
    if not isinstance(obj, dict):
        raise TypeError(f"{path.name} 格式错误")
    return obj, digest(raw)


def hold(message: Record) -> Never:
    print(json.dumps(message, ensure_ascii=False), flush=True)
    while True:
        time.sleep(10)
        print(
            json.dumps(
                {
                    "state": "HOLD",
                    "utc": utc(),
                    "case_id": message["case_id"],
                    "stage": message["stage"],
                    "ready_sha256": message["ready_sha256"],
                }
            ),
            flush=True,
        )


def prepare(lab: Path, stage: str, operator: str, asset: str) -> Never:
    location = check_path(lab)
    require(not any(location.iterdir()), "每案需要独占的已有空目录")
    require(stage in STAGES, "停点无效")
    label(operator)
    label(asset)
    started = utc()
    before = windows.observe()
    token = uuid4().hex
    trial = Trial(token, stage)
    root = location / (PREFIX + token)
    root.mkdir()
    store = project.ProjectStore(root / "project")
    store.root.mkdir()
    identity = folder_id(root)
    trial.save(store, 1)
    project_id = read_record(store.manifest)[0]["projectId"]
    baseline = trial.inspect(store, 1, project_id)["checkpoints"][0]
    metadata = {
        "format": FORMAT,
        "acceptance": "AC-016 / VER-05",
        "case_id": token,
        "stage": stage,
        "operator": operator,
        "asset": asset,
        "dedicated_physical_host_declared": True,
        "folder_id": identity,
        "machine": before["machine"],
        "boot": before["boot"],
        "anchor": before["anchor"],
        "environment": environment(),
        "project_id": project_id,
        "baseline": baseline,
        "inputs": trial.inputs(),
        "started_utc": started,
    }

    def pause(boundary: Record) -> Never:
        trial.check_boundary(boundary)
        ready = {**metadata, "boundary": boundary, "ready_utc": utc()}
        fingerprint = record(root / "ready.json", ready)
        hold(
            {
                "state": "READY",
                "case": str(lab / root.name),
                "asset": asset,
                "case_id": token,
                "stage": stage,
                "ready_utc": ready["ready_utc"],
                "ready_sha256": fingerprint,
                "physical_power_loss_confirmed": False,
            }
        )

    try:
        trial.stop(store, pause)
    finally:
        # 正常退出、Ctrl+C 或异常退出均不应作为物理试验进入验收。
        record(
            root / "aborted.json", {"case_id": token, "utc": utc(), "state": "aborted"}
        )


def witness(root: Path, ready: Record, fingerprint: str, boot: str) -> Record:
    data, checksum = read_record(root / "witness.json")
    required = {
        "kind": "independent_physical_supply_loss",
        "case_id": ready["case_id"],
        "asset": ready["asset"],
        "stage": ready["stage"],
        "ready_sha256": fingerprint,
        "continuous_observation": True,
    }
    require(
        set(data)
        == set(required) | {"observer", "event_utc", "source", "original_sha256"}
        and all(data[k] == v and type(data[k]) is type(v) for k, v in required.items()),
        "独立见证声明、设备、停点或摘要不符",
    )
    require(
        label(data["observer"]).casefold() != ready["operator"].casefold(),
        "需要另一位独立见证人",
    )
    require(
        data["source"] in ("external_recorder", "independent_video"),
        "需要独立于本机日志的原始记录",
    )
    require(
        timestamp(ready["ready_utc"]) < timestamp(data["event_utc"]) < timestamp(boot),
        "见证时间必须在停点与下次开机之间",
    )
    path = root / "witness.bin"
    info = project_files.entry(path)
    require(info and info.st_size > 0, "缺少外部见证原件副本")
    with path.open("rb") as stream:
        require(
            file_digest(stream, "sha256").hexdigest() == data["original_sha256"],
            "外部见证原件摘要不符",
        )
    return {
        "declaration": data,
        "declaration_sha256": checksum,
        "original_bytes": path.stat().st_size,
    }


def verify(root: Path) -> Record:
    root = check_path(root)
    token = root.name.removeprefix(PREFIX)
    require(
        root.name == PREFIX + token
        and re.fullmatch("[0-9a-f]{32}", token)
        and UUID(hex=token).version == 4,
        "只接受本工具创建的试验目录",
    )
    names = {p.name for p in root.iterdir()}
    require("aborted.json" not in names, "准备已取消，不能验收")
    require(
        names <= {"project", "ready.json", "witness.json", "witness.bin"},
        "存在非试验文件或已经核验，拒绝覆盖",
    )
    ready, fingerprint = read_record(root / "ready.json")
    require(
        ready["format"] == FORMAT
        and ready["case_id"] == token
        and ready["dedicated_physical_host_declared"] is True
        and ready["folder_id"] == folder_id(root),
        "试验目录身份不符",
    )
    label(ready["operator"])
    label(ready["asset"])
    require(ready["environment"] == environment(), "试验版本或环境已变化")
    trial = Trial(token, ready["stage"])
    trial.check_boundary(ready["boundary"])
    require(
        ready["inputs"] == trial.inputs()
        and str(UUID(ready["project_id"])) == ready["project_id"]
        and ready["baseline"]["sha256"] == digest(trial.body(1))
        and timestamp(ready["started_utc"])
        <= timestamp(ready["baseline"]["created_at"])
        <= timestamp(ready["boundary"]["created_at"])
        <= timestamp(ready["ready_utc"]),
        "合成输入或停点不符",
    )
    current = windows.observe()
    events = windows.check_restart(ready, ready["ready_utc"], current)
    external = witness(root, ready, fingerprint, current["boot"]["utc"])
    result: Record = {
        "case_id": token,
        "stage": trial.stage,
        "acceptance": ready["acceptance"],
        "physical_power_loss_confirmed": False,
        "ready_sha256": fingerprint,
        "verified_utc": utc(),
        "machine": current["machine"],
        "boot": current["boot"],
        "events": events,
        "witness": external,
    }
    try:
        trial.replay(root, ready, result)
    except ERRORS as exc:
        result.update(status="storage_failed", error=f"{type(exc).__name__} {exc}")
    else:
        result.update(status="pending_independent_review", storage_checks="ok")
    result["finished_utc"] = utc()
    result["report_sha256"] = record(root / "result.json", result)
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    modes = parser.add_subparsers(dest="command", required=True)
    prep = modes.add_parser(
        "prepare", help="专用试验机新建合成工程并停在选定阶段", allow_abbrev=False
    )
    prep.add_argument(
        "--lab", type=Path, required=True, help="专用固定卷上已有的空目录，绝对路径"
    )
    prep.add_argument("--stage", choices=STAGES, required=True)
    prep.add_argument("--operator", required=True, help="执行人代号")
    prep.add_argument("--asset", required=True, help="试验机资产代号")
    prep.add_argument(
        "--dedicated-physical-host",
        action="store_true",
        required=True,
        help="明确确认只使用获准的专用物理试验机",
    )
    post = modes.add_parser(
        "verify", help="同机重启后核对见证，在副本上重放", allow_abbrev=False
    )
    post.add_argument("--case", type=Path, required=True, help="READY 输出的试验目录")
    args = parser.parse_args(argv)
    try:
        if args.command == "prepare":
            prepare(args.lab, args.stage, args.operator, args.asset)
        result = verify(args.case)
    except (*ERRORS, KeyboardInterrupt) as exc:
        result = {
            "status": "refused",
            "physical_power_loss_confirmed": False,
            "utc": utc(),
            "error": f"{type(exc).__name__} {exc}",
        }
    print(json.dumps(result, ensure_ascii=False), flush=True)
    return 0 if result["status"] == "pending_independent_review" else 1


if __name__ == "__main__":
    raise SystemExit(main())
