"""在两端中点建立局部六自由度。平动单位 mm，转角单位 rad。"""

import math
from dataclasses import dataclass, field

from .connector_geometry import _scale
from .contact_geometry import _cross, _minus
from .joint_schema import Link
from .model_input import Dof, InvalidModel, Vector

type Row = dict[Dof, float]
type Matrix = list[list[float]]
_GLOBAL: tuple[Vector, ...] = ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0))


def frame(link: Link) -> tuple[Vector, ...]:
    x, y, z = link.axis
    axis = (x, y, z)
    v = _cross(axis, min(_GLOBAL, key=lambda p: abs(math.sumprod(p, axis))))
    first = _scale(v, 1 / math.hypot(*v))
    return first, _cross(axis, first), axis


def _columns(
    link: Link, points: list[Vector], nodes: list[int]
) -> dict[Dof, list[float]]:
    basis = frame(link)
    x, y, z = link.origin_mm
    result = {}
    for n in nodes:
        r = _minus(points[n - 1], (x, y, z))
        columns = [*basis, *(_cross(b, r) for b in basis)]
        for j, row in enumerate(zip(*columns, strict=True), 1):
            result[n, j] = list(row)
    return result


def _subtract(a: list[float], factor: float, b: list[float]) -> list[float]:
    return [x - factor * y for x, y in zip(a, b, strict=True)]


def _eliminate(rows: Matrix, columns: int) -> list[int]:
    """选主元并同时化简各行的其余项，避免 CCX 的多点约束级联。"""
    pivots = []
    for i in range(len(rows)):
        row = rows[i]
        p = max(range(columns), key=lambda j: abs(row[j]))
        pivot = row[p]
        if abs(pivot) < 1e-13:
            raise InvalidModel("连接器作用区无法独立确定六个自由度，请重选。")
        pivots.append(p)
        rows[i] = [v / pivot for v in row]
        for j, other in enumerate(rows):
            if j != i:
                rows[j] = _subtract(other, other[p], rows[i])
                rows[j][p] = 0.0
    return pivots


def projection(link: Link, points: list[Vector], nodes: list[int]) -> list[Row]:
    """RBE3 等节点权重最小二乘投影 (TᵀT)⁻¹Tᵀ。保留整个作用区的局部变形。"""
    t = _columns(link, points, nodes)
    transposed = list(zip(*t.values(), strict=True))
    rows = [[math.sumprod(a, b) for b in transposed] + list(a) for a in transposed]
    order = _eliminate(rows, 6)
    return [dict(zip(t, rows[order.index(j)][6:], strict=True)) for j in range(6)]


def stable(
    links: list[Link],
    bodies: list[int],
    owners: dict[int, int],
    support: int | None,
    points: list[Vector],
) -> None:
    """按实体刚体运动核对全部独立约束，允许多根销互补自由方向。"""
    width = 6 * len(bodies)
    origin = points[0]
    size = max(math.dist(origin, p) for p in points)
    rows: Matrix = []
    if support:
        index = bodies.index(support) * 6
        for j in range(6):
            row = [0.0] * width
            row[index + j] = 1.0
            rows.append(row)
    for link in links:
        signs = {owners[link.second[0]]: 1.0}
        if link.first:
            signs[owners[link.first[0]]] = -1.0
        x, y, z = link.origin_mm
        r = _scale(_minus((x, y, z), origin), 1 / size)
        for j, axis in enumerate(frame(link) * 2):
            if link.stiffness[j] == 0:
                continue
            coeff = [*axis, *_cross(r, axis)] if j < 3 else [0.0, 0.0, 0.0, *axis]
            row = [0.0] * width
            for body, sign in signs.items():
                i = 6 * bodies.index(body)
                row[i : i + 6] = [sign * v for v in coeff]
            rows.append(row)
    basis: Matrix = []
    for row in rows:
        for v in basis:
            dot = math.sumprod(row, v)
            if dot:
                row = _subtract(row, dot, v)
        length = math.hypot(*row)
        if length > 1e-9:
            basis.append([x / length for x in row])
        if len(basis) == width:
            return
    raise InvalidModel(
        "存在孤立实体或未约束的刚体自由度，请核对支承、销的自由方向及连接关系。"
    )


@dataclass
class Couplings:
    points: list[Vector]
    fixed: set[Dof]
    auxiliary: list[Vector] = field(default_factory=list)
    springs: dict[int, float] = field(default_factory=dict)
    equations: list[Row] = field(default_factory=list)

    def _node(self, link: Link) -> int:
        x, y, z = link.origin_mm
        self.auxiliary.append((x, y, z))
        return len(self.points) + len(self.auxiliary)

    def _scalar(self, link: Link, k: float) -> Dof:
        n = self._node(link)
        # CCX 为 SPRING1 节点激活三个平动分量，标量只用第一个。
        self.fixed.update(((n, 2), (n, 3)))
        if k:
            self.springs[n] = k
            link.spring_nodes.append(n)
        return n, 1

    def rigid(self, link: Link) -> None:
        # q1 为第一端刚体运动，第二端用 q1 + Δq，刚性分量直接共享。
        # 接地时只锁定第一端参考点。Δq 仍由用户指定的弹簧或释放控制。
        ref: list[Dof] = []
        for _ in range(2):
            n = self._node(link)
            ref.extend((n, d) for d in range(1, 4))
        if not link.first:
            self.fixed.update(ref)
        delta = [
            self._scalar(link, k) if k is not None else None for k in link.stiffness
        ]
        for side, nodes in enumerate([link.first, link.second]):
            for key, row in _columns(link, self.points, nodes).items():
                eq = {key: 1.0}
                for i, factor in enumerate(row):
                    eq[ref[i]] = -factor
                    if side and (dof := delta[i]):
                        eq[dof] = -factor
                self.equations.append(eq)

    def distributed(self, link: Link) -> None:
        # 约束及弹簧均作用于两个投影的差。消去同一连接器的所有刚性主元，
        # 使其从属自由度不在其他约束右侧出现。
        if len(link.first) + len(link.second) > 480:
            raise InvalidModel("RBE3 作用区合计超过 480 节点，请缩小选区或调粗网格。")
        first = (
            projection(link, self.points, link.first)
            if link.first
            else [{} for _ in range(6)]
        )
        second = projection(link, self.points, link.second)
        diff = [
            {key: -v for key, v in a.items()} | b
            for a, b in zip(first, second, strict=True)
        ]
        keys = list(diff[0])
        rigid = [
            list(row.values())
            for row, k in zip(diff, link.stiffness, strict=True)
            if k is None
        ]
        pivots = _eliminate(rigid, len(keys))
        for p, row in zip(pivots, rigid, strict=True):
            self.equations.append({keys[p]: 1.0} | dict(zip(keys, row, strict=True)))
        for eq, k in zip(diff, link.stiffness, strict=True):
            if k:
                coeff = list(eq.values())
                for p, row in zip(pivots, rigid, strict=True):
                    coeff = _subtract(coeff, coeff[p], row)
                    coeff[p] = 0.0
                self.equations.append(
                    {self._scalar(link, k): -1.0} | dict(zip(keys, coeff, strict=True))
                )
