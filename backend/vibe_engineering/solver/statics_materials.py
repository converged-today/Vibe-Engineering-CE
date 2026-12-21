"""独立实体的网格归属、温度插值和均匀重力的一致体载荷。"""

import math
from collections import defaultdict
from dataclasses import dataclass
from itertools import batched, combinations, pairwise

from .assembly_geometry import _apart, _bounds, _matches, _tetra_overlap
from .contact_geometry import _cross, _minus
from .model_input import Dof, InvalidModel, Vector, _fmt
from .statics_schema import Conditions, Constant, Curve, Face, Resolved

type Cells = list[tuple[str, list[int]]]


@dataclass
class Bodies:
    nodes: list[int]
    elements: list[int]
    volumes: list[float]


def partition(
    points: list[Vector],
    cells: Cells,
    face_ids: dict[tuple[int, int], int],
    faces: list[Face],
) -> Bodies:
    """沿单元共享节点将原 OCC 面所属体传播到内部节点，不以空间距离归属。"""
    parent = list(range(len(points) + 1))

    def root(n: int) -> int:
        while parent[n] != n:
            parent[n] = parent[parent[n]]
            n = parent[n]
        return n

    volumes = []
    for _, row in cells:
        first = root(row[0])
        for n in row[1:]:
            parent[root(n)] = first
        a, b, c, d = (points[n - 1] for n in row[:4])
        volumes.append(
            math.sumprod(_cross(_minus(b, a), _minus(c, a)), _minus(d, a)) / 6
        )
    owners = {f.id: f.body for f in faces}
    assigned: dict[int, int] = {}
    for (e, _), fid in face_ids.items():
        key = root(cells[e - 1][1][0])
        if assigned.setdefault(key, owners[fid]) != owners[fid]:
            raise InvalidModel("实体归属与网格连通性不符。")
    nodes = [assigned[root(i)] for i in range(1, len(parent))]
    return Bodies(nodes, [nodes[row[0] - 1] for _, row in cells], volumes)


def separate(
    points: list[Vector],
    cells: Cells,
    owners: list[int],
    vectors: list[Vector] | None = None,
) -> None:
    if len(set(owners)) == 1:
        return
    groups: dict[int, list[list[Vector]]] = defaultdict(list)
    motion: dict[int, float] = defaultdict(float)
    for (_, row), body in zip(cells, owners, strict=True):
        groups[body].append([points[i - 1] for i in row[:4]])
        if vectors:
            # 二次四面体形函数绝对值和不超过 2，覆盖角点及中间节点之间的运动。
            span = max(math.hypot(*vectors[n - 1]) for n in row)
            motion[body] = max(motion[body], span * (2 if len(row) == 10 else 1))
    boxes = {
        body: _bounds([p for tet in group for p in tet])
        for body, group in groups.items()
    }
    count = 0
    for a, b in combinations(sorted(groups), 2):
        tol = 1e-7 + motion[a] + motion[b]
        if _apart(boxes[a], boxes[b]) > tol:
            continue
        left, right = groups[a], groups[b]
        for i, j in _matches(list(map(_bounds, left)), list(map(_bounds, right)), tol):
            count += 1
            if count > 200000:
                raise InvalidModel("独立实体间隙检查超过限额，请简化网格。")
            if _tetra_overlap(left[i], right[j], -tol):
                reason = "载荷下无法排除接触" if vectors else "初始贴合或穿透"
                raise InvalidModel(f"实体 {a} 和 {b} {reason}，请使用接触分析。")


def _properties(
    m: Constant | Curve, t: float | None
) -> tuple[float, float, float | None]:
    if isinstance(m, Constant):
        return m.young_mpa, m.poisson, m.density_kg_m3
    assert t is not None
    for point in m.curve:
        if point.temperature_c == t:
            return point.young_mpa, point.poisson, point.density_kg_m3
    for a, b in pairwise(m.curve):
        if a.temperature_c < t < b.temperature_c:
            break
    else:
        raise InvalidModel(f"实体 {m.body} 的计算温度超出曲线范围。")
    r = (t - a.temperature_c) / (b.temperature_c - a.temperature_c)

    def mix(x: float, y: float) -> float:
        return x + (y - x) * r

    density = None
    if a.density_kg_m3 is not None and b.density_kg_m3 is not None:
        density = mix(a.density_kg_m3, b.density_kg_m3)
    return mix(a.young_mpa, b.young_mpa), mix(a.poisson, b.poisson), density


