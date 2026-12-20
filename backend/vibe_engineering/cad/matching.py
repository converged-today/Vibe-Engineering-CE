"""公开端盖两次运行的只读 MAC 对比。所有数值计算在固定参考环境中进行。"""

import json
import os
import re
import subprocess
from hashlib import sha256
from pathlib import Path
from typing import Any

from vibe_engineering.core.errors import Refused

_RUN04 = "Rztnykz9i"
_CHECK = "请核对指定运行的冻结输入、票据、原始结果和六阶场文件。"


def compare(base: Path, review: Path, sha: str, run_id: str) -> dict[str, Any]:
    """只读取显式绑定的 R05。缺少指定材料时不读取旧对比表或其他运行。"""
    if (
        not isinstance(run_id, str)
        or not re.fullmatch(r"R[A-Za-z0-9_-]+", run_id)
        or run_id == _RUN04
        or not isinstance(sha, str)
        or not re.fullmatch(r"[a-fA-F0-9]{64}", sha)
    ):
        raise Refused("INVALID_ARGUMENT", "需指定 R05 的运行号及复核摘要。", _CHECK)
    sha = sha.lower()
    base = base.resolve(strict=True)
    root = base / "Vibe-Engineering-CE"
    python = base / "Vibe-CAE/.venv/Scripts/python.exe"
    backend = base / "tmp/m0next01/ref/backend"
    script = root / "scripts/m3_matching.py"
    r04 = base / f"outputs/Vibe-Engineering-CE/M0-20261219-{_RUN04}/review"
    review = review.absolute()
    if (
        review == r04
        or not review.is_relative_to(base)
        or review.is_relative_to(root / "workspace")
        or review.is_relative_to(base / "Vibe-CAE/workspace")
    ):
        raise Refused("INVALID_ARGUMENT", "请选择提案的独立 R05 复核目录。", _CHECK)
    env = {
        key: value
        for key, value in os.environ.items()
        if not key.upper().startswith(("PYTHON", "CCX_"))
    }
    env.update(
        PYTHONPATH=str(backend),
        PYTHONUTF8="1",
        PYTHONNOUSERSITE="1",
        PYTHONDONTWRITEBYTECODE="1",
    )
    try:
        for path in (
            python,
            script,
            backend,
            r04 / "review.json",
            review / "review.json",
        ):
            if path.resolve(strict=True) != path:
                raise ValueError("不允许重定向路径")
        if sha256((review / "review.json").read_bytes()).hexdigest() != sha:
            raise ValueError("复核摘要不符")
        original = sha256((r04 / "review.json").read_bytes()).hexdigest()
        process = subprocess.run(
            [
                python,
                "-B",
                script,
                "--review",
                review,
                "--sha256",
                sha,
                "--run-id",
                run_id,
            ],
            shell=False,
            cwd=root,
            env=env,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            encoding="utf-8",
            timeout=240,
            check=False,
        )
        if process.returncode:
            raise subprocess.CalledProcessError(
                process.returncode, process.args, stderr=process.stderr
            )
        report = json.loads(process.stdout)
        if not isinstance(report, dict) or not {
            "r04",
            "r05",
            "groups",
            "pairs",
            "mac_matrix",
            "sampling",
            "matching",
        }.issubset(report):
            raise ValueError("对比结果不完整")
        if (
            [row["mode04"] for row in report["pairs"]] != [1, 2, 3, 4, 5, 6]
            or len(report["mac_matrix"]) != 6
            or any(len(row) != 6 for row in report["mac_matrix"])
        ):
            raise ValueError("六阶原序或 MAC 矩阵不完整")
        for rev, folder, run, expected in (
            ("R04", r04, _RUN04, original),
            ("R05", review, run_id, sha),
        ):
            row = report[rev.lower()]
            current = sha256((folder / "review.json").read_bytes()).hexdigest()
            if (
                row["revision"] != rev
                or row["run_id"] != run
                or row["review_sha256"] != current
                or current != expected
            ):
                raise ValueError("运行或复核摘要不匹配")
        return report
    except subprocess.TimeoutExpired as exc:
        raise Refused("CAD_TIMEOUT", "振型对比超时。", _CHECK) from exc
    except (
        OSError,
        RuntimeError,
        ValueError,
        KeyError,
        TypeError,
        subprocess.CalledProcessError,
    ) as exc:
        raise Refused(
            "EVIDENCE_CORRUPT", "无法核实指定的两次运行或振型对比。", _CHECK
        ) from exc
