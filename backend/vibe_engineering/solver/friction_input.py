"""双块小变形库仑接触。独立节点，先压紧再保持压紧量单向推移。"""

from hashlib import sha256

from pydantic import Field, ValidationError

from . import contact_geometry as geom
from .contact_geometry import Digest, Label, Pair, Stack
from .model_input import MAX_INPUT, Deck, InvalidModel, _fmt
from .step_mesh import MeshSummary

# 两步固定增量。与输出时刻一一对应，未完成的加载路径不得当作成功。
INCREMENTS = (1, 4)


class Candidate(Pair):
    mesh_sha256: Digest
    topology_sha256: Digest
    master_body: Label
    slave_body: Label
    gap_mm: float
    area_mm2: float
    normal_dot: float
    height_mm: float


class Conditions(Pair):
    confirmed: bool
    young_mpa: float = Field(ge=100, le=1e6)
    poisson: float = Field(ge=0, le=0.45)
    friction: bool
    use_friction: bool
    mu: float = Field(ge=0.01, le=1)
    t_penalty_n_mm3: float = Field(gt=0)
    compression_mm: float = Field(gt=0)
    tangential_mm: float


class Frozen(Candidate):
    model_id: str = Field(pattern="^friction-[a-f0-9]{64}$")
    input_sha256: Digest
    nodes: Label
    elements: Label
    constrained_dofs: Label
    settings: Conditions
    penalty_n_mm3: float


def _inspect(mesh_id: str, mesh: bytes, topology: bytes) -> tuple[Stack, Candidate]:
    try:
        geom.MeshRef(mesh_id=mesh_id)
        stack = geom.inspect(mesh_id, mesh, topology)
    except (ValidationError, UnicodeError) as exc:
        raise InvalidModel("摩擦接触网格标识或数据格式无效。") from exc
    # 固定底面与顶面位移代替 B5 侧向导向。两种复核证据独立。
    source = stack.candidate
    fields = source.model_dump(exclude={"guide_x_faces", "guide_y_faces"})
    fields["candidate_sha256"] = sha256(
        f"friction-v1:{source.candidate_sha256}".encode("ascii")
    ).hexdigest()
    return stack, Candidate(**fields, height_mm=stack.height)


def inspect_mesh(mesh_id: str, mesh: bytes, topology: bytes) -> Candidate:
    """离线复核原始网格及拓扑，不继承应用或运行授权。"""
    return _inspect(mesh_id, mesh, topology)[1]


def _checked(
    summary: MeshSummary, mesh: bytes, topology: bytes
) -> tuple[Stack, Candidate]:
    if summary.solids != 2 or summary.order != 1 or summary.element_type != "C3D4":
        raise InvalidModel(
            "摩擦接触须为两独立实体的一阶 C3D4 网格，请检查孤立体和阶次。"
        )
    stack, candidate = _inspect(summary.mesh_id, mesh, topology)
    if (
        summary.mesh_sha256 != candidate.mesh_sha256
        or summary.topology_sha256 != candidate.topology_sha256
        or summary.nodes != len(stack.points)
        or summary.elements != len(stack.cells)
    ):
        raise InvalidModel("摩擦接触的网格或面拓扑与摘要不符，请重新划分并检测。")
    return stack, candidate


def detect(summary: MeshSummary, mesh: bytes, topology: bytes) -> Candidate:
    return _checked(summary, mesh, topology)[1]


def _confirm(stack: Stack, c: Candidate, s: Conditions) -> None:
    if not s.confirmed:
        raise InvalidModel("请先核对摩擦接触对、材料、底面固定与顶面两步位移并确认。")
    if s.mesh_id != c.mesh_id or s.candidate_sha256 != c.candidate_sha256:
        raise InvalidModel("网格或摩擦候选已更改，请重新检测并确认。")
    if (s.master_face, s.slave_face) != (c.master_face, c.slave_face):
        raise InvalidModel(
            f"主从面冲突，须为下块面 {c.master_face} 和上块面 {c.slave_face}。"
        )
    if (s.support_face, s.load_face) != (c.support_face, c.load_face):
        raise InvalidModel(
            f"支承或载荷与接触冲突，请固定底面 {c.support_face}，驱动顶面 {c.load_face}。"
        )
    if s.use_friction and not s.friction:
        raise InvalidModel("局部摩擦需要在物理接触中启用全局摩擦。")
    if not s.use_friction:
        raise InvalidModel("此工况须勾选「此对使用摩擦」。无摩擦压紧请另建工况。")
    stiffness = s.young_mpa / stack.height
    if not 0.01 * stiffness <= s.t_penalty_n_mm3 <= 100 * stiffness:
        raise InvalidModel(
            f"切向罚系数须在 {0.01 * stiffness:.8g} 至 {100 * stiffness:.8g} N/mm³ 内。"
        )
    if not 1e-6 * stack.height <= s.compression_mm <= 0.001 * stack.height:
        raise InvalidModel("压紧量超界，须为单块高度的 1e-6 至 0.001 倍。")
    width = max(p[0] for p in stack.points) - min(p[0] for p in stack.points)
    if (
        not 0.01 * s.compression_mm
        <= abs(s.tangential_mm)
        <= 0.001 * min(width, stack.height)
    ):
        raise InvalidModel(
            "切向位移绝对值须至少为压紧量的 1%，且不超过单块高度和 X 宽度各自的 0.1%。"
        )


