"""多实体、非共节点、无摩擦法向压紧。只导出白名单重建的静力输入。"""

import math
from collections import defaultdict
from hashlib import sha256

from .assembly_geometry import Assembly, inspect
from .assembly_results import OUTPUTS, extract
from .assembly_schema import Candidate, Conditions, Frozen, Results
from .model_input import MAX_INPUT, Deck, InvalidModel, _fmt, _geometry
from .step_mesh import MeshSummary

__all__ = [
    "OUTPUTS",
    "Candidate",
    "Conditions",
    "Frozen",
    "Results",
    "build",
    "detect",
    "extract",
    "inspect_mesh",
]


def inspect_mesh(mesh_id: str, mesh: bytes, topology: bytes) -> Candidate:
    """离线按封存的纯网格与真实外单元侧重建相同候选。"""
    return inspect(mesh_id, mesh, topology).candidate


def detect(summary: MeshSummary, mesh: bytes, topology: bytes) -> Candidate:
    return inspect(summary.mesh_id, mesh, topology, summary).candidate


def _confirm(a: Assembly, settings: Conditions) -> None:
    c = a.candidate
    if settings.mesh_id != c.mesh_id or settings.candidate_sha256 != c.candidate_sha256:
        raise InvalidModel("装配网格、拓扑或检测结果已更改，须逐对重新复核。")
    if not settings.confirmed or not all(p.confirmed for p in settings.pairs):
        raise InvalidModel("请逐对复核接触，并确认全部实体的材料、导向、支承与载荷。")
    reviewed = {(p.master_face, p.slave_face) for p in settings.pairs}
    if len(reviewed) != len(settings.pairs) or reviewed != {
        (p.master_face, p.slave_face) for p in c.pairs
    }:
        raise InvalidModel("复核的主从面重复、缺失或与当前装配接触候选不符。")
    if settings.support_face != c.support_face or settings.load_face != c.load_face:
        raise InvalidModel(
            f"支承、载荷与装配压紧路径冲突，请核对支承面 {c.support_face}、加载面 {c.load_face}。"
        )
    # 从侧积分点只按单元/侧编号标识，同一从侧不能归属两对。
    if len({p.slave_face for p in c.pairs}) != len(c.pairs):
        raise InvalidModel("从面重复关联，接触积分点归属不明确，请先分割接触面。")
    area = min(a.geometry.faces[i].area for i in (c.support_face, c.load_face))
    area = min(area, *(p.area_mm2 for p in c.pairs))
    if not 1e-7 <= settings.force_n / (area * settings.young_mpa) <= 1e-3:
        raise InvalidModel(
            "压紧力超出小变形范围，请按最小界面面积核对 1e-7 ≤ F/(A E) ≤ 0.001。"
        )


def _deck(a: Assembly, settings: Conditions, penalty: float) -> Deck:
    c = a.candidate
    faces = a.geometry.faces
    fixed = {(n, 3) for n in faces[c.support_face].nodes}
    for guide in c.guides:
        fixed.update(((guide.xy_node, 1), (guide.xy_node, 2), (guide.y_node, 2)))
    top = faces[c.load_face]
    loads: dict[tuple[int, int], float] = defaultdict(float)
    for side, tri in top.triangles.items():
        for n in tri:
            loads[n, 3] -= settings.force_n * top.areas[side] / (3 * top.area)
    if fixed.intersection(loads) or not math.isclose(
        -math.fsum(loads.values()), settings.force_n, rel_tol=1e-10
    ):
        raise InvalidModel("压紧力与支承冲突或等效节点合力不符。")
    # 刚体旋转到解算局部系，保留原网格标签和原单元侧。仅舍去坐标转换舍入噪声。
    points = []
    for p in a.points:
        x, y, z = (float(_fmt(v)) if abs(v) > a.geometry.tol / 100 else 0.0 for v in p)
        points.append((x, y, z))
    cells = list(a.geometry.model.elements.values())
    for kind, cell in cells:
        _geometry(kind, [points[n - 1] for n in cell])
    lines = ["*HEADING", "VE personal solid - assembly pressure", "*NODE,NSET=ALL"]
    lines.extend(f"{n}," + ",".join(map(_fmt, p)) for n, p in enumerate(points, 1))
    lines.append("*ELEMENT,TYPE=C3D4,ELSET=SOLID")
    lines.extend(
        f"{e}," + ",".join(map(str, nodes)) for e, (_, nodes) in enumerate(cells, 1)
    )
    lines.extend(
        [
            "*MATERIAL,NAME=ISO",
            "*ELASTIC",
            f"{_fmt(settings.young_mpa)},{_fmt(settings.poisson)}",
            "*SOLID SECTION,ELSET=SOLID,MATERIAL=ISO",
            "*SURFACE INTERACTION,NAME=LAW",
            "*SURFACE BEHAVIOR,PRESSURE-OVERCLOSURE=LINEAR",
            _fmt(penalty),
        ]
    )
    for i, pair in enumerate(c.pairs, 1):
        for name, face in (("M", pair.master_face), ("S", pair.slave_face)):
            lines.append(f"*SURFACE,TYPE=ELEMENT,NAME={name}{i}")
            lines.extend(f"{e},S{s}" for e, s in sorted(faces[face].triangles))
        lines.extend(
            ["*CONTACT PAIR,INTERACTION=LAW,TYPE=SURFACE TO SURFACE", f"S{i},M{i}"]
        )
    lines.append("*BOUNDARY")
    lines.extend(f"{n},{d},{d}" for n, d in sorted(fixed))
    # 斜面导向同时承担横向反力。先加载一半，更新实际接触区，再加载到全载。
    increments = "0.5,1.,1.E-5,0.5" if c.inclined else "1.,1.,1.E-5,1."
    frequency = ",FREQUENCY=2" if c.inclined else ""
    lines.extend(["*STEP", "*STATIC", increments, "*CLOAD"])
    lines.extend(f"{n},3,{_fmt(value)}" for (n, _), value in sorted(loads.items()))
    lines.extend(
        [f"*NODE PRINT{frequency},NSET=ALL", "U,RF", f"*NODE FILE{frequency}", "U"]
    )
    for i in range(1, len(c.pairs) + 1):
        lines.extend(
            [
                f"*CONTACT PRINT{frequency},SLAVE=S{i},MASTER=M{i}",
                "CSTR,CDIS,CF" if i == 1 else "CF",
            ]
        )
    lines.extend(["*END STEP", ""])
    data = "\n".join(lines).encode("ascii")
    if len(data) > MAX_INPUT:
        raise InvalidModel("接触输入超过 2 MiB，请简化装配或调粗网格。")
    return Deck(data, "static", 0, points, cells, fixed, dict(loads))


def build(
    summary: MeshSummary, mesh: bytes, topology: bytes, settings: Conditions
) -> tuple[Frozen, Deck]:
    a = inspect(summary.mesh_id, mesh, topology, summary)
    _confirm(a, settings)
    penalty = float(_fmt(50 * settings.young_mpa / a.height))
    deck = _deck(a, settings, penalty)
    fingerprint = sha256(
        settings.model_dump_json().encode() + deck.normalized
    ).hexdigest()
    model = Frozen(
        **a.candidate.model_dump(),
        model_id="assembly-" + fingerprint,
        settings=settings,
        input_sha256=sha256(deck.normalized).hexdigest(),
        nodes=len(deck.points),
        elements=len(deck.cells),
        constrained_dofs=len(deck.fixed),
        penalty_n_mm3=penalty,
        origin_mm=list(a.origin),
        x_axis=list(a.frame[0]),
        y_axis=list(a.frame[1]),
    )
    return model, deck
