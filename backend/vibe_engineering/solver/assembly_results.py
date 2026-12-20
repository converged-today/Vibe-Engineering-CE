"""同次 CCX 2.24 静力增量。核对位移、各对接触积分点、合力及逐体平衡。"""

import math
import re
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path

from . import model_run, r05
from .assembly_schema import ContactResult, Frozen, Results
from .contact_geometry import Side, _cross
from .contact_results import _vectors
from .model_input import Deck, Vector

OUTPUTS = {"ccx.log": 4, "mod.sta": 1, "mod.cvg": 1, "mod.dat": 64, "mod.frd": 16}

_STRESS = b"contact stress (slave element+face,press,tang1,tang2) for all contact elements and time"
_OPENING = b"relative contact displacement (slave element+face,normal,tang1,tang2) for all contact elements and time"
_STATS = b"statistics for slave set "


def _converged(files: dict[str, bytes], increments: int) -> tuple[int, int]:
    log = files["ccx.log"]
    if (
        any(
            s not in log
            for s in (
                b"CalculiX Version 2.24,",
                b"Static analysis was selected",
                b"Newton-Raphson iterative procedure is active",
                b"Job finished",
            )
        )
        or b"*ERROR" in log.upper()
        or b"*WARNING" in log.upper()
        or sum(
            row.strip().partition(b";")[0] == b"convergence" for row in log.splitlines()
        )
        != increments
    ):
        raise ValueError("求解器日志缺少完整收敛记录或含异常。")
    history = re.findall(rb"Number of contact spring elements=\s*([0-9]+)", log)
    steps = files["mod.sta"].splitlines()[2:]
    iterations = files["mod.cvg"].splitlines()[4:]
    index = 0
    if len(steps) != increments or len(history) != len(iterations):
        raise ValueError("增量日志与收敛记录不符。")
    for i, row in enumerate(steps, 1):
        status = _vectors(row, 7)
        if (
            status[:3] != [1, i, 1]
            or status[4:] != [i / increments, i / increments, 1 / increments]
            or not status[3].is_integer()
            or not 1 <= status[3] <= len(iterations) - index
        ):
            raise ValueError("增量尝试次数、迭代数或时间不符。")
        for j in range(1, int(status[3]) + 1):
            info = _vectors(iterations[index], 9)
            if (
                info[:4] != [1, i, 1, j]
                or info[4] <= 0
                or info[4] != int(history[index])
            ):
                raise ValueError("接触积分点或迭代序列不符。")
            index += 1
    if index != len(iterations):
        raise ValueError("收敛序列中出现额外记录。")
    return index, int(history[-1])


def _field(frd: bytes, deck: Deck, increments: int) -> list[Vector]:
    # 只请求最终一个时刻。FRD 的第 1 帧必须对应最后一个实际增量。
    if not frd.rstrip().endswith(b" 9999"):
        raise ValueError
    mesh, frame = frd.rstrip().removesuffix(b" 9999").split(b"    1PSTEP")
    model_run._check_mesh(mesh, deck)
    rows = frame.splitlines()
    info = rows[1]
    if (
        len(rows) != len(deck.points) + 8
        or rows[0].split() != [b"1", str(increments).encode(), b"1"]
        or info[:12].split() != [b"100CL", b"101"]
        or float(info[12:24]) != 1
        or int(info[24:36]) != len(deck.points)
        or info[36:].split() != [b"0", b"1", b"1"]
        or rows[2].split() != [b"-4", b"DISP", b"4", b"1"]
        or rows[-1].strip() != b"-3"
    ):
        raise ValueError("位移场的节点数、时刻或增量与终态不符。")
    vectors = [model_run._vector(row, i) for i, row in enumerate(rows[7:-1], 1)]
    if any(vectors[n - 1][d - 1] for n, d in deck.fixed):
        raise ValueError("导向或支承的约束分量非零。")
    return vectors


def _files(run: Path, model: Frozen, deck: Deck) -> dict[str, bytes]:
    r05.check_path(run, directory=True)
    inp = run / "mod.inp"
    if (
        r05.check_path(inp).st_size != len(deck.normalized)
        or inp.read_bytes() != deck.normalized
        or sha256(deck.normalized).hexdigest() != model.input_sha256
        or "assembly-"
        + sha256(
            model.settings.model_dump_json().encode() + deck.normalized
        ).hexdigest()
        != model.model_id
    ):
        raise ValueError("装配输入与冻结摘要不符。")
    raw = {}
    for name, limit in OUTPUTS.items():
        path = run / name
        if not 0 < r05.check_path(path).st_size <= limit * 1024**2:
            raise ValueError(f"{name} 缺失、为空或过大。")
        raw[name] = path.read_bytes()
    return raw


