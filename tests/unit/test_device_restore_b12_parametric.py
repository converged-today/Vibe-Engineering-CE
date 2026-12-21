"""AC-002/026 · 参数修订和失败草稿分开，工况副本不得更换来源。"""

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


def _design() -> tuple[Row, dict[str, bytes]]:
    state, files = _cases()
    meta: Row = {}
    records = []
    drive = {"name": "width", "unit": "mm", "expression": "5 mm"}
    for i, width in enumerate((4, 5), 1):
        native = json.dumps(
            {
                "format": "solidcraft/91",
                "name": "Test",
                "units": "mm",
                "params": [{"name": "width", "expr": f"{width} mm", "unit": "mm"}],
                "features": [{"type": "box"}],
            }
        ).encode()
        if i == 1:
            original = b"\xef\xbb\xbf" + native
            source = sha256(original).hexdigest()
            files[source] = original
        key = sha256(native).hexdigest()
        step = STEP if width == 5 else STEP.replace(b"sample.step", b"before.step")
        digest = sha256(step).hexdigest()
        files.update({key: native, digest: step})
        meta = {
            "kind": "solidcraft-parametric-v1",
            "name": "Test",
            "rev": f"R0{i}",
            "units": "mm",
            "source_sha256": source,
            "native_sha256": key,
            "step_sha256": digest,
            "solids": 1,
            "volume_mm3": width * 6,
            "size_mm": [width, 2, 3],
            "params": [
                {
                    "name": "width",
                    "expression": f"{width} mm",
                    "unit": "mm",
                    "value": width,
                }
            ],
            "edits": [deepcopy(drive)] if i == 2 else [],
        }
        records.append(
            {
                "native": {"blob_sha256": key},
                "step": {"blob_sha256": digest},
                "time": "2026/12/21 01:31:00",
                "metadata": meta,
            }
        )
    state["parametric"] = {
        "active": source,
        "models": [
            {
                "name": "Test",
                "source": {"blob_sha256": source},
                "records": records,
                "draft": {
                    "edits": [{**drive, "expression": "bad input"}],
                    "redo": [drive],
                },
            }
        ],
    }
    for n in state["nodes"]:
        if "stepMesh" in n:
            n["parametricRevision"] = deepcopy(meta)
            for version in n["stepMesh"]["versions"]:
                version["volume_mm3"] = 30
    return state, files


def test_saved_revision_and_pending_draft_remain_separate(tmp_path: Path) -> None:
    state, files = _design()
    _archive(tmp_path / ARCHIVE, state, files=files)
    _run(tmp_path, *PACK)
    _run(tmp_path, *RESTORE)
    _run(tmp_path, *VERIFY)
    result = _session(tmp_path / DEST, tmp_path / ARCHIVE)
    assert result["parametric"] == state["parametric"]
    assert (
        result["nodes"][1]["parametricRevision"]
        == result["nodes"][-1]["parametricRevision"]
    )
    assert result["nodes"][-1]["parametricRevision"]["rev"] == "R02"
    assert result["paused"] and not result["jobs"]


@pytest.mark.parametrize(
    "fault",
    [
        "active",
        "duplicate",
        "source",
        "unknown",
        "order",
        "hidden",
        "units",
        "native",
        "step",
        "target",
        "drive",
        "redo",
        "draft",
        "value",
        "unit",
        "wrong_model",
        "wrong_volume",
        "wrong_solids",
        "confirm",
        "duplicate_name",
        "copy",
        "size",
        "bool",
        "negative",
        "missing",
    ],
)
def test_reject_bad_revision_or_false_driver(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fault: str
) -> None:
    state, files = _design()
    index = state["parametric"]
    model = index["models"][0]
    old, new = model["records"]
    meta = new["metadata"]
    if fault == "active":
        index["active"] = "e" * 64
    elif fault == "duplicate":
        index["models"].append(deepcopy(model))
    elif fault == "source":
        model["source"] = old["native"]
    elif fault == "unknown":
        model["source"]["blob_sha256"] = "a" * 64
    elif fault == "order":
        model["records"].reverse()
    elif fault == "hidden":
        model["source"]["execute"] = True
    elif fault == "units":
        meta["units"] = "cm"
    elif fault == "native":
        meta["native_sha256"] = old["metadata"]["native_sha256"]
        new["native"] = old["native"]
    elif fault == "step":
        new["step"] = old["step"]
    elif fault == "target":
        meta["step_sha256"] = old["metadata"]["step_sha256"]
        new["step"] = old["step"]
    elif fault == "drive":
        meta["edits"][0]["expression"] = "6 mm"
    elif fault in {"redo", "draft"}:
        model["draft"]["redo" if fault == "redo" else "edits"][0]["confirmed"] = True
    elif fault == "value":
        meta["params"][0]["value"] = 4
    elif fault == "unit":
        meta["params"][0]["unit"] = "in"
    elif fault == "wrong_model":
        meta["source_sha256"] = old["metadata"]["native_sha256"]
    elif fault == "wrong_volume":
        state["nodes"][1]["stepMesh"]["versions"][0]["volume_mm3"] = 24
    elif fault == "wrong_solids":
        meta["solids"] = 2
    elif fault == "confirm":
        meta["confirmed"] = True
    elif fault == "duplicate_name":
        meta["params"] *= 2
    elif fault == "size":
        meta["size_mm"][0] = 0
    elif fault == "bool":
        meta["solids"] = True
    elif fault == "negative":
        meta["volume_mm3"] = -1
    elif fault == "missing":
        del state["parametric"]
    for node in state["nodes"]:
        if "parametricRevision" in node:
            node["parametricRevision"] = deepcopy(meta)
    if fault == "copy":
        del state["nodes"][-1]["parametricRevision"]
    _reject(tmp_path, monkeypatch, state, files)
