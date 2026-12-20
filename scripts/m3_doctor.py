"""只读检查本机公开端盖联调依赖。只查询 Node 版本，不启动编辑器、浏览器或求解器。"""

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tomllib
from collections.abc import Callable
from functools import partial
from hashlib import file_digest, sha256
from importlib.metadata import distributions
from io import TextIOWrapper
from pathlib import Path
from typing import Any

type Record = dict[str, Any]

# 独立于待检查目录。缺少 CE 模块或参考后端时仍能运行诊断。
R04 = "M0-20261219-Rztnykz9i"
ARCHIVE = R04 + "-Rc5fj00ri-design"
REVIEW_SHA = "b62c51b08ceca5a8a807c636885c21bbf4ea96c78ee2635d51d0fb8a563fd05e"
RESULT_SHA = "c5860a3ef7a5d1f95b3b76d8495eac0f67f39cd8ae2a1a29b53802dbb459d18a"
MANIFEST_SHA = "016f27a9468bdb7d854686f3d0667c78e91c04c61ac55d9bc74048144ba0568b"
NATIVE_SHA = "78c23af60eb371e5fedc1af54e87915d61d9b86b5f89644ee9d005d5017ef429"
STEP_SHA = "fee62ccb2a84cd143eaf54515682b0da2bac02edb36b434b6445f312a194ebe9"
GEOMETRY_SHA = "2db23effc919bd05a44ab0f9e4531572c5c8b68b645bbb86a9c816e656c0b49b"
BACKEND_SHA = "0cfda776d0d2b7a54cf346d6de952918975f327b393da1b8e57c784c31a0ee4f"
CCX_SHA = "169fd8aa08231db949e8e68ab7cbf84c3b6d477638bf154593ab085936270f71"
EMBED_SHA = "83983306c9097282a29b3518b31b82544efe91d9e3f8a4f445a8c154dda50ec6"
DATA_SHA = "99fe9b8a560d52ab28686b55fc3cd530a1f9e072903d98d8306d34c45a2379c0"


def _require(ok: object, message: str) -> None:
    if not ok:
        raise ValueError(message)


def _file(path: Path) -> Path:
    _require(
        path.resolve(strict=True) == path and path.is_file() and path.stat().st_size,
        f"文件为空、类型不符或被重定向 {path}",
    )
    return path


def _digest(path: Path, expected: str) -> Record:
    with _file(path).open("rb") as stream:
        actual = file_digest(stream, "sha256").hexdigest()
    _require(
        actual == expected, f"{path.name} 摘要不符，实测 {actual}，期望 {expected}"
    )
    return {"sha256": actual}


def _json(path: Path, expected: str | None = None) -> Record:
    raw = _file(path).read_bytes()
    if expected:
        _require(sha256(raw).hexdigest() == expected, f"{path.name} 摘要不符")
    doc = json.loads(raw)
    if not isinstance(doc, dict):
        raise TypeError(f"{path.name} 格式错误")
    return doc


def _public(folder: Path) -> Record:
    geo = _json(folder / "geometry.json", GEOMETRY_SHA)
    _digest(folder / "native.json", geo["native_report_sha256"])
    for rev in ("R04", "R05"):
        row = geo["revisions"][rev]
        _digest(folder / f"{rev}.native.json", row["native_sha256"])
        _digest(folder / f"{rev}.step", row["step_sha256"])
    return {"sha256": GEOMETRY_SHA, "detail": "固定 4 和 5 mm 公开样件及原生回读报告"}


