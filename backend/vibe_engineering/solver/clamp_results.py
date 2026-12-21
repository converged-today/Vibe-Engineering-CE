"""逐步校验连接器内力、夹紧、锁长和分体平衡。"""

import math
from pathlib import Path

from . import connector as b6
from . import joint_results as joint
from .assembly_results import _STRESS
from .clamp_contact import contacts
from .clamp_output import OUTPUTS, converged, frames, read, tables
from .clamp_schema import ConnectorResult, EvidenceError, Frozen, Results, Stage
from .contact_geometry import _cross
from .joint_results import Field
from .joint_schema import Link
from .model_input import Deck

__all__ = ["OUTPUTS", "extract"]


def _connector(
    m: Frozen,
    item: b6.Connector,
    link: Link,
    deck: Deck,
    u: Field,
    f: Field,
    peak: float,
    size: float,
    scale: float,
    first: Stage | None,
) -> ConnectorResult:
    lock = m.lock_nodes.get(item.id)
    if not isinstance(item, b6.Bolt) or not item.preload:
        if lock is not None:
            raise EvidenceError("无预紧连接器不应有调节节点。")
        basic = joint._transfer(link, item, deck.points, u, f, peak, size, scale)
        return ConnectorResult(
            **basic.model_dump(),
            adjustment_mm=None,
            elastic_extension_mm=basic.axial_displacement_mm
            if item.type == "bolt"
            else None,
        )
    if not lock or not item.force:
        raise EvidenceError("缺少预紧调节节点或预紧力。")
    rigid = item.behavior == "RBE2"
    a, fa = joint._end(link, deck.points, link.first, u, f, rigid, peak)
    b, fb = joint._end(link, deck.points, link.second, u, f, rigid, peak)
    relative = [y - x for x, y in zip(a, b, strict=True)]
    p = u[lock][0]
    forces = []
    for i, (n, k) in enumerate(zip(link.spring_nodes, link.stiffness, strict=True)):
        arm = 1.0 if i < 3 else size
        measured = f[n][0]
        e = u[n][0]
        if (
            not k
            or not math.isclose(
                k * e, measured, rel_tol=2e-6, abs_tol=1e-10 * scale * arm
            )
            or max(abs(fa[i] - measured), abs(fb[i] + measured)) > 0.001 * scale * arm
            or abs(relative[i] + (p if i == 2 else 0.0) - e) * arm
            > 1e-5 * max(peak, abs(p))
        ):
            raise EvidenceError(
                f"螺栓「{item.name}」两端合力、力矩、弹簧力或相对位移不一致。"
            )
        forces.append(measured)
    axial = forces[2]
    if not (
        p > 0
        and axial > 0
        and math.hypot(*relative[3:]) <= 0.1
        and math.isclose(f[lock][0], axial, rel_tol=2e-6)
    ):
        raise EvidenceError("调节力或转角异常，或预紧螺栓已失去拉力。")
    if first is None:
        if not math.isclose(item.force, axial, rel_tol=1e-5):
            raise EvidenceError("首步实测轴力与指定预紧力不符。")
    elif p != next(c.adjustment_mm for c in first.connectors if c.id == item.id):
        raise EvidenceError("外载步未保持预紧调节量。")
    return ConnectorResult(
        id=item.id,
        type=item.type,
        behavior=item.behavior,
        axial_force_n=axial,
        shear_force_n=math.hypot(*forces[:2]),
        axial_displacement_mm=relative[2],
        rotation_rad=relative[5],
        torque_nmm=forces[5],
        axial_stiffness_n_mm=link.stiffness[2],
        adjustment_mm=p,
        elastic_extension_mm=u[link.spring_nodes[2]][0],
    )


