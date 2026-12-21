"""已应用工况与连接器隔离。用合成网格复核，不派发求解作业。"""

import json
from copy import deepcopy
from hashlib import sha256
from importlib import import_module
from pathlib import Path
from zipfile import ZipFile

import pytest
from test_device_restore import (
    ARCHIVE,
    BUNDLE,
    DEST,
    PACK,
    RECEIPT,
    RESTORE,
    SCRIPT,
    STEP,
    VERIFY,
    Row,
    _b5_mapping,
    _b5_mesh,
    _run,
    _session,
)
from test_device_restore_mechanics import _bolt, _mesh_version, _pin, _write
from vibe_engineering.workspace.portable import Invalid


def _settings(mode: str, *, ground: bool = False) -> tuple[Row, dict[str, bytes]]:
    plate = mode in {"joint", "clamp", "statics"}
    solids = 1 if ground or mode == "statics" else (3 if mode == "multifriction" else 2)
    gap = {"joint": 2, "gap": 0.01}.get(mode, 0)
    version, files = _mesh_version(
        solids, plate, plate=plate, gap_mm=gap, flange=mode == "clamp"
    )
    mesh_id = version["mesh_id"]
    mesh = files[version["mesh"]["blob_sha256"]]
    topology = files[version["topology"]["blob_sha256"]]
    if mode == "gap":
        from vibe_engineering.solver import gap_geometry

        candidate = gap_geometry.inspect(mesh_id, mesh, topology).candidate
    else:
        module = import_module("vibe_engineering.solver." + mode)
        candidate = module.inspect_mesh(mesh_id, mesh, topology)
    settings: Row = {
        "mesh_id": mesh_id,
        "candidate_sha256": candidate.candidate_sha256,
        "young_mpa": 210000,
        "poisson": 0.3,
    }
    version[mode] = settings
    if mode == "statics":
        settings.update(
            support_faces=[6],
            loads=[
                {"kind": "force", "faces": [2], "force_n": [0, 0, -100]},
                {"kind": "pressure", "faces": [2], "pressure_mpa": 1},
            ],
        )
        version["support"] = {
            "mesh_id": mesh_id,
            "ids": [],
            "sets": [{"name": "端面", "ids": [2, 6]}],
        }
        version["connectors"] = [
            {**_pin(mesh_id), "enabled": False, "faces": [1], "interaction": "ground"}
        ]
    elif mode == "joint":
        # 连接器工况与销保存于同一版本的不同字段。停用项也必须通过结构及几何检查。
        pin = _pin(mesh_id)
        pin.update(
            behavior="RBE2",
            stiffness=1e7,
            faces=[1] if ground else [1, 8],
            interaction="ground" if ground else "body",
        )
        version["connectors"] = [
            pin,
            {**pin, "id": "p2", "name": "停用销", "enabled": False},
        ]
        settings.update(
            support_face=None if ground else 6,
            load_face=2 if ground else 9,
            force_n=[0, 0, 100],
        )
    else:
        pairs: list[Row] = [
            {"master_face": p.master_face, "slave_face": p.slave_face}
            for p in candidate.pairs
        ]
        settings.update(
            support_face=candidate.support_face,
            load_face=candidate.load_face,
            pairs=pairs,
        )
        if mode == "clamp":
            settings.update(support_face=8, load_face=16, force_n=[0, 0, 200])
            bolt = _bolt(mesh_id)
            bolt.update(behavior="RBE3", head=12, headEdge=9, nut=3, nutEdge=1)
            version["connectors"] = [bolt]
            return version, files
        if mode == "gap":
            settings.update(vector=[0, 0, -0.012])
        elif mode == "spatial":
            settings.update(mode="displacement", vector=[0.0001, 0.0002, -0.001])
        else:
            settings.update(friction=True, compression_mm=0.001, tangential_mm=-0.002)
            for i, pair in enumerate(pairs):
                pair.update(use_friction=True, mu=(0.1, 0.6)[i], t_penalty_n_mm3=100000)
        # 与接触面不重叠的已启用连接器可迁移，工作台仍须单独阻止此组合求解。
        bolt = _bolt(mesh_id)
        del bolt["headEdge"], bolt["nutEdge"]
        bolt.update(head=1, nut=8)
        version["connectors"] = [bolt]
    return version, files


