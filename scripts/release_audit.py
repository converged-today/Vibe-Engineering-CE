"""AC-074。仅读取 Git 索引中的对象，输出离线清单和待复核项，不生成发行包。"""

import argparse
import base64
import json
import os
import re
import stat
import subprocess
import sysconfig
import tarfile
import tomllib
import zipfile
import zlib
from collections import Counter
from email.parser import BytesHeaderParser
from hashlib import sha256
from importlib import metadata
from io import BytesIO
from pathlib import Path, PurePosixPath
from typing import Any

type Data = dict[str, Any]
type Entries = dict[str, tuple[str, bytes]]
ROOT = Path(__file__).resolve().parents[1]
REGISTER = "scripts/release-samples.json"
PREVIEWS = "frontend/src/v1/assets.js"
CAE = "frontend/src/v1/cae.js"
HANDBOOK = re.compile(rb'^const handbook27="([a-zA-Z0-9+/=]+)"$', re.MULTILINE)
_REGISTER_SHA = "4b2d318bb94a178208a53a94db9abeec51525226145beeb2d523957758c0c903"
_CARGO = "src-tauri/Cargo.lock"
_CRATES = "registry+https://github.com/rust-lang/crates.io-index"
_TAURI_ICON = "src-tauri/icon.svg"
_TAURI_ICON_SHA = "81e11a6fc5c995960d296770f8a6306189077b8d3d140d04c2e481e5cba07c68"
_NSIS_HOOK = "src-tauri/windows-hooks.nsh"
_DESKTOP = {
    _CARGO,
    "src-tauri/Cargo.toml",
    "src-tauri/build.rs",
    _TAURI_ICON,
    "src-tauri/tauri.conf.json",
    "src-tauri/src/main.rs",
    "src-tauri/src/service.rs",
    "src-tauri/src/tray.rs",
    "src-tauri/src/update.rs",
    "src-tauri/src/window.rs",
    "src-tauri/src/save.js",
    "src-tauri/tests/exit.mjs",
    _NSIS_HOOK,
    "scripts/build_tauri.py",
    "scripts/tauri_runtime.py",
    "scripts/tauri_service.py",
    "scripts/tauri_updates.py",
}
_REQUIRED = {
    *_DESKTOP,
    REGISTER,
    "LICENSE",
    "README.md",
    "pyproject.toml",
    "uv.lock",
    "frontend/package.json",
    "frontend/package-lock.json",
    "frontend/public/Lucide-LICENSE.txt",
}
_NATIVE = "frontend/src/v1/native-revision-A.json"
_ICON = "frontend/public/favicon.ico"
# 文件集指纹仅锁定复核范围，不证明材料的授权或准确性。
_MODELS = "b9fc5bce6346d6a8ee3fe9883b260889907a5063eba0c301064898fba715a2c3"
_ICON_SHA = "043f4d9fd0f4e27ee52dcd7254cf816d6b3f5fc33b0bdf6c452f60bca6733626"
# 已知脱敏和路径拦截测试中的虚构输入。文件发生任何变化都必须重新复核。
_FIXTURES = {
    "assistant-panel.mjs": "7de0020f96fab4531273b5d9596545cbffe661c0a7e46e83fbcd85a8c38a9e4d",
    "test_m0_probe.py": "9ae37fc5444324b705b894669094a6f4d0cbfb3fdf8c85b8ece2e55236d2db37",
    "test_acceptance_kit.py": "1e44883daac339d7cdc6b2d91cc3dc7e9902965956ea5c1a3d6a5ec6d9138543",
    "test_agent_runtime.py": "ebc2400d0ba930b1b58c4bf5bb4e6f6b6bf4c02ae0f455294df7317b02fdaa38",
    "test_job_live_log.py": "07c7556cffc427967007d6806debfe3c0650e83abd929eb18956ea9768687565",
    "test_job_log_export.py": "a1dc62f627f89c549211ea66b274b5984d97c62a3a5c178fa88688b7e20d4406",
    "test_job_log_parser.py": "454f57b967299c33a6bd828acc3f78db0b59f2bc2ad41b3e5689c1b53c4c1601",
    "test_portable.py": "204a6f3874d513cdd950f26408613f29eb722b82ba2d3f2410e1dc79e56c1f8c",
}
_USER = re.compile(r"(?i)(?:/(?:users|home)/|[a-z]:[\\/]+users[\\/]+)[\w.@-]+")
_SECRET = re.compile(
    r"-----BEGIN (?:[A-Z0-9 ]+ )?PRIVATE KEY-----|\bAKIA[A-Z0-9]{16}\b|"
    r"\b(?:gh[pousr]_|github_pat_|sk-|npm_)[\w-]{20,}|"
    r"(?i:bearer\s+[a-z0-9_+.=-]{8,}|https?://[^/\s:@]+:[^/\s@]+@|"
    r"""\b(?:password|passwd|secret|api[_-]?key|(?:access[_-]?)?token)['"]?\s*[:=]\s*(?:['"][a-z0-9_+.=-]{5,}|(?=[a-z0-9_-]*[0-9])[a-z0-9_-]{12,}))"""
)
_BAD_PARTS = {
    "node_modules",
    ".venv",
    ".env",
    ".npmrc",
    ".pypirc",
    ".ssh",
    ".aws",
    "dist",
    "build",
    "solidcraft",
    "原型源码",
    "预览",
    "test-results",
    "playwright-report",
    "logs",
    "credentials",
    "project.vibe",
    "secret",
    "secrets",
    "workspace-data",
    "__pycache__",
    "artifacts",
    "archive",
    "runs",
    "staging",
}
_EXT = {
    ".py",
    ".js",
    ".mjs",
    ".cjs",
    ".tsx",
    ".ts",
    ".md",
    ".css",
    ".json",
    ".toml",
    ".lock",
    ".txt",
    ".html",
}
_ROOTS = {"backend", "frontend", "scripts", "examples", "tests", "docs"}


