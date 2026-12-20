"""空间接触的显式边界与静力输入。无附加导向、刚性连接或节点合并。"""

import math
from collections import defaultdict
from hashlib import sha256

from .contact_geometry import _cross, _minus
from .model_input import MAX_INPUT, Deck, Dof, InvalidModel, _fmt, _geometry
from .spatial_geometry import Model, inspect
from .spatial_schema import Candidate, Conditions, Frozen
from .step_mesh import MeshSummary


def inspect_mesh(mesh_id: str, mesh: bytes, topology: bytes) -> Candidate:
    return inspect(mesh_id, mesh, topology).candidate


def detect(summary: MeshSummary, mesh: bytes, topology: bytes) -> Candidate:
    return inspect(summary.mesh_id, mesh, topology, summary).candidate


def _separating_motion(a: Model, s: Conditions) -> None:
    # 合力等效作用点为真实加载面面积形心。若存在一种刚体运动令外力做正功，
    # 同时所有相邻界面都能张开或相切，则非负法向压力不可能维持平衡。
    face = a.g.faces[s.load_face]
    x, y, z = (
        math.fsum(
            face.areas[side] * a.g.model.nodes[n][d]
            for side, tri in face.triangles.items()
            for n in tri
        )
        / (3 * face.area)
        for d in range(3)
    )
    rows = []
    for patch in a.patches:
        pair = patch.pair
        if face.body not in (pair.master_body, pair.slave_body):
            continue
        sign = 1 if face.body == pair.slave_body else -1
        for point, normal in patch.samples:
            arm = _minus(point, (x, y, z))
            row = [*normal, *(v / a.size for v in _cross(arm, normal))]
            rows.append([v * sign for v in row])
    scale = math.hypot(*s.vector)
    applied = [v / scale for v in s.vector] + [0.0] * 3
    motion = applied.copy()
    # 交替投影只用于找出明确的反例。未找到的情形仍需以实算和分体平衡判定。
    for _ in range(min(80, 400000 // len(rows))):
        for row in rows:
            dot = math.sumprod(motion, row)
            if dot < 0:
                factor = dot / math.sumprod(row, row)
                motion = [v - factor * w for v, w in zip(motion, row, strict=True)]
        if math.hypot(*motion) < 1e-7:
            return
        if math.sumprod(applied, motion) > 1e-5 and all(
            math.sumprod(motion, row) >= -1e-11 for row in rows
        ):
            raise InvalidModel(
                f"加载面 {s.load_face} 合力会导致滑出或倾覆，现有无摩擦接触不能平衡该载荷。"
            )


def _stability(a: Model, s: Conditions) -> None:
    # 以装配中心为参考。每个活动体三平移三转动，只有接触法向能传力。
    base = a.g.faces[s.support_face].body
    loaded = a.g.faces[s.load_face].body
    fixed = {base}
    if s.mode == "displacement":
        fixed.add(loaded)
    free = sorted(set(a.g.nodes) - fixed)
    dimension = 6 * len(free)
    offsets = {body: k * 6 for k, body in enumerate(free)}
    basis: list[list[float]] = []
    closing = False
    budget = 12_000_000
    for patch in a.patches:
        p = patch.pair
        signs = {p.master_body: -1, p.slave_body: 1}
        for point, normal in patch.samples:
            if loaded in signs and signs[loaded] * math.sumprod(
                normal, s.vector
            ) < -1e-7 * math.hypot(*s.vector):
                closing = True
            if len(basis) == dimension and closing:
                return
            if (
                len(basis) == dimension
                or p.master_face in a.rotational
                or p.slave_face in a.rotational
            ):
                # 回转面的离散法线会人为限制绕轴旋转。只允许由其余界面或显式位移保证稳定。
                continue
            arm = _minus(point, a.center)
            wrench = [*normal, *(v / a.size for v in _cross(arm, normal))]
            row = [0.0] * dimension
            for body, sign in signs.items():
                if body in offsets:
                    i = offsets[body]
                    row[i : i + 6] = [sign * v for v in wrench]
            # 行秩不足意味着即使各接触区全部受压仍存在自由运动，不能靠虚拟弹簧补足。
            budget -= dimension * (len(basis) + 1)
            if budget < 0:
                raise InvalidModel("接触稳定性检查超过预算，请简化装配。")
            for unit in basis:
                dot = math.sumprod(row, unit)
                row = [x - dot * y for x, y in zip(row, unit, strict=True)]
            length = math.hypot(*row)
            if length > 1e-6:
                basis.append([v / length for v in row])
    if not closing:
        raise InvalidModel(f"加载面 {s.load_face} 的向量无法压紧相邻接触，请核对方向。")
    if len(basis) != dimension:
        raise InvalidModel(
            f"实体 {free} 存在未约束的刚体运动，请核对接触法向与边界条件。"
        )


def _confirm(a: Model, settings: Conditions) -> Conditions:
    try:
        s = Conditions.model_validate(settings.model_dump(), strict=True)
    except (TypeError, ValueError, AttributeError) as exc:
        raise InvalidModel("接触工况字段或数值无效。") from exc
    c = a.candidate
    if s.mesh_id != c.mesh_id or s.candidate_sha256 != c.candidate_sha256:
        raise InvalidModel("网格、拓扑或接触候选已更改，请重新复核。")
    if not s.confirmed or not all(pair.confirmed for pair in s.pairs):
        raise InvalidModel("须逐对复核并确认材料、支承与加载条件。")
    if len(s.pairs) != len(c.pairs) or {
        (p.master_face, p.slave_face) for p in s.pairs
    } != {(p.master_face, p.slave_face) for p in c.pairs}:
        raise InvalidModel("复核的主从面缺失、重复或与候选不符。")
    faces = {f.face: f for f in c.faces}
    if s.support_face not in faces or s.load_face not in faces:
        raise InvalidModel("支承面或加载面无效，不能与接触区域共节点。")
    base, top = faces[s.support_face], faces[s.load_face]
    if base.body == top.body:
        raise InvalidModel("支承和加载必须位于不同实体上。")
    size = math.hypot(*s.vector)
    if s.mode == "force":
        area = min(base.area_mm2, top.area_mm2, *(p.area_mm2 for p in c.pairs))
        if not 1e-8 <= size / (s.young_mpa * area) <= 0.001:
            raise InvalidModel(
                "请核对合力及最小作用面积，须满足 1e-8 ≤ |F|/(A E) ≤ 0.001。"
            )
    elif not 1e-8 <= size / a.size <= 0.001:
        raise InvalidModel(
            "位移模与装配直径（到体积形心最大距离的两倍）的比值须在 1e-8 至 0.001 之间。"
        )
    _stability(a, s)
    if s.mode == "force":
        _separating_motion(a, s)
    return s


def validate_settings(
    mesh_id: str, mesh: bytes, topology: bytes, settings: Conditions
) -> None:
    _confirm(inspect(mesh_id, mesh, topology), settings)


def _deck(a: Model, s: Conditions, penalty: float) -> Deck:
    g = a.g
    points = []
    for p in g.model.nodes.values():
        x, y, z = (
            float(_fmt(v)) if abs(v) > g.tol / 100 else 0.0 for v in _minus(p, a.center)
        )
        points.append((x, y, z))
    cells = list(g.model.elements.values())
    for kind, cell in cells:
        _geometry(kind, [points[n - 1] for n in cell])
    tag = sha256(s.model_dump_json().encode()).hexdigest()[:32]
    lines = ["*HEADING", f"VE personal solid spatial {tag}", "*NODE,NSET=ALL"]
    lines.extend(f"{n}," + ",".join(map(_fmt, p)) for n, p in enumerate(points, 1))
    lines.append("*ELEMENT,TYPE=C3D4,ELSET=SOLID")
    lines.extend(
        f"{e}," + ",".join(map(str, nodes)) for e, (_, nodes) in enumerate(cells, 1)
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
    for i, pair in enumerate(a.candidate.pairs, 1):
        for name, face in (("M", pair.master_face), ("S", pair.slave_face)):
            lines.append(f"*SURFACE,TYPE=ELEMENT,NAME={name}{i}")
            lines.extend(f"{e},S{k}" for e, k in sorted(g.faces[face].triangles))
        lines.extend(
            ["*CONTACT PAIR,INTERACTION=LAW,TYPE=SURFACE TO SURFACE", f"S{i},M{i}"]
        )
    fixed: set[Dof] = set()
    loads: dict[Dof, float] = defaultdict(float)
    for name, face in (("BASE", s.support_face), ("LOAD", s.load_face)):
        ids = g.faces[face].nodes
        lines.append(f"*NSET,NSET={name}")
        lines.extend(map(str, sorted(ids)))
        if name == "BASE" or s.mode == "displacement":
            fixed.update((n, d) for n in ids for d in (1, 2, 3))
    lines.extend(["*BOUNDARY", "BASE,1,3", "*STEP", "*STATIC", "1.,1.,1.E-5,1."])
    if s.mode == "displacement":
        lines.append("*BOUNDARY")
        lines.extend(f"LOAD,{d},{d},{_fmt(v)}" for d, v in enumerate(s.vector, 1))
    else:
        top = g.faces[s.load_face]
        for side, tri in top.triangles.items():
            for n in tri:
                for d, v in enumerate(s.vector, 1):
                    if v:
                        loads[n, d] += v * top.areas[side] / (3 * top.area)
        lines.append("*CLOAD")
        lines.extend(f"{n},{d},{_fmt(v)}" for (n, d), v in sorted(loads.items()))
    lines.extend(["*NODE PRINT,NSET=ALL", "U,RF", "*NODE FILE", "U"])
    for i in range(1, len(a.candidate.pairs) + 1):
        lines.extend(
            [
                f"*CONTACT PRINT,SLAVE=S{i},MASTER=M{i}",
                "CSTR,CDIS,CF" if i == 1 else "CF",
            ]
        )
    lines.extend(["*END STEP", ""])
    data = "\n".join(lines).encode("ascii")
    if len(data) > MAX_INPUT:
        raise InvalidModel("空间接触输入超过 2 MiB，请调粗网格。")
    return Deck(data, "static", 0, points, cells, fixed, dict(loads))


def build(
    summary: MeshSummary, mesh: bytes, topology: bytes, settings: Conditions
) -> tuple[Frozen, Deck]:
    a = inspect(summary.mesh_id, mesh, topology, summary)
    s = _confirm(a, settings)
    penalty = float(_fmt(100 * s.young_mpa / a.size))
    deck = _deck(a, s, penalty)
    uid = sha256(s.model_dump_json().encode() + deck.normalized).hexdigest()
    return Frozen(
        **a.candidate.model_dump(),
        settings=s,
        model_id="spatial-" + uid,
        nodes=len(deck.points),
        elements=len(deck.cells),
        constrained_dofs=len(deck.fixed),
        input_sha256=sha256(deck.normalized).hexdigest(),
        origin_mm=list(a.center),
        penalty_n_mm3=penalty,
    ), deck
