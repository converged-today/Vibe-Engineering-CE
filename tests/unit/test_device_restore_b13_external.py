"""AC-033/071 · 对照浏览器的三种双材料输入及 CE 归一化摘要，不联网、不运行求解器。"""

from hashlib import sha256
from importlib import import_module
from pathlib import Path

import pytest
from sample_inputs import sample_file
from test_device_restore import (
    ARCHIVE,
    DEST,
    PACK,
    RESTORE,
    SCRIPT,
    VERIFY,
    Row,
    _archive,
    _run,
    _session,
    _state,
)
from test_device_restore_b11 import _reject
from test_device_restore_b11_external import _RAW
from vibe_engineering.workspace.portable import Invalid

# 以 LF 检出样件，prepareExternal 每个模型分别生成 10 kN 静力和 3 阶模态。
_DIGESTS = {
    "": (
        (
            "af2aa69552bbfe36d1a9e9c1bfcec8670fdcef116a75a10cedfbc3aeeab374e9",
            "ab211d1a0f7aa85ac77b6e20671b62068347132462b42e7c826c0855c61742e1",
        ),
        (
            "891a5677af24e066c54aa38b26bd6cafb1a4f000da7913356bba534d3f97f6fa",
            "842a0bf2bc2500469d45ed27209aa78563ed8cd66ed2b6f0e268fe1a86bfb20f",
        ),
    ),
    "-mixed": (
        (
            "5f9c6a334e196026217ff25791a6c5c63c626ac5325e578faa333951bf37a8d8",
            "06594130eee57133eb3db89d954d4997ba806c546d7701219170b75754b19934",
        ),
        (
            "423ff6e8c0e6a40855da7c3191a20b5b4f29414094153c280d3b84a9b51c0770",
            "a35235c0c4f3abe38befb7c57119f10d2f77a317c8d7f388d0504840596a5718",
        ),
    ),
    "-c3d10": (
        (
            "d3d5e32f6eaf7e6aa81833ebff0d7e363d0ff6da22b81b34b72f6cd84c9cc803",
            "1fed815b6dc4b7c7db8a966164d687af9080303e62c3d37b4fa287239c79eb6a",
        ),
        (
            "6776ce494c1fbb9f88f7726ffbca311dd4043a3eb8ff7188cef730c28aed1613",
            "aa3a22dcc6d6fa3ac6dafa1e8257cad969e470c6555e5dffb85ac4737d0d0225",
        ),
    ),
}


def _example(
    suffix: str, modal: bool, monkeypatch: pytest.MonkeyPatch
) -> tuple[Row, dict[str, bytes]]:
    monkeypatch.syspath_prepend(str(SCRIPT.parent))
    name = "external-dual" + suffix + ".inp"
    raw = (
        sample_file(SCRIPT.parents[1] / "examples/personal-v1" / name)
        .read_bytes()
        .replace(b"\r\n", b"\n")
    )
    digest = sha256(raw).hexdigest()
    info, _, _ = import_module("device_restore_external")._read(raw, 1)
    info.update(name=name, source={"blob_sha256": digest}, unit="mm", worstElement=1)
    family = {"": ["C3D8"], "-mixed": ["C3D10", "C3D4", "C3D8"], "-c3d10": ["C3D10"]}[
        suffix
    ]
    assert info["element_types"] == family and info["element_type"] == (
        family[0] if len(family) == 1 else "MIXED"
    )
    assert info["minElement"] == (61 if suffix == "-mixed" else 1)
    assert info["minDet"] == pytest.approx(1000 if suffix == "-c3d10" else 125)
    state = _state()
    state["externalMesh"] = info
    analysis = "frequency" if modal else "static"
    source, normalized = _DIGESTS[suffix][int(modal)]
    materials = [
        {"elset": "LEFT", "young_mpa": 200000, "poisson": 0},
        {"elset": "RIGHT", "young_mpa": 100000, "poisson": 0},
    ]
    if modal:
        materials[0]["density_kg_m3"] = 8000
        materials[1]["density_kg_m3"] = 2700
    state["externalBinding"] = {
        "schema": 2,
        "source_sha256": digest,
        "analysis": analysis,
        "unit": "mm",
        "fixed": "NSET:FIXED",
        "materials": materials,
        **(
            {"modes": 3} if modal else {"load": "SURFACE:TIP", "force_n": [10000, 0, 0]}
        ),
        "model": {
            "model_id": "model-" + "2" * 32,
            "name": f"外部网格-{digest[:12]}-{analysis}.inp",
            "input_sha256": source,
            "normalized_sha256": normalized,
            "nodes": info["points"],
            "elements": info["count"],
            "element_types": family,
            "analysis": analysis,
            "modes": 3 if modal else 0,
            "constrained_dofs": {"": 12, "-mixed": 51, "-c3d10": 27}[suffix],
        },
    }
    return state, {digest: raw}


