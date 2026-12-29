"""AC-074。用已复核的 Git 索引生成不含待授权素材的 CE 源码包，或按包外摘要只读核验。"""

import argparse
import base64
import json
import re
import stat
import subprocess
import sys
from hashlib import sha256
from io import BytesIO
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Any
from zipfile import ZIP_STORED, BadZipFile, ZipFile, ZipInfo

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))

import release_audit as audit

MANIFEST = "SOURCE-MANIFEST.json"
NOTICE = "NOTICE-V2.7.txt"
INFO = "SOURCE-INFO.txt"
LIMIT = 128 * 1024**2
PENDING = ["confirm-sample-redistribution", "confirm-preview-redistribution"]
EMPTY = b"window.VE_ASSETS={};\n"
REASON = (
    "本包不含未核实再分发权的样件、预览图、V2.7 手册正文和站点图标。"
    "原件摘要、用途与提交来源见 scripts/release-samples.json。"
    "依赖这些原件的验收需在有权使用原件的环境单独复验。"
    "依赖许可字段为包元数据，未对界面、样式、商标或其他内容作授权认定。"
)
GUIDE = f"""Vibe Engineering CE 开源源码包

{REASON}

1. 解压前使用可信来源的 scripts/export_source.py verify 包路径 --sha256 独立取得的摘要 校验。
2. 许可见 LICENSE，第三方声明见 frontend/public/Lucide-LICENSE.txt、NOTICE-V2.7.txt。
3. SOURCE-MANIFEST.json 列出文件、原件剔除记录与依赖。锁文件为 uv.lock、frontend/package-lock.json 和 src-tauri/Cargo.lock。
4. 安装与启动见 README.md。安装依赖需要联网或已有缓存，包内未附开发环境、建模内核和求解器。
5. 本包保留内置工程演练和自建工程。可导入自己的受支持文件。缺件处将显示提示。
6. 运行 docs/development.md 中的 Python 与 Node 单测。仅依赖明确剔除原件的用例会标注缺件。
   需要原件的实机验收、手册检查、基线图比较请使用有权使用原件的完整仓库。
   完整仓的严格发布审计仍需全部原件与授权，不适用于本包。
"""


def _manifest(files: audit.Entries) -> list[audit.Data]:
    return [
        {
            "file": key,
            "mode": mode,
            "bytes": len(body),
            "sha256": sha256(body).hexdigest(),
        }
        for key, (mode, body) in sorted(files.items())
    ]


def _zip(files: audit.Entries) -> bytes:
    # 固定时间戳与权限，原样存储以避免不同 zlib 版本产生不同包摘要。
    stream = BytesIO()
    with ZipFile(stream, "w") as archive:
        for name, (mode, body) in sorted(files.items()):
            info = ZipInfo(name)
            info.create_system = 3
            info.external_attr = int(mode, 8) << 16
            archive.writestr(info, body)
    return stream.getvalue()


def _redact(files: audit.Entries) -> audit.Entries:
    source = {
        key: value
        for key, value in files.items()
        if not audit.sample_path(key) and key != audit._ICON
    }
    source[audit.PREVIEWS] = ("100644", EMPTY)
    mode, body = files[audit.CAE]
    book = audit.handbook(body)
    clean, count = audit.HANDBOOK.subn(b"const handbook27=null", body)
    _, delim, notices = book.rpartition(b"</html>\n<!--\n")
    if count != 1 or not delim or not notices.endswith(b"-->"):
        raise ValueError("手册或许可分隔符发生变化")
    source[audit.CAE] = (mode, clean)
    source[NOTICE] = ("100644", notices[:-3])
    source[INFO] = ("100644", GUIDE.encode())
    # 禁止将原件简单改名、作为字符串或 Base64 复制到其它文件。
    originals = [data for key, (_, data) in files.items() if audit.sample_path(key)]
    originals.extend(audit.preview_images(files[audit.PREVIEWS][1]).values())
    originals.extend([book, files[audit._ICON][1]])
    plain = b"\0".join(data for _, data in source.values())
    for original in originals:
        if original.strip() in plain or base64.b64encode(original) in plain:
            raise ValueError("源码中仍有待复核原件的副本")
    return source


def build(files: audit.Entries, wheels: Path | None = None) -> bytes:
    report = audit.audit(files, installed=True, wheels=wheels, history=True)
    # 只可消解下方按登记逐项移除的复核项。阻断项及缺许可依赖均不可放行。
    if (
        not report["ok"]
        or report["review"] != PENDING
        or not report["history_verified"]
    ):
        raise ValueError(
            "索引、历史或依赖检查未通过，请查看 release_audit.py --installed --history 的明细"
        )
    source = _redact(files)
    manifest = {
        "schema": 1,
        "notice": REASON,
        "files": _manifest(source),
        "source_manifest_sha256": report["manifest_sha256"],
        "removed_samples": report["sample_count"],
        "dependencies": report["dependencies"],
        "omitted_from": {
            r["file"]: r["sha256"]
            for r in report["files"]
            if source.get(r["file"]) != files[r["file"]]
        },
    }
    source[MANIFEST] = (
        "100644",
        (
            json.dumps(manifest, sort_keys=True, ensure_ascii=False, indent=2) + "\n"
        ).encode(),
    )
    return _zip(source)


