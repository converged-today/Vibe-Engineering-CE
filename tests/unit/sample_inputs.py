"""AC-074。仅对干净源码包明确剔除的测试原件标出缺件，完整仓缺件仍是错误。"""

import json
from hashlib import sha256
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
REGISTER = "scripts/release-samples.json"
REGISTER_SHA = "4b2d318bb94a178208a53a94db9abeec51525226145beeb2d523957758c0c903"


def sample_file(path: Path) -> Path:
    manifest = ROOT / "SOURCE-MANIFEST.json"
    if path.exists() or (ROOT / ".git").exists() or not manifest.is_file():
        return path
    key = path.relative_to(ROOT).as_posix()
    data = (ROOT / REGISTER).read_bytes()
    if sha256(data).hexdigest() != REGISTER_SHA:
        raise ValueError("公开包样件登记摘要不符")
    report = json.loads(manifest.read_bytes())
    rows = json.loads(data)
    released = {row["file"]: row["sha256"] for row in report["files"]}
    omitted = report["omitted_from"]
    samples = {row["file"]: row["sha256"] for row in rows["samples"]}
    if (
        report["schema"] != 1
        or released.get(REGISTER) != REGISTER_SHA
        or len(samples) != report["removed_samples"]
        or released.keys() & samples.keys()
        or set(omitted) != set(samples) | {r["file"] for r in rows["assets"]}
        or not samples.items() <= omitted.items()
        or any((ROOT / item).exists() for item in samples)
    ):
        raise ValueError("公开包剔除清单与原件范围不符")
    if key in samples:
        pytest.skip(f"公开源码包不附待核权原件 {key}")
    return path
