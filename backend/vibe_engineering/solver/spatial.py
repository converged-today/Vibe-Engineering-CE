"""三维无摩擦装配静力。以同次 CCX 积分点、界面合力及两端 RF 交叉校验。"""

import math
from dataclasses import dataclass, replace
from hashlib import sha256
from pathlib import Path

from . import model_run, r05
from .assembly_results import _OPENING, _STATS, _STRESS, _converged, _owners
from .contact_geometry import _SIDES, _cross, _minus
from .contact_results import _contact_table, _vectors
from .model_input import Deck, Vector
from .spatial_geometry import fingerprint
from .spatial_input import build, detect, inspect_mesh, validate_settings
from .spatial_schema import Candidate, Conditions, Frozen, Results, Transfer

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

OUTPUTS = {"ccx.log": 4, "mod.sta": 1, "mod.cvg": 1, "mod.dat": 64, "mod.frd": 16}


def _files(run: Path, m: Frozen, deck: Deck) -> dict[str, bytes]:
    r05.check_path(run, directory=True)
    inp = run / "mod.inp"
    if (
        r05.check_path(inp).st_size != len(deck.normalized)
        or inp.read_bytes() != deck.normalized
        or sha256(deck.normalized).hexdigest() != m.input_sha256
        or m.candidate_sha256 != fingerprint(m)
        or m.settings.candidate_sha256 != m.candidate_sha256
        or m.settings.mesh_id != m.mesh_id
        or float(
            deck.normalized.split(b"PRESSURE-OVERCLOSURE=LINEAR\n")[1].splitlines()[0]
        )
        != m.penalty_n_mm3
        or "spatial-"
        + sha256(m.settings.model_dump_json().encode() + deck.normalized).hexdigest()
        != m.model_id
        or (len(deck.points), len(deck.cells), len(deck.fixed))
        != (m.nodes, m.elements, m.constrained_dofs)
    ):
        raise ValueError("输入、网格与本次冻结摘要不符。")
    files = {}
    for name, limit in OUTPUTS.items():
        path = run / name
        if not 0 < r05.check_path(path).st_size <= limit * 1024**2:
            raise ValueError(f"{name} 缺失、为空或过大。")
        files[name] = path.read_bytes()
    return files


def _nodes(deck: Deck, name: bytes) -> set[int]:
    region = deck.normalized.split(b"*NSET,NSET=" + name + b"\n")[1].partition(b"*")[0]
    return set(map(int, region.splitlines()))


def _wrench(force: list[float], point: Vector) -> list[float]:
    x, y, z = force
    return [*force, *_cross(point, (x, y, z))]


def _nodal(
    m: Frozen, deck: Deck, frd: bytes, nodal: bytes
) -> tuple[float, list[float], list[float]]:
    base, top = _nodes(deck, b"BASE"), _nodes(deck, b"LOAD")
    zero = {(n, d) for n in base for d in (1, 2, 3)}
    disp = m.settings.mode == "displacement"
    expected = zero | {(n, d) for n in top for d in (1, 2, 3)} if disp else zero
    if not base or not top or base & top or expected != deck.fixed:
        raise ValueError("支承、加载与冻结自由度不符。")
    tag = deck.normalized.splitlines()[1]
    fields = frd.split(b"    1PSTEP")[1].splitlines()
    if frd.splitlines()[1].strip() != b"1U" + tag or [
        row.split()[1] for row in fields[3:7]
    ] != [b"D1", b"D2", b"D3", b"ALL"]:
        raise ValueError("FRD 工况标识或位移分量不符。")
    field = model_run._fields(frd, replace(deck, fixed=zero), [])
    heading, values = nodal.split(b"displacements (vx,vy,vz) for set ALL and time")
    if heading.split() != [b"S", b"T", b"E", b"P", b"1", b"INCREMENT", b"1"]:
        raise ValueError("非本次静力终态。")
    displacement, force = values.split(b"forces (fx,fy,fz) for set ALL and time")
    t1, *rows = displacement.strip().splitlines()
    t2, *forces = force.strip().splitlines()
    if float(t1) != 1 or float(t2) != 1 or rows.pop(0).strip() or forces.pop(0).strip():
        raise ValueError("节点输出时刻不符。")
    reaction = [0.0] * 6
    applied = [0.0] * 6
    work = peak = free = 0.0
    for n, (row, rf, reference) in enumerate(zip(rows, forces, field, strict=True), 1):
        i, *u = _vectors(row, 4)
        j, *f = _vectors(rf, 4)
        if (
            i != n
            or j != n
            or any(
                not math.isclose(x, y, rel_tol=6e-6)
                for x, y in zip(u, reference, strict=True)
            )
        ):
            raise ValueError(f"节点 {n} 的 DAT 与 FRD 位移或编号不符。")
        peak = max(peak, math.hypot(*u))
        if n in base:
            end = reaction
        elif n in top:
            if disp:
                if any(
                    not math.isclose(x, y, rel_tol=1e-6)
                    for x, y in zip(u, m.settings.vector, strict=True)
                ):
                    raise ValueError("加载面位移与指定位移不符。")
            else:
                prescribed = [deck.loads.get((n, d), 0.0) for d in (1, 2, 3)]
                if math.dist(prescribed, f) > 1e-6 * math.hypot(*prescribed):
                    raise ValueError("加载面实际节点力与冻结载荷不符。")
            work += math.sumprod(u, f)
            end = applied
        else:
            free = max(free, math.hypot(*f))
            continue
        for k, value in enumerate(_wrench(f, deck.points[n - 1])):
            end[k] += value
    scale = math.hypot(*applied[:3])
    if (
        work <= 0
        or not scale
        or free > 1e-5 * scale
        or (not disp and math.dist(applied[:3], m.settings.vector) > 1e-6 * scale)
    ):
        raise ValueError("加载做功、自由节点残余力或实测合力异常。")
    return peak, reaction, applied