def _git(*args: str, stdin: bytes = b"") -> bytes:
    # 禁止部分克隆自动取回缺失对象或写索引；不要 checkout、执行过滤器或扫描工作树。
    env = {
        **os.environ,
        "GIT_NO_LAZY_FETCH": "1",
        "GIT_ALLOW_PROTOCOL": "",
        "GIT_OPTIONAL_LOCKS": "0",
        "GIT_TERMINAL_PROMPT": "0",
    }
    return subprocess.run(
        [
            "git",
            "--no-pager",
            "--no-replace-objects",
            "-c",
            "core.fsmonitor=false",
            *args,
        ],
        cwd=ROOT,
        input=stdin,
        capture_output=True,
        check=True,
        timeout=60,
        env=env,
    ).stdout


def index() -> Entries:
    raw = _git("ls-files", "--cached", "--stage", "--full-name", "-z")
    refs = []
    for entry in raw.split(b"\0")[:-1]:
        spec, path = entry.split(b"\t", 1)
        mode, oid, stage = spec.split()
        if (
            stage != b"0"
            or mode not in (b"100644", b"100755")
            or not re.fullmatch(rb"[0-9a-f]{40}(?:[0-9a-f]{24})?", oid)
        ):
            raise ValueError("索引含未合并内容、链接或子模块")
        refs.append((path.decode(), mode.decode(), oid))
    ids = b"".join(oid + b"\n" for _, _, oid in refs)
    sizes = _git("cat-file", "--batch-check", stdin=ids).splitlines()
    total = 0
    for (_, _, oid), line in zip(refs, sizes, strict=True):
        name, kind, n = line.split()
        total += int(n)
        if (
            name != oid
            or kind != b"blob"
            or int(n) > 16 * 1024**2
            or total > 128 * 1024**2
        ):
            raise ValueError("索引对象异常或超出单文件 16 MiB、总计 128 MiB 核验范围")
    stream = _git("cat-file", "--batch", stdin=ids)
    files = {}
    pos = 0
    for (key, filemode, _), line in zip(refs, sizes, strict=True):
        start = pos + len(line) + 1
        end = start + int(line.split()[-1])
        if stream[pos:start] != line + b"\n" or stream[end : end + 1] != b"\n":
            raise ValueError("读取对象不完整")
        files[key] = (filemode, stream[start:end])
        pos = end + 1
    if len(files) != len(refs) or len(stream) != pos or not files:
        raise ValueError("索引为空或不一致")
    return files


