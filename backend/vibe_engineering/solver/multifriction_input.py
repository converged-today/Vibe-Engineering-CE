"""三至八个矩形块的串联摩擦。保留独立体节点、真实单元侧与逐对复核。"""

import math
from hashlib import sha256
from itertools import pairwise

from pydantic import Field, ValidationError

from .assembly_geometry import Geometry, _geometry_map
from .contact_geometry import Digest, Label, Region, Strict, _box
from .friction_input import INCREMENTS
from .model_input import MAX_INPUT, Deck, InvalidModel, _fmt
from .step_mesh import MeshSummary

_MAX_BODIES = 8


class Interface(Strict):
    master_face: Label
    slave_face: Label


class Pair(Interface):
    master_body: Label
    slave_body: Label
    normal_dot: float
    gap_mm: float
    area_mm2: float


class Candidate(Strict):
    mesh_id: Digest
    mesh_sha256: Digest
    topology_sha256: Digest
    candidate_sha256: Digest
    bodies: list[Label]
    height_mm: float
    support_face: Label
    load_face: Label
    pairs: list[Pair]


class Review(Interface):
    confirmed: bool
    use_friction: bool
    mu: float = Field(ge=0.01, le=1)
    t_penalty_n_mm3: float = Field(gt=0)


class Conditions(Strict):
    mesh_id: Digest
    candidate_sha256: Digest
    support_face: Label
    load_face: Label
    confirmed: bool
    friction: bool
    young_mpa: float = Field(ge=100, le=1e6)
    poisson: float = Field(ge=0, le=0.45)
    compression_mm: float = Field(gt=0)
    tangential_mm: float
    pairs: list[Review] = Field(min_length=2, max_length=_MAX_BODIES - 1)


class Frozen(Candidate):
    model_id: str = Field(pattern=r"^multifriction-[a-f0-9]{64}$")
    input_sha256: Digest
    settings: Conditions
    nodes: Label
    elements: Label
    constrained_dofs: Label
    penalty_n_mm3: float


def _stack(g: Geometry, mesh_id: str, mesh: bytes, topology: bytes) -> Candidate:
    if not 3 <= len(g.nodes) <= _MAX_BODIES:
        raise InvalidModel("多对摩擦须有 3 至 8 个独立实体，请检查实体数及孤立分区。")
    regions = {}
    for label, face in g.faces.items():
        tag = f"实体 {face.body} 面 {label}"
        normal = face.normal
        if normal is None:
            raise InvalidModel(f"{tag} 不是平面，仅支持轴对齐矩形块。")
        axis = max(range(3), key=lambda k: abs(normal[k]))
        positions = [g.model.nodes[n][axis] for n in face.nodes]
        if abs(normal[axis]) < 1 - 1e-12 or max(positions) - min(positions) > 1e-10:
            raise InvalidModel(f"{tag} 未沿坐标轴。")
        direction = axis + 1 if normal[axis] > 0 else -axis - 1
        regions[label] = Region(
            face.body, direction, normal, min(positions), face.triangles, face.areas
        )
    boxes = sorted(
        (_box(regions, b) for b in g.nodes), key=lambda f: regions[f[-3]].position
    )
    base = boxes[0]
    height = regions[base[3]].position - regions[base[-3]].position
    tol = min(height, 1.0) * 1e-10
    pairs = []
    for lower, upper in pairwise(boxes):
        master, slave = regions[lower[3]], regions[upper[-3]]
        tag = f"主面 {lower[3]} 和从面 {upper[-3]}"
        gap = slave.position - master.position
        dot = math.sumprod(master.normal, slave.normal)
        if gap < -tol:
            raise InvalidModel(f"{tag} 初始穿透 {-gap:.8g} mm。")
        if gap > tol:
            raise InvalidModel(f"{tag} 存在间隙 {gap:.8g} mm，实体孤立。")
        if (
            dot > -1 + 1e-12
            or abs(regions[upper[3]].position - slave.position - height) > tol
            or any(
                abs(regions[base[k]].position - regions[upper[k]].position) > tol
                for k in (-1, 1, -2, 2)
            )
        ):
            raise InvalidModel(f"{tag} 须为同尺寸长方体沿 Z 叠放、法向相反且整面贴合。")
        pairs.append(
            Pair(
                master_body=master.body,
                slave_body=slave.body,
                master_face=lower[3],
                slave_face=upper[-3],
                normal_dot=dot,
                gap_mm=gap,
                area_mm2=g.faces[lower[3]].area,
            )
        )
    c = Candidate(
        mesh_id=mesh_id,
        mesh_sha256=sha256(mesh).hexdigest(),
        topology_sha256=sha256(topology).hexdigest(),
        candidate_sha256="0" * 64,
        bodies=[regions[f[3]].body for f in boxes],
        height_mm=height,
        support_face=base[-3],
        load_face=boxes[-1][3],
        pairs=pairs,
    )
    c.candidate_sha256 = sha256(
        b"multifriction-v1:" + c.model_dump_json(exclude={"candidate_sha256"}).encode()
    ).hexdigest()
    return c