@dataclass
class _Samples:
    count: int = 0
    pressure: float = 0.0
    depth: float = 0.0
    area: float = 0.0
    normal: Vector | None = None


def _samples(
    m: Frozen, deck: Deck, pressure: bytes, opening: bytes, count: int, peak: float
) -> list[_Samples]:
    owners = _owners(deck, len(m.pairs))
    samples = [_Samples() for _ in m.pairs]
    seen = set()
    for (side, p), (other, u) in zip(
        _contact_table(pressure, count), _contact_table(opening, count), strict=True
    ):
        if (
            side != other
            or p <= 0
            or u >= 0
            or -u > 2.001 * peak
            or not math.isclose(p, -u * m.penalty_n_mm3, rel_tol=3e-6)
        ):
            raise ValueError("接触应力、单元侧或法向压入量不符。")
        sample = samples[owners[side]]
        sample.count += 1
        sample.pressure = max(p, sample.pressure)
        sample.depth = max(-u, sample.depth)
        if side not in seen:
            seen.add(side)
            e, k = side
            cell = deck.cells[e - 1][1]
            a, b, c = (deck.points[cell[i] - 1] for i in _SIDES[k - 1])
            x, y, z = _cross(_minus(b, a), _minus(c, a))
            size = math.hypot(x, y, z)
            sample.area += size / 2
            sample.normal = (x / size, y / size, z / size)
    return samples


def _transfer(
    m: Frozen, i: int, sample: _Samples, block: bytes, span: float
) -> tuple[Transfer, list[float]]:
    pair = m.pairs[i - 1]
    title, l1, force, l2, center, l3, moment, l4, total = [
        row.strip() for row in block.splitlines() if row.strip()
    ]
    label = f"S{i}, master set M{i} and time".encode()
    if (
        not title.startswith(label)
        or float(title[len(label) :]) != 1
        or l1
        != b"total surface force (fx,fy,fz) and moment about the origin (mx,my,mz)"
        or l2 != b"center of gravity and mean normal"
        or l3 != b"moment about the center of gravity(mx,my,mz)"
        or l4 != b"area,  normal force (+ = tension) and shear force (size)"
    ):
        raise ValueError("界面合力所属主从面、列名或时刻不匹配。")
    wrench = _vectors(force, 6)
    xyz = wrench[:3]
    size = math.hypot(*xyz)
    cx, cy, cz, *normal = _vectors(center, 6)
    local = _vectors(moment, 3)
    area, signed, shear = _vectors(total, 3)
    # 曲面上各积分点均无切应力，但 CF 用未归一化的平均法向分解合力。
    # 核对其投影和余矢量，不把该余量解释为摩擦力。
    if (
        not sample.count
        or not sample.normal
        or signed >= 0
        or shear < 0
        or not 0 < area <= min(pair.area_mm2, sample.area) * 1.005
        or size > area * sample.pressure * 1.005
        or math.hypot(*normal) > 1.00001
        or abs(signed - math.sumprod(xyz, normal)) > 3e-6 * size
        or abs(shear - math.dist(xyz, [signed * n for n in normal])) > 3e-6 * size
        or math.dist(
            wrench[3:],
            [x + y for x, y in zip(local, _wrench(xyz, (cx, cy, cz))[3:], strict=True)],
        )
        > 3e-6 * size * span
        or (
            not pair.curved
            and (math.dist(normal, sample.normal) > 1e-6 or shear > 1e-6 * size)
        )
    ):
        raise ValueError(
            f"主面 {pair.master_face}、从面 {pair.slave_face} 合力、力矩或受压面积异常。"
        )
    return Transfer(
        master_face=pair.master_face,
        slave_face=pair.slave_face,
        force_n=xyz,
        contact_force_n=size,
        contact_points=sample.count,
        contact_area_mm2=area,
        max_pressure_mpa=sample.pressure,
        max_overclosure_mm=sample.depth,
    ), wrench