def _review(folder: Path) -> Record:
    # 先核定两个固定清单的字节，随后只读取其中原有的相对路径。
    review = _json(folder / "review.json", REVIEW_SHA)
    result = _json(folder / "result.json", RESULT_SHA)
    _require(
        result["run_id"] == "Rztnykz9i"
        and result["review_sha256"] == REVIEW_SHA
        and review["revision"] == "R04",
        "R04 运行或原输入错配",
    )
    for name, expected in review["source_sha256"].items():
        _digest(folder / "source" / name, expected)
    _digest(folder / "precheck.json", review["precheck_sha256"])
    _digest(folder / review["submission_path"], review["source_sha256"]["R04.inp"])
    job = folder / "jobs" / result["job_id"]
    _require(
        _json(job / "job.json")["id"] == result["job_id"]
        and _json(folder / "raw.json")["run_id"] == result["run_id"]
        and _json(folder / "confirmation.json")
        == {
            "review_sha256": REVIEW_SHA,
            "confirmation": _json(job / "review/confirm-001.json"),
        },
        "R04 任务、原始记录或回执不匹配",
    )
    for copy in ("input/R04.inp", "work/v001/R04.inp", "run/Rztnykz9i/R04.inp"):
        _digest(job / copy, review["source_sha256"]["R04.inp"])
    for name, expected in result["sha256"].items():
        _digest(job / name, expected)
    ticket = _json(folder / "ticket.json")["ticket"]
    _require(
        ticket["run_id"] == result["run_id"]
        and ticket["idempotency_key"] == REVIEW_SHA
        and ticket
        == _json(folder / "jobs/queue/tickets" / (result["ticket_id"] + ".json")),
        "原运行票据不符",
    )
    return {
        "run_id": result["run_id"],
        "sha256": REVIEW_SHA,
        "result_sha256": RESULT_SHA,
    }


def _archive(folder: Path) -> Record:
    doc = _json(folder / "manifest.json", MANIFEST_SHA)
    for name, expected in doc["sha256"].items():
        path = folder / name
        _require(path.stat().st_nlink == 1, f"{name} 不是独立归档文件")
        _digest(path, expected)
    return {"sha256": MANIFEST_SHA, "detail": "工作台历史对比包，仅供历史查阅"}


def _editor(folder: Path) -> Record:
    version = _json(folder / "build.json")["version"]
    _require(version == "0.64.0-4eaee762965508a4", "SolidCraft 编译版不匹配")
    _digest(folder / "embed.js", EMBED_SHA)
    # 与 m3_solidcraft.mjs 的文件名、顺序、字节拼接规则一致。
    chunks = sorted((folder / "data").glob("*.js"), key=lambda p: p.name)
    content = sha256()
    for path in chunks:
        content.update(path.name.encode())
        content.update(_file(path).read_bytes())
    _require(content.hexdigest() == DATA_SHA, "SolidCraft 离线模块缺失或摘要不符")
    return {
        "version": version,
        "embed_sha256": EMBED_SHA,
        "data_sha256": DATA_SHA,
        "chunks": len(chunks),
    }


def _backend(folder: Path) -> Record:
    # 与 m0_modal.baseline 相同，避免导入工作树或执行待检查的参考代码。
    package = folder / "vibecae"
    _file(package / "__init__.py")
    paths = sorted(package.rglob("*.py"))
    content = sha256()
    for path in paths:
        content.update(path.relative_to(package).as_posix().encode())
        content.update(
            sha256(_file(path).read_bytes().replace(b"\r\n", b"\n")).digest()
        )
    _require(
        content.hexdigest() == BACKEND_SHA, "参考源码摘要不符，请核对固定基线 1ebfc938"
    )
    return {"sha256": BACKEND_SHA, "files": len(paths)}


def _binary(path: Path) -> None:
    with _file(path).open("rb") as stream:
        _require(stream.read(2) == b"MZ", f"Windows 程序或动态库格式无效 {path.name}")


def _python(folder: Path, expected: dict[str, str], modules: tuple[str, ...]) -> Record:
    python = folder / "Scripts/python.exe"
    _binary(python)
    config = _file(folder / "pyvenv.cfg").read_text(encoding="utf-8")
    match = re.search(r"(?m)^version(?:_info)?\s*=\s*(3\.12\.\d+)\s*$", config)
    if not match:
        raise ValueError("需要 Python 3.12 虚拟环境")
    home = re.search(r"(?m)^home\s*=\s*(.+?)\s*$", config)
    if not home or not re.match(r"^[A-Za-z]:[\\/]", home[1]):
        raise ValueError("虚拟环境缺少本地 Python 安装路径")
    _binary(Path(home[1]) / "python.exe")
    site = folder / "Lib/site-packages"
    installed = {
        dist.name.lower().replace("_", "-"): dist.version
        for dist in distributions(path=[str(site)])
    }
    errors = [
        f"{name} 需要 {wanted}，实际 {installed.get(name, '未安装')}"
        for name, wanted in expected.items()
        if installed.get(name) != wanted
    ]
    _require(not errors, "，".join(errors))
    for name in modules:
        _file(site / name)
    return {
        "python": str(python),
        "version": match[1],
        "packages": expected,
    }