def _owners(deck: Deck, pairs: int) -> dict[Side, int]:
    # 实际提交的从侧，不能仅靠 DAT 中的行顺序或名称猜测归属。
    result: dict[Side, int] = {}
    regions = deck.normalized.split(b"*SURFACE,TYPE=ELEMENT,NAME=S")[1:]
    if len(regions) != pairs:
        raise ValueError
    for i, region in enumerate(regions):
        label, *rows = region.partition(b"*")[0].splitlines()
        if int(label) != i + 1 or not rows:
            raise ValueError
        for row in rows:
            e, s = map(int, row.split(b",S"))
            if (e, s) in result:
                raise ValueError
            result[e, s] = i
    return result


@dataclass
class _Samples:
    count: int = 0
    pressure: float = 0.0
    depth: float = 0.0


def _samples(
    pressure: bytes, gap: bytes, model: Frozen, deck: Deck, count: int
) -> list[_Samples]:
    owners = _owners(deck, len(model.pairs))
    samples = [_Samples() for _ in model.pairs]
    stress = pressure.strip().splitlines()
    separation = gap.strip().splitlines()
    if (
        len(stress) != len(separation)
        or len(stress) != count + 2
        or float(stress[0]) != 1
        or float(separation[0]) != 1
        or stress[1].strip()
        or separation[1].strip()
    ):
        raise ValueError("接触积分点数量或时间与收敛记录不符。")
    for p, u in zip(stress[2:], separation[2:], strict=True):
        e, s, value, t1, t2 = _vectors(p, 5)
        ee, ss, opening, x, y = _vectors(u, 5)
        if (
            not e.is_integer()
            or not s.is_integer()
            or e != ee
            or s != ss
            or t1
            or t2
            or x
            or y
            or value <= 0
            or opening >= 0
            or not math.isclose(value, -opening * model.penalty_n_mm3, rel_tol=2e-5)
        ):
            raise ValueError("积分点压力与法向压入量、接触定律或单元侧不符。")
        sample = samples[owners[int(e), int(s)]]
        sample.count += 1
        sample.pressure = max(sample.pressure, value)
        sample.depth = max(sample.depth, -opening)
    return samples


def _statistics(
    block: bytes, index: int, model: Frozen, sample: _Samples
) -> tuple[ContactResult, list[float]]:
    pair = model.pairs[index - 1]
    name = f"S{index}, master set M{index} and time".encode()
    (
        title,
        force_label,
        force,
        center_label,
        center,
        moment_label,
        moment,
        total_label,
        total,
    ) = [line.strip() for line in block.splitlines() if line.strip()]
    if (
        not title.startswith(name)
        or float(title[len(name) :]) != 1
        or not force_label.startswith(b"total surface force")
        or center_label != b"center of gravity and mean normal"
        or not moment_label.startswith(b"moment about the center of gravity")
        or b"normal force (+ = tension)" not in total_label
    ):
        raise ValueError("接触对输出标识或分析时刻不符。")
    wrench = _vectors(force, 6)
    nx, ny, nz = _vectors(center, 6)[3:]
    _vectors(moment, 3)
    area, normal, shear = _vectors(total, 3)
    # 接触法向与施载轴可以不同。CF 的平均法向指向从面外侧，力为负压乘该法向。
    expected = [
        -math.sumprod(pair.normal, d) for d in (model.x_axis, model.y_axis, model.axis)
    ]
    # 斜面分两次加载，第二增量法向随半载形状更新。逐点切应力仍必须为零。
    direction_tolerance = 0.001 if model.inclined else 1.0e-6
    if (
        sample.count < 1
        or not 0 < area <= pair.area_mm2 * 1.005
        or normal >= 0
        or math.dist((nx, ny, nz), expected) > direction_tolerance
        or abs(shear) > direction_tolerance * abs(normal)
        or math.dist(wrench[:3], [normal * t for t in (nx, ny, nz)])
        > (direction_tolerance + 1e-6) * abs(normal)
        or -normal > area * sample.pressure * 1.0001
    ):
        raise ValueError(
            f"主面 {pair.master_face}、从面 {pair.slave_face} 的压紧力、面积或法向不一致。"
        )
    return ContactResult(
        master_face=pair.master_face,
        slave_face=pair.slave_face,
        contact_force_n=-normal,
        contact_area_mm2=area,
        contact_points=sample.count,
        max_pressure_mpa=sample.pressure,
        max_overclosure_mm=sample.depth,
    ), wrench


