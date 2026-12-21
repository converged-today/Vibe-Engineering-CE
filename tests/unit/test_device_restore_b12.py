"""AC-025/071 · 多体支承按当前版本核查，允许选集与工况独立保存。"""

from copy import deepcopy
from hashlib import sha256
from pathlib import Path

import pytest
from test_device_restore import (
    ARCHIVE,
    DEST,
    PACK,
    RESTORE,
    VERIFY,
    Row,
    _archive,
    _b5_contact,
    _b5_mapping,
    _b5_mesh,
    _b5_support,
    _run,
    _session,
)
from test_device_restore_b11 import _cases, _reject


def _assembly(order: int, contact: bool = False) -> tuple[Row, dict[str, bytes]]:
    state, files = _cases()
    state["nodes"].pop()
    del state["cadLedger"], state["vt"]["parts"]["alternate"]
    step = state["nodes"][1]["stepMesh"]
    source = step["source"]["blob_sha256"]
    mesh, nodes, cells = _b5_mesh(2, order, "")
    key = sha256(mesh).hexdigest()
    mapping = _b5_mapping(key, 2, "")
    topo = sha256(mapping).hexdigest()
    import json

    ident = sha256(
        json.dumps(["step-v3", "4.15.2", source, 0.0, order, 5]).encode()
    ).hexdigest()
    version = step["versions"][0]
    version.update(
        mesh_id=ident,
        solids=2,
        nodes=nodes,
        elements=cells,
        element_type="C3D4" if order == 1 else "C3D10",
        mesh={"blob_sha256": key},
        topology={"blob_sha256": topo},
        support=_b5_support(ident, 2, ""),
    )
    version["settings"]["order"] = order
    version["support"]["ids"] = [10, 50]
    if contact:
        version["contact"] = _b5_contact(ident, key, topo, source, "")
        version["support"]["ids"] = []
    return state, {source: files[source], key: mesh, topo: mapping}


@pytest.mark.parametrize("order,contact", [(1, False), (2, False), (1, True)])
def test_multibody_selection_and_empty_applied_support(
    tmp_path: Path, order: int, contact: bool
) -> None:
    state, files = _assembly(order, contact)
    step = state["nodes"][1]["stepMesh"]
    snapshot = deepcopy(step)
    snapshot["versions"][0]["support"]["ids"] = [] if contact else [50]
    state["snaps"][0]["data"]["nodes"][1]["stepMesh"] = snapshot
    _archive(tmp_path / ARCHIVE, state, files=files)
    _run(tmp_path, *PACK)
    _run(tmp_path, *RESTORE)
    _run(tmp_path, *VERIFY)
    restored = _session(tmp_path / DEST, tmp_path / ARCHIVE)
    assert restored["nodes"][1]["stepMesh"] == step
    assert restored["snaps"][0]["data"]["nodes"][1]["stepMesh"] == snapshot
    assert restored["paused"] and not restored["jobs"]


@pytest.mark.parametrize(
    "fault",
    [
        "ids",
        "sets",
        "wrong_version",
        "overlap",
        "contact",
        "confirmed",
        "pair",
        "review",
    ],
)
def test_reject_instance_confirmation_or_wrong_coverage(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fault: str
) -> None:
    state, files = _assembly(1, fault == "contact")
    support = state["nodes"][1]["stepMesh"]["versions"][0]["support"]
    if fault == "ids":
        support["ids"] = [10, 10]
    elif fault == "sets":
        support["sets"][0]["ids"] = [99999]
    elif fault == "overlap":
        support["ids"] = [10, 82]
    elif fault == "wrong_version":
        support["mesh_id"] = "a" * 64
    elif fault == "contact":
        support["ids"] = [10]
    elif fault == "confirmed":
        support["confirmed"] = True
    elif fault == "pair":
        support["pairs"] = [
            {"source_body": 1, "target_body": 2, "transform_sha256": "a" * 64}
        ]
    else:
        support["review_sha256"] = "f" * 64
    _reject(tmp_path, monkeypatch, state, files)
