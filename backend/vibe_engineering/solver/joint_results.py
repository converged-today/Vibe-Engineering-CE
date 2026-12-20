"""同次静力的原生场、各端合力与力矩、广义弹簧力和实际位移交叉核验。"""

import math
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import replace
from hashlib import sha256
from pathlib import Path

from . import model_run, r05
from .connector import Connector
from .contact_geometry import _cross, _minus
from .joint_geometry import check_clearance
from .joint_kinematics import _columns, frame, projection
from .joint_schema import Frozen, Link, Results, Transfer
from .model_input import Deck, Vector

OUTPUTS = {"ccx.log": 4, "mod.dat": 8, "mod.frd": 32, "mod.sta": 1, "mod.cvg": 1}
type Field = dict[int, Vector]


def _read(
    run: Path, model: Frozen, deck: Deck
) -> tuple[dict[str, bytes], list[Vector]]:
    r05.check_path(run, directory=True)
    raw = deck.normalized
    if (
        r05.check_path(run / "mod.inp").st_size != len(raw)
        or (run / "mod.inp").read_bytes() != raw
        or sha256(raw).hexdigest() != model.input_sha256
        or model.model_id
        != "joint-"
        + sha256(model.settings.model_dump_json().encode() + raw).hexdigest()
        or (len(deck.points), len(deck.cells), len(deck.fixed))
        != (model.nodes, model.elements, model.constrained_dofs)
    ):
        raise ValueError("连接器原始输入不符。")
    files = {}
    for name, limit in OUTPUTS.items():
        path = run / name
        if not 0 < r05.check_path(path).st_size <= limit * 1024**2:
            raise ValueError
        files[name] = path.read_bytes()
    log = files["ccx.log"]
    sta = files["mod.sta"].splitlines()
    cvg = files["mod.cvg"].splitlines()
    if (
        b"CalculiX Version 2.24," not in log
        or log.count(b"Static analysis was selected") != 1
        or log.count(b"Job finished") != 1
        or b"*ERROR" in log.upper()
        or b"*WARNING" in log.upper()
        or len(sta) != 3
        or b"SUMMARY OF JOB INFORMATION" not in sta[0]
        or list(map(float, sta[2].split())) != [1.0, 1.0, 1.0, 1.0, 1.0, 1.0, 1.0]
        or len(cvg) != 4
        or b"SUMMARY OF C0NVERGENCE INFORMATION" not in cvg[0]
        or b"1U" + raw.splitlines()[1] not in files["mod.frd"][:100]
    ):
        raise ValueError("连接器运行身份、日志或终态异常。")
    solid = replace(deck, fixed={(n, d) for n, d in deck.fixed if n <= model.nodes})
    return files, model_run._fields(files["mod.frd"], solid, [])


def _tables(
    dat: bytes, model: Frozen, vectors: list[Vector], stamp: bytes
) -> tuple[Field, Field]:
    rows = iter(line.split() for line in dat.splitlines() if line.strip())
    if next(rows) != [b"S", b"T", b"E", b"P", b"1"] or next(rows) != [
        b"INCREMENT",
        b"1",
    ]:
        raise ValueError
    spring = [n for link in model.links for n in link.spring_nodes]
    if len(spring) != model.spring_elements or spring != sorted(set(spring)):
        raise ValueError
    u: Field = {}
    f: Field = {}
    for name, nodes in [
        (b"SOLID" + stamp, list(range(1, model.nodes + 1))),
        (b"SPRINGS", spring),
    ]:
        if not nodes:
            continue
        for table, label in [
            (u, b"displacements (vx,vy,vz)"),
            (f, b"forces (fx,fy,fz)"),
        ]:
            header = next(rows)
            if (
                header[:-1] != (label + b" for set " + name + b" and time").split()
                or float(header[-1]) != 1
            ):
                raise ValueError
            for n in nodes:
                num, *values = next(rows)
                x, y, z = map(float, values)
                if (
                    int(num) != n
                    or n in table
                    or not math.isfinite(math.hypot(x, y, z))
                ):
                    raise ValueError
                if n > model.nodes and (y or z):
                    raise ValueError
                table[n] = (x, y, z)
    if next(rows, None) is not None:
        raise ValueError
    for n, v in enumerate(vectors, 1):
        if not all(
            math.isclose(a, b, rel_tol=6e-6) for a, b in zip(u[n], v, strict=True)
        ):
            raise ValueError("FRD 与 DAT 实体位移不一致。")
    return u, f


