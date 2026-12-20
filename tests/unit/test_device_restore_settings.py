"""B7 已应用工况与连接器隔离。合成网格，不生成求解输入或作业。"""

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
    RECEIPT,
    RESTORE,
    SCRIPT,
    VERIFY,
    Row,
    _run,
    _session,
)
from test_device_restore_mechanics import _bolt, _mesh_version, _pin, _write
from vibe_engineering.workspace.portable import Invalid


def _settings(mode: str, *, ground: bool = False) -> tuple[Row, dict[str, bytes]]:
    is_joint = mode == "joint"
    solids = 1 if ground else (3 if mode == "multifriction" else 2)
    version, files = _mesh_version(solids, is_joint, plate=is_joint)
    mesh_id = version["mesh_id"]
    mesh = files[version["mesh"]["blob_sha256"]]
    topology = files[version["topology"]["blob_sha256"]]
    module = import_module("vibe_engineering.solver." + mode)
    candidate = module.inspect_mesh(mesh_id, mesh, topology)
    settings: Row = {
        "mesh_id": mesh_id,
        "candidate_sha256": candidate.candidate_sha256,
        "young_mpa": 210000,
        "poisson": 0.3,
    }
    version[mode] = settings
    if is_joint:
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
        pairs = [
            {"master_face": p.master_face, "slave_face": p.slave_face}
            for p in candidate.pairs
        ]
        settings.update(
            support_face=candidate.support_face,
            load_face=candidate.load_face,
            pairs=pairs,
        )
        if mode == "spatial":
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
    [("spatial", False), ("multifriction", False), ("joint", False), ("joint", True)],
)
def test_settings_round_trip(tmp_path: Path, mode: str, ground: bool) -> None:
    version, files = _settings(mode, ground=ground)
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
            for mode in ("spatial", "multifriction", "joint")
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
            for mode in ("spatial", "multifriction")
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
            ("joint", fault)
            for fault in (
                "nested_connectors",
                "all_disabled",
                "absent",
                "wrong_pin",
                "disabled_pin",
                "zero_force",
                "ground_support",
            )
        ),
        ("spatial", "bad_vector"),
        ("spatial", "bad_mode"),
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
        applied["load_face"] = applied["support_face"]
    elif fault == "missing_support":
        del applied["support_face"]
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
        changed["connectors"][0].update(head=4, nut=10)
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
    elif fault == "wrong_pin":
        changed["connectors"][0]["mesh_id"] = "a" * 64
    elif fault == "disabled_pin":
        changed["connectors"][1]["faces"] = [1, 500]
    elif fault == "zero_force":
        applied["force_n"] = [0, 0, 0]
    elif fault == "ground_support":
        changed["support"] = {"mesh_id": changed["mesh_id"], "ids": [6], "sets": []}
    elif fault == "bad_vector":
        applied["vector"] = [0, 0]
    elif fault == "bad_mode":
        applied["mode"] = "auto"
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