def _installed(name: str, version: str) -> Data:
    paths = sorted({sysconfig.get_path(key) for key in ("purelib", "platlib")})
    matches = list(metadata.Distribution.discover(name=name, path=paths))
    if len(matches) != 1 or matches[0].version != version:
        return {"installation": "missing" if not matches else "ambiguous-or-different"}
    return {
        "installation": "matched",
        **_license(matches[0].metadata, "importlib.metadata"),
    }


def sample_path(key: str) -> bool:
    return key == _NATIVE or key.startswith("examples/personal-v1/")


def register(files: Entries) -> Data:
    """登记表和原件分别锁定，不能通过自填许可声明更改审计结论。"""
    data = files[REGISTER][1]
    if sha256(data).hexdigest() != _REGISTER_SHA:
        raise ValueError("样件来源或授权登记未复核")
    rows: Data = json.loads(data)
    return rows


def handbook(body: bytes) -> bytes:
    [encoded] = HANDBOOK.findall(body)
    return base64.b64decode(encoded, validate=True)


def preview_images(body: bytes) -> dict[str, bytes]:
    match = re.fullmatch(rb"window\.VE_ASSETS=(\{.*\});\s*", body)
    if not match:
        raise ValueError("无法核对预览图")
    return {
        key: base64.b64decode(url.split(",", 1)[1], validate=True)
        for key, url in json.loads(match[1]).items()
    }


def _check_register(files: Entries, history: bool) -> Data:
    rows = register(files)
    if [row["file"] for row in rows["samples"]] != sorted(
        k for k in files if sample_path(k)
    ):
        raise ValueError("样件范围与登记不符")
    entries = rows["samples"] + rows["assets"]
    if history:
        # 不把提交署名、视图工具或 STEP 导出器当作权利人。
        lines = (
            _git(
                "log",
                "--diff-filter=A",
                "--format=@%H %an",
                "--name-only",
                "--",
                *(item["file"] for item in entries),
            )
            .decode()
            .splitlines()
        )
        first = {}
        origin = ""
        for line in lines:
            if line.startswith("@"):
                origin = line[1:]
            elif line:
                first[line] = origin
    for item in entries:
        key = item["file"]
        body = files[key][1]
        original = handbook(body) if key == CAE else body
        if (
            sha256(original).hexdigest() != item["sha256"]
            or item["redistribution"] is not None
        ):
            raise ValueError("原件或许可状态未复核")
        if (
            key == PREVIEWS
            and [
                {"name": name, "sha256": sha256(data).hexdigest()}
                for name, data in sorted(preview_images(body).items())
            ]
            != item["images"]
        ):
            raise ValueError("预览图与登记不符")
        if item.get("generator") and item["generator"] not in files:
            raise ValueError("登记的生成工具缺失")
        if history:
            commit = item["first_commit"]
            if first.get(key) != commit + " " + item["git_author"]:
                raise ValueError("首次提交信息不符")
            raw = _git("cat-file", "blob", commit + ":" + key)
            if (handbook(raw) if key == CAE else raw) != original:
                raise ValueError("首次提交内容不符")
    return rows


def _license(info: Any, source: str) -> Data:
    fields = [
        ("License-Expression", info.get("License-Expression")),
        ("License", info.get("License")),
    ]
    fields += [
        ("Classifier", row.rsplit(" :: ", 1)[-1])
        for row in info.get_all("Classifier", [])
        if row.startswith("License :: ")
    ]
    result: Data = {
        "notice_count": len(info.get_all("License-File", [])),
    }
    for key, value in fields:
        if (
            value
            and value != "UNKNOWN"
            and re.fullmatch(r"[A-Za-z0-9 .()+-]{1,96}", value)
        ):
            result.update(license=value, license_source=source + "/" + key)
            break
    return result


def _normalized(name: str) -> str:
    return re.sub("[-_.]+", "-", name).lower()


