"""两步库仑接触的实算入口与 CalculiX 2.24 逐增量核验。"""

import math
from collections.abc import Iterator
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from typing import Literal

from . import model_run, r05
from .contact_geometry import Pair, Side, Strict
from .friction_input import (
    INCREMENTS,
    Candidate,
    Conditions,
    Frozen,
    build,
    detect,
    inspect_mesh,
)
from .model_input import Deck, Vector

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
]

OUTPUTS = {"ccx.log": 4, "mod.sta": 1, "mod.cvg": 1, "mod.dat": 64, "mod.frd": 16}
_BALANCE = 0.001
# DAT 的 CSTR / CDIS 以七位有效数字给出。避免把舍入差判为超出库仑极限。
_LOCAL_TOL = 3e-6


class Increment(Strict):
    step: int
    increment: int
    iterations: int
    residual_percent: float
    compression_mm: float
    tangential_mm: float
    max_displacement_mm: float
    reaction_x_n: float
    reaction_z_n: float
    balance_error: float
    contact_force_n: float
    shear_force_n: float
    contact_area_mm2: float
    max_pressure_mpa: float
    max_shear_mpa: float
    max_overclosure_mm: float
    max_tangential_mm: float
    contact_points: int
    sliding_points: int
    state: Literal["stick", "mixed", "slip"]


class Results(Increment):
    increments: int
    history: list[Increment]


@dataclass(frozen=True)
class _Frame:
    step: int
    inc: int
    time: float
    iterations: int
    count: int
    residual: float


def _numbers(row: bytes, count: int) -> list[float]:
    values = list(map(float, row.split()))
    if len(values) != count or not all(map(math.isfinite, values)):
        raise ValueError("数值列不全或非有限。")
    return values


def _convergence(log: bytes, sta: bytes, cvg: bytes) -> list[_Frame]:
    if (
        b"CalculiX Version 2.24," not in log
        or log.count(b"Static analysis was selected") != 2
        or log.count(b"Newton-Raphson iterative procedure is active") != 2
        or log.count(b"Job finished") != 1
        or b"*ERROR" in log.upper()
        or b"*WARNING" in log.upper()
    ):
        raise ValueError("请检查 CCX 版本和两步静力求解终态。")
    status = iter(sta.splitlines()[2:])
    convergence = iter(cvg.splitlines()[4:])
    lines = log.splitlines()
    flags = iter(line.strip() for line in lines if b"convergence" in line)
    times = (
        float(line.split(b"=")[1]) for line in lines if b"actual total time=" in line
    )
    counts = (
        int(line.split(b"=")[1])
        for line in lines
        if b"Number of contact spring elements=" in line
    )
    frames = []
    for step, n in enumerate(INCREMENTS, 1):
        for inc in range(1, n + 1):
            time = step - 1 + inc / n
            row = _numbers(next(status), 7)
            if (
                row[:3] != [step, inc, 1]
                or next(times) != time
                or row[4:] != [time, inc / n, 1 / n]
                or not row[3].is_integer()
                or not 1 <= row[3] <= 100
            ):
                raise ValueError("固定增量未完整执行。")
            iterations = int(row[3])
            for i in range(1, iterations + 1):
                record = _numbers(next(convergence), 9)
                if (
                    record[:4] != [step, inc, 1, i]
                    or record[4] <= 0
                    or next(counts) != record[4]
                    or not record[4].is_integer()
                    or min(record[5:]) < 0
                    or next(flags)
                    != (b"convergence" if i == iterations else b"no convergence")
                ):
                    raise ValueError("收敛记录和日志不一致。")
            if record[5] > 0.5:
                raise ValueError("收敛增量相对残差超过 0.5%。")
            frames.append(
                _Frame(step, inc, time, iterations, int(record[4]), record[5])
            )
    if any(
        next(rows, None) is not None
        for rows in (status, convergence, flags, times, counts)
    ):
        raise ValueError("收敛记录含额外增量。")
    return frames