def _read(raw: bytes) -> audit.Entries:
    files = {}
    seen = set()
    total = 0
    with ZipFile(BytesIO(raw)) as archive:
        for item in archive.infolist():
            key = item.filename
            folded = key.casefold()
            mode = item.external_attr >> 16
            total += item.file_size
            if (
                key != item.orig_filename
                or (key not in (MANIFEST, NOTICE, INFO) and not audit._permitted(key))
                or PurePosixPath(key).as_posix() != key
                or any(
                    PureWindowsPath(x).is_reserved() or x.endswith(".")
                    for x in key.split("/")
                )
                or audit.sample_path(key)
                or key == audit._ICON
                or folded in seen
                or item.compress_type != ZIP_STORED
                or item.flag_bits & 1
                or mode not in (0o100644, 0o100755)
                or item.file_size > 16 * 1024**2
                or total > LIMIT
            ):
                raise ValueError("源码包含重复路径、无权分发的文件或异常条目")
            seen.add(folded)
            files[key] = (f"{mode:o}", archive.read(item))
    if (
        not (audit._REQUIRED | {MANIFEST, NOTICE, INFO, audit.PREVIEWS, audit.CAE})
        <= files.keys()
        or _zip(files) != raw
    ):
        raise ValueError("源码包内容或容器格式异常")
    return files


def verify(raw: bytes, expected: str) -> dict[str, Any]:
    if len(raw) > LIMIT or sha256(raw).hexdigest() != expected:
        raise ValueError("整包与外部 SHA-256 不符或超限")
    files = _read(raw)
    manifest = json.loads(files.pop(MANIFEST)[1])
    origins = audit.register(files)
    omitted = manifest["omitted_from"]
    if (
        manifest["schema"] != 1
        or manifest["files"] != _manifest(files)
        or manifest["notice"] != REASON
        or files[INFO][1] != GUIDE.encode()
        or manifest["removed_samples"] != len(origins["samples"])
        or set(omitted)
        != {item["file"] for item in origins["samples"] + origins["assets"]}
        or any(
            omitted[row["file"]] != row["sha256"]
            for row in origins["samples"] + origins["assets"]
            if row["file"] != audit.CAE
        )
        or files[audit.PREVIEWS][1] != EMPTY
        or not re.search(rb"^const handbook27=null$", files[audit.CAE][1], re.MULTILINE)
        or audit.HANDBOOK.search(files[audit.CAE][1])
        or not all(
            k in files[NOTICE][1]
            for k in (b"three.js authors", b"Lucide Icons", b"Cole Bemis")
        )
    ):
        raise ValueError("文件清单、原件移除范围或署名核对失败")
    deps = manifest["dependencies"]
    locked = audit._deps(files, False, None)
    if len(locked) != len(deps) or any(
        not actual.get("license") or any(actual.get(k) != v for k, v in row.items())
        for row, actual in zip(locked, deps, strict=True)
    ):
        raise ValueError("依赖与锁文件或许可字段不符")
    return {
        "ok": True,
        "sha256": expected,
        "files": len(files) + 1,
        "removed_samples": len(origins["samples"]),
        "dependencies": len(deps),
        "notice": REASON,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    make = commands.add_parser("build")
    make.add_argument("archive", type=Path)
    make.add_argument("--wheels", type=Path)
    check = commands.add_parser("verify")
    check.add_argument("archive", type=Path)
    check.add_argument("--sha256", required=True, help="由可信渠道单独取得的整包摘要")
    args = parser.parse_args()
    try:
        if args.command == "build":
            raw = build(audit.index(), args.wheels)
            result = verify(raw, sha256(raw).hexdigest())
            with args.archive.open("xb") as stream:
                stream.write(raw)
        else:
            if not stat.S_ISREG(args.archive.lstat().st_mode):
                raise ValueError("请指定常规文件")
            with args.archive.open("rb") as stream:
                result = verify(stream.read(LIMIT + 1), args.sha256)
    except (
        ValueError,
        OSError,
        KeyError,
        AttributeError,
        TypeError,
        BadZipFile,
        RuntimeError,
        subprocess.SubprocessError,
    ) as exc:
        print(
            json.dumps(
                {
                    "ok": False,
                    "error": str(exc)
                    if type(exc) is ValueError
                    else "无法只读核验索引或源码包，请检查文件和路径。",
                },
                ensure_ascii=False,
            )
        )
        return 2
    print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
