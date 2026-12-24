"""个人版 V1 第 08–10 章。离线构建或核验 Windows x64 验收包，不执行断电试验。"""

import argparse
import base64
import json
import os
import re
import stat
import subprocess
import tarfile
import tomllib
import zlib
from hashlib import file_digest, sha256
from importlib.metadata import distribution
from io import BytesIO
from pathlib import Path, PurePosixPath
from tempfile import TemporaryDirectory
from typing import Any
from zipfile import ZIP_DEFLATED, BadZipFile, ZipFile, ZipInfo

ROOT = Path(__file__).resolve().parents[1]
PYTHON = "cpython-3.12.16-win-x64.tar.gz"
# Astral python-build-standalone 20261201, x86_64-pc-windows-msvc-install_only_stripped.
PYTHON_SHA = "952f83b16f7e8023bac5e1c48dba9e4c1b9a14d63341eb5433c05869093acb97"
# uv.lock 的 PyMuPDF 1.28.2 Windows x64 wheel，按文件名排序的运行文件与原始声明摘要。
PDF_FILES_SHA = "f9e0e1a4d806f7de48dae2fc2d5efe1cfccf22abb3d57f10c4b37927e0b199d2"
PDF_LICENSE = "Dual Licensed - GNU AFFERO GPL 3.0 or Artifex Commercial License"
# personal-v1 8660ff18ce56a11f8e9ebd0d5feab4fa1e3a838f，逐文件 SHA-256 的有序索引。
PERSONAL_SHA = "33fa6fdc2551bf84f997c4d9145269ad302a1129e04b49f3252c7795f8301fb7"
MANUAL = "02-开发文档.html"
PATHS = b"Lib\nDLLs\nLib/site-packages\n../backend\n../scripts\n"
FORMAT = "VE-CE-acceptance-x64-1"
SAMPLE = "samples/test.zip"
MANIFEST = "MANIFEST.json"
MAX_ITEM = 64 * 1024**2
MAX_TOTAL = 256 * 1024**2
ENTRIES = ("device_restore", "physical_power")
SOURCE = (
    "LICENSE",
    "uv.lock",
    "pyproject.toml",
    "frontend/package.json",
    "frontend/package-lock.json",
    "frontend/tsconfig.json",
    "frontend/index.html",
    "frontend/vite.config.ts",
    "frontend/src/modalData.ts",
    "frontend/src/ModalViewport.tsx",
    "frontend/src/ModalViewport.css",
    "frontend/public/Lucide-LICENSE.txt",
    "docs/v1-device-restore.md",
    "docs/v1-physical-power.md",
)
REQUIRED = {
    *SOURCE,
    SAMPLE,
    "START.md",
    "runtime/LICENSE.txt",
    "runtime/python.exe",
    "runtime/python312.dll",
    "runtime/python312._pth",
    "backend/vibe_engineering/api/server.py",
    "frontend/src/v1/index.js",
    "frontend/dist/index.html",
    "frontend/dist/frontend-licenses.md",
    "frontend/dist/Lucide-LICENSE.txt",
    *(f"scripts/{name}.py" for name in ENTRIES),
}
NOTES = r"""# Vibe Engineering CE · Windows x64 离线验收

只使用来自可信构建机的包。解压前请用 Get-FileHash 核对从构建机另行取得的整包 SHA-256。
MANIFEST.json 记录逐文件长度与 SHA-256，包内清单不能证明发送者身份。
以下命令在解压目录执行。无需安装 Python、npm 或修改系统环境。

    $py = '.\runtime\python.exe'
    & $py -I -B -X utf8 scripts\device_restore.py --help
    & $py -I -B -X utf8 scripts\physical_power.py --help

## AC-071 源机与目标机

{pack}

### 在目标机恢复

在可写的本地目录解压。restored 和 receipt.json 须为全新路径。请从源机单独取得 transfer/manifest.json 的 SHA-256。

    $manifest = Read-Host '源机核验单 SHA-256'
    & $py -I -B -X utf8 scripts\device_restore.py restore --bundle {transfer} --manifest-sha256 $manifest --workspace ..\restored --receipt ..\receipt.json

核对输出 ok 为 true，单独记录 receipt_sha256。用以下命令启动工作台，以新浏览器配置打开 http://127.0.0.1:8765/ ，从 VibeFlow 进入 CAD。不要沿用旧链接中的片段。

    & $py -I -B -X utf8 -m vibe_engineering.api.server --workspace ..\restored --web-dist frontend\dist{kit}

### 回到源机复核

只带回 receipt.json，将它放在源机留存解压目录的上一级。使用源机留存的样件和核验单。不要用目标机上的副本替换源机原件。

    $py = '.\runtime\python.exe'
    $receipt = Read-Host '目标机另行记录的回执 SHA-256'
    & $py -I -B -X utf8 scripts\device_restore.py verify --source samples\test.zip --bundle {transfer} --receipt ..\receipt.json --receipt-sha256 $receipt

复核 source_unchanged 和 physical_status。两项设备摘要均不同时仍须现场复核。原始标识不会写入传递包。

{editor}
未随包提供外部求解器、账户或源机工作区。
请分别阅读 docs/v1-device-restore.md 和 docs/v1-physical-power.md。
AC-016 物理断电单独安排，仅限受控隔离设备。解压与核验不会发起该试验。
同机验证不能证明物理跨机或真实掉电恢复。

## 许可及来源

仅供 Windows x64 本机验收。CE 源码与许可见 backend、frontend、scripts 和 LICENSE。
使用 Astral python-build-standalone 20261201 的 CPython 3.12.16 Windows x64 发行件。
已裁去测试、GUI、安装工具和预装第三方库，增加隔离搜索路径。运行时及其
Microsoft 可分发代码使用条件见 runtime/LICENSE.txt，请保留原许可与相关声明。
Python 库的许可证在 runtime/Lib/site-packages 的各 .dist-info/licenses 目录。
PyMuPDF 1.28.2 的双许可声明见 pymupdf-1.28.2.dist-info/COPYING 和 METADATA。
GNU AGPL 第 3 版全文见根目录 LICENSE。本机测试包未核验对外发布条件。
前端声明见 frontend/dist/frontend-licenses.md 和 Lucide-LICENSE.txt。
"""