def _frd(frame: bytes, i: int, f: _Frame, count: int) -> list[Vector]:
    lines = frame.splitlines()
    if (
        len(lines) != count + 8
        or list(map(int, lines[0].split())) != [i, f.inc, f.step]
        or lines[2].split() != [b"-4", b"DISP", b"4", b"1"]
        or [line.split()[1] for line in lines[3:7]] != [b"D1", b"D2", b"D3", b"ALL"]
        or lines[-1].strip() != b"-3"
    ):
        raise ValueError("FRD 位移帧位置或分量有误。")
    info = lines[1]
    if (
        info[:12].split() != [b"100CL", str(100 + i).encode()]
        or float(info[12:24]) != f.time
        or int(info[24:36]) != count
        or list(map(int, info[36:].split())) != [0, i, 1]
    ):
        raise ValueError("FRD 位移帧时刻与增量不符。")
    return [model_run._vector(row, n) for n, row in enumerate(lines[7:-1], 1)]


def _title(rows: Iterator[bytes], name: bytes, time: float) -> None:
    label, value = next(rows).rsplit(None, 1)
    if label != name or float(value) != time:
        raise ValueError("DAT 输出名称或增量时刻不匹配。")


def _nodal(
    rows: Iterator[bytes],
    f: _Frame,
    disp: list[Vector],
    bottom: set[int],
    top: set[int],
    dx: float,
    dz: float,
) -> tuple[float, list[float], list[float]]:
    if f.inc == 1 and next(rows).split() != [
        b"S",
        b"T",
        b"E",
        b"P",
        str(f.step).encode(),
    ]:
        raise ValueError("DAT 加载步缺失。")
    _title(rows, b"INCREMENT", f.inc)
    _title(rows, b"displacements (vx,vy,vz) for set ALL and time", f.time)
    peak = 0.0
    for node, ref in enumerate(disp, 1):
        label, *v = _numbers(next(rows), 4)
        if label != node or not all(
            math.isclose(a, b, rel_tol=6e-6) for a, b in zip(v, ref, strict=True)
        ):
            raise ValueError("DAT 与 FRD 位移不符。")
        if node in bottom and any(v):
            raise ValueError("底面固定失效。")
        if node in top and (
            v[1]
            or not math.isclose(v[0], dx, rel_tol=1e-6)
            or not math.isclose(v[2], -dz, rel_tol=1e-6)
        ):
            raise ValueError("顶面规定的压紧或切向位移与冻结条件不符。")
        peak = max(peak, math.hypot(*v))
    _title(rows, b"forces (fx,fy,fz) for set ALL and time", f.time)
    forces = []
    for n in range(1, len(disp) + 1):
        label, *vector = _numbers(next(rows), 4)
        if label != n:
            raise ValueError("反力节点缺失或重复。")
        forces.append(vector)

    def total(nodes: set[int]) -> list[float]:
        return [math.fsum(forces[n - 1][j] for n in nodes) for j in range(3)]

    return peak, total(bottom), total(top)


@dataclass
class _Contact:
    low: float = math.inf
    high: float = 0
    shear: float = 0
    overclosure: float = 0
    tangential: float = 0
    sliding: int = 0