def _body_check(
    model: Frozen,
    deck: Deck,
    nodal: bytes,
    wrenches: list[list[float]],
    reaction: list[float],
) -> float:
    # 支承、导向取 DAT 的实际约束分量，加载用冻结的等效节点力。
    # 对每个实体分别核对三方向力和关于局部原点的力矩，包括斜面引起的横向反力。
    sums = {b: [0.0] * 6 for b in model.bodies}

    def add(body: int, values: list[float], sign: float = 1.0) -> None:
        for i, value in enumerate(values):
            sums[body][i] += sign * value

    bottom, top = set(model.bodies), set(model.bodies)
    for p, w in zip(model.pairs, wrenches, strict=True):
        add(p.slave_body, w)
        add(p.master_body, w, -1.0)
        lower, upper = p.master_body, p.slave_body
        if w[2] < 0:
            lower, upper = upper, lower
        bottom.discard(upper)
        top.discard(lower)
    (base,) = bottom
    (load,) = top
    force = model.settings.force_n
    axial = {b: w[2] for b, w in sums.items()}
    axial[base] += reaction[2]
    axial[load] -= force
    guide = {n: g.body for g in model.guides for n in (g.xy_node, g.y_node)}
    forces = nodal.split(b"forces (fx,fy,fz) for set ALL and time")[1].split()
    for n, d in sorted(deck.fixed | deck.loads.keys()):
        if (n, d) in deck.fixed:
            body = base if d == 3 else guide[n]
            f = float(forces[4 * n - 3 + d])
        else:
            body = load
            f = deck.loads[n, d]
        vector: Vector = (
            f if d == 1 else 0.0,
            f if d == 2 else 0.0,
            f if d == 3 else 0.0,
        )
        add(body, [*vector, *_cross(deck.points[n - 1], vector)])
    scale = max(math.hypot(*p) for p in deck.points)
    for body, w in sums.items():
        if (
            max(math.hypot(*w[:3]), math.hypot(*w[3:]) / scale)
            > 0.001 * model.settings.force_n
        ):
            raise ValueError(f"实体 {body} 受力或力矩不平衡。")
    return (
        max(math.hypot(*reaction[:2], reaction[2] - force), *map(abs, axial.values()))
        / force
    )


def _extract(run: Path, model: Frozen, deck: Deck) -> Results:
    files = _files(run, model, deck)
    increments = 2 if model.inclined else 1
    iterations, count = _converged(files, increments)
    disp = _field(files["mod.frd"], deck, increments)
    nodal, rest = files["mod.dat"].split(_STRESS)
    heading = nodal.partition(b"displacements (vx,vy,vz) for set ALL and time")[0]
    if heading.split() != [
        b"S",
        b"T",
        b"E",
        b"P",
        b"1",
        b"INCREMENT",
        str(increments).encode(),
    ]:
        raise ValueError("节点位移、反力和接触输出不属于最终增量。")
    peak, reaction = model_run._static(nodal, deck, disp)
    if math.fsum(disp[n - 1][d - 1] * f for (n, d), f in deck.loads.items()) <= 0:
        raise ValueError("压紧力与加载位移方向不符。")
    pressure, rest = rest.split(_OPENING)
    gap, *stats = rest.split(_STATS)
    samples = _samples(pressure, gap, model, deck, count)
    pairs = []
    wrenches = []
    # CF 是施于从体的合力，各体正负相抵。并联分载按实体平衡，串联不能累加。
    for i, (sample, block) in enumerate(zip(samples, stats, strict=True), 1):
        result, wrench = _statistics(block, i, model, sample)
        wrenches.append(wrench)
        pairs.append(result)
    error = _body_check(model, deck, nodal, wrenches, reaction)
    if error > 0.001:
        raise ValueError("支反力或逐实体界面合力与压紧载荷不平衡。")
    return Results(
        max_displacement_mm=peak,
        balance_error=error,
        reaction_n=reaction[2],
        iterations=iterations,
        contact_points=count,
        max_overclosure_mm=max(p.max_overclosure_mm for p in pairs),
        pairs=pairs,
    )


def extract(run: Path, model: Frozen, deck: Deck) -> Results:
    try:
        return _extract(run, model, deck)
    except (ValueError, OSError, IndexError, KeyError, ArithmeticError) as exc:
        raise ValueError(
            "装配结果不完整或与冻结模型不符，请核对收敛、位移场、反力和接触积分输出。"
        ) from exc
