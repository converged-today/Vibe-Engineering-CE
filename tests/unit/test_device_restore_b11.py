"""AC-025/032/071 · 复用不共用工况，换版时不迁移支承确认。"""

import json
from copy import deepcopy
from hashlib import sha256
from importlib import import_module
from pathlib import Path
from zipfile import ZipFile

import pytest
from test_device_restore import (
    ARCHIVE,
    DEST,
    PACK,
    RESTORE,
    SCRIPT,
    STEP,
    VERIFY,
    Row,
    _archive,
    _b5_mapping,
    _b5_mesh,
    _b5_support,
    _run,
    _session,
    _state,
)
from vibe_engineering.workspace.portable import Invalid


def _cases() -> tuple[Row, dict[str, bytes]]:
    state = _state()
    source = sha256(STEP).hexdigest()
    files = {source: STEP}
    versions: list[Row] = []
    for order in (1, 2):
        mesh, nodes, cells = _b5_mesh(1, order, "")
        digest = sha256(mesh).hexdigest()
        raw = _b5_mapping(digest, 1, "")
        topo = sha256(raw).hexdigest()
        files.update({digest: mesh, topo: raw})
        key = ["step-v3", "4.15.2", source, 0.0, order, 5]
        ident = sha256(json.dumps(key).encode()).hexdigest()
        versions.append(
            {
                "element_type": "C3D4" if order == 1 else "C3D10",
                "nodes": nodes,
                "elements": cells,
                "solids": 1,
                "settings": {"order": order, "fineness": 5, "size_mm": 0},
                "mesh_id": ident,
                "source_unit": "mm",
                "gmsh_version": "4.15.2",
                "mesh": {"blob_sha256": digest},
                "topology": {"blob_sha256": topo},
                "support": _b5_support(ident, 1, ""),
            }
        )
    first, second = versions
    node = state["nodes"][1]
    node["stepMesh"] = {
        "source": {"blob_sha256": source},
        "versions": [first],
        "selected": 0,
    }
    shared = deepcopy(first)
    shared["support"]["ids"] = [20]
    record = {"id": "case-design", "rev": "V1"}
    state["nodes"].append(
        {
            "id": "alternate",
            "name": "第二工况",
            "type": "part",
            "parent": "engine",
            "rev": "V1",
            "vtSnap": "case-design",
            "meshCaseOf": "block",
            "stepMesh": {
                "source": {"blob_sha256": source},
                "versions": [shared, second],
                "selected": 1,
            },
        }
    )
    state["cadLedger"] = {"alternate": [record]}
    state["vt"]["parts"]["alternate"] = {
        "active": "V1",
        "view": "V1",
        "adopted": "V1",
        "entries": {
            "V1": {
                "key": "V1",
                "base": "V1",
                "trial": "",
                "records": [record],
                "cad": {"vtSnap": "case-design"},
                "focus": {},
                "states": {},
                "cache": {},
            }
        },
    }
    return state, files


def _reject(
    tmp: Path, mp: pytest.MonkeyPatch, state: Row, files: dict[str, bytes]
) -> None:
    path = tmp / ARCHIVE
    _archive(path, state, files=files)
    mp.syspath_prepend(str(SCRIPT.parent))
    inspect = import_module("device_restore_state").inspect_state
    with ZipFile(path) as archive, pytest.raises(Invalid):
        inspect(json.loads(archive.read("state.json")), archive)


def test_shared_mesh_versions_keep_distinct_support(tmp_path: Path) -> None:
    state, files = _cases()
    _archive(tmp_path / ARCHIVE, state, files=files)
    summary = _run(tmp_path, *PACK)["summary"]["files"]
    original = state["nodes"][1]["stepMesh"]
    base = original["versions"][0]
    for field in (original["source"], base["mesh"], base["topology"]):
        assert summary[field["blob_sha256"]]["references"] == 2
    _run(tmp_path, *RESTORE)
    _run(tmp_path, *VERIFY)
    restored = _session(tmp_path / DEST, tmp_path / ARCHIVE)
    assert restored["nodes"][1]["stepMesh"] == original
    assert restored["nodes"][-1]["meshCaseOf"] == "block"
    assert restored["nodes"][-1]["stepMesh"] == state["nodes"][-1]["stepMesh"]
    assert not restored["jobs"] and restored["paused"]


@pytest.mark.parametrize(
    "fault",
    [
        "self",
        "cycle",
        "unknown",
        "nonpart",
        "unrelated",
        "wrong_source",
        "wrong_mesh",
        "wrong_quality",
        "wrong_size",
        "old_support",
        "mapping_confirmed",
        "support_confirmed",
        "selection_confirmed",
        "candidate",
    ],
)
def test_reject_stale_case_or_confirmation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fault: str
) -> None:
    active, files = _cases()
    snapshot = deepcopy(active)
    snapshot["snaps"] = []
    active["snaps"][0]["data"] = snapshot
    a, b = snapshot["nodes"][1], snapshot["nodes"][-1]
    step = b["stepMesh"]
    old, latest = step["versions"]
    if fault in ("self", "unknown", "nonpart"):
        b["meshCaseOf"] = {
            "self": "alternate",
            "unknown": "missing",
            "nonpart": "modal",
        }[fault]
    elif fault == "cycle":
        a["meshCaseOf"] = "alternate"
    elif fault == "unrelated":
        step.update(versions=[latest], selected=0)
    elif fault == "wrong_source":
        step["source"]["blob_sha256"] = old["topology"]["blob_sha256"]
    elif fault == "wrong_mesh":
        old["topology"] = latest["topology"]
    elif fault == "wrong_quality":
        old["min_quality"] = 0.65
    elif fault == "wrong_size":
        old["size_mm"] = 7
    elif fault == "old_support":
        latest["support"] = old["support"]
    elif fault == "mapping_confirmed":
        latest["mapping"] = {"confirmed": True, "mesh_id": old["mesh_id"]}
    elif fault == "support_confirmed":
        latest["support"]["confirmed"] = True
    elif fault == "selection_confirmed":
        latest["support"]["sets"][0]["confirmed"] = True
    elif fault == "candidate":
        latest["support"]["candidate_sha256"] = "c" * 64
    _reject(tmp_path, monkeypatch, active, files)
