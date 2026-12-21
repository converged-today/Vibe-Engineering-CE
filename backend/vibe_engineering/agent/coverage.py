"""AC-068 只读检查。仅处理已选中的公开摘要，不读取路径、不绑定工程对象。"""

import json
from collections import defaultdict
from hashlib import sha256
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from vibe_engineering.solver.step_topology import _SIDES

TOOL_ID = "example.support-coverage"
TOOL_VERSION = "1.0.0"
_DOFS = {"UX", "UY", "UZ"}

type Label = Annotated[int, Field(gt=0)]
type Id = Annotated[str, Field(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,95}$")]
type Digest = Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]
type Center = Annotated[list[float], Field(min_length=3, max_length=3)]
type FaceGroup = Annotated[list[Label], Field(min_length=1)]


class _Summary(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)


class _Hole(_Summary):
    hole_id: Id
    center_mm: Center
    # 外层是互斥候选，内层是必须共同覆盖的面（包括拆面）。
    candidates: list[FaceGroup]


class _Expected(_Summary):
    type: Literal["cad.namedRegions"]
    unit: Literal["mm"]
    project_id: Id
    assembly_revision: Id
    instance_id: Id
    object_id: Id
    design_revision: Id
    body_id: Id
    holes: list[_Hole] = Field(min_length=1)


class _Side(_Summary):
    face: Label
    element: Label
    side: int = Field(ge=1, le=4)

    @property
    def key(self) -> tuple[int, int]:
        return self.element, self.side


class _MeshSide(_Side):
    hole_center_mm: Center
    connectivity: list[Label] = Field(min_length=4, max_length=10)


class _Mesh(_Summary):
    type: Literal["cae.meshRevision"]
    unit: Literal["mm"]
    expected_sha256: Digest
    mesh_revision: Id
    element_type: Literal["C3D4", "C3D10"]
    sides: list[_MeshSide]


class _FixedSide(_Side):
    nodes: list[Label]
    dofs: list[Literal["UX", "UY", "UZ"]]


class _Constraints(_Summary):
    type: Literal["cae.boundarySet"]
    unit: Literal["mm"]
    mesh_revision: Id
    mesh_sha256: Digest
    case_id: Id
    revision: Id
    mode: Literal["mounted_modal", "free_modal"]
    supports: list[_FixedSide]


class _Inputs(_Summary):
    expected: _Expected
    mesh: _Mesh
    constraints: _Constraints


def _canonical(value: object) -> bytes:
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode()


def _digest(value: object) -> str:
    return sha256(_canonical(value)).hexdigest()


def _positions(holes: list[_Hole]) -> dict[int, Center]:
    if len({h.hole_id for h in holes}) != len(holes) or len(
        {tuple(h.center_mm) for h in holes}
    ) != len(holes):
        raise ValueError("孔位标识或装配位置重复。")
    positions: dict[int, Center] = {}
    for hole in holes:
        groups: set[frozenset[int]] = set()
        for candidate in hole.candidates:
            group = frozenset(candidate)
            if len(group) != len(candidate) or group in groups:
                raise ValueError(f"{hole.hole_id} 的候选或面重复。")
            groups.add(group)
            for face in group:
                if positions.setdefault(face, hole.center_mm) != hole.center_mm:
                    raise ValueError(f"{hole.hole_id} 与其他孔共用 CAD 面。")
    return positions