def instructions(personal: bool, bundle: bool) -> bytes:
    return NOTES.format(
        pack=(
            "随包已有源机生成的 transfer，跳过 pack。请保留源机的原件和核验单。"
            if bundle
            else r"""源机运行 pack，保留样本和 transfer 原件，再将此包和 transfer 副本送到目标机。
若另行收到源机生成的 transfer，请跳过 pack。示例假设 transfer 与解压目录同级。

    & $py -I -B -X utf8 scripts\device_restore.py pack --source samples\test.zip --bundle ..\transfer"""
        ),
        transfer=r".\transfer" if bundle else r"..\transfer",
        kit=r" --personal-kit .\personal-v1" if personal else "",
        editor=(
            "此包仅供同一用户内部离线测试，按原样携带 V1 手册及完整 SolidCraft 0.64.0。"
            "请保留 personal-v1/SolidCraft 下的 NOTICE、LICENSE-BRAND、代码及字体许可证。"
            "品牌和图标仅随原编辑器使用。未核验对外发布条件。"
            if personal
            else "未附编辑器。查阅 CAD 需追加 --personal-kit 和目标机另行准备的 personal-v1 目录。"
        ),
    ).encode()


def require(ok: object, message: str) -> None:
    if not ok:
        raise ValueError(message)


def safe_name(name: str) -> str:
    if name == "personal-v1/" + MANUAL:
        return name
    for part in name.split("/"):
        require(
            re.fullmatch(r"[A-Za-z0-9_+.-]+", part)
            and not part.endswith(".")
            and not re.fullmatch(
                r"(?i)(?:con|aux|prn|nul|com[0-9]|lpt[0-9])(?:\..*)?", part
            ),
            f"包内路径无效 {name!r}",
        )
    return name


def regular(path: Path) -> None:
    require(
        Path(os.path.abspath(path)) == path.resolve(strict=True),
        f"不接受路径重定向 {path.name}",
    )
    require(stat.S_ISREG(path.lstat().st_mode), f"需要普通文件 {path.name}")


