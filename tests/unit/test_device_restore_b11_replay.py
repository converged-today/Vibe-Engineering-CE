"""AC-024 · 三步重放只保留完成记录，不持久化候选和确认。"""

from importlib import import_module

import pytest
from test_device_restore import SCRIPT, Row
from vibe_engineering.workspace.portable import Invalid

_MESH = "ed963ce6323043797631531e5c2144ce4f2c86b7a2734c5a843c8c75cfc96b34"
_SOURCE = "42cfb42a32a697c3670f7cc21d01a57e040455130b14f7262b9651d91db2bbf8"
_NEXT = "dffc06923a347d0f9d273f90c47a9630e967fa16f327debf77cbfeff22929b7c"
_FINAL = "5907413ba2fceae3ac5759ced7f80ef0316b3a28a1c145e4cfe04ac53fec9a7f"


def _nodes() -> dict[str, Row]:
    steps = []
    items = [
        ("H01", _SOURCE, _SOURCE, [8, 9], [8, 9]),
        ("H03", _SOURCE, _NEXT, [4], [4, 5]),
        ("H02", _NEXT, _FINAL, [8], [8, 9]),
    ]
    for i, (hole, before, after, a, b) in enumerate(items, 1):
        steps.append(
            {
                "index": i,
                "operation": "split_bore",
                "target": hole,
                "z_mm": 3,
                "status": "satisfied" if i == 1 else "done",
                "input_sha256": before,
                "output_sha256": after,
                "before_faces": a,
                "after_faces": b,
            }
        )
    return {
        "a": {
            "type": "part",
            "stepMesh": {
                "source": {"blob_sha256": _SOURCE},
                "versions": [{"mesh_id": _MESH, "topology": {}}, {"mesh_id": "a" * 64}],
                "selected": 1,
            },
        },
        "b": {
            "type": "part",
            "stepMesh": {"source": {"blob_sha256": _FINAL}},
            "coverReplay": {
                "source_id": "a",
                "input_sha256": _SOURCE,
                "mesh_id": _MESH,
                "kernel": "Gmsh 4.15.2 / OpenCASCADE",
                "steps": steps,
                "step_sha256": _FINAL,
            },
        },
    }


def test_revision_uses_recorded_source_version(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.syspath_prepend(str(SCRIPT.parent))
    nodes = _nodes()
    assert import_module("device_restore_cover").replay_source(nodes["b"], nodes) == "a"


@pytest.mark.parametrize(
    "fault",
    [
        "self",
        "missing",
        "other_mesh",
        "other_source",
        "target",
        "kernel",
        "unlinked",
        "partial",
        "failed",
        "paused",
        "missing_hole",
        "duplicate",
        "index",
        "candidate",
        "confirmed",
        "face",
        "count",
        "range",
        "z",
        "operation",
        "same",
        "repeat",
        "changed",
        "reused",
    ],
)
def test_invalid_or_unfinished_replay(
    monkeypatch: pytest.MonkeyPatch, fault: str
) -> None:
    monkeypatch.syspath_prepend(str(SCRIPT.parent))
    check = import_module("device_restore_cover").replay_source
    nodes = _nodes()
    node = nodes["b"]
    report = node["coverReplay"]
    one, two, three = report["steps"]
    if fault in {"self", "missing"}:
        report["source_id"] = "b" if fault == "self" else "missing"
    elif fault == "other_mesh":
        report["mesh_id"] = "b" * 64
    elif fault == "other_source":
        nodes["a"]["stepMesh"]["source"]["blob_sha256"] = "c" * 64
    elif fault == "target":
        node["stepMesh"]["source"]["blob_sha256"] = "d" * 64
    elif fault == "kernel":
        report["kernel"] = "other"
    elif fault == "unlinked":
        three["input_sha256"] = _SOURCE
    elif fault == "partial":
        report["steps"].pop()
    elif fault in {"failed", "paused"}:
        two["status"] = fault
    elif fault in {"missing_hole", "duplicate"}:
        two["target"] = "H04" if fault == "missing_hole" else "H02"
    elif fault == "index":
        two["index"] = 1
    elif fault == "candidate":
        three["candidates"] = ["H06"]
    elif fault == "confirmed":
        report["confirmed"] = True
    elif fault == "face":
        one["after_faces"] = [8, 10]
    elif fault == "count":
        two["after_faces"] = [4, 4]
    elif fault == "range":
        two["before_faces"] = [9999]
    elif fault == "z":
        two["z_mm"] = 4
    elif fault == "operation":
        two["operation"] = "other"
    elif fault in {"same", "repeat"}:
        last = _NEXT if fault == "same" else _SOURCE
        three["output_sha256"] = report["step_sha256"] = last
        node["stepMesh"]["source"]["blob_sha256"] = last
    elif fault == "changed":
        one["output_sha256"] = two["input_sha256"] = "1" * 64
    elif fault == "reused":
        node["meshCaseOf"] = "a"
    with pytest.raises(Invalid):
        check(node, nodes)
