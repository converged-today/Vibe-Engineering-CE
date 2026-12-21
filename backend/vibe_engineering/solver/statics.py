"""独立实体 STEP 小变形静力。只由核实过的网格、外表面和数值参数生成输入。"""

import math
from collections import defaultdict
from dataclasses import dataclass
from hashlib import sha256

from . import connector_geometry, model_input, step_mesh
from .contact_geometry import _cross, _minus
from .model_input import Deck, Dof, InvalidModel, Vector, _fmt
from .statics_materials import (
    Bodies,
    add_weight,
    partition,
    resolve,
    sections,
    separate,
)
from .statics_results import OUTPUTS, extract, read_field
from .statics_schema import (
    Candidate,
    Conditions,
    Face,
    FieldData,
    Force,
    Frozen,
    Resolved,
    Results,
    StaticDeck,
)
from .step_mesh import MeshSummary
from .step_topology import MAX_TOPOLOGY

__all__ = [
    "OUTPUTS",
    "Candidate",
    "Conditions",
    "FieldData",
    "Frozen",
    "Results",
    "build",
    "detect",
    "extract",
    "inspect_mesh",
    "read_field",
    "validate_settings",
]


@dataclass
class _Patch:
    nodes: tuple[int, ...]
    area: float
    inward: Vector


@dataclass
class _Geometry:
    candidate: Candidate
    points: list[Vector]
    cells: list[tuple[str, list[int]]]
    patches: dict[int, list[_Patch]]
    face_ids: dict[tuple[int, int], int]
    bodies: Bodies


def _inspect(
    mesh_id: str, mesh: bytes, topology: bytes, summary: MeshSummary | None = None
) -> _Geometry:
    if len(mesh) > model_input.MAX_INPUT or len(topology) > MAX_TOPOLOGY:
        raise InvalidModel("静力网格或拓扑超过限制。")
    mh, th = sha256(mesh).hexdigest(), sha256(topology).hexdigest()
    if summary:
        try:
            expected = step_mesh._identity(
                summary.input_sha256,
                summary.requested_size_mm,
                summary.order,
                summary.fineness,
                strategy=summary.strategy,
            )
        except step_mesh.DamagedMesh as exc:
            raise InvalidModel("请检查静力 STEP 网格划分策略。") from exc
        if (
            summary.mesh_sha256 != mh
            or summary.topology_sha256 != th
            or mesh_id != expected
        ):
            raise InvalidModel("请检查静力 STEP 网格及拓扑摘要。")
    try:
        faces = connector_geometry.inspect(
            mesh, topology, summary.solids if summary else None
        )
        model = model_input._Input()
        for _, key, args, rows in model_input._cards(mesh.decode("ascii")):
            model.card(key, args, rows)
        points = list(model.nodes.values())
        cells = list(model.elements.values())
        element_type = cells[0][0]
        if (
            list(model.nodes) != list(range(1, len(points) + 1))
            or list(model.elements) != list(range(1, len(cells) + 1))
            or summary
            and (
                summary.nodes != len(points)
                or summary.elements != len(cells)
                or summary.element_type != element_type
                or (summary.order, element_type) not in ((1, "C3D4"), (2, "C3D10"))
            )
        ):
            raise InvalidModel("静力网格编号、数量或单元类型不符。")
        patches: dict[int, list[_Patch]] = {}
        face_ids: dict[tuple[int, int], int] = {}
        candidates = []
        for f in faces.values():
            parts: list[_Patch] = []
            for side, tri in f.triangles.items():
                face_ids[side] = f.id
                a, b, c = (model.nodes[n] for n in tri[:3])
                normal = _cross(_minus(b, a), _minus(c, a))
                norm = math.hypot(*normal)
                # step_topology 中 S1 和 S4 的三个角点按内法向排列。
                k = (1 if side[1] in (1, 4) else -1) / norm
                parts.append(
                    _Patch(tri, norm / 2, (k * normal[0], k * normal[1], k * normal[2]))
                )
            area = math.fsum(p.area for p in parts)
            center = [
                math.fsum(
                    p.area * model.nodes[n][d] for p in parts for n in p.nodes[:3]
                )
                / (3 * area)
                for d in range(3)
            ]
            candidates.append(
                Face(
                    id=f.id,
                    body=f.body,
                    kind=f.kind,
                    side_count=len(parts),
                    node_count=len(f.nodes),
                    area_mm2=area,
                    center_mm=center,
                )
            )
            patches[f.id] = parts
        digest = sha256(f"statics-v1:{mesh_id}:{mh}:{th}".encode()).hexdigest()
        candidate = Candidate(
            mesh_id=mesh_id,
            mesh_sha256=mh,
            topology_sha256=th,
            candidate_sha256=digest,
            bodies=sorted({f.body for f in candidates}),
            element_type="C3D10" if element_type == "C3D10" else "C3D4",
            faces=candidates,
        )
        bodies = partition(points, cells, face_ids, candidates)
        separate(points, cells, bodies.elements)
        return _Geometry(candidate, points, cells, patches, face_ids, bodies)
    except InvalidModel:
        raise
    except (ValueError, ArithmeticError, LookupError, RecursionError) as exc:
        raise InvalidModel("静力分析需要独立实体 STEP 网格和完整的面拓扑。") from exc


def detect(summary: MeshSummary, mesh: bytes, topology: bytes) -> Candidate:
    return _inspect(summary.mesh_id, mesh, topology, summary).candidate