def _side_evidence(data: _Inputs) -> dict[int, list[dict[str, Any]]]:
    positions = _positions(data.expected.holes)
    fixed = {s.key: s for s in data.constraints.supports}
    if len(fixed) != len(data.constraints.supports):
        raise ValueError("固定支承重复引用单元侧。")
    free = data.constraints.mode == "free_modal"
    if free and fixed:
        raise ValueError("自由模态不能包含固定支承。")

    by_face: dict[int, list[dict[str, Any]]] = defaultdict(list)
    elements: dict[int, list[int]] = {}
    seen: set[tuple[int, int]] = set()
    triangles: set[frozenset[int]] = set()
    edges: dict[frozenset[int], int] = {}
    midpoints: dict[int, frozenset[int]] = {}
    corners: set[int] = set()
    quadratic = data.mesh.element_type == "C3D10"
    size = 10 if quadratic else 4
    for side in data.mesh.sides:
        if positions.get(side.face) != side.hole_center_mm:
            raise ValueError(f"面 {side.face} 与预期装配孔位不符。")
        conn = side.connectivity
        if (
            len(conn) != size
            or len(set(conn)) != size
            or elements.setdefault(side.element, conn) != conn
        ):
            raise ValueError(f"单元 {side.element} 的连接与类型或其他侧不符。")
        indices = _SIDES[side.side - 1]
        nodes = [conn[i] for i in indices[: 6 if quadratic else 3]]
        triangle = frozenset(nodes[:3])
        if side.key in seen or triangle in triangles:
            raise ValueError("单元侧或表面三角形重复。")
        seen.add(side.key)
        triangles.add(triangle)
        if quadratic:
            corners.update(nodes[:3])
            for i, mid in enumerate(nodes[3:]):
                edge = frozenset((nodes[i], nodes[(i + 1) % 3]))
                if (
                    edges.setdefault(edge, mid) != mid
                    or midpoints.setdefault(mid, edge) != edge
                ):
                    raise ValueError(f"面 {side.face} 的边与中间节点不相容。")
        support = fixed.pop(side.key, None)
        if support is not None and (
            support.face != side.face
            or len(set(support.nodes)) != len(support.nodes)
            or len(set(support.dofs)) != len(support.dofs)
            or not set(support.nodes) <= set(nodes)
        ):
            raise ValueError(f"面 {side.face} 的固定选区重复或越界。")
        actual = support.nodes if support else []
        dofs = support.dofs if support else []
        by_face[side.face].append(
            {
                "element": side.element,
                "side": side.side,
                "nodes": nodes,
                "mid_nodes": nodes[3:],
                "fixed_nodes": actual,
                "dofs": dofs,
                "missing_nodes": [] if free else sorted(set(nodes) - set(actual)),
                "missing_dofs": [] if free else sorted(_DOFS.difference(dofs)),
            }
        )
    if not corners.isdisjoint(midpoints):
        raise ValueError("表面角点与中间节点混用。")
    if fixed:
        raise ValueError("固定支承引用了当前网格摘要之外的单元侧。")
    return by_face


def inspect_coverage(payload: dict[str, Any]) -> dict[str, Any]:
    """检查三个清单端口。摘要不一致或结构错误抛 ValueError，缺孔返回定位证据。"""
    try:
        data = _Inputs.model_validate(payload)
    except ValidationError as exc:
        field = ".".join(map(str, exc.errors(include_input=False)[0]["loc"]))
        raise ValueError(f"支承检查输入字段缺失或无效：{field}") from exc
    expected, mesh, constraints = data.expected, data.mesh, data.constraints
    if mesh.expected_sha256 != _digest(payload["expected"]):
        raise ValueError("装配位置或 CAD 选区摘要与网格来源不符。")
    if (
        constraints.mesh_revision != mesh.mesh_revision
        or constraints.mesh_sha256 != _digest(payload["mesh"])
    ):
        raise ValueError("固定支承与网格版本或摘要不符。")

    by_face = _side_evidence(data)
    free = constraints.mode == "free_modal"
    holes = []
    missing, ambiguous = [], []
    for hole in expected.holes:
        faces = {
            face: by_face.get(face, []) for group in hole.candidates for face in group
        }
        if free:
            state = "not_applicable"
        elif len(hole.candidates) > 1:
            state = "ambiguous"
            ambiguous.append(hole.hole_id)
        elif not faces or any(not sides for sides in faces.values()):
            state = "missing_face" if not faces else "missing_side"
            missing.append(hole.hole_id)
        elif any(
            s["missing_nodes"] or s["missing_dofs"]
            for sides in faces.values()
            for s in sides
        ):
            state = "incomplete_support"
            missing.append(hole.hole_id)
        else:
            state = "covered"
        holes.append(
            {
                **hole.model_dump(),
                "status": state,
                "faces": [
                    {"face": face, "sides": sides} for face, sides in faces.items()
                ],
            }
        )

    total = len(holes)
    if free:
        status, coverage = "not_applicable", "不适用"
    elif ambiguous:
        status, coverage = "ambiguous", "待确认"
    else:
        status = "incomplete" if missing else "complete"
        coverage = f"{total - len(missing)}/{total}"
    result = {
        "tool_id": TOOL_ID,
        "tool_version": TOOL_VERSION,
        "input_sha256": _digest(payload),
        "expected_sha256": mesh.expected_sha256,
        "mesh_sha256": constraints.mesh_sha256,
        "constraints_sha256": _digest(payload["constraints"]),
        "location": {
            **expected.model_dump(exclude={"holes", "type"}),
            "mesh_revision": mesh.mesh_revision,
            "element_type": mesh.element_type,
            "case_id": constraints.case_id,
            "constraint_revision": constraints.revision,
            "mode": constraints.mode,
        },
        "type": "engineering.checkResult",
        "unit": "1",
        "status": status,
        "coverage": coverage,
        "missing": missing,
        "ambiguous": ambiguous,
        "holes": holes,
    }
    return {**result, "output_sha256": _digest(result)}


def export_coverage(payload: dict[str, Any]) -> bytes:
    """固定 JSON 导出，只从重新检查的输入生成，不接收文件路径或外部结论。"""
    return _canonical(inspect_coverage(payload))