def resolve(s: Conditions, bodies: Bodies) -> list[Resolved]:
    ids = set(bodies.elements)
    if s.materials is None:
        if ids != {1}:
            raise InvalidModel("多实体静力须逐体分配材料。")
        return []
    if {m.body for m in s.materials} != ids:
        raise InvalidModel("请为当前网格每个实体恰好分配一份材料。")
    acceleration = [0.0] * 3
    if s.gravity:
        d = s.gravity.direction
        scale = max(map(abs, d))
        unit = [v / scale for v in d]
        norm = math.hypot(*unit)
        acceleration = [x / norm * s.gravity.acceleration_m_s2 for x in unit]
    volumes: dict[int, list[float]] = defaultdict(list)
    for body, vol in zip(bodies.elements, bodies.volumes, strict=True):
        volumes[body].append(vol)
    result = []
    for m in sorted(s.materials, key=lambda m: m.body):
        e, nu, rho = _properties(m, s.temperature_c)
        volume = math.fsum(volumes[m.body])
        gravity = (
            [0.0, 0.0, 0.0]
            if not s.gravity or rho is None
            else [rho * 1e-9 * volume * a for a in acceleration]
        )
        if (rho is not None and rho * 1e-12 == 0.0) or (
            s.gravity and (not any(gravity) or not math.isfinite(math.hypot(*gravity)))
        ):
            raise InvalidModel(f"实体 {m.body} 的密度或重力超出可计算范围。")
        result.append(
            Resolved.model_validate(
                {
                    "body": m.body,
                    "volume_mm3": volume,
                    "young_mpa": e,
                    "poisson": nu,
                    "gravity_n": gravity,
                }
                | ({"density_kg_m3": rho} if rho is not None else {})
            )
        )
    return result


def add_weight(
    cells: Cells, bodies: Bodies, materials: list[Resolved], loads: dict[Dof, float]
) -> None:
    weights = {m.body: [v / m.volume_mm3 for v in m.gravity_n] for m in materials}
    for (_, nodes), body, volume in zip(
        cells, bodies.elements, bodies.volumes, strict=True
    ):
        # ∫N_i dV/V。C3D10 角点 λ_i(2λ_i−1) 得 −1/20，边中点 4λ_iλ_j 得 1/5。
        fractions = (0.25,) * 4 if len(nodes) == 4 else (-0.05,) * 4 + (0.2,) * 6
        for n, factor in zip(nodes, fractions, strict=True):
            for d, load in enumerate(weights[body], 1):
                if load:
                    loads[n, d] = loads.get((n, d), 0.0) + volume * factor * load


def sections(s: Conditions, bodies: Bodies, materials: list[Resolved]) -> list[str]:
    if not materials:
        assert s.young_mpa is not None and s.poisson is not None
        return [
            "*MATERIAL,NAME=ISO",
            "*ELASTIC",
            f"{_fmt(s.young_mpa)},{_fmt(s.poisson)}",
            "*SOLID SECTION,ELSET=SOLID,MATERIAL=ISO",
        ]
    groups: dict[int, list[int]] = defaultdict(list)
    for i, body_id in enumerate(bodies.elements, 1):
        groups[body_id].append(i)
    lines = []
    for m in materials:
        body = f"BODY{m.body}"
        mat = f"ISO{m.body}"
        lines.append(f"*ELSET,ELSET={body}")
        lines.extend(",".join(map(str, row)) for row in batched(groups[m.body], 16))
        lines.extend(
            [
                f"*MATERIAL,NAME={mat}",
                "*ELASTIC",
                f"{_fmt(m.young_mpa)},{_fmt(m.poisson)}",
            ]
        )
        if m.density_kg_m3 is not None:
            # mm、N、s 一致单位下质量为 t，密度为 t/mm³。体力已离散到 CLOAD，勿再施加 DLOAD。
            lines.extend(["*DENSITY", _fmt(m.density_kg_m3 * 1e-12)])
        lines.append(f"*SOLID SECTION,ELSET={body},MATERIAL={mat}")
    return lines
