"""普通网格与 v4–v6 局部加密的版本绑定、质量摘要与历史快照隔离。"""

import json
from copy import deepcopy
from hashlib import sha256
from importlib import import_module
from pathlib import Path
from zipfile import ZipFile

import pytest
from test_device_restore import (
    ARCHIVE,
    SCRIPT,
    STEP,
    Row,
    _b5_mapping,
    _b5_mesh,
)
from test_device_restore_mechanics import _mesh_version, _write
from test_device_restore_settings import _round_trip, _settings
from vibe_engineering.solver import clamp, gap_geometry
from vibe_engineering.workspace.portable import Invalid

_GENERATIONS = {
    "gap-refined": 4,
    "clamp-refined": 4,
    "gap-graded": 5,
    "clamp-graded": 5,
    "clamp-balanced": 6,
}


def _identity(schema: str, size: float, order: int) -> str:
    key = [schema, "4.15.2", sha256(STEP).hexdigest(), float(size), order, 5]
    return sha256(json.dumps(key).encode()).hexdigest()


@pytest.mark.parametrize(
    "strategy",
    [
        *_GENERATIONS,
        "default",
        "cone-rings",
        "local-curvature",
        "dense-curvature",
    ],
)
def test_restore_strategy_identity(tmp_path: Path, strategy: str) -> None:
    version, files = _mesh_version(2, False)
    version["strategy"] = strategy
    version["settings"]["size_mm"] = 1.5
    schema = "step-v3"
    if strategy in _GENERATIONS:
        version["settings"]["profile"] = strategy
        schema = f"step-v{_GENERATIONS[strategy]}-{strategy}"
    version.update(
        quality_metric="minSICN", min_quality=0.01, worst_element=version["elements"]
    )
    version["mesh_id"] = _identity(schema, 1.5, 1)
    _round_trip(tmp_path, version, files)


@pytest.mark.parametrize(
    ("previous", "latest"),
    [
        ("gap-refined", "gap-graded"),
        ("clamp-refined", "clamp-graded"),
        ("clamp-graded", "clamp-balanced"),
    ],
)
def test_same_mesh_different_profile_keeps_separate_settings(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, previous: str, latest: str
) -> None:
    # 两种算法恰有相同的网格字节和尺寸，候选与连接器也不能跨版本复用。
    mode = latest.split("-")[0]
    old, files = _settings(mode)
    current = deepcopy(old)
    mesh = files[old["mesh"]["blob_sha256"]]
    topology = files[old["topology"]["blob_sha256"]]
    for version, profile in ((old, previous), (current, latest)):
        schema = _GENERATIONS[profile]
        version["settings"].update(size_mm=1.5, profile=profile)
        version["strategy"] = profile
        mesh_id = _identity(f"step-v{schema}-{profile}", 1.5, 1)
        version["mesh_id"] = version[mode]["mesh_id"] = mesh_id
        version["connectors"][0]["mesh_id"] = mesh_id
        candidate = (
            gap_geometry.inspect(mesh_id, mesh, topology).candidate
            if mode == "gap"
            else clamp.inspect_mesh(mesh_id, mesh, topology)
        )
        version[mode]["candidate_sha256"] = candidate.candidate_sha256
    monkeypatch.syspath_prepend(str(SCRIPT.parent))
    inspect = import_module("device_restore_state").inspect_state

    def verify(snapshot: Row) -> None:
        path = tmp_path / ARCHIVE
        _write(path, current, files, snapshot)
        with ZipFile(path) as archive:
            inspect(json.loads(archive.read("state.json")), archive)

    verify(old)
    for key in ("mesh_id", "candidate_sha256"):
        changed = deepcopy(old)
        changed[mode][key] = current[mode][key]
        with pytest.raises(Invalid):
            verify(changed)
    with pytest.raises(Invalid):
        verify({**old, "connectors": current["connectors"]})


