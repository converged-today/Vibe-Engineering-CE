"""多对库仑摩擦联立实算。按从面单元侧拆分同一增量，逐界面核对力与滑移。"""

import math
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass
from hashlib import sha256
from itertools import pairwise
from pathlib import Path
from typing import Literal

from pydantic import Field

from . import friction, model_run, r05
from .assembly_results import _OPENING, _STRESS, _owners
from .contact_geometry import Label, Side, Strict, _cross
from .friction import _Frame, _numbers, _title
from .model_input import Deck
from .multifriction_input import (
    Candidate,
    Conditions,
    Frozen,
    Interface,
    Review,
    _identity,
    build,
    detect,
    inspect_mesh,
    validate_settings,
)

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
_BALANCE = 0.001
# DAT 接触分量各有七位有效数字。
_LOCAL_TOL = 3e-6


class PairResult(Interface):
    contact_force_n: float
    shear_force_n: float
    force_x_n: float
    contact_area_mm2: float
    max_pressure_mpa: float
    max_shear_mpa: float
    max_overclosure_mm: float
    max_tangential_mm: float
    contact_points: Label
    sliding_points: int = Field(ge=0)
    state: Literal["stick", "mixed", "slip"]


class Increment(Strict):
    step: Label
    increment: Label
    iterations: Label
    residual_percent: float
    compression_mm: float
    tangential_mm: float
    max_displacement_mm: float
    reaction_x_n: float
    reaction_z_n: float
    balance_error: float = Field(ge=0, le=_BALANCE)
    pairs: list[PairResult]


class Results(Increment):
    increments: Label
    history: list[Increment]


@dataclass
class _Samples:
    count: int = 0
    sliding: int = 0
    low: float = math.inf
    high: float = 0
    shear: float = 0
    depth: float = 0
    displacement: float = 0

    def add(
        self,
        law: Review,
        penalty: float,
        peak: float,
        pressure: float,
        t1: float,
        t2: float,
        opening: float,
        d1: float,
        d2: float,
    ) -> None:
        if (
            pressure <= 0
            or opening >= 0
            or not math.isclose(pressure, -opening * penalty, rel_tol=_LOCAL_TOL)
        ):
            raise ValueError("压力与法向压入量或罚系数不符。")
        tau = math.hypot(t1, t2)
        delta = math.hypot(d1, d2)
        if math.hypot(delta, opening) > 2 * peak * (1 + _BALANCE):
            raise ValueError("接触相对位移超出节点位移范围。")
        limit = law.mu * pressure
        if tau > limit * (1 + _LOCAL_TOL):
            raise ValueError("切应力超过该对库仑极限。")
        k = law.t_penalty_n_mm3
        # 单向推移。已滑移点的总相对位移包含不可恢复部分，不能按全弹性计算。
        if tau >= limit * (1 - _LOCAL_TOL):
            if k * delta < limit * (1 - 2 * _LOCAL_TOL) or t1 * d1 + t2 * d2 <= 0:
                raise ValueError("滑移点的切向传力与位移不符。")
            self.sliding += 1
        elif not all(
            math.isclose(t, k * d, rel_tol=_LOCAL_TOL) for t, d in ((t1, d1), (t2, d2))
        ):
            raise ValueError("黏着点切应力与该对切向罚系数及位移不符。")
        self.count += 1
        self.low = min(self.low, pressure)
        self.high = max(self.high, pressure)
        self.shear = max(self.shear, tau)
        self.depth = max(self.depth, -opening)
        self.displacement = max(self.displacement, delta)


def _samples(
    rows: Iterator[bytes],
    frame: _Frame,
    model: Frozen,
    owners: dict[Side, int],
    peak: float,
) -> list[_Samples]:
    _title(rows, _STRESS, frame.time)
    stress = [_numbers(next(rows), 5) for _ in range(frame.count)]
    _title(rows, _OPENING, frame.time)
    counts: Counter[Side] = Counter()
    points = [_Samples() for _ in model.pairs]
    for e, side, p, t1, t2 in stress:
        a, b, gap, d1, d2 = _numbers(next(rows), 5)
        if not e.is_integer() or not side.is_integer() or (e, side) != (a, b):
            raise ValueError("CSTR 与 CDIS 的从面单元侧不符。")
        key = int(e), int(side)
        if key not in owners:
            raise ValueError(f"接触单元侧 {key[0]}/S{key[1]} 不属于本次冻结的从面。")
        counts[key] += 1
        i = owners[key]
        law = model.settings.pairs[i]
        try:
            points[i].add(law, model.penalty_n_mm3, peak, p, t1, t2, gap, d1, d2)
        except ValueError as exc:
            raise ValueError(
                f"主面 {law.master_face}、从面 {law.slave_face}，{exc}"
            ) from exc
    # CCX 2.24 对每片重叠子三角形输出七个积分点，滑动时每个单元侧的片数会变。
    if counts.keys() != owners.keys() or any(n % 7 for n in counts.values()):
        raise ValueError("积分点未完整覆盖各对冻结从面单元侧。")
    return points