def inspect_mesh(mesh_id: str, mesh: bytes, topology: bytes) -> Candidate:
    return _inspect(mesh_id, mesh, topology).candidate


def _loads(
    g: _Geometry, s: Conditions, fixed: set[Dof], materials: list[Resolved]
) -> dict[Dof, float]:
    result: dict[Dof, float] = defaultdict(float)
    for item in s.loads:
        group = [p for i in item.faces for p in g.patches[i]]
        area = math.fsum(p.area for p in group)
        for p in group:
            traction = (
                [v / area for v in item.force_n]
                if isinstance(item, Force)
                else [v * item.pressure_mpa for v in p.inward]
            )
            # 直边六节点三角面的角点形函数积分为零，中间节点各分得 1/3。
            for node in p.nodes[-3:]:
                for d, v in enumerate(traction, 1):
                    result[node, d] += p.area * v / 3
    if s.gravity:
        add_weight(g.cells, g.bodies, materials, result)
    loads = {key: float(_fmt(v)) for key, v in result.items() if v}
    if not loads.keys() - fixed:
        raise InvalidModel("载荷抵消或全部落在固定节点，请核对面与方向。")
    return loads


def _deck(g: _Geometry, s: Conditions, materials: list[Resolved]) -> StaticDeck:
    fixed = {
        (n, d)
        for i in s.support_faces
        for p in g.patches[i]
        for n in p.nodes
        for d in range(1, 4)
    }
    supported = {g.bodies.nodes[n - 1] for n, _ in fixed}
    missing = set(g.candidate.bodies) - supported
    if missing:
        raise InvalidModel(f"实体 {min(missing)} 没有固定面，请逐体设置支承。")
    loads = _loads(g, s, fixed, materials)
    stamp = sha256(s.model_dump_json().encode()).hexdigest()[:32].upper()
    nset = "SOLID" + stamp
    lines = ["*HEADING", "VE personal solid - statics " + stamp, "*NODE,NSET=" + nset]
    lines.extend(
        f"{i}," + ",".join(map(_fmt, point)) for i, point in enumerate(g.points, 1)
    )
    lines.append("*ELEMENT,TYPE=" + g.candidate.element_type + ",ELSET=SOLID")
    lines.extend(
        f"{i}," + ",".join(map(str, conn)) for i, (_, conn) in enumerate(g.cells, 1)
    )
    lines.extend(sections(s, g.bodies, materials))
    lines.append("*BOUNDARY")
    lines.extend(f"{n},{d},{d}" for n, d in sorted(fixed))
    lines.extend(["*STEP", "*STATIC", "*CLOAD"])
    lines.extend(f"{n},{d},{_fmt(v)}" for (n, d), v in sorted(loads.items()))
    lines.extend(
        [
            "*NODE PRINT,NSET=" + nset,
            "U,RF",
            "*NODE FILE",
            "U",
            "*EL FILE",
            "S",
            "*END STEP",
            "",
        ]
    )
    raw = "\n".join(lines).encode("ascii")
    if len(raw) > 8 * 1024**2:
        raise InvalidModel("静力输入超过 8 MiB，请简化模型。")
    return StaticDeck(
        raw,
        "static",
        0,
        g.points,
        g.cells,
        fixed,
        loads,
        g.face_ids,
        g.bodies.nodes,
        g.bodies.elements,
        g.bodies.volumes,
    )


def _prepare(g: _Geometry, settings: Conditions) -> tuple[Frozen, Deck]:
    s = Conditions.model_validate(settings.model_dump(), strict=True)
    if (
        s.mesh_id != g.candidate.mesh_id
        or s.candidate_sha256 != g.candidate.candidate_sha256
    ):
        raise InvalidModel("静力工况与原网格或候选不符，请重新复核。")
    if any(
        i not in g.patches
        for ids in [s.support_faces, *(item.faces for item in s.loads)]
        for i in ids
    ):
        raise InvalidModel("支承面或加载面不属于当前网格。")
    materials = resolve(s, g.bodies)
    deck = _deck(g, s, materials)
    fingerprint = sha256(s.model_dump_json().encode() + deck.normalized).hexdigest()
    model = Frozen(
        **g.candidate.model_dump(),
        model_id="statics-" + fingerprint,
        settings=s,
        input_sha256=sha256(deck.normalized).hexdigest(),
        nodes=len(g.points),
        elements=len(g.cells),
        constrained_dofs=len(deck.fixed),
        support_nodes=len(deck.fixed) // 3,
        loaded_nodes=len({n for n, _ in deck.loads}),
        resolved_materials=materials or None,
        applied_n=[
            math.fsum(v for (_, d), v in deck.loads.items() if d == axis)
            for axis in range(1, 4)
        ],
    )
    if len(model.model_dump_json().encode()) > 1024**2:
        raise InvalidModel("静力冻结记录超过 1 MiB，请简化模型。")
    return model, deck


def validate_settings(
    mesh_id: str, mesh: bytes, topology: bytes, settings: Conditions
) -> None:
    _prepare(_inspect(mesh_id, mesh, topology), settings)


def build(
    summary: MeshSummary, mesh: bytes, topology: bytes, settings: Conditions
) -> tuple[Frozen, Deck]:
    return _prepare(_inspect(summary.mesh_id, mesh, topology, summary), settings)
