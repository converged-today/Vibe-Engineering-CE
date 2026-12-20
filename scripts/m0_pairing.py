"""公开端盖的物理点采样、位移 MAC 及近重根子空间比较。"""

from decimal import Decimal
from itertools import pairwise
from typing import Any

import numpy as np
from m0_modal_input import EDGES, FACES, HOLES, check

type Record = dict[str, Any]
type Group = list[int]
MIN_SCORE = 0.90
MIN_MARGIN = 0.05


def sample_points() -> np.ndarray:
    """两个版本共用的毫米坐标，避开圆弧的离散边界。"""
    axis = np.arange(-58, 59, 2, dtype=float)
    xy = np.stack(np.meshgrid(axis, axis), axis=-1).reshape(-1, 2)
    radius = np.linalg.norm(xy, axis=1)
    keep = (radius >= 14) & (radius <= 58)
    for center in HOLES.values():
        # 孔轴由 sin/cos 给出，轴线上不足 1e-13 mm 的误差不能破坏采样对称性。
        keep &= np.linalg.norm(xy - center, axis=1) >= 6 - 1e-10
    return xy[keep]


def interpolate(
    xy: np.ndarray, points: np.ndarray, cells: np.ndarray, modes: np.ndarray
) -> np.ndarray:
    """输入同一份 VTU 内部的点、C3D10 连接和三向位移，返回各采样点的位移。"""
    check(modes.shape == (len(points), 3, 6), "须有三向六阶振型")
    edges = {frozenset(edge): i for i, edge in enumerate(EDGES, 4)}
    sampled = np.zeros((len(xy), 3, 6))
    found = np.zeros(len(xy), dtype=bool)
    bottom = np.abs(points[:, 2]) <= 1e-7
    for face in FACES:
        mids = [edges[frozenset(edge)] for edge in pairwise((*face, face[0]))]
        rows = cells[bottom[cells[:, face]].all(axis=1)]
        for ids in rows[:, [*face, *mids]]:
            check(bottom[ids].all(), "底面中间节点偏离 z=0")
            corners = points[ids[:3], :2]
            lo, hi = corners.min(axis=0), corners.max(axis=0)
            indices = np.flatnonzero(
                ((xy >= lo - 1e-9) & (xy <= hi + 1e-9)).all(axis=1)
            )
            if not len(indices):
                continue
            a, b, c = corners
            uv = np.linalg.solve(np.column_stack((b - a, c - a)), (xy[indices] - a).T).T
            bary = np.column_stack((1 - uv.sum(axis=1), uv))
            inside = bary.min(axis=1) >= -1e-9
            chosen = indices[inside]
            if not len(chosen):
                continue
            w = bary[inside]
            shape = np.column_stack((w * (2 * w - 1), 4 * w * np.roll(w, -1, axis=1)))
            values = np.einsum("ij,jkl->ikl", shape, modes[ids])
            overlap = found[chosen]
            check(
                np.allclose(sampled[chosen[overlap]], values[overlap], atol=1e-8),
                "底面交界处位移不连续",
            )
            sampled[chosen] = values
            found[chosen] = True
    check(found.all(), f"底面缺少 {int((~found).sum())} 个共同采样点")
    check(np.isfinite(sampled).all(), "底面位移异常")
    return sampled


def clusters(hz: list[float]) -> list[Group]:
    """内部下标从零开始，相邻近重根传递分组。"""
    check(len(hz) == 6 and np.isfinite(hz).all() and min(hz) > 0, "须有六阶正频率")
    groups = [[0]]
    for i, (a, b) in enumerate(pairwise(hz), 1):
        check(b >= a, "频率未按原阶次升序排列")
        if Decimal(str(b)) < Decimal(str(a)) * Decimal("1.005"):
            groups[-1].append(i)
        else:
            groups.append([i])
    return groups


def basis(vectors: np.ndarray) -> np.ndarray | None:
    norms = np.linalg.norm(vectors, axis=0)
    if not np.all(norms > 0):
        return None
    u, singular, _ = np.linalg.svd(vectors / norms, full_matrices=False)
    if len(singular) != len(norms) or singular[-1] <= 1e-10 * singular[0]:
        return None
    return u


def group_score(a: np.ndarray | None, b: np.ndarray | None) -> float | None:
    if a is None or b is None or a.shape[1] != b.shape[1]:
        return None
    cosines = np.linalg.svd(a.T @ b, compute_uv=False)
    return min(1.0, float(cosines[-1] ** 2))


def best(scores: list[float | None]) -> int | None:
    candidates = sorted((s, i) for i, s in enumerate(scores) if s is not None)
    if not candidates or candidates[-1][0] < MIN_SCORE:
        return None
    if len(candidates) > 1 and candidates[-1][0] - candidates[-2][0] < MIN_MARGIN:
        return None
    return candidates[-1][1]


def pairing(
    hz04: list[float], hz05: list[float], v04: np.ndarray, v05: np.ndarray
) -> Record:
    """只有双向唯一的单阶匹配才输出频差。子空间的分数不充当单阶 MAC。"""
    left, right = clusters(hz04), clusters(hz05)
    check(
        v04.shape == v05.shape and v04.ndim == 2 and v04.shape[1] == 6,
        "两版采样维度不一致",
    )
    check(np.isfinite(v04).all() and np.isfinite(v05).all(), "采样位移非有限数")
    u = [basis(v04[:, g]) for g in left]
    v = [basis(v05[:, g]) for g in right]
    scores = [[group_score(a, b) for b in v] for a in u]
    modes04 = [basis(v04[:, [k]]) for k in range(6)]
    modes05 = [basis(v05[:, [k]]) for k in range(6)]
    mac = [[group_score(a, b) for b in modes05] for a in modes04]
    pairs: list[Record] = []
    groups: list[Record] = []
    for i, g in enumerate(left):
        j = best(scores[i])
        if j is not None and best([row[j] for row in scores]) != i:
            j = None
        h = [] if j is None else right[j]
        status = "unpaired" if not h else "matched" if len(g) == 1 else "subspace_only"
        groups.append(
            {
                "modes04": [k + 1 for k in g],
                "modes05": [k + 1 for k in h],
                "score": scores[i][j] if j is not None else None,
                "status": status,
            }
        )
        for k in g:
            m = h[0] if status == "matched" else None
            delta = hz05[m] - hz04[k] if m is not None else None
            pairs.append(
                {
                    "mode04": k + 1,
                    "mode05": m + 1 if m is not None else None,
                    "mac": mac[k][m] if m is not None else None,
                    "delta_hz": delta,
                    "delta_percent": 100 * delta / hz04[k]
                    if delta is not None
                    else None,
                    "status": status,
                }
            )
    return {
        "pairs": pairs,
        "groups": groups,
        "mac_matrix": mac,
        "group_scores": scores,
        "groups05": [[k + 1 for k in h] for h in right],
    }