def read(path: Path) -> bytes:
    regular(path)
    require(path.stat().st_size <= MAX_ITEM, f"文件过大 {path.name}")
    return path.read_bytes()


def check_entry(path: Path) -> bool:
    info = path.lstat()
    require(
        not getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
        and (
            stat.S_ISDIR(info.st_mode)
            or (stat.S_ISREG(info.st_mode) and info.st_nlink == 1)
        ),
        f"不接受链接或特殊条目 {path.name}",
    )
    return stat.S_ISDIR(info.st_mode)


def checked_root(directory: Path) -> Path:
    directory = Path(os.path.abspath(directory))
    for ancestor in (*reversed(directory.parents), directory):
        require(check_entry(ancestor), "需要本机普通目录")
    return directory


def personal_files(directory: Path) -> dict[str, bytes]:
    root = checked_root(directory)
    files: dict[str, bytes] = {}
    todo = [root / MANUAL, root / "SolidCraft"]
    count = 0
    while todo:
        item = todo.pop()
        count += 1
        require(count <= 100, "V1 编辑器条目超限")
        if check_entry(item):
            todo.extend(item.iterdir())
            continue
        key = item.relative_to(root).as_posix()
        require(item.stat().st_size <= 4 * 1024**2, "V1 编辑器单文件过大")
        files[key] = read(item)
    hashes = {name: sha256(data).hexdigest() for name, data in files.items()}
    fingerprint = sha256(json.dumps(hashes, sort_keys=True).encode()).hexdigest()
    require(fingerprint == PERSONAL_SHA, "V1 手册或 SolidCraft 文件集合与锁定版本不符")
    return {"personal-v1/" + name: data for name, data in files.items()}


def transfer_files(directory: Path, sample: bytes) -> dict[str, bytes]:
    from device_restore import _bundle

    root = checked_root(directory)
    for name in ("manifest.json", "project.zip"):
        require(not check_entry(root / name), "需要传递文件")
    _, _, manifest_hash = _bundle(root)
    manifest = read(root / "manifest.json")
    require(
        sha256(manifest).hexdigest() == manifest_hash
        and read(root / "project.zip") == sample,
        "传递包已变化或与指定测试 ZIP 不一致",
    )
    return {"transfer/manifest.json": manifest, "transfer/project.zip": sample}


def runtime(path: Path) -> dict[str, bytes]:
    """只从锁定的原版归档读取，禁止把 Python 安装目录或虚拟环境整份带走。"""
    result = {"runtime/python312._pth": PATHS}
    raw = read(path)
    require(sha256(raw).hexdigest() == PYTHON_SHA, "离线 CPython 归档与锁定摘要不符")
    with tarfile.open(fileobj=BytesIO(raw), mode="r:gz") as tar:
        for file in tar:
            name = file.name.removeprefix("python/")
            parts = name.split("/")
            if not file.isfile() or not (
                name
                in {
                    "python.exe",
                    "python3.dll",
                    "python312.dll",
                    "LICENSE.txt",
                    "vcruntime140.dll",
                    "vcruntime140_1.dll",
                }
                or (
                    parts[0] == "DLLs"
                    and name.endswith((".dll", ".pyd"))
                    and not re.search(r"/(?:_test|_tk|tk|tcl)|_test\.pyd", name)
                )
                or (
                    parts[0] == "Lib"
                    and name.endswith(".py")
                    and parts[1]
                    not in {
                        "site-packages",
                        "test",
                        "idlelib",
                        "tkinter",
                        "turtledemo",
                        "lib2to3",
                        "ensurepip",
                        "venv",
                        "__phello__",
                    }
                )
            ):
                continue
            stream = tar.extractfile(file)
            if stream is None:
                raise ValueError("运行时归档读取失败")
            result["runtime/" + safe_name(name)] = stream.read()
    return result


