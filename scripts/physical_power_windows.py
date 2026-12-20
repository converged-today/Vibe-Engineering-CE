"""只读本机 Windows 身份与启动证据。事件只能证明系统报告过异常重启。"""

import ctypes
import re
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from pathlib import Path
from typing import Any
from urllib.parse import quote
from uuid import UUID
from xml.etree import ElementTree

type Record = dict[str, Any]

# 只解析 System 频道的这些来源，不依赖本地化消息文本。
_EVENTS = {
    ("microsoft-windows-kernel-general", 12): "start",
    ("microsoft-windows-kernel-general", 13): "shutdown",
    ("microsoft-windows-kernel-power", 41): "unexpected",
    ("microsoft-windows-kernel-power", 109): "shutdown",
    ("eventlog", 6008): "unclean",
    ("eventlog", 6006): "shutdown",
    ("user32", 1074): "planned",
    ("microsoft-windows-wer-systemerrorreporting", 1001): "bugcheck",
    ("microsoft-windows-eventlog", 104): "log_cleared",
}


def require(ok: object, message: str) -> None:
    if not ok:
        raise ValueError(message)


def timestamp(value: str) -> datetime:
    t = datetime.fromisoformat(value)
    require(t.tzinfo is not None and t.utcoffset() == timedelta(), "需要 UTC 时间")
    return t


class _TrialPath(Path):
    """仅在试验目录内使用。保留 Windows 扩展路径，并让 SQLite 正确解码。"""

    def as_uri(self) -> str:
        # pathlib 会将扩展前缀中的问号解释为 UNC 主机。将整条本机路径
        # 编码为 SQLite file: 路径，避免 #、% 和问号干扰原有的 mode 参数。
        return "file:" + quote(str(self), safe="")


def local_path(path: Path) -> Path:
    if sys.platform != "win32" or isinstance(path, _TrialPath):
        return path
    require(
        path.is_absolute() and re.fullmatch(r"[A-Za-z]:", path.drive),
        "只接受本机绝对路径",
    )
    return _TrialPath("\\\\?\\" + str(path))


def fixed_drive(path: Path) -> None:
    require(
        sys.platform == "win32"
        and sys.version_info[:2] == (3, 12)
        and sys.maxsize > 2**32,
        "仅限 Windows 64 位 CPython 3.12 专用物理试验机",
    )
    require(re.fullmatch(r"[A-Za-z]:", path.drive), "只接受本机盘符")
    require(ctypes.windll.kernel32.GetDriveTypeW(path.anchor) == 3, "需要本机固定卷")


def _machine() -> str:
    import winreg

    def field(key: str, name: str) -> str:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, key) as k:
            value = winreg.QueryValueEx(k, name)[0]
        require(isinstance(value, str) and value.strip(), f"缺少本机 {name}")
        return str(value).strip().casefold()

    guid = UUID(field(r"SOFTWARE\Microsoft\Cryptography", "MachineGuid"))
    require(guid.int != 0, "无效系统身份")
    bios = r"HARDWARE\DESCRIPTION\System\BIOS"
    model = field(bios, "SystemManufacturer") + "|" + field(bios, "SystemProductName")
    require(
        not re.search(r"virtual|vmware|qemu|kvm|xen|parallels|hyper-v", model),
        "检测到虚拟化机型，拒绝作为物理试验机",
    )
    return sha256(f"{guid}|{model}".encode()).hexdigest()


