"""M0 §3 第 2 项的合成回归。只验证记录与文件的关联，实机回读另验。"""

import importlib.util
import json
from copy import deepcopy
from hashlib import sha256
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any
from unittest.mock import Mock

import pytest

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"
VOLUMES = {4: 66955.322106881, 5: 68011.322106881}
type Record = dict[str, Any]


@pytest.fixture
def checker(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    monkeypatch.syspath_prepend(str(SCRIPTS))
    spec = importlib.util.spec_from_file_location(
        "native", SCRIPTS / "m0_native_check.py"
    )
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    # 读数只取决于合成文件的内容。调换文件后即使同步换了摘要，读数也会改变。
    def read_step(engine: object, path: Path, width: int) -> Record:
        data = path.read_bytes()
        return {
            "step_sha256": sha256(data).hexdigest(),
            "volume_mm3": VOLUMES[int(data)],
        }

    loader = SimpleNamespace(import_module=Mock(return_value=Mock(__version__="test")))
    monkeypatch.setattr(module, "importlib", loader)
    monkeypatch.setattr(module, "read_step", read_step)
    return module


def write_json(path: Path, data: Record) -> str:
    raw = json.dumps(data).encode()
    path.write_bytes(raw)
    return sha256(raw).hexdigest()


@pytest.fixture
def sample(tmp_path: Path) -> Record:
    revisions: Record = {}
    for name, width in (("R04", 4), ("R05", 5)):
        features: list[Record] = [
            {"type": kind, "suppressed": False}
            for kind in ("cylinder", "box", "pattern", "move", "cylinder")
        ]
        features[0]["radius"] = 60
        features[1]["width"] = "ribThickness"
        features.extend(
            {"type": "cylinder", "name": f"H{i:02}", "suppressed": False}
            for i in range(1, 9)
        )
        doc = {
            "name": name,
            "format": "solidcraft/91",
            "units": "mm",
            "params": [
                {
                    "name": "ribThickness",
                    "expr": f"{width} mm",
                    "unit": "mm",
                    "model": False,
                }
            ],
            "features": features,
        }
        measured = {
            "units": "mm",
            "closed": True,
            "feature_count": 13,
            "volume_mm3": VOLUMES[width],
            "parameter": {
                "name": "ribThickness",
                "value": width,
                "unit": "mm",
                "error": None,
            },
        }
        step = str(width).encode()
        (tmp_path / f"{name}.step").write_bytes(step)
        revisions[name] = {
            "before": measured,
            "reopened": deepcopy(measured),
            "native_sha256": write_json(tmp_path / f"{name}.native.json", doc),
            "step_sha256": sha256(step).hexdigest(),
            "step_bytes": len(step),
        }
    return {
        "build": "0.64.0-4eaee762965508a4",
        "generator_sha256": sha256(
            (SCRIPTS / "m0_solidcraft.mjs").read_bytes()
        ).hexdigest(),
        "revisions": revisions,
    }


def test_both_revisions_preserve_sources(
    tmp_path: Path, checker: ModuleType, sample: Record
) -> None:
    digest = write_json(tmp_path / "native.json", sample)
    result = checker.verify(tmp_path)
    assert result["native_report_sha256"] == digest
    for name, revision in sample["revisions"].items():
        measured = result["revisions"][name]
        assert measured["native_sha256"] == revision["native_sha256"]
        assert measured["step_sha256"] == revision["step_sha256"]
        assert measured["volume_mm3"] == revision["before"]["volume_mm3"]


@pytest.mark.parametrize(
    ("section", "key", "value", "reason"),
    [
        (None, "generator_sha256", "0" * 64, "生成程序"),
        (None, "build", "unknown", "验证版本"),
        (None, "revisions", {}, "两版记录"),
        ("R04", "native_sha256", "0" * 64, "原生件摘要"),
        ("R04", "step_sha256", "0" * 64, "STEP 摘要"),
        ("R04", "step_bytes", 2, "STEP 长度"),
    ],
)
def test_file_metadata_must_match(
    tmp_path: Path,
    checker: ModuleType,
    sample: Record,
    section: str | None,
    key: str,
    value: object,
    reason: str,
) -> None:
    record = sample if section is None else sample["revisions"][section]
    record[key] = value
    write_json(tmp_path / "native.json", sample)
    with pytest.raises(ValueError, match=reason):
        checker.verify(tmp_path)


@pytest.mark.parametrize(
    ("index", "field", "value", "reason"),
    [
        (1, "width", "5 mm", "参数绑定"),
        (1, "suppressed", True, "特征历史"),
        (-1, "name", "H07", "特征历史"),
        (0, "radius", 61, "两版存在未约定"),
    ],
)
def test_rehashed_feature_changes_are_rejected(
    tmp_path: Path,
    checker: ModuleType,
    sample: Record,
    index: int,
    field: str,
    value: object,
    reason: str,
) -> None:
    path = tmp_path / "R05.native.json"
    doc = json.loads(path.read_bytes())
    doc["features"][index][field] = value
    sample["revisions"]["R05"]["native_sha256"] = write_json(path, doc)
    write_json(tmp_path / "native.json", sample)
    with pytest.raises(ValueError, match=reason):
        checker.verify(tmp_path)


@pytest.mark.parametrize(
    "change", [{"closed": False}, {"volume_mm3": VOLUMES[4]}, {"units": "m"}]
)
def test_reopen_must_match_saved_measurements(
    tmp_path: Path, checker: ModuleType, sample: Record, change: Record
) -> None:
    sample["revisions"]["R05"]["reopened"].update(change)
    write_json(tmp_path / "native.json", sample)
    with pytest.raises(ValueError, match="重开"):
        checker.verify(tmp_path)


@pytest.mark.parametrize("change", [{"value": 5}, {"unit": "cm"}, {"error": "invalid"}])
def test_consistent_but_invalid_parameter_is_rejected(
    tmp_path: Path, checker: ModuleType, sample: Record, change: Record
) -> None:
    for stage in ("before", "reopened"):
        sample["revisions"]["R04"][stage]["parameter"].update(change)
    write_json(tmp_path / "native.json", sample)
    with pytest.raises(ValueError, match="原生参数"):
        checker.verify(tmp_path)


@pytest.mark.parametrize("mixed", ["native", "step"])
def test_cannot_reuse_r04_as_r05_even_with_matching_digest(
    tmp_path: Path, checker: ModuleType, sample: Record, mixed: str
) -> None:
    suffix = "native.json" if mixed == "native" else "step"
    payload = (tmp_path / f"R04.{suffix}").read_bytes()
    (tmp_path / f"R05.{suffix}").write_bytes(payload)
    sample["revisions"]["R05"][mixed + "_sha256"] = sha256(payload).hexdigest()
    write_json(tmp_path / "native.json", sample)
    reason = "原生件参数" if mixed == "native" else "跨内核体积"
    with pytest.raises(ValueError, match=reason):
        checker.verify(tmp_path)