def _wheel(body: bytes, filename: str, row: Data) -> Data:
    # 只解压唯一对应的元数据，不展开文件到磁盘，不执行包内任何代码。
    name, version, *_ = filename.split("-")
    if _normalized(name) != _normalized(row["name"]) or version != row["version"]:
        raise ValueError("wheel 文件名与锁不符")
    with zipfile.ZipFile(BytesIO(body)) as archive:
        entries = [
            i for i in archive.infolist() if i.filename.endswith(".dist-info/METADATA")
        ]
        if len(entries) != 1:
            raise ValueError("wheel 元数据缺失或重复")
        member = entries[0]
        if (
            member.orig_filename != f"{name}-{version}.dist-info/METADATA"
            or member.compress_type not in (zipfile.ZIP_DEFLATED, zipfile.ZIP_STORED)
            or not 0 < member.file_size <= 1024**2
            or stat.S_ISLNK(member.external_attr >> 16)
        ):
            raise ValueError("wheel 元数据不合规")
        content = archive.read(member)
    info = BytesHeaderParser().parsebytes(content)
    if (
        len(content) != member.file_size
        or info.defects
        or len(info.get_all("Name", [])) != 1
        or _normalized(info["Name"]) != _normalized(row["name"])
        or info.get_all("Version") != [version]
        or sum(
            len(info.get_all(field, [])) for field in ("License", "License-Expression")
        )
        > 1
    ):
        raise ValueError("wheel 元数据与锁不符")
    return _license(info, "wheel/METADATA")


def _wheels(folder: Path, uv: Data, rows: list[Data]) -> None:
    if not stat.S_ISDIR(folder.lstat().st_mode):
        raise ValueError("请指定普通目录")
    locked = {(p["name"], p["version"]): p.get("wheels", []) for p in uv["package"]}
    remaining = 128 * 1024**2
    for row in rows:
        if row["source"] != "uv.lock":
            continue
        for spec in locked[(row["name"], row["version"])]:
            filename = spec["url"].rsplit("/", 1)[-1]
            if not re.fullmatch(r"[\w.+-]+\.whl", filename, re.ASCII):
                raise ValueError("wheel 文件名异常")
            path = folder / filename
            try:
                details = path.lstat()
            except FileNotFoundError:
                continue
            size = details.st_size
            remaining -= size
            if (
                not stat.S_ISREG(details.st_mode)
                or details.st_nlink != 1
                or not 0 < size <= 32 * 1024**2
                or remaining < 0
                or size != spec.get("size", size)
            ):
                raise ValueError("wheel 类型或大小异常")
            with path.open("rb") as stream:
                body = stream.read(size + 1)
            if (
                len(body) != size
                or "sha256:" + sha256(body).hexdigest() != spec["hash"]
            ):
                raise ValueError("wheel 摘要与锁不符")
            result = _wheel(body, filename, row)
            if row.get("license") and row["license"] != result.get("license"):
                raise ValueError("包许可声明不一致")
            row.update(result)
            row.setdefault("wheels", []).append(
                {"name": filename, "hash": spec["hash"]}
            )


def _crate(row: Data) -> None:
    # 不运行 cargo 或 build.rs。只读已下载且与锁定 SHA-256 完全匹配的原始归档。
    home = Path(os.environ.get("CARGO_HOME", Path.home() / ".cargo"))
    stem = row["name"] + "-" + row["version"]
    cache = home / "registry" / "cache"
    try:
        for path in sorted(cache.glob("index.crates.io-*/" + stem + ".crate")):
            info = path.lstat()
            if not stat.S_ISREG(info.st_mode) or not 0 < info.st_size <= 32 * 1024**2:
                raise ValueError("Rust 包类型或大小异常")
            data = path.read_bytes()
            if sha256(data).hexdigest() != row["checksum"]:
                raise ValueError("Rust 包摘要与锁定值不符")
            with tarfile.open(fileobj=BytesIO(data), mode="r|gz") as archive:
                for member in archive:
                    if member.name != stem + "/Cargo.toml":
                        continue
                    if not member.isfile() or not 0 < member.size <= 1024**2:
                        raise ValueError("Rust 包清单格式异常")
                    stream = archive.extractfile(member)
                    if stream is None:
                        raise ValueError("无法读取 Rust 包清单")
                    pkg = tomllib.load(stream)["package"]
                    if pkg["name"] != row["name"] or pkg["version"] != row["version"]:
                        raise ValueError("Rust 包身份与锁不符")
                    license_text = pkg.get("license", "")
                    if (
                        re.fullmatch(r"[a-zA-Z0-9 .()+/-]{1,128}", license_text)
                        and not _SECRET.search(license_text)
                        and not _USER.search(license_text)
                    ):
                        row.update(
                            license=license_text, license_source="crate/Cargo.toml"
                        )
                    return
                raise ValueError("Rust 包缺少清单")
    except (OSError, EOFError, tarfile.TarError, zlib.error) as exc:
        raise ValueError("Rust 缓存原件不可读取") from exc


