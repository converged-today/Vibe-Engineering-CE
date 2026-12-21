"""外部实体单元的角点质量与一致节点载荷，顺序与 external-mesh-deck.js 一致。"""

import math
from itertools import product

from vibe_engineering.workspace.portable import Invalid

type Point = list[float]
SIDES = {
    4: ((0, 1, 2), (0, 1, 3), (1, 2, 3), (0, 2, 3)),
    10: (
        (0, 1, 2, 4, 5, 6),
        (0, 1, 3, 4, 8, 7),
        (1, 2, 3, 5, 9, 8),
        (0, 2, 3, 6, 9, 7),
    ),
    8: (
        (0, 1, 2, 3),
        (4, 5, 6, 7),
        (0, 1, 5, 4),
        (1, 2, 6, 5),
        (2, 3, 7, 6),
        (3, 0, 4, 7),
    ),
}
_TET = ((0, 1), (1, 2), (2, 0), (0, 3), (1, 3), (2, 3))
_X = ((0, 1), (3, 2), (7, 6), (4, 5))
_Y = ((0, 3), (1, 2), (5, 6), (4, 7))
_Z = ((0, 4), (1, 5), (2, 6), (3, 7))
_HEX = (*_X, *_Y, *_Z)
_QUAD = ((-1, -1), (1, -1), (1, 1), (-1, 1))
_CORNERS = tuple((x, y, z) for z in (-1, 1) for x, y in _QUAD)
_G = 1 / math.sqrt(3.0)
_GAUSS = (-_G, _G)
_LOCATIONS = (*_CORNERS, *product(_GAUSS, repeat=3), (0, 0, 0))


def _check(ok: object) -> None:
    if not ok:
        raise Invalid("外部网格单元、表面或中间节点不符。")


def _det(p: Point, q: Point, r: Point) -> float:
    return (
        p[0] * (q[1] * r[2] - q[2] * r[1])
        - p[1] * (q[0] * r[2] - q[2] * r[0])
        + p[2] * (q[0] * r[1] - q[1] * r[0])
    )


def _jacobian(points: list[Point], x: float, y: float, z: float) -> float:
    def column(edges: tuple[tuple[int, int], ...], u: float, v: float) -> Point:
        result = [0.0] * 3
        for (i, j), (a, b) in zip(edges, _QUAD, strict=True):
            for k in range(3):
                result[k] += (
                    (points[j][k] - points[i][k]) * (1 + a * u) * (1 + b * v) / 8
                )
        return result

    return _det(column(_X, y, z), column(_Y, x, z), column(_Z, x, y))


def check_edges(cells: dict[int, list[int]]) -> None:
    # 同一条边的阶次和中点号必须一致。中间节点不得充当角点或其他边的中点。
    if not any(len(c) == 10 for c in cells.values()):
        return
    edges: dict[tuple[int, int], int] = {}
    mids: dict[int, tuple[int, int]] = {}
    corners = set()
    for cell in cells.values():
        corners.update(cell[: 8 if len(cell) == 8 else 4])
        for index, (a, b) in enumerate(_HEX if len(cell) == 8 else _TET, 4):
            key = (min(cell[a], cell[b]), max(cell[a], cell[b]))
            mid = cell[index] if len(cell) == 10 else 0
            _check(
                edges.setdefault(key, mid) == mid
                and (not mid or mids.setdefault(mid, key) == key)
            )
    _check(corners.isdisjoint(mids))


def metrics(points: list[Point]) -> tuple[float, float]:
    n = len(points)
    edges = [math.dist(points[i], points[j]) for i, j in (_HEX if n == 8 else _TET)]
    _check(min(edges) > 0 and math.isfinite(max(edges)))
    if n == 8:
        values = [_jacobian(points, *pos) for pos in _LOCATIONS]
        _check(all(map(math.isfinite, values)))
        det = min(values)
    else:
        p, q, r = (
            [x - y for x, y in zip(pt, points[0], strict=True)] for pt in points[1:4]
        )
        det = _det(p, q, r)
        if n == 10:
            for idx, (a, b) in enumerate(_TET, 4):
                mid = [(v + w) / 2 for v, w in zip(points[a], points[b], strict=True)]
                _check(math.dist(points[idx], mid) <= 1e-7 * edges[idx - 4])
    return det, max(edges) / min(edges)


def norm(x: float, y: float, z: float) -> float:
    # 按前端的缩放及补偿求和顺序复核冻结输入，保留浮点末位。
    lengths = [abs(x), abs(y), abs(z)]
    maximum = max(lengths)
    _check(math.isfinite(maximum))
    if maximum == 0:
        return 0.0
    total = comp = 0.0
    for h in lengths:
        a = h / maximum
        term = a * a - comp
        updated = total + term
        comp = (updated - total) - term
        total = updated
    return math.sqrt(total) * maximum


def quadrature(points: list[Point]) -> list[float]:
    weights = [0.0] * 4
    p0, p1, p2, p3 = points
    for s, t in product(_GAUSS, repeat=2):
        p = [
            ((p1[i] - p0[i]) * (1 - t) + (p2[i] - p3[i]) * (1 + t)) / 4
            for i in range(3)
        ]
        q = [
            ((p3[i] - p0[i]) * (1 - s) + (p2[i] - p1[i]) * (1 + s)) / 4
            for i in range(3)
        ]
        area = norm(
            p[1] * q[2] - p[2] * q[1],
            p[2] * q[0] - p[0] * q[2],
            p[0] * q[1] - p[1] * q[0],
        )
        _check(area > 0)
        for i, (a, b) in enumerate(_QUAD):
            weights[i] += ((1 + a * s) * (1 + b * t) / 4) * area
    return weights
