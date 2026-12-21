"""跨版本 STEP 固定支承只读预检。没有保存、投递和求解入口。"""

import json
import math
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from typing import Annotated, Any, Literal

from pydantic import Field

from . import connector_geometry as geo
from . import model_input as inp
from . import step_mesh
from .contact_geometry import Digest, Label, Strict
from .model_input import InvalidModel
from .topology_mapping_geometry import TOL, Region, regions

type FaceIds = Annotated[
    list[Label], Field(min_length=1, max_length=4 * inp.MAX_ELEMENTS)
]
ALGORITHM = "step-support-v1"


class Mesh(Strict):
    mesh_id: Digest
    input_sha256: Digest
    mesh_sha256: Digest
    topology_sha256: Digest
    source_unit: str
    element_type: Literal["C3D4", "C3D10"]
    elements: Label
    nodes: Label


class Pick(Strict):
    label: str
    ids: FaceIds


class Review(Strict):
    review_sha256: Digest
    selections: list[Pick] = Field(min_length=1, max_length=4 * inp.MAX_ELEMENTS)
    target_selection_sha256: Digest


class InstancePair(Strict):
    source_body: Label
    target_body: Label
    transform_sha256: Digest


class MappingInput(Strict):
    source: Mesh
    target: Mesh
    ids: FaceIds
    selection_sha256: Digest
    pairs: list[InstancePair] | None = Field(default=None, min_length=1, max_length=64)
    review: Review | None = None


