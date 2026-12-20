"""公开样件的离线对照，禁止混运行或输出到已有目录。"""

from importlib import import_module
from pathlib import Path
from types import ModuleType
from typing import Any
from unittest.mock import Mock

import pytest


@pytest.fixture
def exporter(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "scripts"))
    return import_module("m3_export")


@pytest.mark.parametrize(
    "key",
    [
        "run_id",
        "review_sha256",
        "nodes",
        "ticket_id",
        "frequencies_hz",
        "simulated",
        "step_sha256",
        "inp_sha256",
        "vtu_sha256",
        "native_sha256",
    ],
)
def test_mixed_data_stops_export(exporter: ModuleType, key: str) -> None:
    report: dict[str, Any] = {}
    proof: dict[str, Any] = {}
    for rev in ("R04", "R05"):
        shared = {
            "revision": rev,
            "run_id": "R-" + rev,
            "job_id": "J1",
            "ticket_id": "Q1",
            "review_sha256": "d" * 64,
            "frequencies_hz": [100, 200, 300, 400, 500, 600],
            "design_mass_kg": 0.18,
            "mesh_mass_kg": 0.1802,
            "nodes": 10,
            "elements": 1,
        }
        report[rev.lower()] = {
            **shared,
            "source_sha256": {rev + ".step": "a" * 64, rev + ".inp": "b" * 64},
            "result_sha256": {"results/model.vtu": "c" * 64},
            "design": {"native_sha256": "e" * 64},
        }
        proof[rev.lower()] = {
            **shared,
            "step_sha256": "a" * 64,
            "inp_sha256": "b" * 64,
            "vtu_sha256": "c" * 64,
            "native_sha256": "e" * 64,
            "simulated": True,
        }
    exporter._check_pair(report, proof)
    proof["r05"][key] = False if key == "simulated" else "other"
    with pytest.raises(ValueError):
        exporter._check_pair(report, proof)


def test_export_refuses_replacement(
    exporter: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    accept = Mock(side_effect=AssertionError("不应回读"))
    monkeypatch.setattr(exporter, "accept", accept)
    target = tmp_path / "known"
    target.mkdir()
    keep = target / "report.json"
    keep.write_bytes(b"known")
    for out in (target, tmp_path / "proposal" / "new"):
        (tmp_path / "proposal").mkdir(exist_ok=True)
        with pytest.raises(ValueError, match="新目录"):
            exporter.export(tmp_path / "proposal", "R-test", tmp_path / "dist", out)
    assert keep.read_bytes() == b"known"
    accept.assert_not_called()
