"""B8 等效螺栓夹紧。一步力控预紧，一步锁定调节量并加载，均保留面接触。"""

from hashlib import sha256
from itertools import batched

from . import connector as b6
from .clamp_geometry import Assembly, bindings, inspect
from .clamp_precision import precision
from .clamp_results import OUTPUTS, extract
from .clamp_schema import Candidate, Conditions, Frozen, Results
from .joint_kinematics import Couplings, stable
from .joint_schema import Link
from .model_input import Deck, InvalidModel, _fmt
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
    "precision",
    "validate_settings",
]


def inspect_mesh(mesh_id: str, mesh: bytes, topology: bytes) -> Candidate:
    return inspect(mesh_id, mesh, topology).candidate


def detect(summary: MeshSummary, mesh: bytes, topology: bytes) -> Candidate:
    return inspect(summary.mesh_id, mesh, topology, summary).candidate


def _couple(c: Couplings, link: Link, item: b6.Connector) -> int | None:
    start = len(c.equations)
    if item.behavior == "RBE2":
        c.rigid(link)
    else:
        c.distributed(link)
    if not isinstance(item, b6.Bolt) or not item.preload:
        return None
    # 令 Δ 为两端投影的几何轴移，e 为轴向弹簧伸长，p 为拧紧调节量。
    # 对该杆所有方程作 Δ = e - p 的代换。首步 p 自由，外功 P·p，
    # 因而 k·e=P。次步仅固定 p，e 随夹持件变形，螺杆仍可增减载。
    spring = link.spring_nodes[2]
    lock = c._scalar(link, 0.0)[0]
    for row in c.equations[start:]:
        if (spring, 1) in row:
            row[lock, 1] = -row[spring, 1]
    return lock