def _cargo(files: Entries, installed: bool, project: str) -> list[Data]:
    manifest = tomllib.loads(files["src-tauri/Cargo.toml"][1].decode())
    package = manifest["package"]
    lock = tomllib.loads(files[_CARGO][1].decode())
    config = json.loads(files["src-tauri/tauri.conf.json"][1])
    bundle = config["bundle"]
    nsis = bundle["windows"]["nsis"]
    if (
        package["name"] != project
        or package["license"] != "AGPL-3.0-only"
        or package["publish"] is not False
        or manifest.keys()
        - {"package", "dependencies", "build-dependencies", "features", "profile"}
        or "tauri" not in manifest["dependencies"]
        or "tauri-build" not in manifest["build-dependencies"]
        or lock.keys() != {"version", "package"}
        or lock["version"] != 4
        or bundle["resources"] != ["runtime/"]
        or bundle.get("externalBin")
        or nsis["installerHooks"] != PurePosixPath(_NSIS_HOOK).name
        or config["app"]["security"]["capabilities"] != []
        or sha256(files[_TAURI_ICON][1]).hexdigest() != _TAURI_ICON_SHA
    ):
        raise ValueError("桌面清单、许可、打包资源或图标未核对")
    direct = {}
    for kind in ("dependencies", "build-dependencies"):
        for name, spec in manifest[kind].items():
            if isinstance(spec, dict):
                if spec.keys() - {"version", "features", "default-features"}:
                    raise ValueError("Rust 直接依赖只允许默认注册表")
                spec = spec["version"]
            if not re.fullmatch(r"[0-9]+(?:\.[0-9]+){0,2}", spec) or name in direct:
                raise ValueError("未核对的 Rust 版本要求")
            direct[name] = spec
    if not all(
        direct.get(name, "").split(".")[0] == "2" for name in ("tauri", "tauri-build")
    ):
        raise ValueError("缺少 Tauri 依赖")

    # 同名不同版本必须按 Cargo.lock 的完整引用区分。仅本仓主包可缺来源与摘要。
    names = Counter(p["name"] for p in lock["package"])
    packages: dict[str, Data] = {}
    rows = []
    for item in lock["package"]:
        name, version = item["name"], item["version"]
        ref = name if names[name] == 1 else name + " " + version
        if (
            not re.fullmatch(r"[A-Za-z0-9_-]+", name)
            or not re.fullmatch(
                r"[0-9]+\.[0-9]+\.[0-9]+(?:[-+][A-Za-z0-9_.+-]+)?", version
            )
            or ref in packages
            or item.keys() - {"name", "version", "source", "checksum", "dependencies"}
        ):
            raise ValueError("Rust 包名、版本或锁定记录异常")
        packages[ref] = item
        if ref == project:
            if version != package["version"] or "source" in item or "checksum" in item:
                raise ValueError("桌面主包身份不符")
            continue
        if item["source"] != _CRATES or not re.fullmatch(
            "[0-9a-f]{64}", item["checksum"]
        ):
            raise ValueError("Rust 下载来源或内容摘要异常")
        rows.append(
            {
                "source": _CARGO,
                "name": name,
                "version": version,
                "registry": "crates.io",
                "checksum": item["checksum"],
            }
        )

    seen: set[str] = set()
    pending = [project]
    while pending:
        ref = pending.pop()
        if ref in seen:
            continue
        seen.add(ref)
        deps = packages[ref].get("dependencies", [])
        if not isinstance(deps, list) or len(set(deps)) != len(deps) or project in deps:
            raise ValueError("Rust 依赖引用异常")
        if ref == project:
            if (
                len(deps) != len(direct)
                or {packages[d]["name"] for d in deps} != direct.keys()
            ):
                raise ValueError("Rust 直接依赖和锁文件不符")
            for dep in deps:
                obj = packages[dep]
                wanted = direct[obj["name"]]
                if obj["version"] != wanted and not obj["version"].startswith(
                    wanted + "."
                ):
                    raise ValueError("Rust 直接依赖版本和锁文件不符")
        pending.extend(deps)
    if seen != packages.keys():
        raise ValueError("Rust 锁文件包含未引用的额外依赖")
    if installed:
        for row in rows:
            _crate(row)
    return rows


