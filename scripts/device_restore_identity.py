"""仅本机 Windows 固件和安装摘要。不接收用户输入的机器号，不查询网络。"""

import sys
from hashlib import sha256
from uuid import UUID

from device_restore_state import require
from vibe_engineering.workspace.portable import checked_digest

type Signals = dict[str, str | None]


def _firmware_uuid(raw: bytes) -> UUID | None:
    # RawSMBIOSData 的 8 字节头之后是以双 NUL 结尾的 SMBIOS 结构。
    if len(raw) < 8 or int.from_bytes(raw[4:8], "little") != len(raw) - 8:
        return None
    pos = 8
    while pos + 4 <= len(raw):
        kind, size = raw[pos : pos + 2]
        if size < 4 or pos + size > len(raw) or kind == 127:
            return None
        if kind == 1 and size >= 24:
            return UUID(bytes_le=raw[pos + 8 : pos + 24])
        end = raw.find(b"\0\0", pos + size)
        if end < 0:
            return None
        pos = end + 2
    return None


def _hardware() -> UUID | None:
    if sys.platform == "win32":
        import ctypes

        read = ctypes.WinDLL("kernel32", use_last_error=True).GetSystemFirmwareTable
        read.argtypes = (ctypes.c_uint, ctypes.c_uint, ctypes.c_void_p, ctypes.c_uint)
        read.restype = ctypes.c_uint
        provider = int.from_bytes(b"RSMB", "big")
        size = read(provider, 0, None, 0)
        if 8 <= size <= 4 * 1024 * 1024:
            data = ctypes.create_string_buffer(size)
            if read(provider, 0, data, size) == size:
                return _firmware_uuid(data.raw)
    return None


def _installation() -> UUID | None:
    if sys.platform == "win32":
        import winreg

        with winreg.OpenKey(
            winreg.HKEY_LOCAL_MACHINE,
            r"SOFTWARE\Microsoft\Cryptography",
            0,
            winreg.KEY_READ | winreg.KEY_WOW64_64KEY,
        ) as key:
            return UUID(str(winreg.QueryValueEx(key, "MachineGuid")[0]))
    return None


def observe(challenge: str) -> Signals:
    result: Signals = {"firmware": None, "installation": None}
    for kind, read in (("firmware", _hardware), ("installation", _installation)):
        try:
            value = read()
        except (AttributeError, ImportError, OSError, ValueError):
            continue
        if value is not None and len(set(value.bytes)) > 1:
            domain = f"VE-device-v1/{challenge}/{kind}/".encode()
            result[kind] = sha256(domain + value.bytes).hexdigest()
    return result


def validate(value: object) -> Signals:
    if not isinstance(value, dict) or value.keys() != {"firmware", "installation"}:
        raise ValueError
    for digest in value.values():
        if digest is not None:
            checked_digest(digest)
    return value


def compare(source: Signals, target: Signals, local: Signals | None = None) -> str:
    # 离线回执仅能支持比对。自报字段或可重算的摘要均不能认证一台物理设备。
    if local is not None:
        for key in source:
            if source[key] and local[key]:
                require(local[key] == source[key], "本机与原核验单不符，请在源机复核。")
    if any(v and v == target[k] for k, v in source.items()):
        return "same_signal_unverified"
    if (
        not all(source.values())
        or not all(target.values())
        or (local is not None and local != source)
    ):
        return "insufficient_evidence"
    return "different_signals_pending_physical_check"