def _deck(
    a: Assembly, s: Conditions, links: list[Link], penalty: float
) -> tuple[Deck, Couplings, dict[str, int]]:
    g = a.geometry
    points = list(g.model.nodes.values())
    cells = list(g.model.elements.values())
    support = g.faces[s.support_face]
    stable(
        links,
        a.candidate.bodies,
        {n: f.body for f in g.faces.values() for n in f.nodes},
        support.body,
        points,
    )
    fixed = {(n, d) for n in support.nodes for d in (1, 2, 3)}
    loads = {
        (n, d): float(_fmt(w * v))
        for n, w in g.weights[s.load_face].items()
        for d, v in enumerate(s.force_n, 1)
        if v
    }
    c = Couplings(points, fixed)
    locks = {}
    preload = {}
    for item, link in zip((x for x in s.connectors if x.enabled), links, strict=True):
        lock = _couple(c, link, item)
        if lock is not None:
            assert isinstance(item, b6.Bolt) and item.force is not None
            locks[item.id] = lock
            preload[lock] = item.force

    # 只写入规范数值和白名单卡片。显示文本和连接器名称不进入指令。
    stamp = sha256(s.model_dump_json().encode()).hexdigest()[:32].upper()
    solid = "SOLID" + stamp
    lines = ["*HEADING", "VE personal solid clamp " + stamp, "*NODE,NSET=" + solid]
    lines.extend(f"{n}," + ",".join(map(_fmt, p)) for n, p in enumerate(points, 1))
    lines.append("*NODE")
    lines.extend(
        f"{n}," + ",".join(map(_fmt, p))
        for n, p in enumerate(c.auxiliary, len(points) + 1)
    )
    lines.append("*ELEMENT,TYPE=C3D4,ELSET=SOLID")
    lines.extend(
        f"{i}," + ",".join(map(str, cell)) for i, (_, cell) in enumerate(cells, 1)
    )
    lines.extend(
        [
            "*MATERIAL,NAME=ISO",
            "*ELASTIC",
            f"{_fmt(s.young_mpa)},{_fmt(s.poisson)}",
            "*SOLID SECTION,ELSET=SOLID,MATERIAL=ISO",
        ]
    )
    for i, (n, k) in enumerate(c.springs.items(), 1):
        lines.extend(
            [
                f"*ELEMENT,TYPE=SPRING1,ELSET=K{i}",
                f"{len(cells) + i},{n}",
                f"*SPRING,ELSET=K{i}",
                "1",
                f"{k:.13E}",
            ]
        )
    for row in c.equations:
        terms = [f"{n},{d},{_fmt(v)}" for (n, d), v in row.items() if abs(v) > 1e-13]
        if len(terms) < 2:
            raise InvalidModel("连接器方程缺少独立自由度。")
        lines.extend(["*EQUATION", str(len(terms))])
        lines.extend(",".join(batch) for batch in batched(terms, 4))
    lines.append("*NSET,NSET=SPRINGS")
    lines.extend(
        ",".join(map(str, batch))
        for batch in batched(sorted(c.springs.keys() | preload.keys()), 16)
    )
    lines.extend(
        [
            "*SURFACE INTERACTION,NAME=LAW",
            "*SURFACE BEHAVIOR,PRESSURE-OVERCLOSURE=LINEAR",
            _fmt(penalty),
        ]
    )
    for i, pair in enumerate(a.candidate.pairs, 1):
        for label, face in (("M", pair.master_face), ("S", pair.slave_face)):
            lines.append(f"*SURFACE,TYPE=ELEMENT,NAME={label}{i}")
            lines.extend(f"{e},S{k}" for e, k in sorted(g.faces[face].triangles))
        lines.extend(
            ["*CONTACT PAIR,INTERACTION=LAW,TYPE=SURFACE TO SURFACE", f"S{i},M{i}"]
        )
    lines.append("*BOUNDARY")
    lines.extend(f"{n},{d},{d}" for n, d in sorted(fixed))
    step = ["*STEP", "*STATIC", "1.,1.,1.E-5,1."]
    lines.extend([*step, "*CLOAD"])
    lines.extend(f"{n},1,{_fmt(v)}" for n, v in preload.items())
    lines.extend(
        [
            "*NODE PRINT,NSET=" + solid,
            "U,RF",
            "*NODE PRINT,NSET=SPRINGS",
            "U,RF",
            "*NODE FILE",
            "U",
        ]
    )
    for i in range(1, len(a.candidate.pairs) + 1):
        lines.extend(
            [
                f"*CONTACT PRINT,SLAVE=S{i},MASTER=M{i}",
                "CSTR,CDIS,CF" if i == 1 else "CF",
            ]
        )
    # 第二步沿用第一步的全部原生输出请求。OP=NEW 解除力控，禁止残留叠加。
    lines.extend(["*END STEP", *step, "*BOUNDARY,FIXED"])
    lines.extend(f"{n},1,1" for n in preload)
    fixed.update((n, 1) for n in preload)
    lines.append("*CLOAD,OP=NEW")
    lines.extend(f"{n},{d},{_fmt(v)}" for (n, d), v in sorted(loads.items()))
    lines.extend(["*END STEP", ""])
    raw = "\n".join(lines).encode("ascii")
    if len(raw) > 8 * 1024**2:
        raise InvalidModel("夹紧输入超过 8 MiB，请简化模型。")
    return Deck(raw, "static", 0, points, cells, fixed, loads), c, locks


def _prepare(a: Assembly, settings: Conditions) -> tuple[Frozen, Deck]:
    try:
        s = Conditions.model_validate(settings.model_dump(), strict=True)
        active, links = bindings(a, s)
        penalty = float(_fmt(100 * s.young_mpa / a.size))
        deck, c, locks = _deck(a, s, links, penalty)
        m = Frozen(
            **a.candidate.model_dump(),
            model_id="clamp-" + "0" * 64,
            input_sha256=sha256(deck.normalized).hexdigest(),
            settings=s,
            nodes=len(deck.points),
            elements=len(deck.cells),
            constrained_dofs=len(deck.fixed),
            auxiliary_nodes=len(c.auxiliary),
            spring_elements=len(c.springs),
            equations=len(c.equations),
            active=active,
            links=links,
            lock_nodes=locks,
            penalty_n_mm3=penalty,
        )
        m.model_id = m.identity()
        if len(m.model_dump_json().encode()) > 1024**2:
            raise InvalidModel("夹紧冻结记录超过 1 MiB，请简化模型。")
        return m, deck
    except InvalidModel:
        raise
    except (ValueError, ArithmeticError, LookupError, TypeError, AttributeError) as exc:
        raise InvalidModel("夹紧工况字段、选区或约束方程无效。") from exc


def build(
    summary: MeshSummary, mesh: bytes, topology: bytes, settings: Conditions
) -> tuple[Frozen, Deck]:
    return _prepare(inspect(summary.mesh_id, mesh, topology, summary), settings)


def validate_settings(
    mesh_id: str, mesh: bytes, topology: bytes, settings: Conditions
) -> None:
    _prepare(inspect(mesh_id, mesh, topology), settings)