def _deps(files: Entries, installed: bool, wheels: Path | None) -> list[Data]:
    py = tomllib.loads(files["pyproject.toml"][1].decode())
    uv = tomllib.loads(files["uv.lock"][1].decode())
    npm = json.loads(files["frontend/package.json"][1])
    lock = json.loads(files["frontend/package-lock.json"][1])["packages"]
    if not (
        py["project"]["license"]
        == npm["license"]
        == lock[""]["license"]
        == "AGPL-3.0-only"
        and b"GNU AFFERO GENERAL PUBLIC LICENSE" in files["LICENSE"][1]
        and b"ISC License" in files["frontend/public/Lucide-LICENSE.txt"][1]
    ):
        raise ValueError("项目许可或 Lucide 声明缺失")
    rows = []
    for pkg in uv["package"]:
        name, version = pkg["name"], pkg["version"]
        if name == py["project"]["name"] and pkg["source"] == {"editable": "."}:
            continue
        artifacts = pkg.get("wheels", []) + ([pkg["sdist"]] if "sdist" in pkg else [])
        if (
            pkg["source"] != {"registry": "https://pypi.org/simple"}
            or not artifacts
            or any(
                not f["url"].startswith("https://files.pythonhosted.org/")
                or not re.fullmatch("sha256:[0-9a-f]{64}", f["hash"])
                for f in artifacts
            )
        ):
            raise ValueError("Python 下载来源或内容摘要异常")
        rows.append(
            {
                "source": "uv.lock",
                "name": name,
                "version": version,
                "registry": "pypi.org",
            }
        )
    names = {row["name"] for row in rows}
    for spec in py["project"]["dependencies"] + py["dependency-groups"]["dev"]:
        if re.split("[<>=!~ ]", spec, maxsplit=1)[0] not in names:
            raise ValueError("缺少 Python 直接依赖")
    for build in py["build-system"]["requires"]:
        name, version = build.split("==")
        match = [row for row in rows if _normalized(row["name"]) == _normalized(name)]
        if match:
            if len(match) != 1 or match[0]["version"] != version:
                raise ValueError("构建依赖和锁定版本不符")
            match[0]["build_requirement"] = True
            continue
        rows.append({"source": "pyproject.toml", "name": name, "version": version})
    for row in rows:
        if not re.fullmatch(r"[\w.-]+", row["name"]) or not re.fullmatch(
            r"[0-9][a-zA-Z0-9_.+-]*", row["version"]
        ):
            raise ValueError("Python 包名或版本异常")
        if row["source"] == "pyproject.toml":
            row["installation"] = "unlocked-build-requirement"
        elif installed:
            row.update(_installed(row["name"], row["version"]))
    if wheels is not None:
        try:
            _wheels(wheels, uv, rows)
        except (
            ValueError,
            OSError,
            EOFError,
            RuntimeError,
            zipfile.BadZipFile,
            zlib.error,
        ) as exc:
            raise InvalidWheel from exc
    for group in ("dependencies", "devDependencies"):
        if npm[group] != lock[""][group] or any(
            "node_modules/" + name not in lock for name in npm[group]
        ):
            raise ValueError("缺少前端直接依赖")
    for path, pkg in lock.items():
        if not path:
            continue
        if (
            not re.fullmatch(
                r"node_modules/(?:@[\w.-]+/)?[\w.-]+(?:/node_modules/(?:@[\w.-]+/)?[\w.-]+)*",
                path,
            )
            or not pkg["resolved"].startswith("https://registry.npmjs.org/")
            or not re.fullmatch(r"sha512-[A-Za-z0-9+/]{86}==", pkg["integrity"])
            or not re.fullmatch(r"[0-9][a-zA-Z0-9_.+-]*", pkg["version"])
            or (
                "license" in pkg
                and not re.fullmatch(r"[\w .()+-]{1,96}", pkg["license"])
            )
        ):
            raise ValueError("npm 下载来源或内容摘要异常")
        row = {
            "source": "frontend/package-lock.json",
            "name": path.split("node_modules/")[-1],
            "version": pkg["version"],
            "registry": "registry.npmjs.org",
        }
        if pkg.get("license"):
            row.update(
                license=pkg["license"], license_source="frontend/package-lock.json"
            )
        rows.append(row)
    if (
        npm["name"] != py["project"]["name"]
        or not re.fullmatch(
            r"2\.[0-9]+\.[0-9]+", npm["devDependencies"]["@tauri-apps/cli"]
        )
        or npm["devDependencies"]["@tauri-apps/cli"]
        != lock["node_modules/@tauri-apps/cli"]["version"]
    ):
        raise ValueError("Tauri CLI 必须与前端锁文件的 2.x 版本一致")
    rows.extend(_cargo(files, installed, py["project"]["name"]))
    return rows


