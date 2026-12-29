"""Local JSON CLI for the same per-system script reviews used by the workbench."""

import argparse
import json
import re
import sqlite3
import subprocess
import sys
import time
from hashlib import file_digest
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from .nodal_report import read_nodal
from .reviews import Reviews
from .script_inventory import Fact, digest

WINDOWS = sys.platform == "win32"


class PDFRuntimeUnavailable(RuntimeError):
    """PDF 子进程无法载入 Windows 动态库。"""


def run_pdf_worker(
    action: str, data: bytes, timeout: int
) -> subprocess.CompletedProcess[bytes]:
    result = subprocess.run(
        [
            sys.executable,
            "-I",
            "-B",
            "-m",
            "vibe_engineering.application.document_pdf",
            action,
        ],
        input=data,
        capture_output=True,
        timeout=timeout,
        check=False,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0) if WINDOWS else 0,
    )
    if WINDOWS and result.returncode and not result.stdout:
        # PyMuPDF 的导入回退可能把原始 DLL 错误包在 ModuleNotFoundError 之前。
        # 原件解析失败时保留原提示，不将本机路径或异常堆栈传给界面。
        error = result.stderr.lower()
        if result.returncode & 0xFFFFFFFF == 0xC0000135 or any(
            marker in error
            for marker in (
                b"msvcp140.dll",
                b"vcruntime140",
                b"dll load failed while importing _mupdf",
                b"dll load failed while importing _extra",
            )
        ):
            raise PDFRuntimeUnavailable(
                "PDF 组件无法加载 Windows 动态库。请从微软安装或修复 Visual C++ v14 "
                "运行库（x64）后重试。https://aka.ms/vc14/vc_redist.x64.exe"
            )
    return result


def _pdf(file: Path) -> tuple[str, str]:
    if file.stat().st_size > 32 * 1024**2:
        raise ValueError("PDF 超过 32 MiB。")
    try:
        p = run_pdf_worker("text", file.read_bytes(), 30)
    except PDFRuntimeUnavailable as exc:
        return "failed", str(exc)
    p.check_returncode()
    pages = json.loads(p.stdout)
    return (
        "completed",
        f"提取 {len(pages)} 页、{sum(len(p['text']) for p in pages)} 个字符。请对照原页核对单位。",
    )


def _odb(file: Path, launcher: Path | None) -> tuple[str, str]:
    if (
        not launcher
        or launcher.name.lower() not in {"smalauncherle.exe", "smalauncher.exe"}
        or not launcher.is_file()
    ):
        raise ValueError(
            "请用 --launcher 指定本机受信任的 Abaqus SMALauncherLE.exe 或 SMALauncher.exe。"
        )
    with TemporaryDirectory(prefix="ve-odb-") as work:
        subprocess.run(
            [
                str(launcher.resolve()),
                "python",
                str(Path(__file__).with_name("odb_probe.py").resolve()),
                str(file.resolve()),
            ],
            cwd=work,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=100,
            check=True,
        )
        data = json.loads((Path(work) / "metrics.json").read_text(encoding="ascii"))
    detail = f"末步末帧 · {data['nodes']} 条节点位移 · 最大位移模长 {data['max_u']:.8g}"
    if "reaction" in data:
        detail += " · 合反力分量 " + ", ".join(f"{n:.8g}" for n in data["reaction"])
    return "completed", detail + "。沿用输入模型单位；读取结果不等于校核通过。"


def _deck(file: Path) -> tuple[str, str]:
    if file.stat().st_size > 64 * 1024**2:
        raise ValueError("输入文件超过 64 MiB。")
    nodes = 0
    reading = False
    types = set()
    included = False
    with file.open(encoding="utf-8-sig", errors="replace") as stream:
        for line in stream:
            s = line.strip().upper()
            if not s or s.startswith("**"):
                continue
            if s.startswith("*"):
                keyword = s.split(",")[0].strip()
                reading = keyword == "*NODE"
                included |= keyword in {"*INCLUDE", "*NGEN", "*NFILL", "*INSTANCE"} or (
                    reading and "INPUT" in s
                )
                if keyword == "*ELEMENT":
                    m = re.search(r"\bTYPE\s*=\s*([A-Z0-9]{1,20})\b", s)
                    if m:
                        types.add(m.group(1))
            elif reading and re.match(r"^\d+\s*,", s):
                nodes += 1
    summary = f"显式节点行 {nodes} · 单元类型 " + (
        ", ".join(sorted(types)[:8]) or "未识别"
    )
    if included or not nodes or not types:
        return (
            "warning",
            summary + "。含引用、实例、生成指令或数据不足，无法据此确定总节点数。",
        )
    if nodes > 1000:
        return "warning", summary + "。超过 Abaqus 学习版结构节点上限。"
    return "completed", summary + "。只做文本盘点，未求解。"


