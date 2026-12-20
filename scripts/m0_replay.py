"""重放 M0 端盖实机链，止于待人工复核，不签署、不提交、不发送模型请求。"""

import argparse
import json
import os
import subprocess
import sys
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path
from time import perf_counter
from typing import Any

from m0_check_mesh import CASES

SCRIPTS = Path(__file__).resolve().parent
ROOT = SCRIPTS.parent
BASE = ROOT.parent


def replay(args: argparse.Namespace) -> None:
    out = args.out.resolve()
    if out.is_relative_to((ROOT / "workspace").resolve()):
        raise ValueError("拒绝向默认工作区写入样件")
    reference = args.backend.resolve(strict=True)
    env = dict(os.environ)
    env.update(
        PYTHONUTF8="1",
        PYTHONDONTWRITEBYTECODE="1",
        CCX_EXECUTABLE=str(args.ccx.resolve(strict=True)),
    )
    env.pop("PYTHONPATH", None)
    out.mkdir()
    native = out / "native"
    mesh = out / "mesh"
    review = out / "review"
    start = perf_counter()
    events: list[dict[str, Any]] = []
    report: dict[str, Any] = {
        "started_utc": datetime.now(UTC).isoformat(),
        "revision": args.revision,
        "events": events,
        "state": "incomplete",
    }

    def run(
        exe: Path | str,
        tool: str,
        *params: str | Path,
        expected: int = 0,
        ref: bool = False,
    ) -> str:
        before = perf_counter()
        program = SCRIPTS / tool
        result = subprocess.run(
            [exe, program, *params],
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            check=False,
            timeout=240,
            cwd=ROOT,
            env=env | {"PYTHONPATH": str(reference)} if ref else env,
        )
        events.append(
            {
                "tool": tool,
                "args": [str(p) for p in params],
                "script_sha256": sha256(program.read_bytes()).hexdigest(),
                "code": result.returncode,
                "expected": expected,
                "elapsed_seconds": round(perf_counter() - before, 3),
                "stdout": result.stdout.strip(),
                "stderr": result.stderr.strip(),
            }
        )
        if result.returncode != expected:
            raise RuntimeError(
                f"{tool} 退出 {result.returncode}，详见 {out / 'replay.json'}"
            )
        print(tool, result.stdout[:115].strip(), flush=True)
        return result.stdout

    try:
        run(
            "node",
            "m0_solidcraft.mjs",
            "--editor",
            args.editor.resolve(strict=True),
            "--out",
            native,
        )
        run(
            args.gmsh,
            "m0_native_check.py",
            "--native",
            native,
            "--out",
            native / "geometry.json",
        )
        for revision in ("R04", "R05"):
            for case in CASES:
                rejected = case in ("symmetric", "missing-h04", "split-missing-h04")
                run(
                    args.gmsh,
                    "m0_mesh.py",
                    "--step",
                    native / (revision + ".step"),
                    "--case",
                    case,
                    "--out",
                    mesh / revision / case,
                    expected=2 if rejected else 0,
                )
        checks = json.loads(
            run(sys.executable, "m0_check_mesh.py", "--native", native, "--mesh", mesh)
        )
        if checks["ok"] is not True:
            raise ValueError("支承或来源链未通过联检")
        summary = json.loads(
            run(
                args.python,
                "m0_modal.py",
                "prepare",
                "--revision",
                args.revision,
                "--geometry",
                native / "geometry.json",
                "--step",
                native / f"{args.revision}.step",
                "--mesh",
                mesh / args.revision / "nominal/mesh.json",
                "--out",
                review,
                ref=True,
            )
        )
        if (
            summary["state"] != "pending_review"
            or summary["sha256"]
            != sha256((review / "review.json").read_bytes()).hexdigest()
        ):
            raise ValueError("预检记录与复核包不一致")
        run(
            args.python,
            "m0_view.py",
            "--review",
            review,
            "--sha256",
            summary["sha256"],
            "--out",
            out / "mesh.html",
            ref=True,
        )
        report.update(
            state=summary["state"], review_sha256=summary["sha256"], checks=checks
        )
    finally:
        report["elapsed_seconds"] = round(perf_counter() - start, 3)
        with (out / "replay.json").open("x", encoding="utf-8") as f:
            json.dump(report, f, indent=2, ensure_ascii=False, allow_nan=False)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--revision", choices=("R04", "R05"), default="R04")
    parser.add_argument(
        "--backend", required=True, type=Path, help="固定基线 1ebfc93 的 backend 目录"
    )
    parser.add_argument(
        "--editor",
        type=Path,
        default=BASE / "outputs/Vibe-Engineering-开源个人版V1文档/SolidCraft",
    )
    parser.add_argument(
        "--gmsh",
        type=Path,
        default=BASE / "Vibe-CAE/build/gmsh-local/Scripts/python.exe",
    )
    parser.add_argument(
        "--python", type=Path, default=BASE / "Vibe-CAE/.venv/Scripts/python.exe"
    )
    parser.add_argument(
        "--ccx", type=Path, default=BASE / ".local/CalculiX/2.24/ccx.exe"
    )
    args = parser.parse_args()
    try:
        replay(args)
    except (ValueError, OSError, RuntimeError, subprocess.SubprocessError) as exc:
        parser.exit(1, f"重放中断，{exc}\n")


if __name__ == "__main__":
    main()