def _balance(
    m: Frozen,
    deck: Deck,
    f: Field,
    wrenches: list[list[float]],
    loaded: bool,
    size: float,
    scale: float,
) -> tuple[list[float], list[float], float]:
    support = {n for n, _ in deck.fixed if n <= m.nodes}
    linked = {n for link in m.links for n in link.first + link.second}
    occupied = support | linked
    if support & linked or any(n in occupied for n, _ in deck.loads):
        raise EvidenceError("支承、载荷与连接器作用区冲突。")
    load = set()
    for n in range(1, m.nodes + 1):
        if n in support or n in linked:
            continue
        expected = [deck.loads.get((n, d), 0.0) if loaded else 0.0 for d in (1, 2, 3)]
        if math.dist(expected, f[n]) > 1e-6 * max(math.hypot(*expected), 1e-3 * scale):
            raise EvidenceError(f"节点 {n} 实际载荷或自由节点残余力异常。")
        if any(expected):
            load.add(n)
    origin = deck.points[0]
    reaction = joint._wrench(deck.points, f, sorted(support), origin)
    applied = joint._wrench(deck.points, f, sorted(load), origin)
    external = math.hypot(*m.settings.force_n)
    if loaded and math.dist(applied[:3], m.settings.force_n) > 1e-6 * external:
        raise EvidenceError("实测加载合力与冻结外载不符。")
    residual = [x + y for x, y in zip(applied, reaction, strict=True)]
    error = max(
        math.hypot(*residual[:3]) / (external if loaded else scale),
        math.hypot(*residual[3:]) / (size * scale),
    )
    # DAT 实体节点 RF 含约束与连接器端力，接触内力已在接触弹簧处抵消。
    # 由 CF 另取从体合力及关于坐标原点的力矩，再平移至统一参考点。
    groups = list(joint._components(deck).values())
    if len(groups) != 2 or not any(support <= nodes for nodes in groups):
        raise EvidenceError("实体连通性或支承归属不符。")
    base = next(face.body for face in m.faces if face.face == m.settings.support_face)
    for nodes in groups:
        body = base if support <= nodes else next(b for b in m.bodies if b != base)
        total = joint._wrench(deck.points, f, sorted(nodes), origin)
        for pair, wrench in zip(m.pairs, wrenches, strict=True):
            sign = 1 if body == pair.slave_body else -1
            offset = _cross(origin, (wrench[0], wrench[1], wrench[2]))
            for i in range(3):
                total[i] += sign * wrench[i]
                total[i + 3] += sign * (wrench[i + 3] - offset[i])
        error = max(
            error,
            math.hypot(*total[:3]) / scale,
            math.hypot(*total[3:]) / (size * scale),
        )
    if not error <= 0.001:
        raise EvidenceError("夹紧整体或分体合力、力矩不平衡。")
    return reaction[:3], applied[:3], error


def _extract(run: Path, m: Frozen, deck: Deck) -> tuple[Results, Field]:
    files = read(run, m, deck)
    history = converged(files)
    fields = frames(files["mod.frd"], deck)
    header, *stages = files["mod.dat"].split(b"S T E P")
    if header.strip():
        raise EvidenceError("DAT 头部异常。")
    size = max(math.dist(deck.points[0], p) for p in deck.points)
    items = [c for c in m.settings.connectors if c.enabled]
    tension = math.fsum(
        item.force for item in items if isinstance(item, b6.Bolt) and item.force
    )
    results: list[Stage] = []
    for step, (block, frame, (iters, count)) in enumerate(
        zip(stages, fields, history, strict=True), 1
    ):
        nodal, interface = block.split(_STRESS)
        u, f = tables(m, nodal, step, frame)
        peak = max(math.hypot(*u[n]) for n in range(1, m.nodes + 1))
        if not 0 < peak <= 0.01 * size:
            raise EvidenceError("位移为零或超过夹紧小变形范围。")
        pairs, wrenches = zip(
            *contacts(m, deck, u, step, count, peak, size, interface), strict=True
        )
        scale = max(tension, math.hypot(*m.settings.force_n) if step == 2 else 0.0)
        connectors = []
        for item, link, selection in zip(items, m.links, m.active, strict=True):
            if not item.id == link.id == selection.id:
                raise EvidenceError("连接器与选区标识不一致。")
            connectors.append(
                _connector(
                    m,
                    item,
                    link,
                    deck,
                    u,
                    f,
                    peak,
                    size,
                    scale,
                    results[0] if results else None,
                )
            )
        reaction, applied, error = _balance(
            m, deck, f, list(wrenches), step == 2, size, scale
        )
        results.append(
            Stage(
                max_displacement_mm=peak,
                balance_error=error,
                reaction_n=reaction,
                applied_n=applied,
                iterations=iters,
                contact_points=count,
                max_overclosure_mm=max(p.max_overclosure_mm for p in pairs),
                pairs=list(pairs),
                connectors=connectors,
            )
        )
    preload, final = results
    # 定点取值使用同一次校验过的末步 DAT 原值，避免再次打开运行文件。
    return Results(**final.model_dump(), preload=preload), u


def verified_field(run: Path, model: Frozen, deck: Deck) -> tuple[Results, Field]:
    try:
        return _extract(run, model, deck)
    except EvidenceError as exc:
        raise ValueError(f"夹紧结果校验失败。{exc}") from exc
    except (
        ValueError,
        OSError,
        ArithmeticError,
        LookupError,
        StopIteration,
        TypeError,
    ) as exc:
        raise ValueError(
            "夹紧结果校验失败，请核对两步收敛、位移、预紧与接触传力。"
        ) from exc


def extract(run: Path, model: Frozen, deck: Deck) -> Results:
    return verified_field(run, model, deck)[0]