def _resultant(
    rows: Iterator[bytes],
    frame: _Frame,
    model: Frozen,
    index: int,
    pt: _Samples,
    expected_z: float,
    peak: float,
) -> tuple[PairResult, list[float]]:
    pair = model.pairs[index]
    law = model.settings.pairs[index]
    i = index + 1
    _title(
        rows,
        f"statistics for slave set S{i}, master set M{i} and time".encode(),
        frame.time,
    )

    def read(name: bytes, size: int) -> list[float]:
        if next(rows) != name:
            raise ValueError(f"接触对 {i} 的 CF 列缺失。")
        return _numbers(next(rows), size)

    wrench = read(
        b"total surface force (fx,fy,fz) and moment about the origin (mx,my,mz)", 6
    )
    x, y, z, nx, ny, nz = read(b"center of gravity and mean normal", 6)
    moment = read(b"moment about the center of gravity(mx,my,mz)", 3)
    area, signed, shear = read(
        b"area,  normal force (+ = tension) and shear force (size)", 3
    )
    normal = nx, ny, nz
    force = wrench[:3]
    load = -signed
    # 串联各对的合力可相同。用接触中心的高度辨认被错换的统计块。
    if abs(z - expected_z) > peak + 1e-6 * max(abs(expected_z), model.height_mm):
        raise ValueError(f"接触对 {i} 的接触中心不在冻结界面。")
    if (
        load <= 0
        or force[2] <= 0
        or not math.isclose(area, pair.area_mm2, rel_tol=0.005)
        or not math.isclose(math.hypot(*normal), 1, rel_tol=1e-5)
        or nz > -0.999
        or not pt.low * (1 - _BALANCE) <= load / area <= pt.high * (1 + _BALANCE)
    ):
        raise ValueError(f"接触对 {i} 的压紧力、法向、压力或面积异常。")
    projected = math.sumprod(force, normal)
    tangent = math.dist(force, [projected * v for v in normal])
    if (
        not math.isclose(projected, signed, rel_tol=1e-5)
        or not math.isclose(tangent, shear, rel_tol=2e-5, abs_tol=load * 2e-6)
        or not 0 <= shear <= law.mu * load * (1 + _BALANCE)
        or shear > area * pt.shear + _BALANCE * load
    ):
        raise ValueError(f"接触对 {i} 的法向或切向传力与 CF 分量、库仑极限不符。")
    arm = _cross((x, y, z), (force[0], force[1], force[2]))
    if math.dist(
        wrench[3:], [a + b for a, b in zip(arm, moment, strict=True)]
    ) > 1e-5 * load * max(math.hypot(x, y, z), model.height_mm, math.sqrt(area)):
        raise ValueError(f"接触对 {i} 的合力矩与接触中心不符。")
    result = PairResult(
        master_face=pair.master_face,
        slave_face=pair.slave_face,
        contact_force_n=load,
        shear_force_n=shear,
        force_x_n=force[0],
        contact_area_mm2=area,
        max_pressure_mpa=pt.high,
        max_shear_mpa=pt.shear,
        max_overclosure_mm=pt.depth,
        max_tangential_mm=pt.displacement,
        contact_points=pt.count,
        sliding_points=pt.sliding,
        state="stick"
        if pt.sliding == 0
        else "slip"
        if pt.sliding == pt.count
        else "mixed",
    )
    return result, wrench


def _balance(
    bottom: list[float], top: list[float], wrenches: list[list[float]], deck: Deck
) -> float:
    # 逐个自由体核对三个方向。串联各截面传同一合力，中间体上下界面力矩互抵。
    if bottom[2] <= 0 or top[2] >= 0:
        raise ValueError("顶底面未建立压紧反力。")
    opposite = [-x for x in top]
    scale = bottom[2]
    length = max(math.hypot(*p) for p in deck.points)
    errors = [math.dist(bottom, opposite)]
    for w in wrenches:
        errors.extend([math.dist(bottom, w[:3]), math.dist(opposite, w[:3])])
    for a, b in pairwise(wrenches):
        errors.extend([math.dist(a[:3], b[:3]), math.dist(a[3:], b[3:]) / length])
    error = max(errors) / scale
    if not error <= _BALANCE:
        raise ValueError("多对接触传力、中间体力矩或全局反力不平衡。")
    return error