def _deck(stack: Stack, s: Conditions, penalty: float) -> Deck:
    tag = sha256(s.model_dump_json().encode()).hexdigest()[:32]
    lines = ["*HEADING", f"VE personal solid friction {tag}", "*NODE,NSET=ALL"]
    lines.extend(
        f"{i}," + ",".join(map(_fmt, p)) for i, p in enumerate(stack.points, 1)
    )
    lines.append("*ELEMENT,TYPE=C3D4,ELSET=SOLID")
    lines.extend(
        f"{i}," + ",".join(map(str, cell)) for i, (_, cell) in enumerate(stack.cells, 1)
    )
    lines.extend(
        [
            "*MATERIAL,NAME=ISO",
            "*ELASTIC",
            f"{_fmt(s.young_mpa)},{_fmt(s.poisson)}",
            "*SOLID SECTION,ELSET=SOLID,MATERIAL=ISO",
        ]
    )
    for face, name in ((s.master_face, "BASE"), (s.slave_face, "SLAB")):
        lines.append(f"*SURFACE,TYPE=ELEMENT,NAME={name}")
        lines.extend(f"{e},S{side}" for e, side in stack.regions[face].triangles)
    lines.extend(
        [
            "*SURFACE INTERACTION,NAME=LAW",
            "*SURFACE BEHAVIOR,PRESSURE-OVERCLOSURE=LINEAR",
            _fmt(penalty),
            "*FRICTION",
            f"{_fmt(s.mu)},{_fmt(s.t_penalty_n_mm3)}",
            "*CONTACT PAIR,INTERACTION=LAW,TYPE=SURFACE TO SURFACE",
            "SLAB,BASE",
        ]
    )
    # Deck.fixed 记录全部规定自由度（包括非零值）。接触面没有直接施加位移。
    fixed: set[tuple[int, int]] = set()
    for face, name in ((s.support_face, "BOT"), (s.load_face, "TOP")):
        nodes = stack.regions[face].nodes
        lines.append(f"*NSET,NSET={name}")
        lines.extend(map(str, sorted(nodes)))
        fixed.update((n, d) for n in nodes for d in (1, 2, 3))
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
            "*CONTACT PRINT,SLAVE=SLAB,MASTER=BASE",
            "CSTR,CDIS,CF",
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
        raise InvalidModel("摩擦求解输入超过容量上限，请调粗网格。")
    return Deck(data, "static", 0, stack.points, stack.cells, fixed, {})


def build(
    summary: MeshSummary, mesh: bytes, topology: bytes, settings: Conditions
) -> tuple[Frozen, Deck]:
    stack, c = _checked(summary, mesh, topology)
    try:
        # 重新验证并隔离 Pydantic 可变草稿，冻结后不再持有草稿引用。
        s = Conditions.model_validate(settings.model_dump())
    except ValidationError as exc:
        raise InvalidModel("请检查材料、库仑摩擦系数、切向罚系数和位移范围。") from exc
    _confirm(stack, c, s)
    penalty = float(_fmt(100 * s.young_mpa / stack.height))
    deck = _deck(stack, s, penalty)
    record = Frozen(
        **c.model_dump(),
        model_id="friction-"
        + sha256(s.model_dump_json().encode() + deck.normalized).hexdigest(),
        input_sha256=sha256(deck.normalized).hexdigest(),
        nodes=len(stack.points),
        elements=len(stack.cells),
        constrained_dofs=len(deck.fixed),
        settings=s,
        penalty_n_mm3=penalty,
    )
    return record, deck