def _points(
    rows: Iterator[bytes], f: _Frame, model: Frozen, sides: set[Side], peak: float
) -> _Contact:
    _title(
        rows,
        b"contact stress (slave element+face,press,tang1,tang2) for all contact elements and time",
        f.time,
    )
    stress = [_numbers(next(rows), 5) for _ in range(f.count)]
    _title(
        rows,
        b"relative contact displacement (slave element+face,normal,tang1,tang2) for all contact elements and time",
        f.time,
    )
    result = _Contact()
    seen: set[Side] = set()
    s = model.settings
    for e, side, p, t1, t2 in stress:
        a, b, gap, d1, d2 = _numbers(next(rows), 5)
        if not e.is_integer() or not side.is_integer() or (e, side) != (a, b):
            raise ValueError("CSTR 与 CDIS 从面单元侧不一致。")
        seen.add((int(e), int(side)))
        if (
            p <= 0
            or gap >= 0
            or not math.isclose(p, -gap * model.penalty_n_mm3, rel_tol=_LOCAL_TOL)
        ):
            raise ValueError("接触压力与法向压入量不符。")
        tau = math.hypot(t1, t2)
        displacement = math.hypot(d1, d2)
        # 初始无间隙，线性三角形上的两端插值位移之差不应超过两倍节点峰值。
        if math.hypot(displacement, gap) > 2 * peak * (1 + _BALANCE):
            raise ValueError("接触相对位移超出两体节点位移范围。")
        limit = s.mu * p
        # 从 CSTR 的两个切向分量判读。单向加载时未滑移点应服从切向罚刚度，
        # 已达到库仑极限的点保留累计滑移，不把总相对位移当成弹性段。
        if tau > limit * (1 + _LOCAL_TOL):
            raise ValueError("接触切应力超过库仑极限。")
        if tau >= limit * (1 - _LOCAL_TOL):
            if (
                s.t_penalty_n_mm3 * displacement < limit * (1 - 2 * _LOCAL_TOL)
                or t1 * d1 + t2 * d2 <= 0
            ):
                raise ValueError("滑移点的切向传力与位移不符。")
            result.sliding += 1
        elif not all(
            math.isclose(t, d * s.t_penalty_n_mm3, rel_tol=_LOCAL_TOL)
            for t, d in ((t1, d1), (t2, d2))
        ):
            raise ValueError("黏着点的切应力与切向罚系数及位移不符。")
        result.low = min(result.low, p)
        result.high = max(result.high, p)
        result.shear = max(result.shear, tau)
        result.overclosure = max(result.overclosure, -gap)
        result.tangential = max(result.tangential, displacement)
    if seen != sides:
        raise ValueError("接触积分点未覆盖冻结的全部从面单元侧。")
    return result


def _resultant(
    rows: Iterator[bytes],
    f: _Frame,
    model: Frozen,
    points: _Contact,
    bottom: list[float],
    top: list[float],
) -> tuple[float, float, float, float]:
    _title(rows, b"statistics for slave set SLAB, master set BASE and time", f.time)

    def read(label: bytes, size: int) -> list[float]:
        if next(rows) != label:
            raise ValueError("CF 接触统计列缺失。")
        return _numbers(next(rows), size)

    force = read(
        b"total surface force (fx,fy,fz) and moment about the origin (mx,my,mz)", 6
    )[:3]
    normal = read(b"center of gravity and mean normal", 6)[3:]
    read(b"moment about the center of gravity(mx,my,mz)", 3)
    area, signed, shear = read(
        b"area,  normal force (+ = tension) and shear force (size)", 3
    )
    load = -signed
    # 面积与平均法向取当前构形。分别比较 CF 全局分量、法向投影、切向合力和两端 RF。
    if (
        load <= 0
        or area <= 0
        or bottom[2] <= 0
        or top[2] >= 0
        or force[2] <= 0
        or not math.isclose(area, model.area_mm2, rel_tol=0.005)
        or not math.isclose(math.hypot(*normal), 1, rel_tol=1e-5)
        or normal[2] > -0.999
        or not points.low * (1 - _BALANCE)
        <= load / area
        <= points.high * (1 + _BALANCE)
    ):
        raise ValueError("接触压紧力、面积、压力范围或法向不符。")
    projection = math.sumprod(force, normal)
    tangential = math.dist(force, [projection * v for v in normal])
    if (
        not math.isclose(projection, signed, rel_tol=1e-5)
        or not math.isclose(tangential, shear, rel_tol=2e-5, abs_tol=load * 2e-6)
        or not 0 <= shear <= model.settings.mu * load * (1 + _BALANCE)
        or shear > area * points.shear + _BALANCE * load
    ):
        raise ValueError("CF 法向或切向合力与接触分量不符。")
    error = (
        max(
            math.dist(bottom, [-x for x in top]),
            math.dist(bottom, force),
            math.dist(top, [-x for x in force]),
        )
        / load
    )
    if not error < _BALANCE:
        raise ValueError("接触传力和顶底面反力不平衡。")
    return area, load, shear, error


