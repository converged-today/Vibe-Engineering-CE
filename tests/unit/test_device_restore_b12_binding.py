"""AC-033/071 · 两条冻结回执由 external-mesh-deck.js 导出并经 parse_model 复验。"""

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
    _run,
    _session,
    _state,
)
from test_device_restore_b11 import _reject
from test_device_restore_b11_external import _RAW, _external

_RAW_MESH = _RAW + b"\n*NSET,NSET=TIP\n4"
_DIGEST = sha256(_RAW_MESH).hexdigest()
_HASHES = {
    "static": (
        "8db0d2c4eb94c6933207179a29b20a12c075a9f571f54e9ee603bb2e7da82685",
        "9bda405d6d9248c0bde71a419ccbd77db180f88526348409827cdaa9ab1041c4",
    ),
    "frequency": (
        "45995c5feac174c6fe1b7e67c3a98fd40145e2cacf7cd84dc17e6f930fdb299b",
        "4a3ac7e169fd7643934c9e3dc1247aa045fd27297dee401929da90e497198c25",
    ),
}


def _binding(analysis: str) -> Row:
    modal = analysis == "frequency"
    source, normalized = _HASHES[analysis]
    return {
        "schema": 1,
        "source_sha256": _DIGEST,
        "unit": "cm",
        "analysis": analysis,
        "elset": "EALL",
        "young_mpa": 200000,
        "poisson": 0.3,
        "fixed": "SURFACE:TOP",
        **(
            {"density_kg_m3": 7850, "modes": 2}
            if modal
            else {"load": "NSET:TIP", "force_n": [-1.5, 0, 1e-7]}
        ),
        "model": {
            "model_id": "model-" + ("a" if modal else "b") * 32,
            "name": f"外部网格-{_DIGEST[:12]}-{analysis}.inp",
            "input_sha256": source,
            "normalized_sha256": normalized,
            "nodes": 4,
            "elements": 1,
            "element_types": ["C3D4"],
            "analysis": analysis,
            "modes": 2 if modal else 0,
            "constrained_dofs": 9,
        },
    }


def _report() -> Row:
    report = _external(_RAW_MESH)
    report["sets"].append({"kind": "NSET", "name": "TIP", "line": 12, "count": 1})
    return report


def test_binding_is_not_a_job_or_a_cad_mapping(tmp_path: Path) -> None:
    state = _state()
    part = state["nodes"][1]
    state.update(externalMesh=_report(), externalBinding=_binding("static"))
    part.update(externalMesh=_report(), externalBinding=_binding("frequency"))
    _archive(tmp_path / ARCHIVE, state, files={_DIGEST: _RAW_MESH})
    assert _run(tmp_path, *PACK)["summary"]["files"][_DIGEST]["references"] == 2
    _run(tmp_path, *RESTORE)
    _run(tmp_path, *VERIFY)
    restored = _session(tmp_path / DEST, tmp_path / ARCHIVE)
    for item, expected in ((restored, state), (restored["nodes"][1], part)):
        assert item["externalBinding"] == expected["externalBinding"]
        assert item["externalMesh"] == expected["externalMesh"]
        assert not item["externalMesh"]["bound"] and not item["externalMesh"]["mapped"]
        assert "stepMesh" not in item
    assert not restored["jobs"] and restored["paused"]


@pytest.mark.parametrize(
    "key,value",
    [
        ("schema", True),
        ("source_sha256", "f" * 64),
        ("unit", "m"),
        ("elset", "OTHER"),
        ("young_mpa", 500000),
        ("poisson", 0.01),
        ("analysis", "frequency"),
        ("fixed", "NSET:SIDE"),
        ("fixed", "NSET:TIP"),
        ("load", "SURFACE:TOP"),
        ("force_n", [-1.5, 0, 0]),
        ("force_n", [0, False, 1]),
        ("confirmed", True),
        ("modes", 2),
        ("model.model_id", "other"),
        ("model.input_sha256", "a" * 64),
        ("model.normalized_sha256", "b" * 64),
        ("model.constrained_dofs", 6),
        ("model.analysis", "frequency"),
        ("model.element_types", ["C3D10"]),
        ("model.nodes", 3),
        ("model.elements", True),
        ("model.grant", True),
        ("model.modes", 1),
        ("model.name", "other"),
        ("model.ticket", "01"),
        ("modal.density_kg_m3", 0),
        ("modal.density_kg_m3", 7800),
        ("modal.modes", 3),
        ("modal.force_n", [1, 0, 0]),
        ("missing", None),
    ],
)
def test_reject_forged_or_detached_binding(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, key: str, value: object
) -> None:
    state = _state()
    state.update(externalMesh=_report(), externalBinding=_binding("static"))
    snap = state["snaps"][0]["data"]
    snap["externalMesh"] = _report()
    bad = deepcopy(state["externalBinding"])
    if key.startswith("modal."):
        bad = _binding("frequency")
        key = key[6:]
    if key.startswith("model."):
        bad["model"][key[6:]] = value
    elif key == "missing":
        del snap["externalMesh"]
    else:
        bad[key] = value
    snap["externalBinding"] = bad
    _reject(tmp_path, monkeypatch, state, {_DIGEST: _RAW_MESH})
