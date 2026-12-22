"""AC-002/026 · 端盖设计、驱动草稿和网格来源必须一致。"""

from copy import deepcopy
from hashlib import sha256
from importlib import import_module
from pathlib import Path

import pytest
from sample_inputs import sample_file
from test_device_restore import SCRIPT, Row
from vibe_engineering.workspace.portable import Invalid

_SOURCE = "78c23af60eb371e5fedc1af54e87915d61d9b86b5f89644ee9d005d5017ef429"
_DRIVE = {
    "name": "ribThickness",
    "expression": "5 mm",
    "unit": "mm",
    "source_sha256": _SOURCE,
}


def _revision(rev: str, rib: int, volume: float, native: str, step: str) -> Row:
    return {
        "metadata": {
            "kind": "solidcraft-cover-v1",
            "name": "A 前端盖",
            "rev": rev,
            "rib": rib,
            "units": "mm",
            "size_mm": [120, 120, 12],
            "solids": 1,
            "volume_mm3": volume,
            "build": "0.64.0-4eaee762965508a4",
            "native_sha256": native,
            "source_sha256": _SOURCE,
            "step_sha256": step,
        },
        "native": {"blob_sha256": native},
        "step": {"blob_sha256": step},
        "time": "2026/12/21 01:03:50",
    }


def _system() -> Row:
    old = _revision(
        "R04",
        4,
        66955.32210688101,
        _SOURCE,
        "fee62ccb2a84cd143eaf54515682b0da2bac02edb36b434b6445f312a194ebe9",
    )
    new = _revision(
        "R05",
        5,
        68011.32210688101,
        "d8b890cf430ec0296f7e1c5a4450580d92e2ef5629485fce84b1e23126428340",
        "14d1fcdc13a462ad19a24eb3f6b04b3d4e6d9ec35d4b7384a25868ffb5072804",
    )
    return {
        "nativeCover": {"records": [old, new], "draft": None},
        "nodes": [
            {
                "type": "part",
                "stepMesh": {
                    "source": deepcopy(r["step"]),
                    "versions": [
                        {
                            "source_unit": "mm",
                            "solids": 1,
                            "volume_mm3": r["metadata"]["volume_mm3"],
                        }
                    ],
                },
                "nativeRevision": deepcopy(r["metadata"]),
            }
            for r in (old, new)
        ],
    }


def test_native_draft_and_published_revisions(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.syspath_prepend(str(SCRIPT.parent))
    inspect = import_module("device_restore_cover").inspect_cover
    path = Path("frontend/src/v1/native-revision-A.json")
    source = sample_file(SCRIPT.parents[1] / path).read_bytes().replace(b"\r\n", b"\n")
    assert sha256(source).hexdigest() == _SOURCE
    state = _system()
    roles: dict[int, str] = {}
    inspect(state, roles)
    assert sorted(roles.values()) == ["document", "document", "step", "step"]
    state["nodes"].pop()
    state["nativeCover"]["records"].pop()
    state["nativeCover"]["draft"] = _DRIVE
    roles.clear()
    inspect(state, roles)
    assert sorted(roles.values()) == ["document", "step"]


@pytest.mark.parametrize(
    "fault",
    [
        "order",
        "missing",
        "foreign",
        "drive",
        "draft",
        "step",
        "native",
        "expression",
        "source",
        "units",
        "rib",
        "volume_mm3",
        "build",
        "time",
        "hidden",
        "node",
        "metadata",
        "type",
        "confirmed",
        "mesh_volume",
        "mesh_unit",
    ],
)
def test_reject_mismatched_native_metadata(
    monkeypatch: pytest.MonkeyPatch, fault: str
) -> None:
    monkeypatch.syspath_prepend(str(SCRIPT.parent))
    inspect = import_module("device_restore_cover").inspect_cover
    state = _system()
    cover = state["nativeCover"]
    old, new = cover["records"]
    node = state["nodes"][-1]
    if fault == "order":
        cover["records"].reverse()
    elif fault == "missing":
        del state["nativeCover"]
    elif fault == "foreign":
        new["metadata"]["step_sha256"] = new["step"]["blob_sha256"] = "e" * 64
    elif fault == "draft":
        cover["draft"] = _DRIVE
    elif fault == "drive":
        state["nodes"].pop()
        cover["records"].pop()
        cover["draft"] = {**_DRIVE, "expression": "7 mm"}
    elif fault in ("step", "native"):
        new[fault] = old[fault]
    elif fault == "source":
        new["metadata"]["source_sha256"] = new["metadata"]["native_sha256"]
    elif fault == "time":
        new["time"] = {"x": 1}
    elif fault == "hidden":
        new["step"]["authorized"] = True
    elif fault == "node":
        node["stepMesh"]["source"] = old["step"]
    elif fault == "mesh_volume":
        node["stepMesh"]["versions"][0]["volume_mm3"] = old["metadata"]["volume_mm3"]
    elif fault == "mesh_unit":
        node["stepMesh"]["versions"][0]["source_unit"] = "m"
    elif fault == "metadata":
        node["nativeRevision"] = old["metadata"]
    elif fault == "type":
        node["type"] = "analysis"
    elif fault == "confirmed":
        node["nativeRevision"]["confirmed"] = True
    else:
        new["metadata"][fault] = 0
        node["nativeRevision"] = new["metadata"]
    with pytest.raises(Invalid):
        inspect(state, {})
