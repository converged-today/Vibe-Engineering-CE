"""从 C3D4 的外边界核实两个矩形块。面号只在当前网格版本内有效。"""

import json
import math
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from typing import Annotated, Any

from pydantic import BaseModel, ConfigDict, Field

from . import model_input as inp
from . import step_mesh
from .model_input import InvalidModel, Vector

Digest = Annotated[str, Field(pattern="^[a-f0-9]{64}$")]
Label = Annotated[int, Field(gt=0)]
type Side = tuple[int, int]
type Triangle = tuple[int, int, int]
# 正体积 C3D4，按外法向排列 S1 .. S4。
_SIDES = ((0, 2, 1), (0, 1, 3), (1, 2, 3), (2, 0, 3))


def unique_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise ValueError("重复字段")
    return fields


class Strict(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", allow_inf_nan=False)


class _Face(Strict):
    id: Label
    body: Label
    kind: str
    sides: list[list[int]] = Field(min_length=1)


class _Topology(Strict):
    version: int = Field(alias="schema", ge=1, le=1)
    mesh_sha256: Digest
    faces: list[_Face]


class MeshRef(Strict):
    mesh_id: Digest


class Pair(MeshRef):
    candidate_sha256: Digest
    master_face: Label
    slave_face: Label
    support_face: Label
    load_face: Label


class Candidate(Pair):
    mesh_sha256: Digest
    topology_sha256: Digest
    master_body: Label
    slave_body: Label
    gap_mm: float
    area_mm2: float
    normal_dot: float
    guide_x_faces: list[int]
    guide_y_faces: list[int]


@dataclass
class Region:
    body: int
    axis: int  # ±1、±2、±3 分别表示 X、Y、Z 的有向外法线
    normal: Vector
    position: float
    triangles: dict[Side, Triangle]
    areas: dict[Side, float]

    @property
    def nodes(self) -> set[int]:
        return {node for tri in self.triangles.values() for node in tri}


@dataclass
class Stack:
    candidate: Candidate
    points: list[Vector]
    cells: list[tuple[str, list[int]]]
    regions: dict[int, Region]
    height: float


def _minus(a: Vector, b: Vector) -> Vector:
    return a[0] - b[0], a[1] - b[1], a[2] - b[2]


def _cross(a: Vector, b: Vector) -> Vector:
    return (
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    )


def _mesh(data: bytes) -> inp._Input:
    model = inp._Input()
    cards = list(inp._cards(data.decode("ascii")))
    if [(key, args) for _, key, args, _ in cards] != [
        ("NODE", {}),
        ("ELEMENT", {"TYPE": "C3D4", "ELSET": "SOLID"}),
    ]:
        raise InvalidModel("接触只支持 STEP 生成的一阶 C3D4 纯网格。")
    for _, key, args, rows in cards:
        model.card(key, args, rows)
    for labels in (model.nodes.keys(), model.elements.keys()):
        if list(labels) != list(range(1, len(labels) + 1)):
            raise InvalidModel("网格标签须从 1 连续编号。")
    return model


def _boundary(model: inp._Input) -> tuple[dict[Side, Triangle], dict[int, int]]:
    """按完整共面三角形连通，检查内部面方向及两体节点隔离。"""
    pending: dict[Triangle, tuple[Side, Triangle]] = {}
    closed: set[Triangle] = set()
    adjacent: dict[int, list[int]] = {e: [] for e in model.elements}
    for e, (kind, cell) in model.elements.items():
        if not model.nodes.keys() >= set(cell):
            raise InvalidModel(f"单元 {e} 节点引用缺失。")
        inp._geometry(kind, [model.nodes[n] for n in cell])
        for s, (i, j, k) in enumerate(_SIDES, 1):
            tri = cell[i], cell[j], cell[k]
            a, b, c = sorted(tri)
            key = a, b, c
            if key in closed:
                raise InvalidModel(f"单元 {e} 的 S{s} 非流形。")
            if key not in pending:
                pending[key] = (e, s), tri
                continue
            (other, _), (x, y, z) = pending.pop(key)
            if tri not in ((x, z, y), (y, x, z), (z, y, x)):
                raise InvalidModel(f"单元 {e} 与 {other} 重复或内部面方向冲突。")
            closed.add(key)
            adjacent[e].append(other)
            adjacent[other].append(e)
    components: dict[int, int] = {}
    used: set[int] = set()
    for seed in model.elements:
        if seed in components:
            continue
        todo = [seed]
        nodes: set[int] = set()
        while todo:
            elem = todo.pop()
            if elem not in components:
                components[elem] = seed
                nodes.update(model.elements[elem][1])
                todo.extend(adjacent[elem])
        if nodes & used:
            raise InvalidModel(f"实体在单元 {seed} 所属分区共用节点，请分体划分。")
        used.update(nodes)
    if used != model.nodes.keys() or len(set(components.values())) != 2:
        raise InvalidModel("存在孤立节点、孤立实体或共节点连接，须恰好两个独立实体。")
    return dict(pending.values()), components


def _regions(model: inp._Input, topology: _Topology) -> dict[int, Region]:
    boundary, components = _boundary(model)
    mapping: dict[int, int] = {}
    regions: dict[int, Region] = {}
    for face in topology.faces:
        tag = f"实体 {face.body} 面 {face.id}"
        if face.id in regions:
            raise InvalidModel(f"{tag} 编号重复。")
        if face.kind != "Plane" or face.body not in (1, 2):
            raise InvalidModel(f"{tag} 超出两体平面范围。")
        triangles: dict[Side, Triangle] = {}
        areas: dict[Side, float] = {}
        normals: list[Vector] = []
        for e, s in face.sides:
            side = e, s
            if side not in boundary:
                raise InvalidModel(f"{tag} 含重复、未知或内部单元面 {e}/S{s}。")
            if mapping.setdefault(face.body, components[e]) != components[e]:
                raise InvalidModel(f"{tag} 跨体或归属冲突。")
            tri = triangles[side] = boundary.pop(side)
            a, b, c = (model.nodes[n] for n in tri)
            x, y, z = _cross(_minus(b, a), _minus(c, a))
            length = math.hypot(x, y, z)
            normals.append((x / length, y / length, z / length))
            areas[side] = length / 2
        normal = normals[0]
        axis = max(range(3), key=lambda i: abs(normal[i]))
        reference = math.copysign(1, normal[axis])
        if any(n[axis] * reference < 1 - 1e-12 for n in normals):
            raise InvalidModel(f"{tag} 法向不一致或未沿坐标轴。")
        pos = [model.nodes[n][axis] for tri in triangles.values() for n in tri]
        if max(pos) - min(pos) > 1e-9:
            raise InvalidModel(f"{tag} 不是单一平面。")
        regions[face.id] = Region(
            face.body, int(reference) * (axis + 1), normal, min(pos), triangles, areas
        )
    if boundary or len(set(mapping.values())) != 2:
        raise InvalidModel("两个实体的外表面有遗漏或归属重复。")
    return regions


def _box(regions: dict[int, Region], body: int) -> dict[int, int]:
    faces = {r.axis: i for i, r in regions.items() if r.body == body}
    if (
        faces.keys() != {-1, 1, -2, 2, -3, 3}
        or sum(r.body == body for r in regions.values()) != 6
    ):
        raise InvalidModel(f"实体 {body} 面分割、重复或缺失，须为六面长方体。")
    size = {
        k: regions[faces[k]].position - regions[faces[-k]].position for k in (1, 2, 3)
    }
    if min(size.values()) < 0.01 or max(size.values()) > 1e4:
        raise InvalidModel(
            f"实体 {body} 尺寸或面方向无效，边长须在 0.01 至 10000 mm 内。"
        )
    for axis, i in faces.items():
        area = math.prod(v for k, v in size.items() if k != abs(axis))
        if not math.isclose(math.fsum(regions[i].areas.values()), area, rel_tol=1e-9):
            raise InvalidModel(f"实体 {body} 面 {i} 区域未完整覆盖。")
    return faces


def inspect(mesh_id: str, mesh: bytes, raw: bytes) -> Stack:
    digest = sha256(mesh).hexdigest()
    topology_digest = sha256(raw).hexdigest()
    try:
        topo = _Topology.model_validate(
            json.loads(raw.decode("utf-8"), object_pairs_hook=unique_keys)
        )
        if topo.mesh_sha256 != digest:
            raise InvalidModel("拓扑与网格版本不一致。")
        model = _mesh(mesh)
        regions = _regions(model, topo)
    except InvalidModel:
        raise
    except (RecursionError, ValueError) as exc:
        raise InvalidModel("网格或拓扑字段、单元面编号无效。") from exc
    lower, upper = sorted(
        (_box(regions, b) for b in (1, 2)), key=lambda f: regions[f[-3]].position
    )
    master, slave = regions[lower[3]], regions[upper[-3]]
    zone = f"面 {lower[3]} 与面 {upper[-3]}"
    gap = slave.position - master.position
    normal_dot = math.sumprod(master.normal, slave.normal)
    height = master.position - regions[lower[-3]].position
    tol = 1e-10 * min(height, 1.0)
    for k in (1, 2):
        if min(regions[f[k]].position for f in (lower, upper)) <= max(
            regions[f[-k]].position for f in (lower, upper)
        ):
            raise InvalidModel(f"{zone} 无有效重合区域，存在孤立实体。")
    if gap < -tol:
        raise InvalidModel(f"{zone} 初始穿透 {-gap:.8g} mm。")
    if gap > tol:
        raise InvalidModel(f"{zone} 间隙 {gap:.8g} mm，存在孤立实体。")
    if (
        normal_dot > -1 + 1e-12
        or abs(regions[upper[3]].position - slave.position - height) > tol
        or any(
            abs(regions[lower[k]].position - regions[upper[k]].position) > tol
            for k in (-1, 1, -2, 2)
        )
    ):
        raise InvalidModel(f"{zone} 须法向相反、整面重合且两块同尺寸。")
    fingerprint = sha256(
        f"stack-v1:{mesh_id}:{digest}:{topology_digest}".encode()
    ).hexdigest()
    candidate = Candidate(
        mesh_id=mesh_id,
        mesh_sha256=digest,
        topology_sha256=topology_digest,
        candidate_sha256=fingerprint,
        master_body=master.body,
        slave_body=slave.body,
        master_face=lower[3],
        slave_face=upper[-3],
        support_face=lower[-3],
        load_face=upper[3],
        guide_x_faces=[lower[-1], upper[-1]],
        guide_y_faces=[lower[-2], upper[-2]],
        area_mm2=math.fsum(master.areas.values()),
        gap_mm=gap,
        normal_dot=normal_dot,
    )
    return Stack(
        candidate,
        list(model.nodes.values()),
        list(model.elements.values()),
        regions,
        height,
    )


def read_stack(root: Path, mesh_id: str) -> tuple[Stack, bytes, bytes]:
    summary, mesh = step_mesh.read_mesh(root, mesh_id)
    if summary.solids != 2 or summary.element_type != "C3D4":
        raise InvalidModel("仅支持两个独立实体的一阶 C3D4 网格，请检查孤立部件和阶次。")
    if not summary.topology_sha256:
        raise InvalidModel("旧网格缺少面拓扑，请重新划分网格。")
    raw = step_mesh.read_topology(root, mesh_id)
    stack = inspect(mesh_id, mesh, raw)
    if (
        summary.mesh_id != mesh_id
        or summary.mesh_sha256 != stack.candidate.mesh_sha256
        or summary.topology_sha256 != stack.candidate.topology_sha256
        or summary.nodes != len(stack.points)
        or summary.elements != len(stack.cells)
    ):
        raise step_mesh.DamagedMesh
    return stack, mesh, raw
