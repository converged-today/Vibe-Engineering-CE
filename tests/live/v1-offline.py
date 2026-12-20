"""用已经 check --sha256 --extract --smoke 的本批内部验收包在全新目录复测。"""

import argparse
import json
import os
import socket
import subprocess
import sys
import time
import urllib.request
from hashlib import file_digest
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]


def digest(path: Path) -> str:
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--kit", type=Path, required=True)
    parser.add_argument("--original", type=Path, required=True)
    samples = parser.add_mutually_exclusive_group(required=True)
    samples.add_argument("--transfer", type=Path, help="源端留存的 CAD 传递目录")
    samples.add_argument(
        "--mesh", action="store_true", help="用 v1-step 的备份另建传递包"
    )
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    kit, out = args.kit.resolve(), args.out.resolve()
    original = args.original.resolve()
    bundle = out / "transfer" if args.mesh else args.transfer.resolve()
    out.mkdir()
    base = [str(kit / "runtime/python.exe"), "-I", "-B", "-X", "utf8"]
    restored, receipt = out / "restored", out / "receipt.json"

    def task(
        label: str, command: list[str], *, cwd: Path = kit, expected: int = 0
    ) -> dict[str, Any]:
        result = subprocess.run(
            command,
            check=False,
            cwd=cwd,
            capture_output=True,
            timeout=90,
            encoding="utf-8",
        )
        (out / f"{label}.json").write_text(result.stdout, encoding="utf-8")
        if result.returncode != expected:
            raise RuntimeError(result.stderr or result.stdout)
        record: dict[str, Any] = json.loads(result.stdout)
        return record

    if args.mesh:
        packed = task(
            "pack",
            [
                *base,
                "scripts/device_restore.py",
                "pack",
                "--source",
                str(original),
                "--bundle",
                str(bundle),
            ],
        )
        assert packed["ok"] and packed["source_unchanged"]
    incoming = bundle if args.mesh else kit / "transfer"
    manifest = digest(bundle / "manifest.json")
    assert digest(incoming / "manifest.json") == manifest
    assert digest(original) == digest(incoming / "project.zip")
    # 只核实无停点和无见证时的拒绝。绝不执行 prepare 或任何电源操作。
    refused = task(
        "no-witness",
        [*base, "scripts/physical_power.py", "verify", "--case", str(out / "missing")],
        expected=1,
    )
    assert refused["physical_power_loss_confirmed"] is False
    result = task(
        "receive",
        [
            *base,
            "scripts/device_restore.py",
            "restore",
            "--bundle",
            str(incoming),
            "--manifest-sha256",
            manifest,
            "--workspace",
            str(restored),
            "--receipt",
            str(receipt),
        ],
    )
    assert result["ok"] and not result["physical_verified"]
    assert digest(receipt) == result["receipt_sha256"]
    report = task(
        "source-check",
        [
            sys.executable,
            "-I",
            "-B",
            "-X",
            "utf8",
            "scripts/device_restore.py",
            "verify",
            "--source",
            str(original),
            "--bundle",
            str(bundle),
            "--receipt",
            str(receipt),
            "--receipt-sha256",
            digest(receipt),
        ],
        cwd=ROOT,
    )
    assert report["source_unchanged"] and not report["physical_verified"]
    assert report["physical_status"] in {
        "same_signal_unverified",
        "insufficient_evidence",
    }
    print("PASS · 本机恢复与源端核验", report["physical_status"], flush=True)
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = str(listener.getsockname()[1])
    url = f"http://127.0.0.1:{port}/"
    with (out / "service.log").open("wb") as log:
        server = subprocess.Popen(
            [
                *base,
                "-m",
                "vibe_engineering.api.server",
                "--workspace",
                str(restored),
                "--web-dist",
                "frontend/dist",
                "--personal-kit",
                "personal-v1",
                "--port",
                port,
            ],
            cwd=kit,
            stdout=log,
            stderr=log,
        )
        try:
            for _ in range(120):
                if server.poll() is not None:
                    raise RuntimeError("离线包服务无法启动，请查看 service.log")
                try:
                    with urllib.request.urlopen(url, timeout=1) as page:
                        assert "开源个人版 V1" in page.read().decode()
                    break
                except OSError:
                    time.sleep(0.15)
            else:
                raise TimeoutError(url)
            subprocess.run(
                ["node", str(Path(__file__).with_suffix(".cjs").resolve())],
                check=True,
                timeout=150,
                cwd=ROOT,
                env={
                    **os.environ,
                    "V1_URL": url,
                    "V1_TEST_WORK": str(out),
                    "V1_TEST_MESH": "1" if args.mesh else "0",
                },
            )
        finally:
            server.terminate()
            server.wait(timeout=10)


if __name__ == "__main__":
    main()
