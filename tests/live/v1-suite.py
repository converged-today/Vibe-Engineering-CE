"""在独立服务和全新临时目录中验收构建产物。每条脚本使用自己的会话。"""

import os
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[2]
KIT = Path(
    os.getenv("VE_PERSONAL_KIT", ROOT.parent / "vibe-engineering-docs/docs/personal-v1")
)
ARCHIVE = os.getenv("VE_CE_MODAL_ARCHIVE")
CCX = os.getenv("VE_V1_CCX")
GMSH = os.getenv("VE_V1_GMSH")
COUPLED = (
    "v1-spatial",
    "v1-multifriction",
    "v1-joint",
    "v1-gap",
    "v1-clamp",
    "v1-statics",
    "v1-field",
    "v1-materials",
    "v1-library",
    "v1-gap-series",
    "v1-clamp-series",
    "v1-gap-graded-series",
    "v1-clamp-graded-series",
    "v1-clamp-balanced-series",
    "v1-clamp-fine-series",
    "v1-mesh-quality",
    "v1-quality-bore",
)
MECHANICS = ("v1-assembly", "v1-friction", "v1-connectors", *COUPLED)
DECK = os.getenv("VE_V1_DECK")


def run(script: str, work: str, /, *, restart: bool = False) -> None:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = str(s.getsockname()[1])
    url = "http://127.0.0.1:" + port + "/"
    command = [
        sys.executable,
        "-B",
        "-m",
        "vibe_engineering.api.server",
        "--port",
        port,
        "--workspace",
        work,
    ]
    if dist := os.getenv("VE_V1_DIST"):
        command.extend(["--web-dist", dist])
    if KIT.is_dir():
        command.extend(["--personal-kit", str(KIT)])
    if ARCHIVE:
        command.extend(["--modal-archive", ARCHIVE])
    if script in {"v1-step", "v1-surfaces", "v1-contact", *MECHANICS}:
        if not GMSH:
            raise ValueError("网格联调需指定 VE_V1_GMSH")
        command.extend(["--gmsh-env", GMSH])
    if script in {"v1-models", "v1-step", "v1-surfaces", "v1-contact", *MECHANICS}:
        if not CCX:
            raise ValueError("实机测试需指定 VE_V1_CCX")
        command.extend(["--ccx", CCX])
    if script == "v1-real":
        if not CCX or not DECK:
            raise ValueError("实机测试需指定 VE_V1_CCX 与 VE_V1_DECK")
        command.extend(["--ccx", CCX, "--modal-deck", DECK])
    server = subprocess.Popen(command, cwd=ROOT, stdout=subprocess.DEVNULL)
    try:
        for _ in range(100):
            if server.poll() is not None:
                raise RuntimeError("本机服务启动失败")
            try:
                with urllib.request.urlopen(url, timeout=1) as response:
                    if "开源个人版 V1" not in response.read().decode():
                        raise RuntimeError("请先构建个人版工作台")
                    break
            except OSError:
                time.sleep(0.1)
        else:
            raise TimeoutError(url)
        timeout = 300 if script in {"v1-materials", "v1-library"} else 180
        if script.endswith("-series"):
            timeout = 900
        subprocess.run(
            ["node", str(Path(__file__).with_name(script + ".cjs"))],
            cwd=ROOT,
            check=True,
            timeout=timeout,
            env={
                **os.environ,
                "V1_URL": url,
                "VE_PERSONAL_KIT": str(KIT),
                "V1_TEST_WORK": work,
                "V1_RESTART": str(int(restart)),
            },
        )
    finally:
        server.terminate()
        server.wait(timeout=10)


def check(script: str) -> None:
    evidence = (
        os.getenv("VE_V1_EVIDENCE")
        if script
        in {
            "v1-real",
            "v1-models",
            "v1-portable",
            "v1-step",
            "v1-surfaces",
            "v1-contact",
            *MECHANICS,
        }
        else None
    )
    if evidence:
        Path(evidence).mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix="ce-v1-", dir=evidence, delete=not evidence) as work:
        if script in {"v1-portable", "v1-mesh-quality"}:
            for device in ("source", "destination"):
                folder = Path(work) / device
                folder.mkdir()
                run(script, str(folder), restart=device == "destination")
        else:
            run(script, work)
        if script != "v1-mesh-quality" and script in {
            "v1-real",
            "v1-models",
            "v1-recovery",
            "v1-contact",
            "v1-assembly",
            "v1-friction",
            *COUPLED,
            "v1-surfaces",
        }:
            run(script, work, restart=True)
        if evidence:
            print("实机证据", work)


if __name__ == "__main__":
    scripts = ["v1-flow", "v1-trials", "v1-session", "v1-panes", "v1-recovery"]
    if KIT.is_dir():
        scripts.append("v1-portable")
    if CCX:
        scripts.append("v1-models")
    if CCX and GMSH:
        scripts.extend(["v1-step", "v1-surfaces", "v1-contact", *MECHANICS])
    if CCX and DECK:
        scripts.append("v1-real")
    for name in sys.argv[1:] or scripts:
        check(name)