def _wrench(
    points: list[Vector], forces: Field, nodes: Iterable[int], origin: Vector
) -> list[float]:
    totals = [0.0] * 6
    for n in nodes:
        f = forces[n]
        m = _cross(_minus(points[n - 1], origin), f)
        for j, val in enumerate((*f, *m)):
            totals[j] += val
    return totals


def _end(
    link: Link,
    points: list[Vector],
    nodes: list[int],
    u: Field,
    f: Field,
    rigid: bool,
    peak: float,
) -> tuple[list[float], list[float]]:
    if not nodes:
        return [0.0] * 6, [0.0] * 6
    x, y, z = link.origin_mm
    values = _wrench(points, f, nodes, (x, y, z))
    force = [
        math.sumprod(axis, values[offset : offset + 3])
        for offset in (0, 3)
        for axis in frame(link)
    ]
    rows = projection(link, points, nodes)
    q = [math.fsum(c * u[n][d - 1] for (n, d), c in row.items()) for row in rows]
    if rigid:
        for (n, d), coeff in _columns(link, points, nodes).items():
            if abs(math.sumprod(coeff, q) - u[n][d - 1]) > 1e-5 * peak:
                raise ValueError("刚性连接器端部位移不符合刚体运动。")
    else:
        for n in nodes:
            for d in range(3):
                expected = math.fsum(
                    rows[i][n, d + 1] * val for i, val in enumerate(force)
                )
                if abs(expected - f[n][d]) > 1e-5 * max(1e-12, math.hypot(*force)):
                    raise ValueError("分布连接器端部节点力与作用区权重不符。")
    return q, force


def _transfer(
    link: Link,
    item: Connector,
    points: list[Vector],
    u: Field,
    f: Field,
    peak: float,
    size: float,
    total: float,
) -> Transfer:
    a, fa = _end(link, points, link.first, u, f, item.behavior == "RBE2", peak)
    b, fb = _end(link, points, link.second, u, f, item.behavior == "RBE2", peak)
    relative = [y - x for x, y in zip(a, b, strict=True)]
    # 第一端的实体节点力为正拉。接地时仅取第二端实体力的反向。
    forces = [-v for v in fb]
    springs = iter(link.spring_nodes)
    for i, k in enumerate(link.stiffness):
        scale = 1.0 if i < 3 else size
        tol = 0.001 * total * scale
        if link.first and abs(forces[i] - fa[i]) > tol:
            raise ValueError("连接器两端合力或力矩不平衡。")
        if k is None:
            expected = 0.0
        elif not k:
            if abs(forces[i]) > tol:
                raise ValueError("自由分量存在传力。")
            continue
        else:
            node = next(springs)
            expected = u[node][0]
            measured = f[node][0]
            # 近零广义力在 CCX 的 MPC 消元和 DAT 有限精度下有绝对舍入误差。
            if abs(forces[i] - measured) > tol or not math.isclose(
                k * expected, measured, rel_tol=2e-6, abs_tol=1e-10 * total * scale
            ):
                raise ValueError("弹簧力与端部合力或刚度不匹配。")
            forces[i] = measured
        if abs(relative[i] - expected) * scale > 1e-4 * peak:
            raise ValueError("相对位移或转角与约束不一致。")
        relative[i] = expected
    if next(springs, None) is not None or math.hypot(*relative[3:]) > 0.1:
        raise ValueError("请核对弹簧节点和小转角假设。")
    return Transfer(
        id=item.id,
        type=item.type,
        behavior=item.behavior,
        axial_force_n=forces[2],
        shear_force_n=math.hypot(*forces[:2]),
        axial_displacement_mm=relative[2],
        rotation_rad=relative[5],
        torque_nmm=forces[5],
        axial_stiffness_n_mm=link.stiffness[2] or None,
    )