@pytest.mark.parametrize(
    ("profile", "other"),
    [
        ("gap-refined", "clamp-refined"),
        ("gap-graded", "clamp-graded"),
        ("clamp-graded", "clamp-balanced"),
        ("clamp-balanced", "clamp-graded"),
    ],
)
@pytest.mark.parametrize(
    "fault",
    [
        "auto",
        "size_mismatch",
        "single",
        "quadratic",
        "unknown",
        "null",
        "missing_strategy",
        "missing_profile",
        "extra_setting",
        "other_strategy",
        "other_profile",
        "standard_strategy",
        "unknown_legacy_strategy",
        "strategy_only",
        "legacy_identity",
        "wrong_generation",
        "different_algorithm",
        "other_identity",
        "no_topology",
        "ticket",
        "confirmed",
        "quality_report",
        "quality_filter",
        "metric_report",
        "failed_quality",
        "bad_element",
    ],
)
def test_reject_profile_mismatch(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    fault: str,
    profile: str,
    other: str,
) -> None:
    # 主版本始终有效。损坏只放进历史快照，重算普通 ZIP 摘要和匹配的网格编号。
    solids = 1 if fault == "single" else 2
    order = 2 if fault == "quadratic" else 1
    mesh, nodes, elements = _b5_mesh(solids, order, "")
    digest = sha256(mesh).hexdigest()
    raw = _b5_mapping(digest, solids, "")
    topo = sha256(raw).hexdigest()
    files = {sha256(STEP).hexdigest(): STEP, digest: mesh, topo: raw}
    version: Row = {
        "mesh_id": _identity("step-v3", 1.5, order),
        "settings": {"size_mm": 1.5, "fineness": "5", "order": str(order)},
        "element_type": "C3D10" if order == 2 else "C3D4",
        "nodes": nodes,
        "elements": elements,
        "solids": solids,
        "source_unit": "mm",
        "gmsh_version": "4.15.2",
        "mesh": {"blob_sha256": digest},
        "topology": {"blob_sha256": topo},
    }
    snapshot = deepcopy(version)
    settings = snapshot["settings"]
    generation = _GENERATIONS[profile]
    other_schema = f"step-v{_GENERATIONS[other]}-{other}"
    settings["profile"] = snapshot["strategy"] = profile
    schema = f"step-v{generation}-{profile}"
    if fault == "auto":
        settings["size_mm"] = 0
    elif fault == "size_mismatch":
        snapshot["size_mm"] = 2
    elif fault == "unknown":
        unknown = "gap-balanced" if generation == 6 else "other"
        settings["profile"] = snapshot["strategy"] = unknown
        schema = f"step-v{generation}-{unknown}"
    elif fault == "null":
        settings["profile"] = None
        snapshot["strategy"] = "default"
        schema = "step-v3"
    elif fault == "missing_strategy":
        del snapshot["strategy"]
    elif fault == "missing_profile":
        del settings["profile"]
        snapshot["strategy"] = "default"
    elif fault == "extra_setting":
        settings["strategy"] = settings["profile"]
    elif fault == "other_strategy":
        snapshot["strategy"] = other
    elif fault == "other_profile":
        settings["profile"] = other
        schema = other_schema
    elif fault == "standard_strategy":
        snapshot["strategy"] = "default"
    elif fault in {"unknown_legacy_strategy", "strategy_only"}:
        del settings["profile"]
        if fault == "unknown_legacy_strategy":
            snapshot["strategy"] = "other"
        schema = "step-v3"
    elif fault == "legacy_identity":
        schema = "step-v3"
    elif fault == "wrong_generation":
        wrong = {4: 5, 5: 6, 6: 5}[generation]
        schema = f"step-v{wrong}-{profile}"
    elif fault == "different_algorithm":
        schema = (
            "step-v5-gap-graded"
            if generation == 4
            else f"step-v4-{profile.split('-')[0]}-refined"
        )
    elif fault == "other_identity":
        schema = other_schema
    elif fault == "no_topology":
        del snapshot["topology"], snapshot["strategy"]
        schema = "step-v2"
    elif fault == "ticket":
        snapshot["ticket_id"] = "stale-ticket"
    elif fault == "confirmed":
        settings["confirmed"] = True
    elif fault == "quality_report":
        snapshot["quality_report"] = {
            "mesh_sha256": digest,
            "status": "accepted",
            "failed": [],
        }
    elif fault == "quality_filter":
        settings["quality"] = {"selected": 1, "threshold": 0.01}
    elif fault == "metric_report":
        snapshot["quality_metric"] = '{"status":"accepted"}'
    elif fault == "failed_quality":
        snapshot["min_quality"] = 0.009
    elif fault == "bad_element":
        snapshot["worst_element"] = elements + 1
    snapshot["mesh_id"] = _identity(schema, settings["size_mm"], order)
    path = tmp_path / ARCHIVE
    _write(path, version, files, snapshot)
    monkeypatch.syspath_prepend(str(SCRIPT.parent))
    inspect = import_module("device_restore_state").inspect_state
    with ZipFile(path) as archive, pytest.raises(Invalid):
        inspect(json.loads(archive.read("state.json")), archive)