@pytest.mark.parametrize(
    ("mode", "ground"),
    [
        ("spatial", False),
        ("multifriction", False),
        ("joint", False),
        ("joint", True),
        ("gap", False),
        ("clamp", False),
        ("statics", False),
    ],
)
def test_settings_round_trip(tmp_path: Path, mode: str, ground: bool) -> None:
    version, files = _settings(mode, ground=ground)
    _round_trip(tmp_path, version, files)


def test_statics_quadratic(tmp_path: Path) -> None:
    from vibe_engineering.solver import statics

    mesh, nodes, elements = _b5_mesh(1, 2, "")
    step = sha256(STEP).hexdigest()
    digest = sha256(mesh).hexdigest()
    raw = _b5_mapping(digest, 1, "")
    topology = sha256(raw).hexdigest()
    mesh_id = sha256(
        json.dumps(["step-v3", "4.15.2", step, 0.0, 2, 5]).encode()
    ).hexdigest()
    candidate = statics.inspect_mesh(mesh_id, mesh, raw)
    version: Row = {
        "element_type": "C3D10",
        "nodes": nodes,
        "elements": elements,
        "solids": 1,
        "settings": {"order": 2, "fineness": 5, "size_mm": 0},
        "source_unit": "mm",
        "gmsh_version": "4.15.2",
        "mesh_id": mesh_id,
        "mesh": {"blob_sha256": digest},
        "topology": {"blob_sha256": topology},
        "statics": {
            "mesh_id": mesh_id,
            "candidate_sha256": candidate.candidate_sha256,
            "support_faces": [10],
            "loads": [{"kind": "pressure", "faces": [30, 40], "pressure_mpa": 1}],
            "young_mpa": 210000,
            "poisson": 0.3,
        },
    }
    _round_trip(tmp_path, version, {step: STEP, digest: mesh, topology: raw})


def _round_trip(tmp_path: Path, version: Row, files: dict[str, bytes]) -> None:
    record = _write(tmp_path / ARCHIVE, version, files)
    _run(tmp_path, *PACK)
    _run(tmp_path, *RESTORE)
    _run(tmp_path, *VERIFY)
    state = _session(tmp_path / DEST, tmp_path / ARCHIVE)
    assert state["nodes"][1]["stepMesh"] == record
    assert state["snaps"][0]["data"]["nodes"][1]["stepMesh"] == record
    assert not state["jobs"] and state["paused"] and state["mode"] == "只读"
    for path in (tmp_path / BUNDLE / "manifest.json", tmp_path / RECEIPT):
        assert "confirmed" not in path.read_text(encoding="utf-8")