def _history(
    dat: bytes,
    frd: bytes,
    frames: list[_Frame],
    model: Frozen,
    deck: Deck,
) -> list[Increment]:
    def nodes(group: bytes) -> set[int]:
        part = deck.normalized.split(b"*NSET,NSET=" + group + b"\n")[1]
        return set(map(int, part.split(b"*", 1)[0].splitlines()))

    bottom, top = nodes(b"BOT"), nodes(b"TOP")
    if deck.fixed != {(n, d) for n in bottom | top for d in (1, 2, 3)} or deck.loads:
        raise ValueError("多对摩擦模型的规定自由度或载荷不符。")
    z0 = deck.points[min(bottom) - 1][2]
    owners = _owners(deck, len(model.pairs))
    if not frd.rstrip().endswith(b" 9999"):
        raise ValueError("FRD 未结束。")
    mesh, *fields = frd.rstrip().removesuffix(b" 9999").split(b"    1PSTEP")
    if b"1U" + deck.normalized.splitlines()[1] not in mesh:
        raise ValueError("FRD 工况与本次多对摩擦输入不符。")
    model_run._check_mesh(mesh, deck)
    if len(fields) != len(frames):
        raise ValueError("FRD 增量帧数不符。")
    rows = filter(None, map(bytes.strip, dat.splitlines()))
    history = []
    s = model.settings
    for number, (frame, field) in enumerate(zip(frames, fields, strict=True), 1):
        dx = (frame.time - 1) * s.tangential_mm
        try:
            disp = friction._frd(field, number, frame, model.nodes)
            peak, bot, drive = friction._nodal(
                rows, frame, disp, bottom, top, dx, s.compression_mm
            )
            samples = _samples(rows, frame, model, owners, peak)
            pairs = []
            wrenches = []
            for i, pt in enumerate(samples):
                result, wrench = _resultant(
                    rows, frame, model, i, pt, z0 + (i + 1) * model.height_mm, peak
                )
                pairs.append(result)
                wrenches.append(wrench)
            error = _balance(bot, drive, wrenches, deck)
        except (ValueError, StopIteration) as exc:
            raise ValueError(
                f"步 {frame.step} 增量 {frame.inc} 的多对摩擦输出不完整或异常。{exc}"
            ) from exc
        history.append(
            Increment(
                step=frame.step,
                increment=frame.inc,
                iterations=frame.iterations,
                residual_percent=frame.residual,
                compression_mm=s.compression_mm,
                tangential_mm=dx,
                max_displacement_mm=peak,
                reaction_x_n=bot[0],
                reaction_z_n=bot[2],
                balance_error=error,
                pairs=pairs,
            )
        )
    if next(rows, None) is not None:
        raise ValueError("DAT 含额外增量或接触输出。")
    # 压紧后端面可能已有小幅侧向反力，比较推移前后的变化方向。
    first, last = history[0], history[-1]
    if (last.reaction_x_n - first.reaction_x_n) * s.tangential_mm >= 0 or any(
        (b.force_x_n - a.force_x_n) * s.tangential_mm >= 0
        or min(b.shear_force_n, b.max_shear_mpa, b.max_tangential_mm) <= 0
        for a, b in zip(first.pairs, last.pairs, strict=True)
    ):
        raise ValueError("未核实各界面与规定推移方向相符的切向传力。")
    return history


def extract(run: Path, model: Frozen, deck: Deck) -> Results:
    try:
        r05.check_path(run, directory=True)
        path = run / "mod.inp"
        if (
            _identity(model) != model.model_id
            or sha256(deck.normalized).hexdigest() != model.input_sha256
            or r05.check_path(path).st_size != len(deck.normalized)
            or r05.digest(path) != model.input_sha256
            or (model.nodes, model.elements, model.constrained_dofs)
            != (len(deck.points), len(deck.cells), len(deck.fixed))
        ):
            raise ValueError("多对摩擦冻结模型与实际求解输入不一致。")
        data = {}
        for name, limit in OUTPUTS.items():
            path = run / name
            if not 0 < r05.check_path(path).st_size <= limit * 1024**2:
                raise ValueError(f"输出文件 {name} 为空或超限。")
            data[name] = path.read_bytes()
        frames = friction._convergence(
            data["ccx.log"], data["mod.sta"], data["mod.cvg"]
        )
        history = _history(data["mod.dat"], data["mod.frd"], frames, model, deck)
    except (OSError, StopIteration, IndexError, ArithmeticError, KeyError) as exc:
        raise ValueError("多对摩擦输出缺失、截断或格式异常。") from exc
    return Results(
        **history[-1].model_dump(exclude={"iterations"}),
        iterations=sum(x.iterations for x in history),
        increments=len(history),
        history=history,
    )