def _permitted(key: str) -> bool:
    p = PurePosixPath(key)
    if (
        (not re.fullmatch(r"[\w./-]+", key) and key != "Vibe Engineering.command")
        or _USER.search(key)
        or _SECRET.search(key)
        or p.is_absolute()
        or ".." in p.parts
        or any(
            v.casefold() in _BAD_PARTS or v.casefold().startswith(".env.")
            for v in p.parts
        )
    ):
        return False
    if len(p.parts) == 1:
        return key in _REQUIRED | {
            "AGENTS.md",
            ".gitignore",
            ".python-version",
            "Vibe Engineering.command",
            "VibeEngineering-Tauri.command",
            "VibeEngineering.cmd",
        }
    if p.parts[0] == "src-tauri":
        return key in _DESKTOP
    if p.parts[0] not in _ROOTS:
        return False
    if "workspace" in key.casefold().split("/") and not key.startswith(
        "backend/vibe_engineering/workspace/"
    ):
        return False
    if key in {
        "scripts/MacWorkbench.swift",
        "backend/vibe_engineering/agent/codex.json",
    }:
        return True
    if key == _ICON or key.startswith("examples/personal-v1/"):
        return True
    if p.suffix in {".json", ".txt", ".lock"}:
        return key in _REQUIRED | {_NATIVE, "frontend/tsconfig.json"} or (
            key.startswith("examples/agent/")
            and p.name in {"manifest.json", "complete.json", "missing-h04.json"}
        )
    if p.suffix == ".html":
        return key in {
            "frontend/index.html",
            "frontend/tests/verification/index.html",
            "scripts/m0_view.html",
        }
    return p.suffix in _EXT and not re.search(
        r"(?i)(?:credential|secret|token|prototype|交互原型|界面核对)", p.stem
    )


class InvalidWheel(Exception):
    pass


