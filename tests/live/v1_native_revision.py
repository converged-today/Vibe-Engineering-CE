"""AC-002 / AC-026。用隔离的 CE 服务完成三次冷启动，最后独立测量下载件。"""

import argparse
import json
import os
import socket
import subprocess
import sys
import time
import urllib.request
from hashlib import sha256
from importlib import import_module
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = Path(__file__).with_name("v1-native-revision.cjs")


def run_phase(folder: Path, dist: Path, kit: Path, phase: int) -> None:
    shots = folder / str(phase)
    shots.mkdir()
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = str(sock.getsockname()[1])
    url = f"http://127.0.0.1:{port}/"
    args = [
        sys.executable,
        "-B",
        "-X",
        "utf8",
        "-m",
        "vibe_engineering.api.server",
        "--port",
        port,
        "--workspace",
        str(folder / "workspace"),
        "--personal-kit",
        str(kit),
        "--web-dist",
        str(dist),
        "--gmsh-env",
        os.environ["VE_V1_GMSH"],
    ]
    with (shots / "server.log").open("xb") as log:
        process = subprocess.Popen(args, cwd=ROOT, stdout=log, stderr=log)
        try:
            for _ in range(100):
                if process.poll() is not None:
                    raise RuntimeError(f"本机服务启动失败，请检查 {log.name}")
                try:
                    with urllib.request.urlopen(url, timeout=2) as response:
                        if "开源个人版 V1" not in response.read().decode():
                            raise ValueError("请构建个人版工作台。")
                        break
                except OSError:
                    time.sleep(0.2)
            else:
                raise TimeoutError(url)
            with (shots / "test.log").open("xb") as test_log:
                subprocess.run(
                    ["node", str(SCRIPT)],
                    cwd=ROOT,
                    check=True,
                    timeout=300,
                    stdout=test_log,
                    stderr=test_log,
                    env=dict(
                        os.environ,
                        V1_URL=url,
                        V1_SHOTS=str(shots),
                        V1_RESTART=str(phase),
                    ),
                )
        finally:
            process.terminate()
            process.wait(timeout=10)


def measure(folder: Path) -> None:
    sys.path.insert(0, str(ROOT / "scripts"))
    geometry = import_module("m0_geometry")
    gmsh = import_module("gmsh")
    results = {}
    report = json.loads((folder / "2/report.json").read_text(encoding="utf-8"))
    gmsh.initialize([], readConfigFiles=False)
    try:
        gmsh.option.setString("Geometry.OCCTargetUnit", "MM")
        gmsh.option.setNumber("General.Terminal", 0)
        for index, (rev, rib) in enumerate((("R04", 4), ("R05", 5))):
            meta = report["cover"]["records"][index]["metadata"]
            for suffix in (".native.json", ".step"):
                name = rev + suffix
                assert (folder / "1" / name).read_bytes() == (
                    folder / "2" / name
                ).read_bytes()
            native = (folder / "2" / (rev + ".native.json")).read_bytes()
            assert sha256(native).hexdigest() == meta["native_sha256"]
            doc = json.loads(native)
            assert doc["name"] == rev and doc["units"] == "mm"
            assert doc["params"] == [
                {
                    "name": "ribThickness",
                    "expr": f"{rib} mm",
                    "unit": "mm",
                    "model": False,
                }
            ]
            shape = geometry.read_step(gmsh, folder / "2" / (rev + ".step"), rib)
            assert shape["step_sha256"] == meta["step_sha256"]
            shape["native_sha256"] = meta["native_sha256"]
            shape["native_volume_mm3"] = meta["volume_mm3"]
            shape["difference_mm3"] = shape["volume_mm3"] - meta["volume_mm3"]
            assert abs(shape["difference_mm3"]) <= geometry.TOL_MM3
            # m0_geometry 的示例质量估算不属于几何换版记录。
            results[rev] = {k: v for k, v in shape.items() if not k.endswith("_kg")}
    finally:
        gmsh.finalize()
    delta = results["R05"]["volume_mm3"] - results["R04"]["volume_mm3"]
    assert abs(delta - 1056) <= geometry.TOL_MM3
    data = {"gmsh": gmsh.__version__, "delta_mm3": delta, "revisions": results}
    (folder / "geometry.json").write_text(json.dumps(data, indent=2), encoding="utf-8")
    print("PASS", gmsh.__version__, delta, "mm³")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--measure", action="store_true")
    args = parser.parse_args()
    folder = args.output.resolve()
    if not __debug__:
        raise RuntimeError("实测需启用断言。")
    if args.measure:
        if (folder / "geometry.json").exists():
            raise FileExistsError("请保留已有回读记录。")
        measure(folder)
        return
    dist = Path(os.environ["VE_V1_DIST"]).resolve(strict=True)
    kit = Path(os.environ["VE_PERSONAL_KIT"]).resolve(strict=True)
    gmsh = Path(os.environ["VE_V1_GMSH"])
    python = (gmsh / "Scripts/python.exe").resolve(strict=True)
    folder.mkdir()
    for key in ("TEMP", "TMP", "TMPDIR"):
        os.environ[key] = str(folder)
    for phase in range(3):
        run_phase(folder, dist, kit, phase)
        print("PASS", folder / str(phase), flush=True)
    subprocess.run(
        [
            str(python),
            "-B",
            "-X",
            "utf8",
            str(Path(__file__).resolve()),
            "--measure",
            str(folder),
        ],
        cwd=folder,
        check=True,
        timeout=120,
    )


if __name__ == "__main__":
    main()