def inspect_artifact(file: Path, launcher: Path | None) -> Fact:
    return inspect_with_digest(file, launcher)[0]


def inspect_with_digest(file: Path, launcher: Path | None) -> tuple[Fact, str]:
    kind = file.suffix.lower()
    names = {".pdf": "PyMuPDF", ".odb": "Abaqus", ".inp": "INP", ".dat": "DAT"}
    if kind not in names or not file.is_file() or file.is_symlink():
        raise ValueError("请选择已有的本地 PDF、INP、DAT 或 ODB 普通文件。")
    key = file.name
    if not re.fullmatch(r"[\w.() -]{1,128}", key):
        raise ValueError("请简化文件名。")
    before = file.stat()
    with file.open("rb") as stream:
        sha = file_digest(stream, "sha256").hexdigest()
    try:
        if kind == ".pdf":
            status, detail = _pdf(file)
        elif kind == ".odb":
            status, detail = _odb(file, launcher)
        elif kind == ".dat":
            table = read_nodal(file)
            names[kind] = table.tool
            status, detail = "completed", table.summary()
        else:
            status, detail = _deck(file)
    except (subprocess.SubprocessError, OSError, KeyError, json.JSONDecodeError):
        status, detail = (
            "failed",
            "工具未完成读取。检查文件是否完整、软件版本与运行环境。",
        )
    after = file.stat()
    if (before.st_mtime_ns, before.st_size) != (after.st_mtime_ns, after.st_size):
        raise ValueError("读取期间文件有变动，请重试。")
    version = digest((sha + status + detail).encode())
    return Fact(
        names[kind], "artifact", key, version, status, detail + f" 文件 SHA-256 {sha}"
    ), sha


def main() -> None:
    parser = argparse.ArgumentParser(
        description="本机工程工具和脚本复盘，不执行项目脚本"
    )
    parser.add_argument(
        "--project",
        type=Path,
        required=True,
        help="独立项目目录或工作台「脚本复盘」所示的目录",
    )
    parser.add_argument(
        "action", choices=["scan", "review", "watch", "inspect", "export", "settings"]
    )
    parser.add_argument("file", type=Path, nargs="?")
    parser.add_argument("--report", type=int)
    parser.add_argument("--launcher", type=Path)
    parser.add_argument("--batch", type=int, default=5)
    parser.add_argument("--days", type=int, default=7)
    parser.add_argument("--pause", action="store_true")
    args = parser.parse_args()
    try:
        if not args.project.is_dir():
            raise ValueError("项目目录不存在。")
        store = Reviews(args.project)
        if args.action == "export":
            report = (
                args.report if args.report is not None else store.read()["selected"]
            )
            print(store.markdown(report), end="")
            return
        facts = []
        if args.action == "inspect":
            if not args.file:
                raise ValueError("缺少文件。")
            facts.append(inspect_artifact(args.file, args.launcher))
        settings = None
        if args.action == "settings":
            settings = {
                "batch": args.batch,
                "days": args.days,
                "enabled": not args.pause,
            }
        while True:
            alerts = store.update(
                facts, force=args.action == "review", settings=settings
            )
            if args.action == "watch":
                print(
                    json.dumps(
                        dict(store.progress(), warnings=alerts),
                        ensure_ascii=False,
                    ),
                    flush=True,
                )
                time.sleep(60)
                continue
            data = store.read()
            result: dict[str, Any] = {"ok": True, "warnings": alerts, "data": data}
            if facts:
                result["observation"] = facts[0].detail
                result["ok"] = facts[0].status != "failed"
            print(json.dumps(result, ensure_ascii=False))
            if not result["ok"]:
                raise SystemExit(1)
            return
    except KeyboardInterrupt:
        return
    except (OSError, ValueError, OverflowError, sqlite3.Error) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