def _extract(run: Path, m: Frozen, deck: Deck) -> Results:
    files = _files(run, m, deck)
    iterations, count = _converged(files, 1)
    history = files["mod.cvg"].splitlines()[4:]
    log = files["ccx.log"].splitlines()
    flags = [row.strip() for row in log if b"convergence" in row]
    times = [
        float(row.partition(b"=")[2]) for row in log if b"actual total time=" in row
    ]
    if (
        flags != [b"no convergence"] * (iterations - 1) + [b"convergence"]
        or times != [1.0]
        or any(min(_vectors(row, 9)[5:]) < 0 for row in history)
        or _vectors(history[-1], 9)[5] > 0.5
    ):
        raise ValueError("终态增量未完整收敛或相对残差超过 0.5%。")
    nodal, contact = files["mod.dat"].split(_STRESS)
    peak, reaction, applied = _nodal(m, deck, files["mod.frd"], nodal)
    span = max(math.hypot(*p) for p in deck.points)
    if peak > span * 0.01:
        raise ValueError("位移超出小变形范围，请核对支承与接触稳定性。")
    pressure, rest = contact.split(_OPENING)
    opening, *stats = rest.split(_STATS)
    samples = _samples(m, deck, pressure, opening, count, peak)
    # 以实际所选的支承面、加载面归属统计，而非候选建议面。
    owners = {f.face: f.body for f in m.faces}
    sums = {b: [0.0] * 6 for b in m.bodies}
    sums[owners[m.settings.support_face]] = reaction.copy()
    sums[owners[m.settings.load_face]] = applied.copy()
    pairs = []
    for i, (sample, block) in enumerate(zip(samples, stats, strict=True), 1):
        transfer, wrench = _transfer(m, i, sample, block, span)
        pairs.append(transfer)
        p = m.pairs[i - 1]
        for k, x in enumerate(wrench):
            sums[p.slave_body][k] += x
            sums[p.master_body][k] -= x
    # 接触对的 CF 为从体所受力，逐体核对分载，整体和各体均按实测加载合力归一。
    scale = math.hypot(*applied[:3])
    sums[0] = [x + y for x, y in zip(reaction, applied, strict=True)]
    error = 0.0
    for body, total in sums.items():
        error = max(
            error,
            math.hypot(*total[:3]) / scale,
            math.hypot(*total[3:]) / (scale * span),
        )
        if error > 0.001:
            raise ValueError(
                (f"实体 {body}" if body else "整体") + "合力或力矩不平衡。"
            )
    return Results(
        max_displacement_mm=peak,
        reaction_n=reaction[:3],
        applied_n=applied[:3],
        balance_error=error,
        iterations=iterations,
        contact_points=count,
        pairs=pairs,
        max_overclosure_mm=max(p.max_overclosure_mm for p in pairs),
    )


def extract(run: Path, model: Frozen, deck: Deck) -> Results:
    try:
        return _extract(run, model, deck)
    except (ValueError, OSError, KeyError, IndexError, ArithmeticError) as exc:
        raise ValueError(
            "空间接触结果不完整或与冻结模型不符，请核对日志、位移、反力与各界面传力。"
        ) from exc