def dependencies(files: dict[str, bytes]) -> dict[str, dict[str, str]]:
    """从 uv.lock 的生产依赖闭包逐项读取 wheel RECORD，保留原许可证。"""
    packages = tomllib.loads(files["uv.lock"].decode("utf-8"))["package"]
    locked = {p["name"]: p for p in packages}
    todo = [d["name"] for d in locked["vibe-engineering-ce"]["dependencies"]]
    versions: dict[str, dict[str, str]] = {}
    while todo:
        name = todo.pop()
        if name in versions:
            continue
        pkg = locked[name]
        todo.extend(d["name"] for d in pkg.get("dependencies", []))
        dist = distribution(name)
        license_id = (
            dist.metadata.get("License-Expression")
            or dist.metadata.get("License")
            or ""
        )
        require(dist.version == pkg["version"], f"{name} 版本与 uv.lock 不一致")
        pdf = name == "pymupdf"
        if pdf:
            require(
                dist.version == "1.28.2" and license_id == PDF_LICENSE,
                "PyMuPDF 版本或双许可声明变化，需重新核对",
            )
        else:
            require(
                license_id in ("MIT", "Apache-2.0", "BSD-3-Clause", "PSF-2.0"),
                f"{name} 需重新核对许可证",
            )
        pdf_files: dict[str, str] = {}
        license_found = False
        for item in dist.files or ():
            rel = item.as_posix()
            if pdf and rel == "pymupdf-1.28.2.dist-info/COPYING":
                license_found = True
            elif item.parts[0].endswith(".dist-info"):
                if item.name != "METADATA" and "licenses" not in item.parts:
                    continue
                license_found |= item.name.startswith("LICENSE")
            elif item.parts[0] == ".." or (
                item.suffix not in {".py", ".pyd"}
                and not (pdf and rel == "pymupdf/mupdfcpp64.dll")
            ):
                continue
            key = "runtime/Lib/site-packages/" + safe_name(rel)
            content = read(Path(item.locate()))
            digest = sha256(content)
            actual = base64.urlsafe_b64encode(digest.digest()).decode().rstrip("=")
            require(
                item.hash
                and item.hash.mode == "sha256"
                and item.hash.value == actual
                and item.size == len(content)
                and key not in files,
                f"安装记录不符或重复 {key}",
            )
            if pdf:
                pdf_files[rel] = digest.hexdigest()
            files[key] = content
        require(license_found, f"{name} 缺少原始许可")
        if pdf:
            require(
                sha256(json.dumps(pdf_files, sort_keys=True).encode()).hexdigest()
                == PDF_FILES_SHA,
                "PyMuPDF 运行文件或原始声明与锁定的 Windows wheel 不符",
            )
        versions[name] = {"version": dist.version, "license": license_id}
    return versions


def application(root: Path, dist: Path) -> dict[str, bytes]:
    from frontend_build import checked_assets

    files = {name: read(root / name) for name in SOURCE}
    for pattern in (
        "backend/vibe_engineering/**/*.py",
        "frontend/src/v1/*.js",
        "frontend/src/v1/*.ts",
        "frontend/src/v1/*.tsx",
        "frontend/src/v1/*.css",
        "frontend/src/v1/native-revision-A.json",
        *(f"scripts/{name}*.py" for name in ENTRIES),
    ):
        for path in root.glob(pattern):
            name = path.relative_to(root).as_posix()
            if not any(
                p.startswith(".") or p == "__pycache__" for p in name.split("/")
            ):
                files[name] = read(path)
    # 保留本次构建的动态分块、预览图和手册，不复制旧 dist 或其它本机文件。
    index = read(dist / "index.html")
    assets = checked_assets(index, lambda name: read(dist / name))
    require(
        {PurePosixPath(n).suffix for n in assets if n.startswith("assets/index-")}
        == {".js", ".css"},
        "请先构建 V1 工作台",
    )
    files["frontend/dist/index.html"] = index
    for name, data in assets.items():
        files["frontend/dist/" + name] = data
    for name in ["frontend-licenses.md", "Lucide-LICENSE.txt"]:
        files["frontend/dist/" + name] = read(dist / name)
    for key, content in files.items():
        require(
            not re.search(rb"(?i)[a-z]:[\\/]+(?:users|vibecae)[\\/]+", content),
            f"文件含本机目录，请在打包前移除 {key}",
        )
    return files