def parse_events(xml: str) -> list[Record]:
    root = ElementTree.fromstring(xml)
    rows: list[Record] = []
    for event in root.findall("{*}Event"):
        system = event.find("{*}System")
        if system is None:
            raise ValueError("事件缺少 System")
        source = system.find("{*}Provider")
        when = system.find("{*}TimeCreated")
        if source is None or when is None or system.findtext("{*}Channel") != "System":
            raise ValueError("系统事件来源不完整")
        provider = source.attrib["Name"]
        number = int(system.findtext("{*}EventID") or "")
        kind = _EVENTS.get((provider.casefold(), number))
        if kind is None:
            continue
        at = timestamp(when.attrib["SystemTime"])
        machine = system.findtext("{*}Computer")
        if not machine:
            raise ValueError("事件没有计算机标识")
        row: Record = {
            "provider": provider,
            "id": number,
            "kind": kind,
            "record": int(system.findtext("{*}EventRecordID") or ""),
            "utc": at.isoformat(),
            "host": sha256(machine.casefold().encode()).hexdigest(),
        }
        if kind == "unexpected":
            data = event.findall("{*}EventData/{*}Data")
            row["flags"] = {
                d.get("Name"): d.text
                for d in data
                if d.get("Name")
                in (
                    "BugcheckCode",
                    "PowerButtonTimestamp",
                    "SleepInProgress",
                    "LongPowerButtonPressDetected",
                    "BugcheckInfoFromEFI",
                )
            }
        rows.append(row)
    rows.sort(key=lambda x: x["record"])
    require(
        rows and len({x["record"] for x in rows}) == len(rows), "系统日志缺失或重复"
    )
    return rows


def observe() -> Record:
    machine = _machine()
    # 系统目录来自系统 API。固定命令只读本机日志，不接受调用者的命令、频道或主机。
    buffer = ctypes.create_unicode_buffer(32768)
    length = ctypes.windll.kernel32.GetSystemDirectoryW(buffer, len(buffer))
    require(0 < length < len(buffer), "无法定位 Windows 系统目录")
    ids = " or ".join(f"EventID={n}" for _, n in _EVENTS)
    raw = subprocess.run(
        [
            str(Path(buffer.value) / "wevtutil.exe"),
            "qe",
            "System",
            f"/q:*[System[({ids})]]",
            "/rd:true",
            "/c:128",
            "/f:xml",
            "/e:Events",
            "/uni:true",
        ],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        check=True,
        timeout=20,
        creationflags=subprocess.CREATE_NO_WINDOW,
    ).stdout
    rows = parse_events(raw.decode("utf-16-le").lstrip("\ufeff"))
    boots = [r for r in rows if r["kind"] == "start"]
    require(boots, "没有可复核的系统启动事件")
    require(
        boots[-1]["record"] > 0 and timestamp(boots[-1]["utc"]) <= datetime.now(UTC),
        "系统启动记录异常",
    )
    return {"machine": machine, "boot": boots[-1], "anchor": rows[-1], "events": rows}


def check_restart(before: Record, ready: str, now: Record) -> list[Record]:
    old, new = before["boot"], now["boot"]
    require(
        before["machine"] == now["machine"] and old["host"] == new["host"],
        "试验机身份不符",
    )
    require(old != new, "同一次开机，拒绝验收")
    events = now["events"]
    anchor = before["anchor"]
    require(
        old in events and anchor in events and old["record"] <= anchor["record"],
        "原启动事件或日志锚点丢失",
    )
    fresh = [e for e in events if e["record"] > anchor["record"]]
    require(
        sorted(e["kind"] for e in fresh) == ["start", "unclean", "unexpected"],
        "需要唯一一次异常重启及事件 41、6008，拒绝正常关机、崩溃或多次启动",
    )
    require(all(e["host"] == old["host"] for e in fresh), "跨机日志")
    boot_time = timestamp(new["utc"])
    require(
        timestamp(old["utc"])
        <= timestamp(anchor["utc"])
        <= timestamp(ready)
        < boot_time
        <= datetime.now(UTC),
        "启动和停点时间不符",
    )
    require(
        all(
            boot_time <= timestamp(e["utc"]) <= boot_time + timedelta(minutes=5)
            for e in fresh
        ),
        "异常事件与本次启动不在同一时间窗",
    )
    flags = next(e["flags"] for e in fresh if e["kind"] == "unexpected")
    require(
        all(
            flags.get(key) in ("0", "false")
            for key in ("BugcheckCode", "PowerButtonTimestamp", "SleepInProgress")
        )
        and all(v in ("0", "false") for v in flags.values()),
        "异常事件存在其他原因或缺少必要字段",
    )
    return fresh