def _inspect(
    mesh_id: str, mesh: bytes, topology: bytes, summary: MeshSummary | None = None
) -> tuple[Geometry, Candidate]:
    try:
        if summary and (summary.element_type != "C3D4" or summary.order != 1):
            raise InvalidModel("多对摩擦仅支持一阶 C3D4 独立体网格。")
        g = _geometry_map(mesh, topology)
        c = _stack(g, mesh_id, mesh, topology)
        if summary and (
            summary.solids != len(c.bodies)
            or summary.nodes != len(g.model.nodes)
            or summary.elements != len(g.model.elements)
            or summary.mesh_sha256 != c.mesh_sha256
            or summary.topology_sha256 != c.topology_sha256
        ):
            raise InvalidModel("网格、拓扑或统计与多对摩擦摘要不一致。")
        return g, c
    except InvalidModel:
        raise
    except (
        ValueError,
        ArithmeticError,
        TypeError,
        IndexError,
        RecursionError,
        KeyError,
    ) as exc:
        raise InvalidModel("多对摩擦网格、单元侧、拓扑或网格标识无效。") from exc


def inspect_mesh(mesh_id: str, mesh: bytes, topology: bytes) -> Candidate:
    return _inspect(mesh_id, mesh, topology)[1]


def detect(summary: MeshSummary, mesh: bytes, topology: bytes) -> Candidate:
    return _inspect(summary.mesh_id, mesh, topology, summary)[1]


def _checked(g: Geometry, c: Candidate, settings: Conditions) -> Conditions:
    try:
        s = Conditions.model_validate(settings.model_dump(), strict=True)
    except ValidationError as exc:
        raise InvalidModel("请核对材料、摩擦系数、切向罚系数及位移参数。") from exc
    if s.mesh_id != c.mesh_id or s.candidate_sha256 != c.candidate_sha256:
        raise InvalidModel("多对摩擦网格或候选已变更，请重新检测与复核。")
    if not s.confirmed or not s.friction:
        raise InvalidModel("请启用全局摩擦并确认材料、底面固定及顶面两步位移。")
    if (s.support_face, s.load_face) != (c.support_face, c.load_face):
        raise InvalidModel(
            f"支承或加载面冲突，应为底面 {c.support_face}、顶面 {c.load_face}。"
        )
    if len(s.pairs) != len(c.pairs):
        raise InvalidModel("须逐对复核全部界面，多对摩擦接触对数不符。")
    k = s.young_mpa / c.height_mm
    for p, review in zip(c.pairs, s.pairs, strict=True):
        tag = f"主面 {p.master_face} 和从面 {p.slave_face}"
        if (review.master_face, review.slave_face) != (p.master_face, p.slave_face):
            raise InvalidModel(f"主从面缺失、重复或次序错误，请从下至上复核{tag}。")
        if not review.confirmed or not review.use_friction:
            raise InvalidModel(f"{tag} 须单独复核并勾选此对使用摩擦。")
        if not 0.01 * k <= review.t_penalty_n_mm3 <= 100 * k:
            raise InvalidModel(
                f"{tag} 切向罚系数须在 {0.01 * k:.8g} 至 {100 * k:.8g} N/mm³ 内。"
            )
    if not 1e-6 * c.height_mm <= s.compression_mm <= 0.001 * c.height_mm:
        raise InvalidModel("压紧量须为单块高度的 1e-6 至 0.001 倍。")
    x = [p[0] for p in g.model.nodes.values()]
    if (
        not 0.01 * s.compression_mm
        <= abs(s.tangential_mm)
        <= 0.001 * min(c.height_mm, max(x) - min(x))
    ):
        raise InvalidModel(
            "切向位移绝对值须至少为压紧量的 1%，且不超过单块高度及 X 宽度的 0.1%。"
        )
    return s