def _components(deck: Deck) -> dict[int, set[int]]:
    parent = list(range(len(deck.points) + 1))

    def root(n: int) -> int:
        while parent[n] != n:
            parent[n] = parent[parent[n]]
            n = parent[n]
        return n

    for _, nodes in deck.cells:
        first = root(nodes[0])
        for n in nodes[1:]:
            parent[root(n)] = first
    groups: dict[int, set[int]] = defaultdict(set)
    for n in range(1, len(parent)):
        groups[root(n)].add(n)
    return groups


def _balance(
    model: Frozen, deck: Deck, u: Field, f: Field, size: float, total: float
) -> tuple[list[float], float]:
    support = {n for n, _ in deck.fixed if n <= model.nodes}
    connected: set[int] = set()
    for link in model.links:
        connected.update(link.first + link.second)
        if not link.first:
            support.update(link.second)
    applied = {}
    for n in range(1, model.nodes + 1):
        if n in support or n in connected:
            continue
        force = (
            deck.loads.get((n, 1), 0.0),
            deck.loads.get((n, 2), 0.0),
            deck.loads.get((n, 3), 0.0),
        )
        if math.dist(f[n], force) > 1e-5 * total:
            raise ValueError("实体节点载荷不符。")
        if any(force):
            applied[n] = force
    origin = deck.points[0]
    reaction = _wrench(deck.points, f, sorted(support), origin)
    load = _wrench(deck.points, applied, applied, origin)
    if math.dist(load[:3], model.settings.force_n) > 1e-8 * total:
        raise ValueError("合力与加载输入不符。")
    residual = [a + b for a, b in zip(load, reaction, strict=True)]
    error = max(math.hypot(*residual[:3]), math.hypot(*residual[3:]) / size) / total
    # 所有实体的内力分别自平衡。全局平衡单独通过不能排除串错界面的情况。
    groups = _components(deck)
    if len(groups) != len(model.bodies):
        raise ValueError("实体数量与原网格不一致。")
    for nodes in groups.values():
        body = _wrench(deck.points, f, sorted(nodes), origin)
        error = max(
            error, math.hypot(*body[:3]) / total, math.hypot(*body[3:]) / (size * total)
        )
    if len(groups) > 1:
        deformed = {
            n: (x + u[n][0], y + u[n][1], z + u[n][2])
            for n, (x, y, z) in enumerate(deck.points, 1)
        }
        check_clearance(groups, deformed, model.links)
    if not error <= 0.001:
        raise ValueError("合力或力矩不平衡。")
    return reaction[:3], error


def extract(run: Path, model: Frozen, deck: Deck) -> Results:
    try:
        files, vectors = _read(run, model, deck)
        stamp = deck.normalized.splitlines()[1].split()[-1]
        u, f = _tables(files["mod.dat"], model, vectors, stamp)
        size = max(math.dist(p, deck.points[0]) for p in deck.points)
        peak = max(math.hypot(*u[n]) for n in range(1, model.nodes + 1))
        if not 0 < peak <= 0.05 * size:
            raise ValueError("位移为零或超出线性小变形范围。")
        total = math.hypot(*model.settings.force_n)
        reaction, error = _balance(model, deck, u, f, size, total)
        transfers = []
        active = (c for c in model.settings.connectors if c.enabled)
        for link, c, selection in zip(model.links, active, model.active, strict=True):
            if not link.id == c.id == selection.id:
                raise ValueError
            transfers.append(_transfer(link, c, deck.points, u, f, peak, size, total))
        return Results(
            max_displacement_mm=peak,
            balance_error=error,
            reaction_n=reaction,
            connectors=transfers,
        )
    except (OSError, ArithmeticError, LookupError, StopIteration, TypeError) as exc:
        raise ValueError("连接器原始输出不完整或无法读取。") from exc
