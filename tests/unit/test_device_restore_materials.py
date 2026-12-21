"""B9 已应用静力工况的逐体材料、温度与重力。仅核对，不运行求解器。"""

import json
from copy import deepcopy
from importlib import import_module
from pathlib import Path
from zipfile import ZipFile

import pytest
from test_device_restore import (
    ARCHIVE,
    BUNDLE,
    DEST,
    PACK,
    RESTORE,
    SCRIPT,
    VERIFY,
    Row,
    _run,
    _session,
)
from test_device_restore_mechanics import _mesh_version, _write
from vibe_engineering.solver import statics
from vibe_engineering.workspace.portable import Invalid


def _materials(*, single: bool = False) -> tuple[Row, dict[str, bytes]]:
    # 相隔 5 mm 的独立块体。每体六面，编号 1、7 为固定端，对面 2、8 为加载端。
    version, files = _mesh_version(1 if single else 2, False, gap_mm=5)
    candidate = statics.inspect_mesh(
        version["mesh_id"],
        files[version["mesh"]["blob_sha256"]],
        files[version["topology"]["blob_sha256"]],
    )
    constant = {
        "body": 1,
        "name": "钢",
        "source": "自定义",
        "young_mpa": 200000,
        "poisson": 0.3,
        "density_kg_m3": 7800,
    }
    curve = {
        "body": 1 if single else 2,
        "name": "温度曲线",
        "source": "自定义",
        "curve": [
            {
                "temperature_c": 0,
                "young_mpa": 120000,
                "poisson": 0.2,
                "density_kg_m3": 3000,
            },
            {
                "temperature_c": 100,
                "young_mpa": 80000,
                "poisson": 0.3,
                "density_kg_m3": 2000,
            },
        ],
    }
    version["statics"] = {
        "mesh_id": version["mesh_id"],
        "candidate_sha256": candidate.candidate_sha256,
        "materials": [curve] if single else [curve, constant],
        "temperature_c": 50,
        "gravity": {"acceleration_m_s2": -10, "direction": [0, 3, 4]},
        "support_faces": [1] if single else [1, 7],
        "loads": [
            {
                "kind": "force",
                "faces": [2] if single else [2, 8],
                "force_n": [2000, 0, 0],
            }
        ],
    }
    return version, files


@pytest.mark.parametrize("case", ["single", "twins", "gravity_only", "no_density"])
def test_restore_materials_and_distinct_snapshot(tmp_path: Path, case: str) -> None:
    version, files = _materials(single=case == "single")
    snapshot = deepcopy(version)
    previous = snapshot["statics"]
    previous["materials"].reverse()
    previous["temperature_c"] = 25
    previous["gravity"]["direction"] = [-2, 0, 0]
    current = version["statics"]
    if case == "single":
        # 同一网格的旧快照不能因当前版本新增了逐体材料而被升级。
        del previous["materials"], previous["temperature_c"], previous["gravity"]
        previous.update(young_mpa=210000, poisson=0.3)
    if case == "gravity_only":
        current["loads"] = []
        material = current["materials"][0]
        del current["temperature_c"], material["curve"]
        material.update(young_mpa=110000, poisson=0.2, density_kg_m3=2700)
    if case == "no_density":
        del current["gravity"], current["materials"][1]["density_kg_m3"]
        for point in current["materials"][0]["curve"]:
            del point["density_kg_m3"]
    record = _write(tmp_path / ARCHIVE, version, files, snapshot)
    for command in (PACK, RESTORE, VERIFY):
        _run(tmp_path, *command)
    state = _session(tmp_path / DEST, tmp_path / ARCHIVE)
    assert state["nodes"][1]["stepMesh"] == record
    assert state["snaps"][0]["data"]["nodes"][1]["stepMesh"] == {
        **record,
        "versions": [snapshot],
    }
    assert not state["jobs"] and state["paused"] and state["mode"] == "只读"


def test_pack_rejects_nested_material_authority(tmp_path: Path) -> None:
    version, files = _materials()
    version["statics"]["materials"][0]["curve"][0]["confirmed"] = True
    _write(tmp_path / ARCHIVE, version, files)
    _run(tmp_path, *PACK, ok=False)
    assert not (tmp_path / BUNDLE).exists()