def _digest(data: object) -> str:
    return sha256(
        json.dumps(data, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


@dataclass
class Surface:
    faces: dict[int, geo.Face]
    points: geo.Points

    def evidence(self, ids: list[int]) -> dict[str, Any]:
        sides: list[geo.Side] = []
        nodes: set[int] = set()
        mids: set[int] = set()
        for i in ids:
            f = self.faces[i]
            sides.extend(f.triangles)
            nodes.update(f.nodes)
            mids.update(n for tri in f.triangles.values() for n in tri[3:])
        if len(set(ids)) != len(ids) or len(sides) != len(set(sides)):
            raise InvalidModel("选区包含重复 CAD 面或单元侧。")
        # 与浏览器分别按 INP 标签归一化，包含直边二阶中间节点，固定 UX/UY/UZ。
        return {
            "ids": sorted(ids),
            "sides": len(sides),
            "nodes": len(nodes),
            "corners": len(nodes - mids),
            "mids": len(mids),
            "corner_sha256": _digest(sorted(nodes - mids)),
            "mid_sha256": _digest(sorted(mids)),
            "dofs": 3 * len(nodes),
            # 与 surface_support.support_deck 冻结时的选区摘要一致。
            "selection_sha256": _digest([sorted(ids), sorted(sides), sorted(nodes)]),
            "dof_sha256": _digest([[n, 1, 3] for n in sorted(nodes)]),
        }


def _read(root: Path, ref: Mesh) -> Surface:
    summary, raw = step_mesh.read_mesh(root, ref.mesh_id)
    if summary.order != (2 if ref.element_type == "C3D10" else 1) or any(
        getattr(summary, k) != v for k, v in ref.model_dump().items()
    ):
        raise InvalidModel(
            "实体数、STEP、网格、单位或面拓扑与本机版本不符，请重新选择。"
        )
    topology = step_mesh.read_topology(root, ref.mesh_id)
    if sha256(topology).hexdigest() != ref.topology_sha256:
        raise step_mesh.DamagedMesh
    # 与连接器共用外边界复核。逐单元重建 S1…S4，检查边中点、连通性和全覆盖。
    faces = geo.inspect(raw, topology, summary.solids)
    if set(faces) != set(range(1, len(faces) + 1)):
        raise InvalidModel("CAD 面编号与本机面拓扑不符。")
    model = inp._Input()
    for _, key, args, rows in inp._cards(raw.decode("ascii")):
        model.card(key, args, rows)
    if (
        len(model.nodes) != ref.nodes
        or len(model.elements) != ref.elements
        or any(kind != ref.element_type for kind, _ in model.elements.values())
    ):
        raise InvalidModel("单元类型、单元数或节点数与该版本登记不符。")
    return Surface(faces, model.nodes)


def _row(
    old: Region, candidates: list[Region], src: Surface, dst: Surface
) -> dict[str, Any]:
    exact = [r for r in candidates if old.matches(r)]
    row: dict[str, Any] = {
        "label": old.label,
        "source": {**old.describe(), **src.evidence(old.ids)},
        "target": None,
        "status": "缺失",
        "alternatives": [],
    }
    if len(exact) > 1:
        row["status"] = "歧义"
        row["alternatives"] = [r.ids for r in exact]
    if len(exact) != 1:
        return row
    found = exact[0]
    row["target"] = {**found.describe(), **dst.evidence(found.ids)}
    # 对称位置仅用于提醒操作者重选，绝不能替换安装中心或补缺孔。
    alternatives = [
        r.ids
        for r in candidates
        if r is not found
        and old.same_shape(r)
        and abs(math.hypot(*old.center) - math.hypot(*r.center)) <= TOL
    ]
    row["alternatives"] = alternatives
    if len(found.ids) > len(old.ids):
        row["status"] = "拆分"
    elif len(found.ids) < len(old.ids):
        row["status"] = "合并"
    elif alternatives:
        row["status"] = "歧义"
    else:
        row["status"] = "唯一匹配"
    return row


def preflight(
    workspace: Path, spec: MappingInput, gmsh: Path | None = None
) -> dict[str, Any]:
    if spec.source.mesh_id == spec.target.mesh_id:
        raise InvalidModel("请选用不同网格版本。")
    if spec.source.source_unit != spec.target.source_unit:
        raise InvalidModel("源件与目标文件单位不同，请先核实并统一单位。")
    if len(set(spec.ids)) != len(spec.ids):
        raise InvalidModel("源支承面重复。")
    root = step_mesh.mesh_root(workspace)
    src = _read(root, spec.source)
    if not set(spec.ids) <= src.faces.keys():
        raise InvalidModel("源支承须使用完整 CAD 孔壁或平面，不能沿用局部单元侧。")
    source = src.evidence(spec.ids)
    if source["selection_sha256"] != spec.selection_sha256:
        raise InvalidModel("源支承面、单元侧、完整节点或固定自由度不符。")
    dst = _read(root, spec.target)
    assembly = any(f.body != 1 for mesh in (src, dst) for f in mesh.faces.values())
    extra: dict[str, Any] = {}
    if assembly:
        from .assembly_mapping import pair_instances
        from .freeform import compare

        extra, rows = pair_instances(
            src, dst, spec, compare(root, gmsh, src, dst, spec)
        )
    else:
        if spec.pairs is not None:
            raise InvalidModel("单实体支承不接受装配配对。")
        selected = regions(src.faces, src.points, spec.ids)
        candidates = regions(dst.faces, dst.points, None)
        rows = [_row(region, candidates, src, dst) for region in selected]
    missing = [r["label"] for r in rows if r["target"] is None]
    target_ids = [i for r in rows if r["target"] for i in r["target"]["ids"]]
    target = dst.evidence(target_ids)
    result: dict[str, Any] = {
        "algorithm": "step-assembly-support-v1" if assembly else ALGORITHM,
        **extra,
        "coverage": f"{len(rows) - len(missing)}/{len(rows)}",
        "missing": missing,
        "positions": rows,
        "source": {**spec.source.model_dump(), "support": source},
        "target": {**spec.target.model_dump(), "support": target},
    }
    token = _digest(result)
    result.update(review_sha256=token, reviewed=False)
    if spec.review:
        review = spec.review
        if token != review.review_sha256:
            raise InvalidModel("网格版本、选区或映射依据已改变，旧确认失效。")
        if missing:
            raise InvalidModel(
                f"安装位置覆盖 {result['coverage']}，{'、'.join(missing)} 无有效匹配。"
            )
        expected = [{"label": r["label"], "ids": r["target"]["ids"]} for r in rows]
        if [p.model_dump() for p in review.selections] != expected:
            raise InvalidModel("逐项重选与安装位置不符，请核对歧义、重复或遗漏的面。")
        if review.target_selection_sha256 != target["selection_sha256"]:
            raise InvalidModel("目标面、单元侧、完整节点或固定自由度不符。")
        result.update(reviewed=True, ids=target["ids"])
    return result
