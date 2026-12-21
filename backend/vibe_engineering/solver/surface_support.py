"""按当前 STEP 版本的真实单元面重建固定支承，冻结源文件保留反查依据。"""

import json
from hashlib import sha256
from pathlib import Path
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field

from . import connector_geometry, step_mesh
from .model_input import MAX_ELEMENTS, MAX_MODES, InvalidModel

type Digest = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
type Side = tuple[int, int]
# CalculiX S1..S4，角点和三条边的中点在 C3D10 连接表中的下标。
_SIDES = (
    (0, 1, 2, 4, 5, 6),
    (0, 1, 3, 4, 8, 7),
    (1, 2, 3, 5, 9, 8),
    (0, 2, 3, 6, 9, 7),
)


class SurfaceInput(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", allow_inf_nan=False)

    name: str = Field(min_length=1, max_length=128, pattern=r'^[^\\/:*?"<>|]+\.inp$')
    mesh_id: Digest
    input_sha256: Digest
    mesh_sha256: Digest
    topology_sha256: Digest
    selection_sha256: Digest
    ids: list[Annotated[int, Field(ge=1, lt=2**31)]] = Field(
        min_length=1, max_length=MAX_ELEMENTS * 4
    )
    young_mpa: float = Field(gt=0)
    poisson: float = Field(gt=-1, lt=0.5)
    density_kg_m3: float = Field(gt=0)
    modes: int = Field(ge=1, le=MAX_MODES)


def _selected(
    ids: list[int], topology: bytes, mesh: bytes
) -> tuple[list[Side], list[int]]:
    data = json.loads(topology)
    if data["schema"] != 1 or data["mesh_sha256"] != sha256(mesh).hexdigest():
        raise InvalidModel("该选区的拓扑与网格不匹配。")
    faces: dict[int, list[Side]] = {}
    exterior: set[Side] = set()
    for face in data["faces"]:
        sides = [(n, s) for n, s in face["sides"]]
        if face["body"] != 1 or face["id"] in faces or not sides:
            raise InvalidModel("无法确认单实体的面归属。")
        faces[face["id"]] = sides
        for pair in sides:
            if not 1 <= pair[1] <= 4 or pair in exterior:
                raise InvalidModel("单元侧重复或编号无效。")
            exterior.add(pair)
    if not faces:
        raise InvalidModel("该网格缺少可追溯的表面。")
    last = max(faces)
    selected: set[Side] = set()
    for label in ids:
        if label > last:
            cell, side = divmod(label - last - 1, 4)
            group = [(cell + 1, side + 1)]
        else:
            group = faces.get(label, [])
        if not group or any(x not in exterior or x in selected for x in group):
            raise InvalidModel("选面重复、已失效或不在当前外表面。")
        selected.update(group)
    nodes: set[int] = set()
    # 从 INP 独立重建外表面。不能让内部共享面被当作固定支承。
    boundary: dict[tuple[int, ...], Side | None] = {}
    _, header, section = mesh.partition(b"*ELEMENT,")
    if not header:
        raise InvalidModel("缺少实体网格。")
    for line in section.splitlines()[1:]:
        cell_label, _, rest = line.partition(b",")
        element = int(cell_label)
        row = [int(v) for v in rest.split(b",")]
        if len(row) not in (4, 10):
            raise InvalidModel("支承只支持一次或二次四面体。")
        for side, indices in enumerate(_SIDES, 1):
            key = tuple(sorted(row[i] for i in indices[:3]))
            if key in boundary:
                if boundary[key] is None:
                    raise InvalidModel("多个实体单元重复共面。")
                boundary[key] = None
            else:
                boundary[key] = (element, side)
            if (element, side) in selected:
                nodes.update(row[i] for i in indices if i < len(row))
    if {
        pair for pair in boundary.values() if pair is not None
    } != exterior or not nodes:
        raise InvalidModel("面映射未完整覆盖网格外表面。")
    return sorted(selected), sorted(nodes)


def _assembly_selected(
    ids: list[int], topology: bytes, mesh: bytes, solids: int
) -> tuple[list[Side], list[int]]:
    """独立实体模态，逐连通体检查完整固定面，拒绝缺失或局部单元侧。"""
    faces = connector_geometry.inspect(mesh, topology, solids)
    if len(ids) != len(set(ids)) or set(ids).difference(faces):
        raise InvalidModel("独立实体模态只接受当前网格上不重复的完整 CAD 面。")
    missing = set(range(1, solids + 1)).difference(faces[i].body for i in ids)
    if missing:
        names = "、".join(map(str, sorted(missing)))
        raise InvalidModel(f"实体 {names} 未指定完整固定面，请逐体复核。")
    return (
        sorted(pair for i in ids for pair in faces[i].triangles),
        sorted({n for i in ids for n in faces[i].nodes}),
    )


def support_deck(workspace: Path, spec: SurfaceInput) -> str:
    if not spec.name.isprintable():
        raise InvalidModel("请检查输入文件名。")
    root = step_mesh.mesh_root(workspace)
    try:
        summary, mesh = step_mesh.read_mesh(root, spec.mesh_id)
        topology = step_mesh.read_topology(root, spec.mesh_id)
    except LookupError as exc:
        raise InvalidModel(
            "本机缺少原网格归档，请用相同设置重新生成并复核选区。"
        ) from exc
    except step_mesh.DamagedMesh as exc:
        raise InvalidModel("本机网格归档已损坏，请重新生成。") from exc
    if (
        not 1 <= summary.solids <= 64
        or summary.input_sha256 != spec.input_sha256
        or summary.mesh_sha256 != spec.mesh_sha256
        or sha256(topology).hexdigest() != spec.topology_sha256
    ):
        raise InvalidModel("实体数、几何、网格或拓扑已改变，请重新选择支承。")
    try:
        if summary.solids == 1:
            sides, labels = _selected(spec.ids, topology, mesh)
        else:
            sides, labels = _assembly_selected(spec.ids, topology, mesh, summary.solids)
    except InvalidModel:
        raise
    except (KeyError, TypeError, IndexError, ValueError) as exc:
        raise InvalidModel("无法读取该网格的单元面映射。") from exc
    ids = sorted(spec.ids)
    bound = json.dumps([ids, sides, labels], separators=(",", ":")).encode("ascii")
    if sha256(bound).hexdigest() != spec.selection_sha256:
        raise InvalidModel("所选面、单元侧或节点集合与本机复核不符。")
    rows = [
        "** STEP SHA256 " + spec.input_sha256,
        "** MESH SHA256 " + spec.mesh_sha256,
        "** MESH ID " + spec.mesh_id,
        "** TOPOLOGY SHA256 " + spec.topology_sha256,
        "** SUPPORT SHA256 " + spec.selection_sha256,
        "** N mm s tonne",
    ]
    if summary.solids > 1:
        rows.append(
            f"** {summary.solids} INDEPENDENT BODIES, NO CONTACT, UNIFORM MATERIAL"
        )
    for i in range(0, len(ids), 16):
        rows.append("** FACE IDS " + ",".join(map(str, ids[i : i + 16])))
    rows.extend([mesh.decode("ascii").rstrip(), "*NSET,NSET=FIXED"])
    for i in range(0, len(labels), 12):
        rows.append(",".join(map(str, labels[i : i + 12])))
    rows.extend(
        [
            "*MATERIAL,NAME=MAT",
            "*ELASTIC",
            f"{spec.young_mpa},{spec.poisson}",
            "*DENSITY",
            str(spec.density_kg_m3 * 1e-12),
            "*SOLID SECTION,ELSET=SOLID,MATERIAL=MAT",
            "*BOUNDARY",
            "FIXED,1,3",
            "*STEP",
            "*FREQUENCY",
            str(spec.modes),
            "*NODE FILE",
            "U",
            "*END STEP",
            "",
        ]
    )
    return "\n".join(rows)
