"""Windows x64 离线入口。只使用随包解释器，系统运行库就绪前只导入标准库。"""

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
from collections.abc import Callable, Iterable
from pathlib import Path, PureWindowsPath
from tempfile import TemporaryDirectory
from typing import Any
from zipfile import BadZipFile, ZipFile

ROOT = Path(__file__).resolve().parent
APP = "vibe-engineering-ce.exe"
IDENTIFIER = "org.vibeengineering.ce.desktop"
WEB = "MicrosoftEdgeWebView2RuntimeInstallerX64.exe"
VC = "vc_redist.x64.exe"
SYSTEM = {
    WEB: (
        "3676000d661ef2532b384d985c4e508862f3f7c0426a9e7c66895c28d9f0c8ac",
        ["/silent", "/install"],
    ),
    VC: (
        "7aca0477c32519e54d888102ecf02495c8c05f83d61858a73bf75958ddc29835",
        ["/install", "/quiet", "/norestart"],
    ),
}
ABAQUS = "642bf8f057729e2667c6b10f8c20b91203f3bc40077f0bdb222f13f001a36858"
type Spec = dict[str, Any]


def digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def checked(path: Path, expected: str) -> None:
    if path.resolve(strict=True) != path or digest(path) != expected:
        raise ValueError(f"{path.name} 校验失败，请重新解压原始离线包。")


def installed(name: str) -> bool:
    import winreg

    if name == VC:
        try:
            key = r"SOFTWARE\Microsoft\VisualStudio\14.0\VC\Runtimes\x64"
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, key) as reg:
                version = tuple(
                    winreg.QueryValueEx(reg, k)[0] for k in ("Major", "Minor")
                )
                if not winreg.QueryValueEx(reg, "Installed")[0] or version < (14, 40):
                    return False
            system = Path(os.environ["SystemRoot"]) / "System32"
            return all(
                (system / f"{dll}.dll").is_file()
                for dll in ("msvcp140", "vcruntime140", "vcruntime140_1")
            )
        except OSError:
            return False
    client = r"Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}"
    for hive, key, base in (
        (winreg.HKEY_LOCAL_MACHINE, "SOFTWARE\\WOW6432Node\\", "ProgramFiles(x86)"),
        (winreg.HKEY_CURRENT_USER, "Software\\", "LOCALAPPDATA"),
    ):
        try:
            with winreg.OpenKey(hive, key + client) as reg:
                version = winreg.QueryValueEx(reg, "pv")[0]
            folder = Path(os.environ[base]) / "Microsoft/EdgeWebView/Application"
            if (
                int(version.split(".")[0]) >= 110
                and (folder / version / "msedgewebview2.exe").is_file()
            ):
                return True
        except (OSError, KeyError, ValueError):
            continue
    return False


def prerequisites(media: Path, check: bool) -> None:
    for name, (sha, flags) in SYSTEM.items():
        label = "WebView2" if name == WEB else "VC++ x64"
        if installed(name):
            print(f"{label} 已安装，复用本机版本。")
            continue
        path = media / name
        checked(path, sha)
        if check:
            print(f"{label} 需要补齐，离线安装包已核验。")
            continue
        print(
            f"正在安装 {label}，如 Windows 请求授权，请核对发布者为 Microsoft。",
            flush=True,
        )
        try:
            rc = subprocess.run([path, *flags], cwd=media, check=False).returncode
        except OSError as exc:
            if getattr(exc, "winerror", None) != 740:
                raise
            # 仅在安装器明确要求提升权限时，提升已核验的微软安装器。工作台保持普通权限。
            shell = (
                Path(os.environ["SystemRoot"])
                / "System32/WindowsPowerShell/v1.0/powershell.exe"
            )
            script = (
                "$ErrorActionPreference='Stop'\n"
                "$p=Start-Process -FilePath $env:VE_INSTALLER -ArgumentList $env:VE_FLAGS "
                "-Verb RunAs -WindowStyle Hidden -PassThru -Wait\nexit $p.ExitCode"
            )
            rc = subprocess.run(
                [shell, "-NoProfile", "-NonInteractive", "-Command", script],
                env={
                    **os.environ,
                    "VE_INSTALLER": str(path),
                    "VE_FLAGS": " ".join(flags),
                },
                check=False,
            ).returncode
        if rc in (1641, 3010):
            raise ValueError(
                f"{label} 需要重启，请保存其他工作并重启 Windows 后再次打开。"
            )
        if not installed(name):
            raise ValueError(
                f"{label} 安装后未就绪（返回码 {rc}），请检查系统安装权限。"
            )


def valid_file_set(folder: Path, files: dict[str, str]) -> bool:
    try:
        if folder.resolve(strict=True) != folder:
            return False
        names = set()
        for p in folder.rglob("*"):
            if p.is_symlink() or p.is_junction():
                return False
            if not p.is_dir():
                name = p.relative_to(folder).as_posix()
                if name not in files or digest(p) != files[name]:
                    return False
                names.add(name)
        return names == files.keys()
    except (OSError, ValueError):
        return False


