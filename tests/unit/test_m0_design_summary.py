"""公开端盖 CAD 概览的合成回归。复用对比入口，不重开编辑器。"""

import json
from copy import deepcopy
from hashlib import sha256
from importlib import import_module
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

type Record = dict[str, Any]
type Sample = tuple[ModuleType, Record, Record]


def freeze(geo: Record) -> None:
    raw = json.dumps(geo["native_design"], indent=2) + "\n"
    geo["native_report_sha256"] = sha256(raw.encode()).hexdigest()


@pytest.fixture
def sample(monkeypatch: pytest.MonkeyPatch) -> Sample:
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "scripts"))
    compare = import_module("m0_compare")
    report: Record = {"build": "0.64.0-4eaee762965508a4", "revisions": {}}
    geo: Record = {
        "source": "合成几何",
        "solidcraft_verified": True,
        "native_design": report,
        "material": {"name": "示例铝", **compare.MATERIAL},
        "revisions": {},
    }
    for rev, width in (("R04", 4), ("R05", 5)):
        refs = {
            kind + "_sha256": sha256((rev + kind).encode()).hexdigest()
            for kind in ("step", "native")
        }
        volume = compare.theoretical_volume(width)
        body = {
            "closed": True,
            "units": "mm",
            "faces": 52,
            "feature_count": 13,
            "volume_mm3": volume + 1e-10,
            "bbox": {"min": [-60, -60, 0], "max": [60, 60, 12]},
            "parameter": {
                "name": "ribThickness",
                "expression": f"{width} mm",
                "unit": "mm",
                "value": width,
                "error": None,
            },
        }
        report["revisions"][rev] = {**refs, "before": deepcopy(body), "reopened": body}
        geo["revisions"][rev] = {
            **refs,
            "native": rev + ".native.json",
            "step": rev + ".step",
            "unit": "mm",
            "faces": 52,
            "solids": 1,
            "rib_mm": width,
            "bbox_mm": [-60, -60, -1e-7, 60, 60, 12],
            "volume_mm3": volume,
            "mass_kg": volume * 2700 / 1e9,
            "cylinders_x_y_radius_mm": {
                key: [*xy, 4] for key, xy in compare.HOLES.items()
            },
        }
    freeze(geo)
    step = geo["revisions"]["R05"]
    result: Record = {
        "input": {
            "revision": "R05",
            "rib_mm": 5,
            "source": geo["source"],
            "source_sha256": {"R05.step": step["step_sha256"]},
            "units": "mm-N-MPa",
            "material": compare.MATERIAL.copy(),
            "volume_mm3": step["volume_mm3"],
            "design_mass_kg": step["mass_kg"],
            "loads": [],
            "constraints": [],
            "request": "modal",
            "ccx": "ccx",
            "mesh": {
                "holes": {key: {"node_count": 6} for key in compare.HOLES},
                "nodes": 100,
                "elements": 20,
                "element_type": "C3D10",
                "corner_volume_mm3": 68100,
                "quality": {},
            },
        },
        "run_id": "R5",
        "job_id": "J1",
        "ticket_id": "Q1",
        "review_sha256": "f" * 64,
        "sha256": {},
        "metrics": {"mass": {"value": 0.000184}},
        "fields": [{"dat_hz": str(i)} for i in range(1, 7)],
        "solver_version": "2.24",
        "warnings": [],
    }
    return compare, geo, result


def test_summary_uses_reopened_body_not_step_or_mesh(sample: Sample) -> None:
    compare, geo, result = sample
    data = compare.summary(geo, result)
    native = geo["native_design"]["revisions"]["R05"]
    body = native["reopened"]
    assert data["design"] == {
        "native_sha256": native["native_sha256"],
        "step_sha256": native["step_sha256"],
        "parameter": "ribThickness",
        "rib_mm": 5,
        "faces": 52,
        "feature_count": 13,
        "bbox": body["bbox"],
        "units": "mm",
        "build": geo["native_design"]["build"],
        "volume_mm3": body["volume_mm3"],
    }
    assert data["design"]["volume_mm3"] != data["volume_mm3"]
    assert data["design_mass_kg"] != data["mesh_mass_kg"]


@pytest.mark.parametrize(
    "fault",
    [
        "digest",
        "frozen_step",
        "native_file",
        "wrong_revision",
        "changed_after_reopen",
        "parameter",
        "volume",
        "mass",
        "density",
        "bbox",
        "faces",
        "units",
    ],
)
def test_refuse_inconsistent_sources_even_when_report_is_rehashed(
    sample: Sample, fault: str
) -> None:
    compare, geo, result = sample
    native = geo["native_design"]["revisions"]
    record = result["input"]
    step = geo["revisions"]["R05"]
    body = native["R05"]["reopened"]
    if fault == "digest":
        geo["native_design"]["elapsed_seconds"] = 1.0
    elif fault == "frozen_step":
        record["source_sha256"]["R05.step"] = native["R04"]["step_sha256"]
    elif fault == "native_file":
        step["native"] = "R04.native.json"
    elif fault == "wrong_revision":
        body.update(native["R04"]["reopened"])
    elif fault == "changed_after_reopen":
        native["R05"]["before"]["closed"] = False
    elif fault == "parameter":
        body["parameter"]["expression"] = "4 mm"
    elif fault == "volume":
        body["volume_mm3"] += 1
        step["volume_mm3"] = record["volume_mm3"] = body["volume_mm3"]
    elif fault == "mass":
        step["mass_kg"] = record["design_mass_kg"] = 0.184
    elif fault == "density":
        geo["material"]["rho_kg_m3"] = 270
    elif fault == "bbox":
        body["bbox"]["min"][2] = -1
    elif fault == "faces":
        body["faces"] = 51
    elif fault == "units":
        body["units"] = "m"
    if fault != "changed_after_reopen":
        native["R05"]["before"] = deepcopy(body)
    if fault != "digest":
        freeze(geo)
    with pytest.raises(ValueError):
        compare.summary(geo, result)