def sample_bytes(path: Path) -> bytes:
    from device_restore_state import inspect_state
    from vibe_engineering.workspace.portable_zip import _verify

    content = read(path)
    stream = BytesIO(content)
    state, _ = _verify(stream, None)
    with ZipFile(stream) as archive:
        inspect_state(state, archive)
    require(
        not re.search(rb"(?i)[a-z]:[\\/]+(?:users|vibecae)[\\/]+", content),
        "测试包包含本机路径",
    )
    return content


def describe(data: bytes) -> dict[str, int | str]:
    return {"bytes": len(data), "sha256": sha256(data).hexdigest()}


def write_archive(
    target: Path, files: dict[str, bytes], packages: dict[str, Any]
) -> None:
    require(REQUIRED <= files.keys(), f"验收资料不全 {sorted(REQUIRED - files.keys())}")
    manifest = {
        "format": FORMAT,
        "python": PYTHON,
        "python_sha256": PYTHON_SHA,
        "packages": packages,
        "files": {name: describe(data) for name, data in files.items()},
    }
    with ZipFile(target, "x") as archive:
        for name in sorted(files):
            archive.writestr(ZipInfo(safe_name(name)), files[name], ZIP_DEFLATED)
        archive.writestr(
            ZipInfo(MANIFEST), json.dumps(manifest, indent=2, sort_keys=True)
        )


def verify(
    path: Path, *, expected: str = "", extract: Path | None = None
) -> dict[str, Any]:
    regular(path)
    with path.open("rb") as stream:
        require(path.stat().st_size <= MAX_TOTAL, "验收包过大")
        digest = file_digest(stream, "sha256").hexdigest()
        require(
            not expected or digest == expected.lower(), "整包 SHA-256 与指定摘要不符"
        )
        stream.seek(0)
        with ZipFile(stream) as archive:
            seen: set[str] = set()
            total = 0
            for entry in archive.infolist():
                key = safe_name(entry.orig_filename).lower()
                total += entry.file_size
                require(
                    key not in seen
                    and stat.S_IFMT(entry.external_attr >> 16) == 0
                    and entry.file_size <= MAX_ITEM
                    and total <= MAX_TOTAL
                    and entry.flag_bits == (0 if key.isascii() else 0x800)
                    and not entry.extra
                    and not entry.comment,
                    f"重复、异常或超限条目 {key}",
                )
                seen.add(key)
            require(MANIFEST in archive.namelist(), "验收包缺少清单")
            manifest = json.loads(archive.read(MANIFEST))
            inventory = manifest["files"]
            require(
                manifest["format"] == FORMAT
                and manifest["python_sha256"] == PYTHON_SHA
                and isinstance(inventory, dict)
                and REQUIRED <= inventory.keys()
                and set(archive.namelist()) == inventory.keys() | {MANIFEST},
                "清单与包内目录不一致",
            )
            for name, item in inventory.items():
                require(
                    describe(archive.read(name)) == item, f"文件摘要或长度异常 {name}"
                )
            index = archive.read("frontend/dist/index.html")
            if b'name="ve-build"' in index:
                from frontend_build import checked_assets

                def read_web(name: str) -> bytes:
                    key = "frontend/dist/" + name
                    require(key in inventory, f"验收包缺少前端资源 {name}")
                    return archive.read(key)

                checked_assets(index, read_web)
            if extract is not None:
                # 所有成员完整核验后才创建新目录，绝不覆盖现有工作区。
                extract.mkdir()
                for name in archive.namelist():
                    target = extract / name
                    target.parent.mkdir(parents=True, exist_ok=True)
                    with target.open("xb") as output:
                        output.write(archive.read(name))
                    if name != MANIFEST:
                        require(
                            describe(read(target)) == inventory[name], "解压后回读不符"
                        )
    return {"sha256": digest, "files": len(inventory), "uncompressed_bytes": total}