@pytest.mark.parametrize(
    ("mode", "fault"),
    [
        *(
            (mode, fault)
            for mode in ("spatial", "multifriction", "joint", "gap", "clamp", "statics")
            for fault in (
                "version",
                "candidate",
                "confirmed",
                "mixed",
                "extra",
                "wrong_load",
                "missing_support",
            )
        ),
        *(
            (mode, fault)
            for mode in ("spatial", "multifriction", "gap", "clamp")
            for fault in (
                "pair_confirmed",
                "pair_extra",
                "swapped",
                "missing_pair",
                "connector_overlap",
            )
        ),
        *(
            ("multifriction", fault)
            for fault in ("reverse", "disabled_pair", "penalty", "mu", "zero_slip")
        ),
        *(
            (mode, fault)
            for mode in ("joint", "clamp")
            for fault in (
                "nested_connectors",
                "all_disabled",
                "absent",
                "wrong_connector",
                "zero_force",
            )
        ),
        *(
            ("statics", fault)
            for fault in (
                "active_connector",
                "modal_support",
                "duplicate_support",
                "unknown_face",
                "load_authority",
                "pressure",
                "empty_load",
                "wrong_unit",
                "zero_force",
            )
        ),
        ("joint", "disabled_pin"),
        ("joint", "ground_support"),
        ("spatial", "bad_vector"),
        ("spatial", "bad_mode"),
        ("gap", "bad_vector"),
        ("gap", "bad_mode"),
        ("gap", "receding"),
        ("clamp", "no_preload"),
        ("clamp", "oversized"),
    ],
)
def test_settings_recheck_each_snapshot(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mode: str, fault: str
) -> None:
    version, files = _settings(mode, ground=fault == "ground_support")
    changed = deepcopy(version)
    applied = changed[mode]
    if fault == "version":
        applied["mesh_id"] = "a" * 64
    elif fault == "candidate":
        applied["candidate_sha256"] = "b" * 64
    elif fault == "confirmed":
        applied["confirmed"] = False
    elif fault == "mixed":
        changed["joint" if mode != "joint" else "spatial"] = {}
    elif fault == "extra":
        applied["run_authorized"] = True
    elif fault == "wrong_load":
        if mode == "statics":
            applied["loads"][0]["faces"] = applied["support_faces"]
        else:
            applied["load_face"] = applied["support_face"]
    elif fault == "missing_support":
        del applied["support_faces" if mode == "statics" else "support_face"]
    elif fault == "pair_confirmed":
        applied["pairs"][0]["confirmed"] = True
    elif fault == "pair_extra":
        applied["pairs"][0]["execute_now"] = True
    elif fault == "swapped":
        p = applied["pairs"][0]
        p["master_face"], p["slave_face"] = p["slave_face"], p["master_face"]
    elif fault == "missing_pair":
        applied["pairs"].pop()
    elif fault == "connector_overlap":
        changed["connectors"][0].update(
            head=applied["pairs"][0]["master_face"],
            nut=applied["pairs"][0]["slave_face"],
        )
    elif fault == "reverse":
        applied["pairs"].reverse()
    elif fault == "disabled_pair":
        applied["pairs"][-1]["use_friction"] = False
    elif fault == "penalty":
        applied["pairs"][-1]["t_penalty_n_mm3"] = 0.01
    elif fault == "mu":
        applied["pairs"][-1]["mu"] = 1.2
    elif fault == "zero_slip":
        applied["tangential_mm"] = 0
    elif fault == "nested_connectors":
        applied["connectors"] = changed["connectors"]
    elif fault == "all_disabled":
        changed["connectors"][0]["enabled"] = False
    elif fault == "absent":
        del changed["connectors"]
    elif fault == "wrong_connector":
        changed["connectors"][0]["mesh_id"] = "a" * 64
    elif fault == "disabled_pin":
        changed["connectors"][1]["faces"] = [1, 500]
    elif fault == "zero_force":
        target = applied["loads"][0] if mode == "statics" else applied
        target["force_n"] = [0, 0, 0]
    elif fault == "ground_support":
        changed["support"] = {"mesh_id": changed["mesh_id"], "ids": [6], "sets": []}
    elif fault == "bad_vector":
        applied["vector"] = [0, 0]
    elif fault == "bad_mode":
        applied["mode"] = "auto"
    elif fault == "receding":
        applied["vector"] = [0, 0, 0.012]
    elif fault == "no_preload":
        changed["connectors"][0]["preload"] = False
        del changed["connectors"][0]["force"]
    elif fault == "oversized":
        changed["connectors"][0]["diameter"] = 0.02
    elif fault == "active_connector":
        changed["connectors"][0]["enabled"] = True
    elif fault == "modal_support":
        changed["support"]["ids"] = [6]
    elif fault == "duplicate_support":
        applied["support_faces"] *= 2
    elif fault == "unknown_face":
        applied["loads"][0]["faces"] = [999]
    elif fault == "load_authority":
        applied["loads"][1]["confirmed"] = True
    elif fault == "pressure":
        applied["loads"][1]["pressure_mpa"] = -1
    elif fault == "empty_load":
        applied["loads"] = []
    elif fault == "wrong_unit":
        applied["loads"][1]["pressure_pa"] = 1e6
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
