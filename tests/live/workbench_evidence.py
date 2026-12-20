"""显式验收本轮本地交付目录，只在独立测试副本内制造错配。"""

import json
import os
import shutil
from importlib import import_module
from pathlib import Path
from typing import Any

import pytest

HTML = "782bfa0faeb0951d4f7a77c2cffea293705240c5041af55906c754b29a703ff2"
MANIFEST = "016f27a9468bdb7d854686f3d0667c78e91c04c61ac55d9bc74048144ba0568b"


@pytest.fixture
def reviewer(monkeypatch: pytest.MonkeyPatch) -> Any:
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "scripts"))
    return import_module("m0_verify_workbench").check_report


@pytest.fixture
def package() -> Path:
    return Path(os.environ["VE_CE_WORKBENCH"]).resolve(strict=True)


def test_readonly_delivery(package: Path, reviewer: Any) -> None:
    assert reviewer(package, HTML, MANIFEST)["display_checks"] == {"R04": 18, "R05": 18}
    with pytest.raises(ValueError, match="文件摘要不符"):
        reviewer(package, "0" * 64, MANIFEST)
    with pytest.raises(ValueError, match="文件摘要不符"):
        reviewer(package, HTML, "0" * 64)


@pytest.mark.parametrize(
    ("name", "key", "value", "reason"),
    [
        ("roundtrip", "runs.1.modes.0.comparison.text", "5778.733", "显示与原表不符"),
        ("roundtrip", "runs.0.run_id", "Rc5fj00ri", "运行错配"),
        ("sampling", "slices.4.groups.0.modes05", [2], "配对发生变化"),
        ("sampling", "vtu_sha256.1", "0" * 64, "场文件不符"),
        ("evidence/negative-R04", "other.run_id", "Rztnykz9i", "交叉反例"),
        ("evidence/recover-R05", "restored_result_sha256", {}, "恢复证据"),
        ("evidence/offline", "syntheticEntry", True, "离线检查"),
        ("evidence/relocate-R05", "zip.copy_unchanged", False, "移位证据"),
        ("evidence/comparison", "r05.nodes", 10650, "文件摘要不符"),
    ],
)
def test_refuse_mixed_evidence(
    tmp_path: Path,
    package: Path,
    reviewer: Any,
    name: str,
    key: str,
    value: Any,
    reason: str,
) -> None:
    work = tmp_path / "copy"
    work.mkdir()
    for item in ("roundtrip.json", "sampling.json", "Workbench.html"):
        shutil.copyfile(package / item, work / item)
    shutil.copytree(package / "evidence", work / "evidence")
    file = work / (name + ".json")
    body = json.loads(file.read_bytes())
    obj = body
    *keys, last = key.split(".")
    for k in keys:
        obj = obj[int(k) if k.isnumeric() else k]
    obj[int(last) if last.isnumeric() else last] = value
    file.write_text(json.dumps(body), encoding="utf-8")
    with pytest.raises(ValueError, match=reason):
        reviewer(work, HTML, MANIFEST)