def validate_settings(
    mesh_id: str, mesh: bytes, topology: bytes, settings: Conditions
) -> None:
    _checked(*_inspect(mesh_id, mesh, topology), settings)


def _deck(g: Geometry, s: Conditions, penalty: float) -> Deck:
    tag = sha256(s.model_dump_json().encode()).hexdigest()[:32]
    points = list(g.model.nodes.values())
    cells = list(g.model.elements.values())
    lines = ["*HEADING", f"VE personal solid multifriction {tag}", "*NODE,NSET=ALL"]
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
        ]
    )
    for i, p in enumerate(s.pairs, 1):
        for name, face in (("M", p.master_face), ("S", p.slave_face)):
            lines.append(f"*SURFACE,TYPE=ELEMENT,NAME={name}{i}")
            lines.extend(f"{e},S{side}" for e, side in sorted(g.faces[face].triangles))
        lines.extend(
            [
                f"*SURFACE INTERACTION,NAME=LAW{i}",
                "*SURFACE BEHAVIOR,PRESSURE-OVERCLOSURE=LINEAR",
                _fmt(penalty),
                "*FRICTION",
                f"{_fmt(p.mu)},{_fmt(p.t_penalty_n_mm3)}",
                f"*CONTACT PAIR,INTERACTION=LAW{i},TYPE=SURFACE TO SURFACE",
                f"S{i},M{i}",
            ]
        )
    fixed: set[tuple[int, int]] = set()
    for face, name in ((s.support_face, "BOT"), (s.load_face, "TOP")):
        nodes = g.faces[face].nodes
        lines.append(f"*NSET,NSET={name}")
        lines.extend(map(str, sorted(nodes)))
        fixed.update((n, d) for n in nodes for d in (1, 2, 3))
    # 端面规定位移。中间各块无外力和位移约束，平衡取决于上下两对接触。
    lines.extend(
        [
            "*BOUNDARY",
            "BOT,1,3",
            "TOP,1,2",
            "*STEP",
            "*STATIC,DIRECT",
            f"{_fmt(1 / INCREMENTS[0])},1.",
            "*BOUNDARY",
            f"TOP,3,3,-{_fmt(s.compression_mm)}",
            "*NODE PRINT,NSET=ALL",
            "U,RF",
            "*NODE FILE",
            "U",
        ]
    )
    for i in range(1, len(s.pairs) + 1):
        lines.extend(
            [
                f"*CONTACT PRINT,SLAVE=S{i},MASTER=M{i}",
                "CSTR,CDIS,CF" if i == 1 else "CF",
            ]
        )
    lines.extend(
        [
            "*END STEP",
            "*STEP",
            "*STATIC,DIRECT",
            f"{_fmt(1 / INCREMENTS[1])},1.",
            "*BOUNDARY",
            f"TOP,1,1,{_fmt(s.tangential_mm)}",
            "*END STEP",
            "",
        ]
    )
    data = "\n".join(lines).encode("ascii")
    if len(data) > MAX_INPUT:
        raise InvalidModel("多对摩擦输入超过 2 MiB，请调粗网格。")
    return Deck(data, "static", 0, points, cells, fixed, {})


def _identity(model: Frozen) -> str:
    return (
        "multifriction-"
        + sha256(model.model_dump_json(exclude={"model_id"}).encode()).hexdigest()
    )


def build(
    summary: MeshSummary, mesh: bytes, topology: bytes, settings: Conditions
) -> tuple[Frozen, Deck]:
    g, c = _inspect(summary.mesh_id, mesh, topology, summary)
    s = _checked(g, c, settings)
    penalty = float(_fmt(100 * s.young_mpa / c.height_mm))
    deck = _deck(g, s, penalty)
    frozen = Frozen(
        **c.model_dump(),
        model_id="multifriction-" + "0" * 64,
        input_sha256=sha256(deck.normalized).hexdigest(),
        settings=s,
        nodes=len(deck.points),
        elements=len(deck.cells),
        constrained_dofs=len(deck.fixed),
        penalty_n_mm3=penalty,
    )
    frozen.model_id = _identity(frozen)
    return frozen, deck