def _ce(folder: Path) -> Record:
    lock = tomllib.loads(_file(folder.parent / "uv.lock").read_text(encoding="utf-8"))
    versions = {p["name"]: p["version"] for p in lock["package"]}
    deps = ("fastapi", "pydantic", "pydantic-core", "uvicorn", "pytest", "httpx2")
    result = _python(
        folder,
        {name: versions[name] for name in deps},
        (
            "fastapi/__init__.py",
            "pydantic/__init__.py",
            "uvicorn/__init__.py",
            "pytest/__init__.py",
            "httpx2/__init__.py",
            "pydantic_core/_pydantic_core.cp312-win_amd64.pyd",
        ),
    )
    backend = folder.parent / "backend"
    pth = _file(folder / "Lib/site-packages/vibe_engineering_ce.pth")
    _require(
        Path(pth.read_text(encoding="utf-8").strip()) == backend,
        "CE 可编辑安装指向其他后端",
    )
    for name in (
        "api/iteration.py",
        "cad/bridge.py",
        "cad/iteration.py",
        "cad/release.py",
        "cad/solver.py",
    ):
        _file(backend / "vibe_engineering" / name)
    for script in (
        "m3_solidcraft.mjs",
        "m3_native_check.py",
        "m3_surface.py",
        "m0_geometry.py",
        "m0_native_check.py",
        "m0_mesh.py",
        "m0_modal.py",
        "m0_modal_input.py",
        "m0_modal_results.py",
        "m0_view.py",
        "m0_audit.py",
        "m3_result.py",
    ):
        _file(folder.parent / "scripts" / script)
    return result


def _reference(folder: Path) -> Record:
    return _python(
        folder,
        {
            "pydantic": "2.14.4",
            "numpy": "2.5.5",
            "pyvista": "0.49.3",
            "vtk": "9.7.2",
        },
        (
            "pydantic/__init__.py",
            "pyvista/__init__.py",
            "numpy/_core/_multiarray_umath.cp312-win_amd64.pyd",
            "vtkmodules/vtkCommonCore.cp312-win_amd64.pyd",
        ),
    )


def _gmsh(folder: Path) -> Record:
    result = _python(folder, {"gmsh": "4.15.2"}, ("gmsh.py",))
    _binary(folder / "Lib/gmsh-4.15.dll")
    return result


def _node(path: Path) -> Record:
    _require(path.name.lower() == "node.exe", "PATH 中未找到 node.exe")
    _binary(path)
    probe = subprocess.run(
        [str(path), "--version"],
        capture_output=True,
        text=True,
        timeout=10,
        stdin=subprocess.DEVNULL,
        check=False,
        env={k: v for k, v in os.environ.items() if not k.upper().startswith("NODE_")},
    )
    version = probe.stdout.strip()
    match = re.fullmatch(r"v(\d+)\.\d+\.\d+", version)
    _require(
        probe.returncode == 0 and match and int(match[1]) >= 24,
        "需要 Node.js 24 或更新版本",
    )
    return {"version": version}


def _frontend(folder: Path) -> Record:
    packages = _json(folder / "package-lock.json")["packages"]
    declared = _json(folder / "package.json")
    names = {"playwright", "playwright-core", "@playwright/test", "typescript", "vite"}
    for section in ("dependencies", "devDependencies"):
        _require(packages[""][section] == declared[section], f"{section} 与锁文件不符")
        names.update(declared[section])
    versions = {}
    for name in sorted(names):
        _require(re.fullmatch(r"(?:@[\w-]+/)?[\w-]+", name), "前端包名无效")
        key = "node_modules/" + name
        info = _json(folder / key / "package.json")
        _require(
            info["name"] == name and info["version"] == packages[key]["version"],
            f"{name} 与锁文件不符",
        )
        versions[name] = info["version"]
    for entry in (
        "@playwright/test/index.js",
        "playwright/index.js",
        "vite/bin/vite.js",
        "typescript/bin/tsc",
    ):
        _file(folder / "node_modules" / entry)
    return {"packages": versions}


