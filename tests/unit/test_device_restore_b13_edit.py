"""AC-024 · 合成记录只测逐步偏移凭据，不执行几何内核或求解器。"""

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


def _offsets() -> tuple[Row, dict[str, bytes]]:
    state, raw = _cases()
    source = state["nodes"][1]["stepMesh"]
    version = source["versions"][0]
    version["volume_mm3"] = 1
    original = source["source"]["blob_sha256"]
    mesh = version["mesh"]["blob_sha256"]
    topo = version["topology"]["blob_sha256"]
    output = STEP.replace(b"sample.step", b"moved.step")
    final = sha256(output).hexdigest()
    target = state["nodes"][-1]
    del target["meshCaseOf"]
    target["stepMesh"] = deepcopy(source)
    target["stepMesh"]["source"]["blob_sha256"] = final
    derived = target["stepMesh"]["versions"][0]
    del derived["support"]
    derived.update(
        volume_mm3=1.5,
        mesh_id=sha256(
            json.dumps(["step-v3", "4.15.2", final, 0.0, 1, 5]).encode()
        ).hexdigest(),
    )
    before = {"solids": 1, "bounds_mm": [0, 0, -1, 1, 1, 1], "volume_mm3": 1}
    mid = {"solids": 1, "bounds_mm": [0, -1, -1, 1, 1, 1], "volume_mm3": 2}
    after = {"solids": 1, "bounds_mm": [0, -0.5, -1, 1, 1, 1], "volume_mm3": 1.5}
    operations = []
    for i, (start, end, offset, y, input_sha, output_sha) in enumerate(
        [
            (before, mid, 1, 0, original, "b" * 64),
            (mid, after, -0.5, -1, "b" * 64, final),
        ],
        1,
    ):
        operations.append(
            {
                "operation": "offset",
                "index": i,
                "face_id": 10,
                "offset_mm": offset,
                "selection": {
                    "body": 1,
                    "normal": [0, -1, 0],
                    "center_mm": [1 / 3, y, 0],
                    "area_mm2": 1,
                },
                "input_sha256": input_sha,
                "output_sha256": output_sha,
                "before": deepcopy(start),
                "after": deepcopy(end),
                "status": "done",
                "message": "已回读闭合实体并核对移动后的平面。",
            }
        )
    target["stepEdit"] = {
        "source_id": "block",
        "source_unit": "mm",
        "kernel": "Gmsh 4.15.2 / OpenCASCADE",
        "mesh_id": version["mesh_id"],
        "mesh_sha256": mesh,
        "topology_sha256": topo,
        "input_sha256": original,
        "step_sha256": final,
        "status": "completed",
        "before": before,
        "after": after,
        "steps": operations,
    }
    return state, {original: STEP, mesh: raw[mesh], topo: raw[topo], final: output}


def test_saved_offsets_keep_plane_and_original(tmp_path: Path) -> None:
    state, files = _offsets()
    _archive(tmp_path / ARCHIVE, state, files=files)
    _run(tmp_path, *PACK)
    _run(tmp_path, *RESTORE)
    _run(tmp_path, *VERIFY)
    recovered = _session(tmp_path / DEST, tmp_path / ARCHIVE)
    assert recovered["nodes"][1] == state["nodes"][1]
    assert recovered["nodes"][-1] == state["nodes"][-1]
    assert recovered["paused"] and not recovered["jobs"]


@pytest.mark.parametrize(
    "path,value",
    [
        ("source_id", "alternate"),
        ("mesh_id", "a" * 64),
        ("mesh_sha256", "a" * 64),
        ("topology_sha256", "b" * 64),
        ("step_sha256", "c" * 64),
        ("source_unit", "m"),
        ("step_base64", "hidden"),
        ("status", "blocked"),
        ("confirmed", True),
        ("steps.0.message", "ok"),
        ("steps.1.status", "paused"),
        ("steps.0.index", 2),
        ("steps.1.input_sha256", "e" * 64),
        ("steps.0.offset_mm", 0),
        ("steps.1.offset_mm", 0.5),
        ("steps.0.offset_mm", 1.1),
        ("steps.0.face_id", 20),
        ("steps.0.face_id", 120001),
        ("steps.0.selection.normal", [0, 1, 0]),
        ("steps.1.selection.center_mm", [1 / 3, 0, 0]),
        ("steps.1.selection.area_mm2", 2),
        ("steps.1.selection.body", 2),
        ("steps.1.before.volume_mm3", 10),
        ("steps.0.selection.confirmed", True),
        ("steps.1.after.solids", 2),
        ("steps.1.selection.review_sha256", "d" * 64),
    ],
)
def test_reject_altered_plane_or_auth(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, path: str, value: object
) -> None:
    state, files = _offsets()
    node = state["nodes"][-1]
    fields = path.split(".")
    target = node["stepEdit"]
    for key in fields[:-1]:
        target = target[int(key)] if key.isdigit() else target[key]
    target[fields[-1]] = value
    _reject(tmp_path, monkeypatch, state, files)