def build(
    sample: Path,
    output: Path,
    dist: Path,
    python: Path,
    personal_kit: Path | None = None,
    bundle: Path | None = None,
) -> dict[str, Any]:
    require(not output.exists(), "请选择新的验收包路径")
    files = application(ROOT, dist)
    files[SAMPLE] = sample_bytes(sample)
    files["START.md"] = instructions(personal_kit is not None, bundle is not None)
    if bundle is not None:
        files.update(transfer_files(bundle, files[SAMPLE]))
    if personal_kit is not None:
        files.update(personal_files(personal_kit))
    files.update(runtime(python))
    packages = dependencies(files)
    require(
        any(name.endswith(".cp312-win_amd64.pyd") for name in files),
        "请在 Windows x64 的 CE Python 3.12 环境构建",
    )
    with TemporaryDirectory(dir=output.parent) as temp:
        archive = Path(temp) / "kit.zip"
        write_archive(archive, files, packages)
        report = verify(archive)
        if os.name == "nt":
            archive.rename(output)  # Windows 上若目标已存在则拒绝发布。
        else:
            os.link(archive, output)
    return report


def smoke(folder: Path) -> None:
    command = [str(folder.resolve() / "runtime/python.exe"), "-I", "-B", "-X", "utf8"]
    probe = """
import ctypes, sqlite3, ssl, sys
import pymupdf
from pathlib import Path
assert sys.version_info[:3] == (3, 12, 16) and sys.flags.isolated
assert all(Path(p).resolve().is_relative_to(Path.cwd()) for p in sys.path)
from vibe_engineering.api.server import serve
from vibe_engineering.application.document_pdf import _pages, _report
assert pymupdf.__version__ == '1.28.2'
assert '端盖' in _pages(_report('工程报告', '端盖')).decode()
"""
    for args in (
        ["-c", probe],
        ["-m", "vibe_engineering.api.server", "--help"],
        *([f"scripts/{name}.py", "--help"] for name in ENTRIES),
    ):
        subprocess.run(
            [*command, *args],
            cwd=folder,
            check=True,
            timeout=60,
            stdout=subprocess.DEVNULL,
        )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_subparsers(dest="mode", required=True)
    make = modes.add_parser("build", help="从本地锁定依赖和已构建的前端生成新 ZIP")
    make.add_argument(
        "--sample", type=Path, required=True, help="经确认的 VE-P1 测试 ZIP"
    )
    make.add_argument("--output", type=Path, required=True)
    make.add_argument(
        "--personal-kit", type=Path, help="仅内部测试，原样携带指定 V1 编辑器和手册"
    )
    make.add_argument(
        "--bundle", type=Path, help="源机 pack 生成的传递目录，必须匹配 --sample"
    )
    make.add_argument("--web-dist", type=Path, default=ROOT / "frontend/dist")
    make.add_argument(
        "--runtime", type=Path, default=ROOT.parent / "installer-cache" / PYTHON
    )
    check = modes.add_parser("check", help="默认校验清单和全部文件，不执行包内程序")
    check.add_argument("--archive", type=Path, required=True)
    check.add_argument("--sha256", default="", help="可信构建端提供的整包摘要")
    check.add_argument("--extract", type=Path, help="核验后解压到新目录")
    check.add_argument(
        "--smoke", action="store_true", help="显式测试 API 导入及三个 --help"
    )
    args = parser.parse_args()
    try:
        if args.mode == "build":
            report = build(
                args.sample,
                args.output,
                args.web_dist,
                args.runtime,
                args.personal_kit,
                args.bundle,
            )
        else:
            if args.smoke and not (args.extract and args.sha256):
                parser.error("--smoke 需要 --extract 和来自可信构建端的 --sha256")
            report = verify(args.archive, expected=args.sha256, extract=args.extract)
            if args.smoke:
                smoke(args.extract)
                report["smoke"] = "API import + --help"
    except (
        ValueError,
        zlib.error,
        OSError,
        KeyError,
        TypeError,
        BadZipFile,
        ImportError,
        subprocess.SubprocessError,
    ) as exc:
        parser.error(str(exc))
    print(json.dumps(report, ensure_ascii=False))


if __name__ == "__main__":
    main()