def gmsh_config(target: Path) -> bytes:
    home = target / "python-nuget" / "tools"
    return (
        f"home = {home}\nimplementation = CPython\nuv = 0.14.0\n"
        "version_info = 3.12.10\npython-version = 3.12\ninclude-system-site-packages = false\n"
    ).encode()


def extract(archive: Path, stage: Path, spec: Spec) -> None:
    with archive.open("rb") as source:
        if hashlib.file_digest(source, "sha256").hexdigest() != spec["sha256"]:
            raise ValueError(f"{archive.name} 已损坏，请重新解压离线包。")
        source.seek(0)
        with ZipFile(source) as bundle:
            if sorted(bundle.namelist()) != sorted(spec["files"]):
                raise ValueError("离线组件与清单不一致。")
            for name in bundle.namelist():
                path = PureWindowsPath(name)
                if (
                    not path.parts
                    or path.anchor
                    or ".." in path.parts
                    or ":" in name
                    or path.as_posix() != name
                    or path.is_reserved()
                ):
                    raise ValueError("离线组件文件名无效。")
                dest = stage / name
                dest.parent.mkdir(parents=True, exist_ok=True)
                with bundle.open(name) as src, dest.open("xb") as out:
                    shutil.copyfileobj(src, out)


def provision(
    media: Path, cache: Path, name: str, spec: Spec, check: bool
) -> Path | None:
    # 保留有改动的目录。只有全部校验成功后才发布新目录，允许中断后再次启动。
    base = f"{name}-{spec['sha256'][:12]}"
    for i in range(100):
        target = cache / (base if not i else f"{base}-{i}")
        files = dict(spec["files"])
        if name == "gmsh":
            files["gmsh/pyvenv.cfg"] = hashlib.sha256(gmsh_config(target)).hexdigest()
        if not os.path.lexists(target):
            break
        if valid_file_set(target, files):
            print(f"{name} 已就绪，复用本机缓存。")
            return target
    else:
        raise ValueError(f"请检查 {name} 的离线缓存目录。")
    archive = media / f"{name}.zip"
    if check:
        checked(archive, spec["sha256"])
        print(f"{name} 需要补齐，离线包已核验。")
        return None
    cache.mkdir(parents=True, exist_ok=True)
    if cache.resolve() != cache:
        raise ValueError("离线工具目录不能是链接。")
    print(f"正在从离线包准备 {name}…", flush=True)
    with TemporaryDirectory(dir=cache) as temp:
        stage = Path(temp) / "payload"
        extract(archive, stage, spec)
        if name == "gmsh":
            (stage / "gmsh/pyvenv.cfg").write_bytes(gmsh_config(target))
        if not valid_file_set(stage, files):
            raise ValueError(f"{name} 解压后校验失败。")
        try:
            stage.rename(target)
        except FileExistsError:
            if not valid_file_set(target, files):
                raise
    return target


def local(paths: Iterable[Path | None], verify: Callable[[Path], None]) -> Path | None:
    for candidate in paths:
        if candidate and candidate.is_absolute() and candidate.exists():
            try:
                verify(candidate)
                return candidate
            except (ValueError, OSError):
                continue
    return None


def detect_abaqus(agent: Path, check: bool) -> None:
    from vibe_engineering.agent.abaqus import launcher

    config = agent / "abaqus.json"
    if os.path.lexists(config):
        try:
            launcher(agent)
            print("Abaqus 已复用本机配置。")
        except (OSError, ValueError):
            print("Abaqus 原配置未通过校验，已保留，请在本机配置中核对。")
        return
    sub = "SIMULIA/CAE/2026LE/win_b64/code/bin/SMALauncherLE.exe"
    for drive in dict.fromkeys(
        [os.environ["ProgramFiles"], r"D:\Program Files", r"C:\Program Files"]
    ):
        path = Path(drive) / sub
        if local([path], lambda p: checked(p, ABAQUS)):
            if not check:
                agent.mkdir(parents=True, exist_ok=True)
                with config.open("x", encoding="utf-8") as stream:
                    json.dump({"launcher": str(path), "sha256": ABAQUS}, stream)
            print("已识别本机 Abaqus 2026 LE，授权及 ODB 由工作台检测。")
            return
    print("未发现匹配的 Abaqus 2026 LE，可使用 CalculiX。")


def codex_client(work: Path, agent: Path) -> list[str] | None:
    # 复用服务的路径筛选。发现阶段不执行客户 PATH 中的程序，也不访问登录令牌。
    from vibe_engineering.agent.codex import ADAPTER, discover

    try:
        existing = discover(work, agent)
        if not existing:
            return None
        cmd = existing.command
        cli, _home, *node = cmd[cmd.index(str(ADAPTER)) + 1 :]
        with Path(node[0] if node else cli).open("rb") as stream:
            if stream.read(2) != b"MZ" or not Path(cli).stat().st_size:
                return None
        return [*node, cli]
    except (OSError, ValueError):
        return None


