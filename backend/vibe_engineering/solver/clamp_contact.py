"""逐对核对 CCX 从侧 CSTR/CDIS 和 CF，区分真实脱开与输出缺失。"""

import math
from dataclasses import dataclass, field

from .assembly_geometry import _unit
from .assembly_results import _OPENING, _STATS, _owners
from .clamp_schema import Contact, EvidenceError, Frozen
from .contact_geometry import _SIDES, Side, _cross, _minus
from .contact_results import _vectors
from .joint_results import Field
from .model_input import Deck, Vector
from .spatial_schema import Pair


@dataclass
class _Samples:
    sides: set[Side] = field(default_factory=set)
    points: int = 0
    pressure: float = 0.0
    depth: float = 0.0


def _surface(deck: Deck, name: str) -> set[Side]:
    region = deck.normalized.split(f"*SURFACE,TYPE=ELEMENT,NAME={name}\n".encode())[
        1
    ].partition(b"*")[0]
    return {
        (int(e), int(k)) for row in region.splitlines() for e, k in [row.split(b",S")]
    }


def _triangle(deck: Deck, side: Side) -> list[int]:
    e, k = side
    return [deck.cells[e - 1][1][i] for i in _SIDES[k - 1]]


def _area_vector(deck: Deck, side: Side) -> Vector:
    a, b, c = (deck.points[n - 1] for n in _triangle(deck, side))
    return _cross(_minus(b, a), _minus(c, a))


def _samples(
    m: Frozen,
    deck: Deck,
    stress: bytes,
    opening: bytes,
    step: int,
    count: int,
    peak: float,
) -> list[_Samples]:
    owners = _owners(deck, len(m.pairs))
    samples = [_Samples() for _ in m.pairs]

    def rows(block: bytes) -> list[bytes]:
        time, *data = block.strip().splitlines()
        values = [row for row in data if row.strip()]
        if float(time) != step or len(values) != count:
            raise EvidenceError("接触积分点数量或时刻不符。")
        return values

    for left, right in zip(rows(stress), rows(opening), strict=True):
        e, k, p, a, b = _vectors(left, 5)
        i, j, gap, c, d = _vectors(right, 5)
        if p <= 0 or gap >= 0:
            raise EvidenceError(
                f"第 {step} 步从侧 {e:g}/S{k:g} 出现非压缩积分点，"
                f"压力 {p:g} MPa，法向间隙 {gap:g} mm。"
            )
        if (
            (e, k) != (i, j)
            or not e.is_integer()
            or not k.is_integer()
            or any((a, b, c, d))
            or -gap > 2.001 * peak
            or not math.isclose(p, -gap * m.penalty_n_mm3, rel_tol=3e-6)
        ):
            raise EvidenceError("接触单元侧、压力、切向分量或罚刚度不符。")
        side = int(e), int(k)
        sample = samples[owners[side]]
        sample.points += 1
        sample.pressure = max(sample.pressure, p)
        sample.depth = max(sample.depth, -gap)
        sample.sides.add(side)
    return samples


def _separated(deck: Deck, u: Field, index: int, axis: Vector) -> bool:
    # 两个变形后的三角面片集在从面初始外法线上严格分离才接受零接触。
    def positions(name: str) -> list[float]:
        ids = {
            n
            for side in _surface(deck, name + str(index))
            for n in _triangle(deck, side)
        }
        return [
            math.sumprod(axis, deck.points[n - 1]) + math.sumprod(axis, u[n])
            for n in ids
        ]

    return min(positions("M")) > max(positions("S"))


def _transfer(
    deck: Deck,
    u: Field,
    step: int,
    index: int,
    pair: Pair,
    sample: _Samples,
    block: bytes,
    size: float,
) -> tuple[Contact, list[float]]:
    title, l1, force, l2, center, l3, moment, l4, total = [
        r.strip() for r in block.splitlines() if r.strip()
    ]
    label = f"S{index}, master set M{index} and time".encode()
    if (
        not title.startswith(label)
        or float(title[len(label) :]) != step
        or l1
        != b"total surface force (fx,fy,fz) and moment about the origin (mx,my,mz)"
        or l2 != b"center of gravity and mean normal"
        or l3 != b"moment about the center of gravity(mx,my,mz)"
        or l4 != b"area,  normal force (+ = tension) and shear force (size)"
    ):
        raise EvidenceError("接触合力所属主从面、列名或时刻不符。")
    wrench = _vectors(force, 6)
    xyz = wrench[:3]
    strength = math.hypot(*xyz)
    axis = _unit(_area_vector(deck, min(_surface(deck, f"S{index}"))))
    if not sample.points:
        # 2.24 在零面积时无法定义形心和单位法向。仅这几个派生槽允许
        # 原生 NaN，必须同时有明确的零合力、零力矩、零面积和脱开几何。
        area_raw, *rest = total.split()
        area = float(area_raw)
        if (
            any(wrench)
            or area != 0
            or center.split() != [b"NaN"] * 6
            or moment.split() != [b"NaN"] * 3
            or rest != [b"NaN"] * 2
            or not _separated(deck, u, index, axis)
        ):
            raise EvidenceError("接触点为空，但合力、面积或实际间隙不能证实分离。")
    else:
        cx, cy, cz, *normal = _vectors(center, 6)
        local = _vectors(moment, 3)
        area, signed, shear = _vectors(total, 3)
        active = sum(math.hypot(*_area_vector(deck, side)) / 2 for side in sample.sides)
        arm = _cross((cx, cy, cz), (xyz[0], xyz[1], xyz[2]))
        span = max(size, math.hypot(cx, cy, cz))
        if (
            not 0 < area <= min(pair.area_mm2, active) * 1.005
            or signed >= 0
            or strength > area * sample.pressure * 1.005
            or math.dist(normal, axis) > 0.01
            or not 0 <= shear <= 0.01 * strength
            or math.hypot(*normal) > 1.00001
            or abs(signed - math.sumprod(xyz, normal)) > 3e-6 * strength
            or abs(shear - math.dist(xyz, [signed * n for n in normal]))
            > 3e-6 * strength
            or math.dist(wrench[3:], [x + y for x, y in zip(local, arm, strict=True)])
            > 3e-6 * strength * span
        ):
            raise EvidenceError(
                f"接触面 {pair.master_face}/{pair.slave_face} 合力、力矩或受压面积异常。"
            )
    return Contact(
        master_face=pair.master_face,
        slave_face=pair.slave_face,
        force_n=xyz,
        contact_force_n=strength,
        contact_area_mm2=area,
        contact_points=sample.points,
        max_pressure_mpa=sample.pressure,
        max_overclosure_mm=sample.depth,
        separated=not sample.points,
    ), wrench


def contacts(
    m: Frozen,
    deck: Deck,
    u: Field,
    step: int,
    count: int,
    peak: float,
    size: float,
    block: bytes,
) -> list[tuple[Contact, list[float]]]:
    stress, rest = block.split(_OPENING)
    opening, *stats = rest.split(_STATS)
    samples = _samples(m, deck, stress, opening, step, count, peak)
    return [
        _transfer(deck, u, step, i, p, s, b, size)
        for i, (p, s, b) in enumerate(zip(m.pairs, samples, stats, strict=True), 1)
    ]