def _history(
    dat: bytes, frd: bytes, frames: list[_Frame], model: Frozen, deck: Deck
) -> list[Increment]:
    # 只读已经按摘要核对的服务端输入。面号对应的实际单元侧与端面节点来自这次运行。
    def group(label: bytes) -> list[bytes]:
        return deck.normalized.split(label + b"\n")[1].split(b"*", 1)[0].splitlines()

    bottom = set(map(int, group(b"*NSET,NSET=BOT")))
    top = set(map(int, group(b"*NSET,NSET=TOP")))
    sides = {
        (int(e), int(s))
        for row in group(b"*SURFACE,TYPE=ELEMENT,NAME=SLAB")
        for e, s in [row.split(b",S")]
    }
    if not frd.rstrip().endswith(b" 9999"):
        raise ValueError("FRD 未结束。")
    mesh, *fields = frd.rstrip().removesuffix(b" 9999").split(b"    1PSTEP")
    if b"1U" + deck.normalized.splitlines()[1] not in mesh:
        raise ValueError("FRD 工况与冻结输入不符。")
    model_run._check_mesh(mesh, deck)
    rows = filter(None, map(bytes.strip, dat.splitlines()))
    history = []
    s = model.settings
    for i, (f, field) in enumerate(zip(frames, fields, strict=True), 1):
        dx = (f.time - 1) * s.tangential_mm
        disp = _frd(field, i, f, model.nodes)
        peak, bot, drive = _nodal(rows, f, disp, bottom, top, dx, s.compression_mm)
        pt = _points(rows, f, model, sides, peak)
        area, load, shear, error = _resultant(rows, f, model, pt, bot, drive)
        history.append(
            Increment(
                step=f.step,
                increment=f.inc,
                iterations=f.iterations,
                residual_percent=f.residual,
                compression_mm=s.compression_mm,
                tangential_mm=dx,
                max_displacement_mm=peak,
                reaction_x_n=bot[0],
                reaction_z_n=bot[2],
                balance_error=error,
                contact_force_n=load,
                shear_force_n=shear,
                contact_area_mm2=area,
                max_pressure_mpa=pt.high,
                max_shear_mpa=pt.shear,
                max_overclosure_mm=pt.overclosure,
                max_tangential_mm=pt.tangential,
                contact_points=f.count,
                sliding_points=pt.sliding,
                state="stick"
                if not pt.sliding
                else "slip"
                if pt.sliding == f.count
                else "mixed",
            )
        )
    if next(rows, None) is not None:
        raise ValueError("DAT 存在额外结果。")
    last = history[-1]
    # 端面全约束产生泊松效应，压紧结束时可能已有较小的切向反力。
    if (
        last.shear_force_n <= 0
        or last.max_shear_mpa <= 0
        or last.max_tangential_mm <= 0
        or (last.reaction_x_n - history[0].reaction_x_n) * s.tangential_mm >= 0
    ):
        raise ValueError("未核实沿规定方向的切向传力。")
    return history


def extract(run: Path, model: Frozen, deck: Deck) -> Results:
    try:
        r05.check_path(run, directory=True)
        if (
            sha256(deck.normalized).hexdigest() != model.input_sha256
            or any(
                getattr(model, key) != getattr(model.settings, key)
                for key in Pair.model_fields
            )
            or r05.check_path(run / "mod.inp").st_size != len(deck.normalized)
            or r05.digest(run / "mod.inp") != model.input_sha256
            or model.model_id
            != "friction-"
            + sha256(
                model.settings.model_dump_json().encode() + deck.normalized
            ).hexdigest()
            or (model.nodes, model.elements, model.constrained_dofs)
            != (len(deck.points), len(deck.cells), len(deck.fixed))
        ):
            raise ValueError("摩擦模型与实际求解输入不一致。")
        data = {}
        for name, limit in OUTPUTS.items():
            path = run / name
            if not 0 < r05.check_path(path).st_size <= limit * 1024**2:
                raise ValueError(f"输出文件 {name} 为空或超限。")
            data[name] = path.read_bytes()
        frames = _convergence(data["ccx.log"], data["mod.sta"], data["mod.cvg"])
        history = _history(data["mod.dat"], data["mod.frd"], frames, model, deck)
    except (OSError, StopIteration, IndexError, OverflowError) as exc:
        raise ValueError("摩擦接触输出缺失、截断或格式异常。") from exc
    return Results(
        **history[-1].model_dump(exclude={"iterations"}),
        iterations=sum(frame.iterations for frame in history),
        increments=len(history),
        history=history,
    )
