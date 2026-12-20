"""连接器参与线性静力求解，原实体和内部参考自由度分开计数。"""

from hashlib import sha256
from itertools import batched

from . import connector as b6
from .joint_geometry import Geometry, bindings, inspect
from .joint_kinematics import Couplings, stable
from .joint_results import OUTPUTS, extract
from .joint_schema import Candidate, Conditions, Frozen, Link, Results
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
    "validate_settings",
]


def inspect_mesh(mesh_id: str, mesh: bytes, topology: bytes) -> Candidate:
    return inspect(mesh_id, mesh, topology).candidate


def detect(summary: MeshSummary, mesh: bytes, topology: bytes) -> Candidate:
    return inspect(summary.mesh_id, mesh, topology, summary).candidate


def _deck(
    g: Geometry, s: Conditions, active: list[b6.Selection], links: list[Link]
) -> tuple[Deck, Couplings]:
    points = list(g.model.nodes.values())
    cells = list(g.model.elements.values())
    support = g.faces[s.support_face] if s.support_face else None
    stable(
        links,
        g.candidate.bodies,
        {n: f.body for f in g.faces.values() for n in f.nodes},
        support.body if support else None,
        points,
    )
    fixed = {(n, d) for n in (support.nodes if support else set()) for d in range(1, 4)}
    loads = {
        (n, d): float(_fmt(weight * force))
        for n, weight in g.weights[s.load_face].items()
        for d, force in enumerate(s.force_n, 1)
        if force
    }
    couplings = Couplings(points, fixed)
    lines = ["*HEADING", "VE personal solid - joint", "** SOURCE " + s.candidate_sha256]
    for c, link, selection in zip(
        (c for c in s.connectors if c.enabled), links, active, strict=True
    ):
        # 只写规范量与区域摘要，用户名称、标识、显示文字都不能成为求解器语句。
        lines.extend(
            [
                "** CONNECTOR "
                + b6._digest(c.model_dump(exclude_none=True, exclude={"display"})),
                "** SELECTION " + selection.selection_sha256,
            ]
        )
        if c.behavior == "RBE2":
            couplings.rigid(link)
        else:
            couplings.distributed(link)
    lines.append("*NODE,NSET=ALL")
    lines.extend(f"{i}," + ",".join(map(_fmt, p)) for i, p in enumerate(points, 1))
    if couplings.auxiliary:
        lines.append("*NODE")
        lines.extend(
            f"{n}," + ",".join(map(_fmt, p))
            for n, p in enumerate(couplings.auxiliary, len(points) + 1)
        )
    lines.append("*ELEMENT,TYPE=" + cells[0][0] + ",ELSET=SOLID")
    lines.extend(
        f"{i}," + ",".join(map(str, conn)) for i, (_, conn) in enumerate(cells, 1)
    )
    lines.extend(
        [
            "*MATERIAL,NAME=ISO",
            "*ELASTIC",
            f"{_fmt(s.young_mpa)},{_fmt(s.poisson)}",
            "*SOLID SECTION,ELSET=SOLID,MATERIAL=ISO",
        ]
    )
    for i, (node, k) in enumerate(couplings.springs.items(), 1):
        lines.extend(
            [
                f"*ELEMENT,TYPE=SPRING1,ELSET=K{i}",
                f"{len(cells) + i},{node}",
                f"*SPRING,ELSET=K{i}",
                "1",
                f"{k:.13E}",
            ]
        )
    for eq in couplings.equations:
        terms = [f"{n},{d},{_fmt(v)}" for (n, d), v in eq.items() if abs(v) > 1e-13]
        if len(terms) < 2:
            raise InvalidModel("连接器方程缺少独立自由度。")
        lines.extend(["*EQUATION", str(len(terms))])
        lines.extend(",".join(batch) for batch in batched(terms, 4))
    if couplings.springs:
        lines.append("*NSET,NSET=SPRINGS")
        lines.extend(
            ",".join(map(str, batch)) for batch in batched(couplings.springs, 16)
        )
    if fixed:
        lines.append("*BOUNDARY")
        lines.extend(f"{n},{d},{d}" for n, d in sorted(fixed))
    lines.extend(["*STEP", "*STATIC", "*CLOAD"])
    lines.extend(f"{n},{d},{_fmt(f)}" for (n, d), f in sorted(loads.items()))
    lines.extend(["*NODE PRINT,NSET=ALL", "U,RF"])
    if couplings.springs:
        lines.extend(["*NODE PRINT,NSET=SPRINGS", "U,RF"])
    lines.extend(["*NODE FILE", "U", "*END STEP", ""])
    # FRD 保留标题，DAT 保留节点集名称。嵌入同一规范输入的指纹，
    # 防止特定载荷下参数不同、输出数值相同的两次运行互换场文件。
    stamp = sha256("\n".join(lines[2:]).encode("ascii")).hexdigest()[:32].upper()
    lines[1] += " " + stamp
    lines[lines.index("*NODE,NSET=ALL")] = "*NODE,NSET=SOLID" + stamp
    lines[lines.index("*NODE PRINT,NSET=ALL")] = "*NODE PRINT,NSET=SOLID" + stamp
    raw = "\n".join(lines).encode("ascii")
    if len(raw) > 8 * 1024**2:
        raise InvalidModel("连接器输入超过 8 MiB，请简化模型。")
    return Deck(raw, "static", 0, points, cells, fixed, loads), couplings


def _prepare(g: Geometry, settings: Conditions) -> tuple[Frozen, Deck]:
    try:
        s = Conditions.model_validate(settings.model_dump(), strict=True)
        active, links = bindings(g, s)
        deck, couplings = _deck(g, s, active, links)
        fingerprint = sha256(s.model_dump_json().encode() + deck.normalized).hexdigest()
        model = Frozen(
            **g.candidate.model_dump(),
            model_id="joint-" + fingerprint,
            settings=s,
            input_sha256=sha256(deck.normalized).hexdigest(),
            nodes=len(deck.points),
            elements=len(deck.cells),
            constrained_dofs=len(deck.fixed),
            auxiliary_nodes=len(couplings.auxiliary),
            spring_elements=len(couplings.springs),
            equations=len(couplings.equations),
            active=active,
            links=links,
        )
        if len(model.model_dump_json().encode()) > 1024**2:
            raise InvalidModel("连接器冻结记录超过 1 MiB。")
        return model, deck
    except InvalidModel:
        raise
    except (ValueError, ArithmeticError, LookupError, TypeError) as exc:
        raise InvalidModel("连接器参数、作用区或约束方程无效。") from exc


def build(
    summary: MeshSummary, mesh: bytes, topology: bytes, settings: Conditions
) -> tuple[Frozen, Deck]:
    return _prepare(inspect(summary.mesh_id, mesh, topology, summary), settings)


def validate_settings(
    mesh_id: str, mesh: bytes, topology: bytes, settings: Conditions
) -> None:
    _prepare(inspect(mesh_id, mesh, topology), settings)
