"""只接受逐对确认的间隙工况，直接使用独立体网格和真实面集。"""

import math
from hashlib import sha256

from .gap_geometry import Model, inspect
from .gap_schema import INCREMENTS, PENALTY_FACTOR, Candidate, Conditions, Frozen
from .model_input import MAX_INPUT, Deck, Dof, InvalidModel, _fmt, _support
from .step_mesh import MeshSummary


def detect(summary: MeshSummary, mesh: bytes, topology: bytes) -> Candidate:
    return inspect(summary.mesh_id, mesh, topology, summary).candidate


def _confirm(model: Model, settings: Conditions) -> Conditions:
    try:
        s = Conditions.model_validate(settings.model_dump(), strict=True)
    except (ValueError, TypeError, AttributeError) as exc:
        raise InvalidModel("间隙工况字段或数值无效。") from exc
    c = model.candidate
    if (s.mesh_id, s.candidate_sha256) != (c.mesh_id, c.candidate_sha256):
        raise InvalidModel("网格版本或间隙候选已变更，请重新检测。")
    if not s.confirmed or not all(p.confirmed for p in s.pairs):
        raise InvalidModel("须逐对确认主从面，并确认材料、支承与整面位移。")
    if len(s.pairs) != len(c.pairs) or {
        (p.master_face, p.slave_face) for p in s.pairs
    } != {(p.master_face, p.slave_face) for p in c.pairs}:
        raise InvalidModel("主从面与候选不符、重复或缺少配对。")
    owner = {f.face: f.body for f in c.faces}
    if s.support_face not in owner or s.load_face not in owner:
        raise InvalidModel("支承或位移面无效，不能与接触面共节点。")
    if owner[s.support_face] == owner[s.load_face]:
        raise InvalidModel("初始间隙未闭合，另一实体存在未约束的刚体运动。")
    if any(0 < abs(v) < 1e-29 for v in s.vector):
        raise InvalidModel("位移分量过小，超出增量输出的数值范围。")
    stroke = math.hypot(*s.vector)
    if not 1e-8 <= stroke / model.size <= 0.01:
        raise InvalidModel("整面位移模须为装配直径的 1e-8 至 0.01。")
    # 从面外法线指向主面。从体沿它运动，或主体沿反方向运动，均可接近。
    if not any(
        math.sumprod(n, s.vector) * (1 if p.slave_body == owner[s.load_face] else -1)
        > stroke * 1e-6
        for p, patch in zip(c.pairs, model.patches, strict=True)
        for n in patch.normals.values()
    ):
        raise InvalidModel("位移向量无法使任何相向面接近，请核对方向。")
    return s


def validate_settings(
    mesh_id: str, mesh: bytes, topology: bytes, settings: Conditions
) -> None:
    _prepare(inspect(mesh_id, mesh, topology), settings)


def _deck(model: Model, s: Conditions, penalty: float) -> Deck:
    g = model.g
    points = list(g.model.nodes.values())
    cells = list(g.model.elements.values())
    tag = sha256(s.model_dump_json().encode()).hexdigest()[:32]
    lines = ["*HEADING", f"VE personal solid gap {tag}", "*NODE,NSET=ALL"]
    lines.extend(f"{n}," + ",".join(map(_fmt, p)) for n, p in enumerate(points, 1))
    lines.append("*ELEMENT,TYPE=C3D4,ELSET=SOLID")
    lines.extend(
        f"{e}," + ",".join(map(str, cell)) for e, (_, cell) in enumerate(cells, 1)
    )
    lines.extend(
        [
            "*MATERIAL,NAME=ISO",
            "*ELASTIC",
            f"{_fmt(s.young_mpa)},{_fmt(s.poisson)}",
            "*SOLID SECTION,ELSET=SOLID,MATERIAL=ISO",
            "*SURFACE INTERACTION,NAME=LAW",
            "*SURFACE BEHAVIOR,PRESSURE-OVERCLOSURE=LINEAR",
            _fmt(penalty),
        ]
    )
    for i, p in enumerate(model.candidate.pairs, 1):
        for name, face in (("M", p.master_face), ("S", p.slave_face)):
            lines.append(f"*SURFACE,TYPE=ELEMENT,NAME={name}{i}")
            lines.extend(f"{e},S{k}" for e, k in sorted(g.faces[face].triangles))
        lines.extend(
            ["*CONTACT PAIR,INTERACTION=LAW,TYPE=SURFACE TO SURFACE", f"S{i},M{i}"]
        )
    fixed: set[Dof] = set()
    for name, face in (("BASE", s.support_face), ("LOAD", s.load_face)):
        ids = g.faces[face].nodes
        lines.append(f"*NSET,NSET={name}")
        lines.extend(map(str, sorted(ids)))
        fixed.update((n, d) for n in ids for d in (1, 2, 3))
    # 在所有接触对尚未传力的初始状态，两体各自须约束全部六个刚体模态。
    _support(points, cells, fixed)
    lines.extend(["*BOUNDARY", "BASE,1,3"])
    # 同一作业内连续加载，每个采样点是完整静力步的终态。
    # 只在首步注册输出，后续沿用，加载面各分量均为累计位移。
    dt = _fmt(1 / INCREMENTS)
    for step in range(1, INCREMENTS + 1):
        lines.extend(["*STEP", "*STATIC,DIRECT", f"{dt},{dt}", "*BOUNDARY"])
        lines.extend(
            f"LOAD,{d},{d},{_fmt(v * step / INCREMENTS)}"
            for d, v in enumerate(s.vector, 1)
        )
        if step == 1:
            lines.extend(["*NODE PRINT,NSET=ALL", "U,RF", "*NODE FILE", "U"])
            for i in range(1, len(model.candidate.pairs) + 1):
                lines.extend(
                    [
                        f"*CONTACT PRINT,SLAVE=S{i},MASTER=M{i}",
                        "CSTR,CDIS,CF" if i == 1 else "CF",
                    ]
                )
        lines.append("*END STEP")
    lines.append("")
    data = "\n".join(lines).encode("ascii")
    if len(data) > MAX_INPUT:
        raise InvalidModel("间隙接触输入超过 2 MiB，请简化网格。")
    return Deck(data, "static", 0, points, cells, fixed, {})


def _prepare(a: Model, settings: Conditions) -> tuple[Conditions, float, Deck]:
    s = _confirm(a, settings)
    penalty = float(_fmt(PENALTY_FACTOR * s.young_mpa / a.size))
    return s, penalty, _deck(a, s, penalty)


def build(
    summary: MeshSummary, mesh: bytes, topology: bytes, settings: Conditions
) -> tuple[Frozen, Deck]:
    a = inspect(summary.mesh_id, mesh, topology, summary)
    s, penalty, deck = _prepare(a, settings)
    uid = sha256(s.model_dump_json().encode() + deck.normalized).hexdigest()
    return Frozen(
        **a.candidate.model_dump(),
        settings=s,
        model_id="gap-" + uid,
        nodes=len(deck.points),
        elements=len(deck.cells),
        constrained_dofs=len(deck.fixed),
        input_sha256=sha256(deck.normalized).hexdigest(),
        penalty_n_mm3=penalty,
    ), deck
