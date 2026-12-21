"""AC-024 · 通用 STEP 重放的输入、单位、实体和中间摘要必须连续。"""

import json
from copy import deepcopy
from hashlib import sha256
from pathlib import Path

import pytest
from test_device_restore import (
    ARCHIVE,
    DEST,
    PACK,
    RESTORE,
    STEP,
    VERIFY,
    Row,
    _archive,
    _run,
    _session,
)
from test_device_restore_b11 import _cases, _reject
from test_device_restore_b12 import _assembly


def _history() -> tuple[Row, dict[str, bytes]]:
    state, blobs = _cases()
    source = state["nodes"][1]["stepMesh"]
    record = source["versions"][0]
    record["volume_mm3"] = 6
    keep = {
        ref["blob_sha256"]
        for ref in [source["source"], record["mesh"], record["topology"]]
    }
    files = {k: blobs[k] for k in keep}
    target = state["nodes"][-1]
    del target["meshCaseOf"]
    prepared, more = _assembly(2)
    step = prepared["nodes"][1]["stepMesh"]
    files.update(more)
    final = STEP.replace(b"sample.step", b"output.step")
    digest = sha256(final).hexdigest()
    files[digest] = final
    step["source"] = {"blob_sha256": digest}
    version = step["versions"][0]
    del version["support"]
    version.update(
        volume_mm3=12,
        mesh_id=sha256(
            json.dumps(["step-v3", "4.15.2", digest, 0.0, 2, 5]).encode()
        ).hexdigest(),
    )
    target["stepMesh"] = step
    start = {"solids": 1, "volume_mm3": 6, "bounds_mm": [0, 0, 0, 1, 2, 3]}
    scaled = {"solids": 1, "volume_mm3": 12, "bounds_mm": [0, 0, 0, 2, 2, 3]}
    moved = {**scaled, "bounds_mm": [10, 0, 0, 12, 2, 3]}
    rotated = {**scaled, "bounds_mm": [-2, 10, 0, 0, 12, 3]}
    end = {**rotated, "solids": 2}
    operations: list[tuple[Row, Row]] = [
        ({"operation": "scale", "factors": [2, 1, 1]}, scaled),
        (
            {
                "operation": "translate",
                "axis": "X",
                "value": 1,
                "unit": "cm",
                "value_mm": 10,
            },
            moved,
        ),
        ({"operation": "rotate", "axis": "Z", "angle_deg": 90}, rotated),
        (
            {
                "operation": "split",
                "axis": "Y",
                "value": 11,
                "unit": "mm",
                "value_mm": 11,
            },
            end,
        ),
    ]
    before = start
    current = source["source"]["blob_sha256"]
    steps = []
    for index, (op, after) in enumerate(operations, 1):
        output = str(index) * 64 if index < 4 else digest
        steps.append(
            {
                **op,
                "index": index,
                "message": "已重放并回读闭合实体。",
                "status": "done",
                "before": deepcopy(before),
                "after": deepcopy(after),
                "input_sha256": current,
                "output_sha256": output,
            }
        )
        current = output
        before = after
    target["stepReplay"] = {
        "source_id": "block",
        "mesh_id": record["mesh_id"],
        "input_sha256": source["source"]["blob_sha256"],
        "kernel": "Gmsh 4.15.2 / OpenCASCADE",
        "source_unit": "mm",
        "status": "completed",
        "before": start,
        "after": end,
        "steps": steps,
        "step_sha256": digest,
    }
    return state, files


def test_derived_geometry_keeps_history_and_source(tmp_path: Path) -> None:
    state, files = _history()
    _archive(tmp_path / ARCHIVE, state, files=files)
    _run(tmp_path, *PACK)
    _run(tmp_path, *RESTORE)
    _run(tmp_path, *VERIFY)
    restored = _session(tmp_path / DEST, tmp_path / ARCHIVE)
    assert restored["nodes"][-1] == state["nodes"][-1]
    assert restored["nodes"][1] == state["nodes"][1]
    assert restored["paused"] and not restored["jobs"]


@pytest.mark.parametrize(
    "fault",
    [
        "origin",
        "self",
        "kernel",
        "source_unit",
        "status",
        "step_sha256",
        "input_sha256",
        "mesh_id",
        "step_base64",
        "confirmed",
        "intermediate",
        "paused",
        "empty",
        "length",
        "index",
        "bounds",
        "solids",
        "axes",
        "degrees",
        "factors",
        "unit",
        "unit_mm",
        "plane",
        "volume",
        "before",
        "step_auth",
        "duplicate",
        "identity",
        "operation",
        "source_volume",
        "target_volume",
    ],
)
def test_reject_invalid_replay(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fault: str
) -> None:
    state, files = _history()
    node = state["nodes"][-1]
    report = node["stepReplay"]
    steps = report["steps"]
    if fault in {"origin", "self"}:
        report["source_id"] = "missing" if fault == "origin" else "alternate"
    elif fault == "intermediate":
        steps[1]["input_sha256"] = "c" * 64
    elif fault == "paused":
        steps[-1]["status"] = "paused"
    elif fault == "empty":
        report["steps"] = []
    elif fault == "length":
        report["steps"] *= 3
    elif fault == "index":
        steps[0]["index"] = True
    elif fault == "bounds":
        report["before"]["bounds_mm"][0] = 1
    elif fault == "solids":
        steps[-1]["after"]["solids"] = report["after"]["solids"] = 1
    elif fault == "axes":
        steps[1]["axis"] = "W"
    elif fault == "degrees":
        steps[2]["angle_deg"] = 361
    elif fault == "factors":
        steps[0]["factors"] = [1, 1, 1]
    elif fault == "unit":
        steps[1]["unit"] = "mm"
    elif fault == "unit_mm":
        steps[1]["value_mm"] = 30
    elif fault == "plane":
        steps[-1].update(value=20, value_mm=20)
    elif fault == "volume":
        steps[1]["after"]["volume_mm3"] = 3
    elif fault == "before":
        steps[2]["before"]["bounds_mm"][0] = 8
    elif fault == "step_auth":
        steps[0]["confirmed"] = True
    elif fault == "duplicate":
        node["coverReplay"] = deepcopy(report)
    elif fault == "identity":
        node["meshCaseOf"] = "block"
    elif fault == "operation":
        steps[1]["operation"] = "copy"
    elif fault == "source_volume":
        state["nodes"][1]["stepMesh"]["versions"][0]["volume_mm3"] = 7
    elif fault == "target_volume":
        node["stepMesh"]["versions"][0]["volume_mm3"] = 5
    else:
        report[fault] = "b" * 64
    _reject(tmp_path, monkeypatch, state, files)
