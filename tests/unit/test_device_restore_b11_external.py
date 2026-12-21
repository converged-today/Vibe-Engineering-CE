"""AC-033 · 保留外部网格检查原文，拒绝绑定、引用文件和可执行卡片。"""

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

_RAW = b"""*NODE,NSET=NALL
1,0,0,0
2,1,0,0
3,0,1,0
4,0,0,1
*ELEMENT,TYPE=C3D4,ELSET=EALL
7,1,2,3,4
*NSET,NSET=SIDE,GENERATE
1,3,1
*SURFACE,NAME=TOP,TYPE=ELEMENT
EALL,S1"""


def _external(data: bytes = _RAW) -> Row:
    return {
        "name": "mesh.INP",
        "source": {"blob_sha256": sha256(data).hexdigest()},
        "unit": "cm",
        "points": 4,
        "count": 1,
        "element_type": "C3D4",
        "bad": 0,
        "minDet": 1,
        "minElement": 7,
        "worst": 2**0.5,
        "worstElement": 7,
        "bounds_mm": [0, 0, 0, 10, 10, 10],
        "sets": [
            {"kind": "NSET", "name": "NALL", "line": 1, "count": 4},
            {"kind": "ELSET", "name": "EALL", "line": 6, "count": 1},
            {"kind": "NSET", "name": "SIDE", "line": 8, "count": 3},
            {"kind": "SURFACE", "name": "TOP", "line": 10, "count": 1},
        ],
        "issues": [],
        "errors": 0,
        "bound": False,
        "mapped": False,
    }


def test_independent_units_and_repeated_raw_input(tmp_path: Path) -> None:
    raw = b"\xef\xbb\xbf" + _RAW.replace(b"4,0,0,1", b"4,0,0,1D+00").replace(
        b"\n", b"\r\n"
    )
    digest = sha256(raw).hexdigest()
    state = _state()
    state["externalMesh"] = _external(raw)
    part = state["nodes"][1]
    part["externalMesh"] = _external(raw)
    part["externalMesh"].update(
        name="复核.txt", unit="m", bounds_mm=[0, 0, 0, 1000, 1000, 1000]
    )
    state["snaps"][0]["data"]["externalMesh"] = _external(raw)
    _archive(tmp_path / ARCHIVE, state, files={digest: raw})
    assert _run(tmp_path, *PACK)["summary"]["files"][digest] == {
        "bytes": len(raw),
        "role": "mesh",
        "references": 3,
    }
    _run(tmp_path, *RESTORE)
    _run(tmp_path, *VERIFY)
    restored = _session(tmp_path / DEST, tmp_path / ARCHIVE)
    assert restored["externalMesh"] == state["externalMesh"]
    assert restored["nodes"][1] == part
    assert restored["snaps"][0]["data"]["externalMesh"] == state["externalMesh"]
    assert restored["paused"] and not restored["jobs"]


@pytest.mark.parametrize(
    "change",
    [
        {"mapped": True},
        {"bound": True},
        {"bound": 0},
        {"errors": 1},
        {"bad": 1},
        {"minDet": 2},
        {"minDet": True},
        {"count": True},
        {"bounds_mm": [False, 0, 0, 10, 10, 10]},
        {"worst": 1},
        {"minElement": 1},
        {"worstElement": 1},
        {"unit": "mm"},
        {"points": 3},
        {"element_type": "C3D10"},
        {"sets": []},
        {"name": "../outside.inp"},
        {"name": "x.cmd"},
        {"support": {"ids": [1]}},
        {"source": {"blob_sha256": sha256(_RAW).hexdigest(), "confirmed": True}},
    ],
)
def test_reject_altered_or_bound_report_in_snapshot(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    change: Row,
) -> None:
    state = _state()
    state["externalMesh"] = _external()
    bad = deepcopy(state["externalMesh"])
    bad.update(change)
    state["snaps"][0]["data"]["nodes"][1]["externalMesh"] = bad
    _reject(tmp_path, monkeypatch, state, {sha256(_RAW).hexdigest(): _RAW})


@pytest.mark.parametrize(
    "raw",
    [
        _RAW + b"\n*INCLUDE, INPUT=other.inp",
        _RAW + b"\n*STEP\n*END STEP",
        _RAW + b"\n*NODE",
        _RAW + b"\n*NODE\n4,0,0,1",
        _RAW + b"\n*NSET,NSET=EMPTY",
        _RAW.replace(b"C3D4", b"C3D10"),
        _RAW + b"\n*NSET,NSET=SIDE\n5",
        _RAW.replace(b"1,3,1", b"1,500001,1"),
        _RAW.replace(b"1,3,1", b"1,4,2"),
        _RAW.replace(b"EALL,S1", b"MISSING,S1"),
        _RAW.replace(b"EALL,S1", b"8,S2"),
        _RAW.replace(b"C3D4", b"C3D4,INPUT=mesh.inp"),
        _RAW.replace(b"7,1,2,3,4", b"7,1,2,4,3"),
        _RAW.replace(b"7,1,2,3,4", b"7,1,2,3,9"),
        _RAW.replace(b"7,1,2,3,4", b"7,1,2,3,3"),
        _RAW.replace(b"1,0,0,0", b"1,0,0,1e-500"),
        _RAW + b"\n**\xff",
    ],
)
def test_reject_false_clean_raw(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, raw: bytes
) -> None:
    state = _state()
    state["nodes"][1]["externalMesh"] = _external(raw)
    _reject(tmp_path, monkeypatch, state, {sha256(raw).hexdigest(): raw})