def _browser(folder: Path) -> Record:
    browsers = _json(folder / "node_modules/playwright-core/browsers.json")["browsers"]
    shells = [b for b in browsers if b["name"] == "chromium-headless-shell"]
    _require(
        len(shells) == 1 and re.fullmatch("[0-9]+", shells[0]["revision"]),
        "缺少 Chromium 无头浏览器版本",
    )
    shell = shells[0]
    # Bridge 清除 PLAYWRIGHT_* 变量，Windows 版默认从 LOCALAPPDATA 找无头程序。
    local = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData/Local")
    exe = (
        local
        / "ms-playwright"
        / ("chromium_headless_shell-" + shell["revision"])
        / "chrome-headless-shell-win64/chrome-headless-shell.exe"
    )
    _binary(exe)
    return {
        "path": str(exe),
        "revision": shell["revision"],
        "version": shell["browserVersion"],
    }


def doctor(base: Path) -> Record:
    base = Path(os.path.abspath(base))
    ce, cae = base / "Vibe-Engineering-CE", base / "Vibe-CAE"
    outputs = base / "outputs/Vibe-Engineering-CE"
    native = outputs / R04 / "native"
    checks: list[Record] = []

    def probe(
        key: str, title: str, path: Path, check: Callable[[Path], Record]
    ) -> None:
        item: Record = {"id": key, "name": title, "path": str(path)}
        try:
            item.update(check(path), ok=True)
        except OSError as exc:
            item.update(
                ok=False, path=str(exc.filename or path), detail="缺失或无法读取文件"
            )
        except (
            KeyError,
            TypeError,
            ValueError,
            AttributeError,
            RuntimeError,
            subprocess.TimeoutExpired,
        ) as exc:
            item.update(ok=False, detail=f"检查失败，{exc}")
        checks.append(item)

    probe(
        "native",
        "R04 原生件",
        native / "R04.native.json",
        partial(_digest, expected=NATIVE_SHA),
    )
    probe(
        "step", "R04 交换件", native / "R04.step", partial(_digest, expected=STEP_SHA)
    )
    probe("public", "公开端盖样件", native, _public)
    probe("review", "R04 冻结输入与指定运行", outputs / R04 / "review", _review)
    probe("archive", "工作台历史归档", outputs / ARCHIVE, _archive)
    probe(
        "solidcraft",
        "SolidCraft 本地编译版",
        base / "outputs/Vibe-Engineering-开源个人版V1文档/SolidCraft",
        _editor,
    )
    probe("node", "Node.js", Path(shutil.which("node") or "未找到"), _node)
    probe("frontend", "CE 前端与 Playwright 包", ce / "frontend", _frontend)
    probe("browser", "Playwright 无头浏览器", ce / "frontend", _browser)
    probe("gmsh", "独立 Gmsh", cae / "build/gmsh-local", _gmsh)
    probe("reference", "参考项目虚拟环境", cae / ".venv", _reference)
    probe("backend", "固定参考后端", base / "tmp/m0next01/ref/backend", _backend)
    probe(
        "ccx",
        "CalculiX 2.24",
        base / ".local/CalculiX/2.24/ccx.exe",
        partial(_digest, expected=CCX_SHA),
    )
    probe("ce", "CE 后端与测试依赖", ce / ".venv", _ce)
    failed = sum(not item["ok"] for item in checks)
    return {
        "ok": failed == 0,
        "base": str(base),
        "failed": failed,
        "summary": f"共检查 {len(checks)} 项，{failed} 项未通过。",
        "scope": "只读核对路径、包版本和关键摘要，仅查询 Node 版本。未安装依赖、改型、签署或求解。",
        "checks": checks,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument(
        "--base", type=Path, required=True, help="CE 与参考项目的共同父目录"
    )
    report = doctor(parser.parse_args(argv).base)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    if isinstance(sys.stdout, TextIOWrapper):
        sys.stdout.reconfigure(encoding="utf-8")
    raise SystemExit(main())