@pytest.mark.parametrize(
    "fault",
    [
        "legacy",
        "missing_body",
        "duplicate_body",
        "unknown_body",
        "bool_body",
        "unfixed_body",
        "missing_name",
        "blank_source",
        "mixed_formats",
        "mixed_curve",
        "null_gravity",
        "null_density",
        "no_density",
        "partial_density",
        "no_curve_density",
        "zero_density",
        "missing_temperature",
        "unused_temperature",
        "outside_temperature",
        "single_point",
        "unordered",
        "duplicate_temperature",
        "bad_modulus",
        "bad_poisson",
        "zero_direction",
        "short_direction",
        "zero_acceleration",
        "no_load",
        "confirmed",
        "curve_confirmed",
        "gravity_confirmed",
        "resolved",
        "stale_candidate",
    ],
)
def test_restore_rejects_invalid_material_snapshot(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fault: str
) -> None:
    version, files = _materials()
    changed = deepcopy(version)
    s = changed["statics"]
    variable, constant = s["materials"]
    points = variable["curve"]
    if fault == "legacy":
        del s["materials"], s["temperature_c"], s["gravity"]
        s.update(young_mpa=200000, poisson=0.3)
    elif fault == "missing_body":
        s["materials"].pop()
    elif fault == "duplicate_body":
        constant["body"] = 2
    elif fault == "unknown_body":
        variable["body"] = 3
    elif fault == "bool_body":
        constant["body"] = True
    elif fault == "unfixed_body":
        s["support_faces"] = [1, 3]
    elif fault == "missing_name":
        del constant["name"]
    elif fault == "blank_source":
        variable["source"] = " "
    elif fault == "mixed_formats":
        s.update(young_mpa=200000, poisson=0.3)
    elif fault == "mixed_curve":
        variable.update(young_mpa=200000, poisson=0.3)
    elif fault == "null_gravity":
        s["gravity"] = None
    elif fault == "null_density":
        del s["gravity"]
        constant["density_kg_m3"] = None
    elif fault == "no_density":
        del constant["density_kg_m3"]
    elif fault == "partial_density":
        del s["gravity"], points[0]["density_kg_m3"]
    elif fault == "no_curve_density":
        for point in points:
            del point["density_kg_m3"]
    elif fault == "zero_density":
        points[0]["density_kg_m3"] = 0
    elif fault == "missing_temperature":
        del s["temperature_c"]
    elif fault == "unused_temperature":
        s["materials"][0] = {**constant, "body": 2}
    elif fault == "outside_temperature":
        s["temperature_c"] = 101
    elif fault == "single_point":
        points.pop()
    elif fault == "unordered":
        points.reverse()
    elif fault == "duplicate_temperature":
        points[0]["temperature_c"] = 100
    elif fault == "bad_modulus":
        points[1]["young_mpa"] = 0
    elif fault == "bad_poisson":
        constant["poisson"] = 0.5
    elif fault == "zero_direction":
        s["gravity"]["direction"] = [0, 0, 0]
    elif fault == "short_direction":
        s["gravity"]["direction"].pop()
    elif fault == "zero_acceleration":
        s["gravity"]["acceleration_m_s2"] = 0
    elif fault == "no_load":
        del s["gravity"]
        s["loads"] = []
    elif fault == "confirmed":
        s["confirmed"] = False
    elif fault == "curve_confirmed":
        points[0]["confirmed"] = True
    elif fault == "gravity_confirmed":
        s["gravity"]["confirmed"] = True
    elif fault == "resolved":
        s["resolved_materials"] = [constant]
    elif fault == "stale_candidate":
        s["candidate_sha256"] = "f" * 64
    else:
        pytest.fail(fault)
    path = tmp_path / ARCHIVE
    _write(path, version, files, changed)
    monkeypatch.syspath_prepend(str(SCRIPT.parent))
    inspect = import_module("device_restore_state").inspect_state
    with ZipFile(path) as archive:
        state = json.loads(archive.read("state.json"))
        original = deepcopy(state)
        with pytest.raises(Invalid):
            inspect(state, archive)
        assert state == original