def audit(
    files: Entries,
    *,
    installed: bool = False,
    summary: bool = False,
    wheels: Path | None = None,
    history: bool = False,
) -> Data:
    blocked = []
    fixtures = []
    manifest = []
    samples = []
    for key, (mode, data) in sorted(files.items()):
        digest = sha256(data).hexdigest()
        reasons = []
        if not _permitted(key):
            reasons.append("unexpected-path")
        elif key == _ICON:
            if digest != _ICON_SHA:
                reasons.append("unreviewed-icon")
        else:
            try:
                text = data.decode("utf-8")
            except UnicodeDecodeError:
                text = "\0"
            if "\0" in text or text.startswith(
                "version https://git-lfs.github.com/spec/v1"
            ):
                reasons.append("binary-or-lfs")
            if _USER.search(text):
                reasons.append("user-path")
            if _SECRET.search(text):
                reasons.append("credential-pattern")
            if (
                key.startswith(("tests/unit/", "frontend/tests/"))
                and _FIXTURES.get(PurePosixPath(key).name) == digest
                and reasons
            ):
                fixtures.append(key)
                reasons = []
        if sample_path(key):
            samples.append(f"{key}:{digest}\n")
        if reasons:
            blocked.append(
                {
                    "file": key
                    if _permitted(key)
                    else "sha256:" + sha256(key.encode()).hexdigest(),
                    "reasons": reasons,
                }
            )
        else:
            manifest.append(
                {"file": key, "bytes": len(data), "sha256": digest, "mode": mode}
            )
    review = []
    model_hash = sha256("".join(samples).encode()).hexdigest()
    if model_hash != _MODELS:
        blocked.append({"reasons": ["sample-inventory-changed"]})
    if samples:
        review.append("confirm-sample-redistribution")
    evidence: Data = {}
    if not blocked and REGISTER in files:
        try:
            evidence = _check_register(files, history)
            if evidence["assets"]:
                review.append("confirm-preview-redistribution")
        except (ValueError, KeyError, subprocess.SubprocessError):
            blocked.append({"reasons": ["unverified-origin-register"]})
    deps = []
    if not _REQUIRED <= files.keys():
        blocked.append(
            {
                "reasons": ["missing-release-files"],
                "missing": sorted(_REQUIRED - files.keys()),
            }
        )
    elif not blocked:
        try:
            deps = _deps(files, installed, wheels)
        except InvalidWheel:
            blocked.append({"reasons": ["invalid-wheel"]})
        except (KeyError, TypeError, ValueError, AttributeError, RecursionError):
            blocked.append({"reasons": ["invalid-lock-or-notice"]})
    missing = [r["name"] for r in deps if not r.get("license")]
    if missing:
        review.append("missing-license-metadata")
    report: Data = {
        "snapshot": "git-index",
        "ok": not blocked,
        "review": review,
        "blocked": blocked,
        "tracked": len(files),
        "bytes": sum(len(body) for _, body in files.values()),
        "manifest_sha256": sha256(
            json.dumps(manifest, sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest(),
        "sample_count": len(samples),
        "sample_sha256": model_hash,
        "origin_register": REGISTER,
        "history_verified": bool(evidence and history),
        "redaction_tests": fixtures,
        "dependencies_by_source": dict(Counter(r["source"] for r in deps)),
        "licenses": dict(Counter(r.get("license", "unknown") for r in deps)),
        "license_sources": dict(
            Counter(r.get("license_source", "unknown") for r in deps)
        ),
        "missing_licenses": missing,
    }
    if not summary:
        report.update(files=manifest, dependencies=deps, origins=evidence)
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--installed",
        action="store_true",
        help="补充本机 Python 的匹配版本及 Cargo 缓存里摘要完全匹配的包许可",
    )
    parser.add_argument("--summary", action="store_true", help="省略逐文件与逐依赖明细")
    parser.add_argument(
        "--history", action="store_true", help="核对样件首次 Git 提交、署名与原件内容"
    )
    parser.add_argument(
        "--wheels", type=Path, help="仅从指定目录核对 uv.lock 中的原始 wheel 许可"
    )
    parser.add_argument("--strict", action="store_true", help="有待复核项时也退出失败")
    args = parser.parse_args()
    try:
        result = audit(
            index(),
            installed=args.installed,
            summary=args.summary,
            wheels=args.wheels,
            history=args.history,
        )
        if args.strict and result["review"]:
            result["ok"] = False
    except (OSError, ValueError, subprocess.SubprocessError):
        result = {"ok": False, "blocked": [{"reasons": ["git-index-unavailable"]}]}
    print(json.dumps(result, sort_keys=True, ensure_ascii=False, indent=2))
    return 0 if result["ok"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