@pytest.mark.parametrize("suffix", list(_DIGESTS))
def test_preserve_static_and_modal_materials(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, suffix: str
) -> None:
    state, files = _example(suffix, False, monkeypatch)
    snap, _ = _example(suffix, True, monkeypatch)
    snap["snaps"] = []
    state["snaps"][0]["data"] = snap
    _archive(tmp_path / ARCHIVE, state, files=files)
    _run(tmp_path, *PACK)
    _run(tmp_path, *RESTORE)
    _run(tmp_path, *VERIFY)
    recovered = _session(tmp_path / DEST, tmp_path / ARCHIVE)
    assert recovered["externalBinding"] == state["externalBinding"]
    assert recovered["snaps"][0]["data"]["externalBinding"] == snap["externalBinding"]
    assert recovered["paused"] and not recovered["jobs"]


@pytest.mark.parametrize(
    "fault",
    [
        "legacy",
        "family",
        "repeat",
        "omit",
        "order",
        "density",
        "old_property",
        "load",
        "source",
        "auth",
        "mixed_keys",
        "confirm",
        "unknown",
        "model_types",
        "wrong_dofs",
        "missing_density",
    ],
)
def test_reject_stale_materials(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fault: str
) -> None:
    state, files = _example(
        "-mixed", fault in ("density", "missing_density"), monkeypatch
    )
    binding = state["externalBinding"]
    rows = binding["materials"]
    if fault == "legacy":
        binding["schema"] = 1
    elif fault == "family":
        state["externalMesh"]["element_type"] = "C3D4"
    elif fault == "repeat":
        rows[1]["elset"] = "LEFT"
    elif fault == "omit":
        rows.pop()
    elif fault == "order":
        rows.reverse()
    elif fault == "density":
        rows[0]["density_kg_m3"] = 7600
    elif fault == "old_property":
        binding["young_mpa"] = 200000
    elif fault == "load":
        binding["load"] = "NSET:END"
    elif fault == "source":
        binding["source_sha256"] = "d" * 64
    elif fault == "auth":
        binding["confirmed"] = True
    elif fault == "mixed_keys":
        rows[0]["density_kg_m3"] = 8000
    elif fault == "confirm":
        rows[1]["confirmed"] = True
    elif fault == "unknown":
        rows[0]["elset"] = "OTHER"
    elif fault == "model_types":
        binding["model"]["element_types"].reverse()
    elif fault == "wrong_dofs":
        binding["model"]["constrained_dofs"] = 30
    elif fault == "missing_density":
        del rows[1]["density_kg_m3"]
    _reject(tmp_path, monkeypatch, state, files)


_TET = b"""*NODE
1,0,0,0
2,2,0,0
3,0,2,0
4,0,0,2
5,1,0,0
6,1,1,0
7,0,1,0
8,0,0,1
9,1,0,1
10,0,1,1
*ELEMENT,TYPE=C3D10,ELSET=SOLID
1,1,2,3,4,
** continued
5,6,7,8,9,10
*SURFACE,NAME=END
SOLID,S1"""