def arguments(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(allow_abbrev=False)
    parser.add_argument("--manifest-sha256", required=True)
    modes = parser.add_mutually_exclusive_group()
    for mode in ("--check", "--prepare-only", "--login", "--self-test"):
        modes.add_argument(mode, action="store_true")
    parser.add_argument("--port", type=int)
    for key, env in (
        ("personal-kit", "VE_PERSONAL_KIT"),
        ("ccx", "VE_V1_CCX"),
        ("gmsh-env", "VE_V1_GMSH"),
    ):
        parser.add_argument("--" + key, type=Path, default=os.getenv(env))
    for key in ("workspace", "tools", "agent-home"):
        parser.add_argument("--" + key, type=Path)
    return parser.parse_args(argv)


def run(args: argparse.Namespace) -> int:
    media = ROOT / "packages"
    app = ROOT / "app"
    manifest = ROOT / "manifest.json"
    checked(manifest, args.manifest_sha256)
    index = json.loads(manifest.read_bytes())
    checked(Path(__file__).resolve(), index["launcher"])
    print("正在检查本机环境和桌面程序…", flush=True)
    if not valid_file_set(app, index["app"]):
        raise ValueError("桌面程序或内置 Python 不完整，请重新解压原始离线包。")
    prerequisites(media, args.check)
    sys.path.insert(0, str(app / "runtime/scripts"))
    from desktop_launch import TITLE, verify_kit
    from vibe_engineering.solver.r05 import check_solver
    from vibe_engineering.solver.step_mesh import check_gmsh

    root = Path(os.environ["LOCALAPPDATA"]) / IDENTIFIER
    work = (args.workspace or root / "workspace").resolve()
    tools = (args.tools or root / "tools").absolute()
    agent = args.agent_home or (
        root / "assistant" if work == root / "workspace" else None
    )
    cache = root / "tools/offline"
    blocked = [work]
    if agent:
        agent = agent.absolute()
        blocked.append(agent.resolve())
    if (agent and agent.resolve().is_relative_to(work)) or any(
        cache.resolve().is_relative_to(p) for p in blocked
    ):
        raise ValueError("工程、助手与离线工具目录需要分开。")
    dirs = list(
        dict.fromkeys(
            [tools, root / "tools", work.parent / "tools", ROOT.parent / "ve-tools"]
        )
    )
    flags: list[str] = []
    cad = [
        p / sub
        for p in dirs
        for sub in ("personal/" + TITLE, TITLE, "personal-v1", ".")
    ]
    ccx = [p / sub for p in dirs for sub in ("ccx.exe", "CalculiX/2.24/ccx.exe")]
    ccx.extend(Path(p) / "ccx.exe" for p in os.get_exec_path() if Path(p).is_absolute())
    for name, flag, candidates, sub, verify in (
        ("SolidCraft", "--personal-kit", [args.personal_kit, *cad], ".", verify_kit),
        ("CalculiX", "--ccx", [args.ccx, *ccx], "ccx.exe", check_solver),
        (
            "gmsh",
            "--gmsh-env",
            [args.gmsh_env, *(p / "gmsh" for p in dirs)],
            "gmsh",
            check_gmsh,
        ),
    ):
        found = local(candidates, verify)
        if found:
            print(f"{name} 已复用本机工具。")
        else:
            folder = provision(media, cache, name, index[name], args.check)
            if folder is None:
                continue
            found = folder / sub
            verify(found)
        flags.extend([flag, str(found)])

    existing = codex_client(work, agent or work)
    if existing:
        print("已发现本机 Codex CLI。")
    else:
        cli = provision(media, cache, "Codex", index["Codex"], args.check)
        if cli:
            os.environ["PATH"] = os.pathsep.join(
                [str(cli / "bin"), str(cli / "codex-path"), os.environ["PATH"]]
            )
            existing = codex_client(work, agent or work)
            if not existing:
                print("Codex 不可用，请检查 CODEX_HOME 是否与工程、助手目录分开。")
    if args.login:
        if not existing:
            raise ValueError("未找到 Codex CLI。")
        return subprocess.run([*existing, "login"], check=False).returncode
    if agent:
        try:
            detect_abaqus(agent, args.check or args.self_test)
        except OSError:
            print("无法保存 Abaqus 配置，仍可使用 CalculiX。")
    if args.check or args.prepare_only:
        return 0
    if args.self_test:
        os.environ["VE_TAURI_TEST_KIT"] = flags[1]
        return subprocess.run(
            [app / APP, "--self-test"], cwd=app, check=False
        ).returncode
    for option in ("workspace", "agent_home", "tools", "port"):
        value = getattr(args, option)
        if value is not None:
            flags.extend(["--" + option.replace("_", "-"), str(value)])
    print("启动工作台。首次使用 Codex 请登录并在本机配置中确认连接。", flush=True)
    subprocess.Popen([app / APP, *flags], cwd=app)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(run(arguments(sys.argv[1:])))
    except (OSError, ValueError, BadZipFile, KeyError, ImportError) as error:
        print(f"启动未完成。{error}", file=sys.stderr)
        sys.exit(1)
