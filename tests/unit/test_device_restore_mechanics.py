"""B6 离线迁移。用独立编号的实心块和带孔环复核版本、拓扑、条件和授权隔离。"""

import json
import math
from copy import deepcopy
from hashlib import sha256
from itertools import product
from pathlib import Path

import pytest
from test_device_restore import (
    ARCHIVE,
    BUNDLE,
    DEST,
    PACK,
    RESTORE,
    STEP,
    VERIFY,
    Row,
    _archive,
    _run,
    _session,
    _state,
)
from vibe_engineering.solver import assembly, contact_geometry, friction_input
from vibe_engineering.workspace.portable_state import encode


def _mesh(
    solids: int, ring: bool, plate: bool, gap_mm: float, flange: bool
) -> tuple[bytes, bytes, int, int]:
    # 每扇区按体对角线剖分成六个正向四面体。扇区内面和环间接触面分别处理。
    nodes: list[str] = []
    cells: list[str] = []
    faces: list[Row] = []
    sectors = 8 if ring else 1
    layers = 2 if flange else 1
    stride = 2 * (layers + 1)
    for body in range(1, solids + 1):
        base = len(nodes)
        group: list[Row] = []
        kinds = ["Cylinder", "Cylinder", "Plane", "Plane"] if ring else ["Plane"] * 6
        if plate:
            # 内孔使用整圆柱，外缘压到正方形四侧，供连接器独立指定支承和加载平面。
            kinds = ["Cylinder", *(["Plane"] * 6)]
        if flange:
            # 只将远离贴合面的半幅外侧面作为支承/加载面，不与接触或孔边共节点。
            kinds.append("Plane")
        for kind in kinds:
            face = {"id": len(faces) + 1, "body": body, "kind": kind, "sides": []}
            faces.append(face)
            group.append(face)
        for i in range(sectors if ring else 2):
            for dz in range(layers + 1):
                for dr in (0, 1):
                    theta = i * math.tau / sectors
                    radius = 3.0 + 4 * dr
                    if plate and dr:
                        radius /= max(abs(math.cos(theta)), abs(math.sin(theta)))
                    x, y = (
                        (radius * math.cos(theta), radius * math.sin(theta))
                        if ring
                        else (10 * dr, 10 * i)
                    )
                    z = (10 + gap_mm) * (body - 1) + 10 * dz // layers
                    nodes.append(f"{len(nodes) + 1},{x},{y},{z}")
        for i, layer in product(range(sectors), range(layers)):
            first = base + stride * i + 2 * layer
            last = base + 2 * layer if ring and i == sectors - 1 else first + stride
            order = (
                first + 1,
                first + 2,
                last + 1,
                last + 2,
                first + 3,
                first + 4,
                last + 3,
                last + 4,
            )
            start = len(cells)
            for n, m in ((2, 4), (4, 3), (3, 7), (7, 5), (5, 6), (6, 2)):
                cells.append(
                    f"{len(cells) + 1},"
                    + ",".join(str(order[k - 1]) for k in (1, n, m, 8))
                )
            sides = group
            if plate:
                outside = (1, 4, 5, 6)[((i + 1) // 2) % 4]
                if flange and outside == 1 and layer == body - 1:
                    outside = 7
                sides = [group[0], group[outside], group[2], group[3]]
            for item, (a, b, side) in zip(
                sides,
                ((3, 4, 1), (1, 6, 3), (1, 2, 1), (4, 5, 3), (5, 6, 1), (2, 3, 3))[
                    : len(sides)
                ],
                strict=True,
            ):
                if (item is group[2] and layer) or (
                    item is group[3] and layer < layers - 1
                ):
                    continue
                item["sides"].extend([[start + a, side], [start + b, side]])
    lines = ["*NODE", *nodes, "*ELEMENT,TYPE=C3D4,ELSET=SOLID", *cells]
    mesh = ("\n".join(lines) + "\n").encode()
    topology = encode(
        {"schema": 1, "mesh_sha256": sha256(mesh).hexdigest(), "faces": faces}
    )
    return mesh, topology, len(nodes), len(cells)


def _pin(mesh_id: str) -> Row:
    return {
        "id": "p1",
        "name": "销连接",
        "mesh_id": mesh_id,
        "enabled": True,
        "type": "pin",
        "interaction": "body",
        "behavior": "RBE3",
        "faces": [1, 5],
        "rotation": "spring",
        "torsion": 100,
        "axial": "spring",
        "stiffness": 1e6,
    }


def _bolt(mesh_id: str) -> Row:
    return {
        "id": "b1",
        "name": "螺栓连接",
        "mesh_id": mesh_id,
        "enabled": True,
        "type": "bolt",
        "boltType": "nut",
        "behavior": "RBE2",
        "head": 3,
        "headEdge": 1,
        "nut": 8,
        "nutEdge": 5,
        "diameter": 0.005,
        "young": 205e9,
        "poisson": 0.28,
        "density": 7870,
        "preload": True,
        "force": 1000,
    }


def _mesh_version(
    solids: int,
    ring: bool,
    plate: bool = False,
    *,
    gap_mm: float = 0,
    flange: bool = False,
) -> tuple[Row, dict[str, bytes]]:
    mesh, topology, nodes, elements = _mesh(solids, ring, plate, gap_mm, flange)
    step = sha256(STEP).hexdigest()
    digest = sha256(mesh).hexdigest()
    topo = sha256(topology).hexdigest()
    mesh_id = sha256(
        json.dumps(["step-v3", "4.15.2", step, 0.0, 1, 5]).encode()
    ).hexdigest()
    version: Row = {
        "element_type": "C3D4",
        "nodes": nodes,
        "elements": elements,
        "solids": solids,
        "settings": {"order": "1", "fineness": "5", "size_mm": 0},
        "source_unit": "mm",
        "gmsh_version": "4.15.2",
        "mesh_id": mesh_id,
        "mesh": {"blob_sha256": digest},
        "topology": {"blob_sha256": topo},
    }
    return version, {step: STEP, digest: mesh, topo: topology}


def _version(mode: str) -> tuple[Row, dict[str, bytes]]:
    solids = 3 if mode == "assembly" else (1 if mode == "ground" else 2)
    version, files = _mesh_version(solids, mode != "friction")
    mesh_id = version["mesh_id"]
    mesh = files[version["mesh"]["blob_sha256"]]
    topology = files[version["topology"]["blob_sha256"]]
    if mode == "assembly":
        c = assembly.inspect_mesh(mesh_id, mesh, topology)
        assert len(c.pairs) == 2
        version["assembly"] = {
            "mesh_id": mesh_id,
            "candidate_sha256": c.candidate_sha256,
            "support_face": c.support_face,
            "load_face": c.load_face,
            "guide": "two-point",
            "young_mpa": 210000,
            "poisson": 0.3,
            "force_n": 1000,
            "pairs": [
                {"master_face": p.master_face, "slave_face": p.slave_face}
                for p in c.pairs
            ],
        }
        version["connectors"] = [{**_pin(mesh_id), "enabled": False}]
    elif mode == "friction":
        f = friction_input.inspect_mesh(mesh_id, mesh, topology)
        version["friction"] = {
            "mesh_id": mesh_id,
            "candidate_sha256": f.candidate_sha256,
            "master_face": f.master_face,
            "slave_face": f.slave_face,
            "support_face": f.support_face,
            "load_face": f.load_face,
            "young_mpa": 210000,
            "poisson": 0.3,
            "friction": True,
            "use_friction": True,
            "mu": 0.1,
            "compression_mm": 0.001,
            "tangential_mm": -0.002,
            "t_penalty_n_mm3": 1e5,
        }
    elif mode == "ground":
        version["connectors"] = [
            {**_pin(mesh_id), "interaction": "ground", "faces": [1]}
        ]
        version["support"] = {"mesh_id": mesh_id, "ids": [3], "sets": []}
    elif mode == "pin":
        version["connectors"] = [_pin(mesh_id)]
    else:
        bolt = _bolt(mesh_id)
        if mode == "screw":
            del bolt["nut"], bolt["nutEdge"]
            bolt.update(boltType="screw", thread=5)
        version["connectors"] = [bolt]
    return version, files


def _write(
    path: Path, version: Row, files: dict[str, bytes], snapshot: Row | None = None
) -> Row:
    state = _state()
    record = {
        "selected": 0,
        "versions": [version],
        "source": {"blob_sha256": sha256(STEP).hexdigest()},
    }
    state["nodes"][1]["stepMesh"] = record
    state["snaps"][0]["data"]["nodes"][1]["stepMesh"] = {
        **record,
        "versions": [version if snapshot is None else snapshot],
    }
    _archive(path, state, files=files)
    return record


@pytest.mark.parametrize(
    "mode", ["assembly", "friction", "pin", "ground", "bolt", "screw"]
)
def test_restore_applied_conditions_only(tmp_path: Path, mode: str) -> None:
    version, files = _version(mode)
    record = _write(tmp_path / ARCHIVE, version, files)
    _run(tmp_path, *PACK)
    _run(tmp_path, *RESTORE)
    _run(tmp_path, *VERIFY)
    state = _session(tmp_path / DEST, tmp_path / ARCHIVE)
    assert state["nodes"][1]["stepMesh"] == record
    assert state["snaps"][0]["data"]["nodes"][1]["stepMesh"] == record
    assert not state["jobs"] and state["paused"] and state["mode"] == "只读"


@pytest.mark.parametrize("mode", ["contact", "assembly", "friction"])
def test_b6_active_connectors_restore_without_joint(tmp_path: Path, mode: str) -> None:
    # B6 可保存不冲突的接触与启用连接器。迁移时不得把旧工程提升为连接器实算。
    version, files = _version("assembly" if mode == "assembly" else "friction")
    if mode == "assembly":
        version["connectors"][0]["enabled"] = True
    else:
        bolt = _bolt(version["mesh_id"])
        del bolt["headEdge"], bolt["nutEdge"]
        bolt.update(head=1, nut=8)
        version["connectors"] = [bolt]
        if mode == "contact":
            del version["friction"]
            candidate = contact_geometry.inspect(
                version["mesh_id"],
                files[version["mesh"]["blob_sha256"]],
                files[version["topology"]["blob_sha256"]],
            ).candidate
            version["contact"] = {
                **candidate.model_dump(include=set(contact_geometry.Pair.model_fields)),
                "guide": "xmin-ymin",
                "young_mpa": 210000,
                "poisson": 0.3,
                "force_n": 1000,
            }
    record = _write(tmp_path / ARCHIVE, version, files)
    _run(tmp_path, *PACK)
    _run(tmp_path, *RESTORE)
    _run(tmp_path, *VERIFY)
    state = _session(tmp_path / DEST, tmp_path / ARCHIVE)
    assert state["nodes"][1]["stepMesh"] == record
    assert not state["jobs"] and state["paused"]


@pytest.mark.parametrize(
    ("mode", "key", "value"),
    [
        ("assembly", "assembly.confirmed", False),
        ("assembly", "assembly.pairs.0.confirmed", True),
        ("assembly", "assembly.pairs.0.master_face", 3),
        ("assembly", "assembly.pairs.1.slave_face", 12),
        ("assembly", "assembly.guide", "xmin-ymin"),
        ("assembly", "assembly.mesh_id", "0" * 64),
        ("assembly", "assembly.force_n", True),
        ("assembly", "assembly.candidate_sha256", "0" * 64),
        ("assembly", "assembly.load_face", 1),
        ("assembly", "contact", {}),
        ("assembly", "friction", {}),
        ("friction", "friction.confirmed", True),
        ("friction", "friction.mesh_id", "f" * 64),
        ("friction", "friction.support_face", 1),
        ("friction", "friction.slave_face", 8),
        ("friction", "friction.candidate_sha256", "a" * 64),
        ("friction", "friction.mu", 1.01),
        ("friction", "friction.compression_mm", 1e-8),
        ("friction", "friction.tangential_mm", 0),
        ("friction", "friction.t_penalty_n_mm3", 1),
        ("friction", "friction.friction", False),
        ("friction", "friction.use_friction", False),
        ("pin", "connectors", {}),
        ("pin", "connectors.0.faces", [1, 7]),
        ("pin", "connectors.0.mesh_id", "c" * 64),
        ("pin", "connectors.0.torsion", 0),
        ("pin", "connectors.0.enabled", 1),
        ("pin", "connectors.0.confirmed", True),
        ("pin", "connectors.0.ticket", "bogus"),
        ("ground", "support.ids", [1]),
        ("ground", "support.ids", [13]),
        ("bolt", "connectors.0.nut", 4),
        ("bolt", "connectors.0.headEdge", 5),
        ("bolt", "connectors.0.preload", False),
        ("screw", "connectors.0.thread", 7),
    ],
)
def test_reject_changed_snapshot(
    tmp_path: Path, mode: str, key: str, value: object
) -> None:
    version, files = _version(mode)
    snapshot = deepcopy(version)
    *parts, last = key.split(".")
    target = snapshot
    for part in parts:
        target = target[int(part)] if isinstance(target, list) else target[part]
    target[last] = value
    _write(tmp_path / ARCHIVE, version, files, snapshot)
    _run(tmp_path, *PACK, ok=False)
    assert not (tmp_path / BUNDLE).exists()


@pytest.mark.parametrize(
    "fault",
    ["omit", "duplicate", "active_conflict", "support_conflict", "disabled_wrong_face"],
)
def test_recheck_each_pair_and_connector(tmp_path: Path, fault: str) -> None:
    version, files = _version("assembly")
    snapshot = deepcopy(version)
    pairs = snapshot["assembly"]["pairs"]
    if fault == "omit":
        pairs.pop()
    elif fault == "duplicate":
        pairs.append(deepcopy(pairs[0]))
    elif fault in ("active_conflict", "support_conflict"):
        # 跨体螺栓与接触面或底部支承重叠。复用禁令必须在快照中重新核对。
        bolt = _bolt(version["mesh_id"])
        del bolt["headEdge"], bolt["nutEdge"]
        if fault == "active_conflict":
            bolt.update(head=4, nut=8)
        else:
            bolt.update(head=3, nut=12)
        snapshot["connectors"] = [bolt]
    else:
        snapshot["connectors"][0]["faces"] = [1, 500]
    _write(tmp_path / ARCHIVE, version, files, snapshot)
    _run(tmp_path, *PACK, ok=False)
    assert not (tmp_path / BUNDLE).exists()


def test_reject_relabelled_planar_faces(tmp_path: Path) -> None:
    # 重新计算 ZIP、拓扑与网格摘要后，平面仍然不能冒充一对完整圆柱面。
    version, files = _version("friction")
    del version["friction"]
    version["connectors"] = [{**_pin(version["mesh_id"]), "faces": [1, 7]}]
    ref = version["topology"]
    mapping = json.loads(files.pop(ref["blob_sha256"]))
    for index in (0, 6):
        mapping["faces"][index]["kind"] = "Cylinder"
    raw = encode(mapping)
    ref["blob_sha256"] = sha256(raw).hexdigest()
    files[ref["blob_sha256"]] = raw
    _write(tmp_path / ARCHIVE, version, files)
    _run(tmp_path, *PACK, ok=False)
    assert not (tmp_path / BUNDLE).exists()