def test_continued_quadratic_cell(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.syspath_prepend(str(SCRIPT.parent))
    read = import_module("device_restore_external")._read
    summary, _, mesh = read(_TET, 1)
    assert mesh.cells[1] == list(range(1, 11))
    assert summary["minDet"] == 8


@pytest.mark.parametrize(
    "data",
    [
        _TET.replace(b",4,\n", b",4\n"),
        _TET.replace(b"5,1,0,0", b"5,1.2,0,0"),
        _TET.replace(b"SOLID,S1", b"SOLID,S5"),
        _TET.replace(b"C3D10", b"C3D6"),
        _TET + b"\n*ELEMENT,TYPE=C3D4\n2,1,2,3,4",
        _TET + b"\n*ELEMENT,TYPE=C3D4\n2,1,5,3,4",
        _TET + b"\n*NODE\n11,1,0,0\n*ELEMENT,TYPE=C3D10\n2,1,2,3,4,11,6,7,8,9,10",
    ],
)
def test_reject_bad_quadratic_edges(
    monkeypatch: pytest.MonkeyPatch, data: bytes
) -> None:
    monkeypatch.syspath_prepend(str(SCRIPT.parent))
    with pytest.raises(Invalid):
        import_module("device_restore_external")._read(data, 1)


_BRICK = b"""*NODE
1,0,0,0
2,3,0,0
3,2,2,0
4,0,2,0
5,0,0,2
6,3,0,2
7,2,2,2
8,0,2,2
*ELEMENT,TYPE=C3D8,ELSET=BODY
1,1,2,3,4,5,6,7,8
*SURFACE,NAME=TOP
BODY,S2
*SURFACE,NAME=SIDE
1,S6"""


def test_trapezoidal_face_and_sixth_side(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.syspath_prepend(str(SCRIPT.parent))
    report, _, mesh = import_module("device_restore_external")._read(_BRICK, 1)
    binding = import_module("device_restore_binding")
    boundary, _ = binding._topology(mesh)
    assert report["minDet"] == pytest.approx(1)
    # 底宽 3、顶宽 2、高 2 的梯形。一致面力权重之和为 5，不可用等分代替。
    top = binding._region(mesh, "SURFACE:TOP", boundary)
    assert top == pytest.approx({5: 4 / 3, 6: 4 / 3, 7: 7 / 6, 8: 7 / 6})
    assert binding._region(mesh, "SURFACE:SIDE", boundary) == pytest.approx(
        {4: 1, 1: 1, 5: 1, 8: 1}
    )


@pytest.mark.parametrize(
    "data",
    [
        _BRICK.replace(b"7,2,2,2", b"7,-1,2,2"),
        _BRICK.replace(b"1,S6", b"1,S7"),
        _BRICK.replace(b"7,2,2,2", b"7,0,2,2"),
    ],
)
def test_reject_inverted_or_collapsed_brick(
    monkeypatch: pytest.MonkeyPatch, data: bytes
) -> None:
    monkeypatch.syspath_prepend(str(SCRIPT.parent))
    with pytest.raises(Invalid):
        import_module("device_restore_external")._read(data, 1)


@pytest.mark.parametrize(
    "data",
    [
        _RAW + b"\n*ELEMENT,TYPE=C3D4\n99,2,3,1,4",
        _BRICK + b"\n*ELEMENT,TYPE=C3D8\n99,2,3,4,1,6,7,8,5",
        _TET + b"\n*ELEMENT,TYPE=C3D10\n99,2,3,1,4,6,7,5,9,10,8",
        _TET + b"\n*ELEMENT,TYPE=C3D4\n99,2,3,1,4",
        _RAW
        + b"\n*NODE\n5,0.5,0,0\n6,0.5,0.5,0\n7,0,0.5,0\n8,0,0,0.5\n9,0.5,0,0.5\n10,0,0.5,0.5"
        b"\n*ELEMENT,TYPE=C3D10\n99,2,3,1,4,6,7,5,9,10,8",
    ],
    ids=["C3D4", "C3D8", "C3D10", "C3D10-C3D4", "C3D4-C3D10"],
)
def test_reject_repeated_corner_connectivity(
    monkeypatch: pytest.MonkeyPatch, data: bytes
) -> None:
    monkeypatch.syspath_prepend(str(SCRIPT.parent))
    with pytest.raises(Invalid, match="角点连接重复"):
        import_module("device_restore_external")._read(data, 1)


def test_adjacent_cells_may_share_one_face(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.syspath_prepend(str(SCRIPT.parent))
    raw = _RAW + b"\n*NODE\n5,0,0,-1\n*ELEMENT,TYPE=C3D4\n99,1,3,2,5"
    summary, _, _ = import_module("device_restore_external")._read(raw, 1)
    assert summary["count"] == 2
