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
    "v1-mesh-reuse",
    "v1-mesh-restore",
    "v1-static-transfer",
    "v1-geometry-revision",
    "v1-support-mapping",
    "v1-topology-mapping",
    "v1-cover-replay",
    "v1-external-import",
    "v1-parametric",
    "v1-step-replay",
    "v1-assembly-mapping",
    "v1-assembly-modal",
    "v1-mapped-solve",
    "v1-external-solve",
    "v1-external-bar",
    "v1-external-solve-guards",
    "v1-step-edit",
    "v1-step-flow",
    "v1-freeform-mapping",
    "v1-freeform-modal",
    "v1-external-materials",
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
    synthetic = script == "v1-analysis-external-mock"
    if not synthetic and KIT.is_dir():
        command.extend(["--personal-kit", str(KIT)])
    if not synthetic and ARCHIVE:
        command.extend(["--modal-archive", ARCHIVE])
    if script in {"v1-step", "v1-surfaces", "v1-contact", *MECHANICS}:
        if not GMSH:
            raise ValueError("网格联调需指定 VE_V1_GMSH")
        command.extend(["--gmsh-env", GMSH])
    if script in {
        "v1-models",
        "v1-validation-runs",
        "v1-analysis-external",
        "v1-step",
        "v1-surfaces",
        "v1-contact",
        *MECHANICS,
    }:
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
        if script in {
            "v1-interface",  # Load the editor twice and the independent history viewer.
            "v1-geometry-revision",
            "v1-support-mapping",
            "v1-mesh-reuse",
            "v1-parametric",
            "v1-step-replay",
            "v1-assembly-mapping",
            "v1-external-solve",
            "v1-step-edit",
            "v1-step-flow",
            "v1-freeform-mapping",
            "v1-freeform-modal",
            "v1-external-materials",
        }:
            timeout = 420
        if script.endswith("-series"):
            timeout = 900
        scenario = "v1-analysis-external" if synthetic else script
        subprocess.run(
            ["node", str(Path(__file__).with_name(scenario + ".cjs"))],
            cwd=ROOT,
            check=True,
            timeout=timeout,
            env={
                **os.environ,
                "V1_URL": url,
                "V1_ANALYSIS_MOCK": str(int(synthetic)),
                "VE_PERSONAL_KIT": str(KIT),
                "V1_TEST_WORK": work,
                "VE_MAPPING_FIXTURES": str(Path(work) / "fixtures"),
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
            "v1-validation-runs",
            "v1-analysis-external",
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
        if script in {"v1-support-mapping", "v1-topology-mapping", "v1-cover-replay"}:
            if not GMSH or not os.getenv("VE_V1_A_STEP"):
                raise ValueError("孔位换版验证需要 VE_V1_GMSH 和 VE_V1_A_STEP")
            subprocess.run(
                [
                    str(Path(GMSH) / "Scripts/python.exe"),
                    "-ISB",
                    "-X",
                    "utf8",
                    str(ROOT / "scripts/make_mapping_samples.py"),
                    os.environ["VE_V1_A_STEP"],
                    str(Path(work) / "fixtures"),
                ],
                check=True,
                cwd=ROOT,
                timeout=60,
            )
        if script == "v1-freeform-modal":
            run("v1-freeform-mapping", work)
            run("v1-freeform-mapping", work, restart=True)
        if script == "v1-mapped-solve":
            run("v1-assembly-mapping", work)
            run("v1-assembly-mapping", work, restart=True)
        if script in {"v1-portable", "v1-mesh-quality", "v1-mesh-restore"}:
            for device in ("source", "destination"):
                folder = Path(work) / device
                folder.mkdir()
                run(script, str(folder), restart=device == "destination")
        else:
            run(script, work)
        if script not in {"v1-mesh-quality", "v1-mesh-restore"} and script in {
            "v1-real",
            "v1-models",
            "v1-validation-runs",
            "v1-analysis-external",
            "v1-analysis-external-mock",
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
    scripts = [
        "v1-job-paths",
        "v1-flow",
        "v1-trials",
        "v1-session",
        "v1-project-activity",
        "v1-panes",
        "v1-recovery",
        "v1-handbook",
        "v1-solver-review",
        "v1-assembly-positions",
        "v1-analysis-external-mock",
    ]
    if KIT.is_dir():
        scripts.append("v1-portable")
        if (KIT / "05-界面核对.html").is_file():
            scripts.append("v1-interface")
    if CCX:
        scripts.extend(["v1-models", "v1-analysis-external", "v1-validation-runs"])
    if CCX and GMSH:
        scripts.extend(["v1-step", "v1-surfaces", "v1-contact", *MECHANICS])
        if not os.getenv("VE_V1_A_STEP"):
            scripts.remove("v1-support-mapping")
            scripts.remove("v1-topology-mapping")
            scripts.remove("v1-cover-replay")
        if not KIT.is_dir():
            scripts.remove("v1-step-replay")
            scripts.remove("v1-geometry-revision")
            scripts.remove("v1-parametric")
        if not os.getenv("VE_FREEFORM_FIXTURES"):
            scripts.remove("v1-freeform-mapping")
            scripts.remove("v1-freeform-modal")
        if not os.getenv("VE_ASSEMBLY_FIXTURES"):
            scripts.remove("v1-assembly-mapping")
            scripts.remove("v1-assembly-modal")
            scripts.remove("v1-mapped-solve")
    if CCX and DECK:
        scripts.append("v1-real")
    for name in sys.argv[1:] or scripts:
        check(name)
