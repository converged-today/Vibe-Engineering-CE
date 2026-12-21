"""逐对读取 CalculiX 的 CSTR、CDIS 和 CF。零面积时平均法向无定义。"""

import math
from collections.abc import Iterator
from dataclasses import dataclass, field

from .assembly_results import _OPENING, _STATS, _STRESS, _owners
from .contact_geometry import _SIDES, Side, _cross, _minus
from .contact_results import _vectors
from .friction import _Frame, _title
from .gap_geometry import deformed_patch
from .gap_schema import Frozen, Transfer
from .model_input import Deck, Vector

type PressureRows = list[tuple[Side, float]]


@dataclass
class _Sample:
    count: int = 0
    sides: set[Side] = field(default_factory=set)
    pressure: float = 0
    depth: float = 0


def _samples(
    rows: Iterator[bytes],
    f: _Frame,
    m: Frozen,
    deck: Deck,
    peak: float,
    pressure_rows: PressureRows | None,
) -> list[_Sample]:
    owners = _owners(deck, len(m.pairs))
    samples = [_Sample() for _ in m.pairs]
    _title(rows, _STRESS, f.time)
    pressure = [_vectors(next(rows), 5) for _ in range(f.count)]
    _title(rows, _OPENING, f.time)
    for e, k, p, t1, t2 in pressure:
        cell, side, u, x, y = _vectors(next(rows), 5)
        if (
            not e.is_integer()
            or not k.is_integer()
            or (e, k) != (cell, side)
            or (e, k) not in owners
        ):
            raise ValueError("接触积分点不属于本次从面，或两张表的单元侧不一致。")
        if (
            t1
            or t2
            or x
            or y
            or p <= 0
            or not 0 < -u <= 2.001 * peak
            or not math.isclose(p, -u * m.penalty_n_mm3, rel_tol=3e-6)
        ):
            raise ValueError("接触压力、切向分量或法向压入量不符合无摩擦罚接触定律。")
        key = (int(e), int(k))
        if pressure_rows is not None:
            pressure_rows.append((key, p))
        sample = samples[owners[key]]
        sample.count += 1
        sample.sides.add(key)
        sample.depth = max(sample.depth, -u)
        sample.pressure = max(sample.pressure, p)
    return samples


def _statistics(
    rows: Iterator[bytes],
    index: int,
    f: _Frame,
    sample: _Sample,
    span: float,
    area_limit: float,
) -> tuple[list[float], float]:
    _title(rows, _STATS + f"S{index}, master set M{index} and time".encode(), f.time)

    def read(label: bytes) -> bytes:
        if next(rows) != label:
            raise ValueError(f"第 {index} 对界面传力统计标签缺失。")
        return next(rows)

    wrench = _vectors(
        read(b"total surface force (fx,fy,fz) and moment about the origin (mx,my,mz)"),
        6,
    )
    center = read(b"center of gravity and mean normal")
    local = read(b"moment about the center of gravity(mx,my,mz)")
    totals = read(b"area,  normal force (+ = tension) and shear force (size)")
    if not sample.count:
        # CCX 2.24 只有在这三个派生量上写 NaN。合力、原点力矩和面积须有明确的零值。
        if (
            any(wrench)
            or center.split() != [b"NaN"] * 6
            or local.split() != [b"NaN"] * 3
            or totals.split()[1:] != [b"NaN"] * 2
            or float(totals.split()[0]) != 0
        ):
            raise ValueError(f"第 {index} 对无积分点但存在传力、受压面积或无效统计。")
        return wrench, 0.0

    xyz = wrench[:3]
    size = math.hypot(*xyz)
    cx, cy, cz, *normal = _vectors(center, 6)
    moment = _vectors(local, 3)
    area, signed, shear = _vectors(totals, 3)
    # 曲面平均法向一般不是单位向量。CF 的切向余量不是局部摩擦力。
    arm = _cross((cx, cy, cz), (xyz[0], xyz[1], xyz[2]))
    if (
        signed >= 0
        or shear < 0
        or not 0 < area <= 1.005 * area_limit
        or size > area * sample.pressure * 1.005
        or math.hypot(*normal) > 1.00001
        or abs(signed - math.sumprod(xyz, normal)) > 3e-6 * size
        or abs(shear - math.dist(xyz, [signed * n for n in normal])) > 3e-6 * size
        or math.dist(wrench[3:], [a + b for a, b in zip(moment, arm, strict=True)])
        > 3e-6 * span * size
    ):
        raise ValueError(f"第 {index} 对接触力、法向投影、压力范围、力矩或面积不符。")
    return wrench, area


def transfers(
    rows: Iterator[bytes],
    f: _Frame,
    m: Frozen,
    deck: Deck,
    points: list[Vector],
    peak: float,
    span: float,
    pressure_rows: PressureRows | None = None,
) -> list[tuple[Transfer, list[float]]]:
    samples = _samples(rows, f, m, deck, peak, pressure_rows)
    result = []
    for i, (pair, sample) in enumerate(zip(m.pairs, samples, strict=True), 1):
        patch = deformed_patch(deck, i, points, span)
        gap = patch.low
        if (sample.count == 0 and gap < -span * 1e-8) or (
            sample.count and (gap >= 0 or min(gap, -sample.depth) < -0.001 * span)
        ):
            raise ValueError(
                f"第 {i} 对变形后间隙与积分点状态不符或压入过大，请细化网格。"
            )
        active = 0.0
        for e, k in sample.sides:
            cell = deck.cells[e - 1][1]
            a, b, c = (points[cell[j] - 1] for j in _SIDES[k - 1])
            active += math.hypot(*_cross(_minus(b, a), _minus(c, a))) / 2
        wrench, area = _statistics(rows, i, f, sample, span, min(active, patch.area))
        result.append(
            (
                Transfer(
                    master_face=pair.master_face,
                    slave_face=pair.slave_face,
                    closed=sample.count > 0,
                    force_n=wrench[:3],
                    contact_force_n=math.hypot(*wrench[:3]),
                    contact_area_mm2=area,
                    contact_points=sample.count,
                    max_pressure_mpa=sample.pressure,
                    max_overclosure_mm=sample.depth,
                    min_gap_mm=gap,
                ),
                wrench,
            )
        )
    return result
