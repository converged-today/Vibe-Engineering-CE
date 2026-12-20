"""用三维 C3D10 形函数复算共同底面，并在其他切片检查配对稳定性。只读技术回归。"""

import argparse
import importlib
import json
from pathlib import Path
from typing import Any

import numpy as np
import pyvista as pv
from m0_compare import DEFAULT, compare
from m0_modal_input import check
from m0_modal_results import digest
from m0_pairing import interpolate, pairing, sample_points

type Obj = dict[str, Any]
EPS = 1e-9  # 坐标重建与重心坐标的浮点余量，仅用于本次毫米制直边网格。


def coordinates(offset: float, z: float) -> np.ndarray:
    """独立构造 2 mm 格点，不依赖自动选面的孔号顺序。"""
    rows = []
    angles = np.arange(8) * np.pi / 4
    axes = np.column_stack((np.cos(angles), np.sin(angles))) * 50
    for iy in range(-58, 59, 2):
        for ix in range(-58, 59, 2):
            x, y = ix + offset, iy + offset
            if (
                14**2 <= x * x + y * y <= 58**2
                and np.min(np.sum((axes - [x, y]) ** 2, axis=1)) >= 36 - EPS
            ):
                rows.append([x, y, z])
    return np.array(rows)


def volume_sample(grid: Any, fields: np.ndarray, sites: np.ndarray) -> np.ndarray:
    """先做包围盒筛选，再精确解四个重心坐标，由 VTK 计算十节点形函数。"""
    check(
        len(sites) > 0 and sites.shape == (len(sites), 3) and np.isfinite(sites).all(),
        "采样坐标异常",
    )
    check(
        fields.shape == (grid.n_points, 3, 6) and np.isfinite(fields).all(),
        "须有完整的三向六阶场",
    )
    check(
        np.all(grid.celltypes == int(pv.CellType.QUADRATIC_TETRA)), "需要纯二次四面体"
    )
    tetra = importlib.import_module("vtkmodules.vtkCommonDataModel").vtkQuadraticTetra
    cells = grid.cell_connectivity.reshape(-1, 10)
    p = grid.points[cells]
    # 直边单元才能由角点解位置。按 VTK 单元的参数节点逐个重建实际坐标。
    param = np.asarray(tetra().GetParametricCoords()).reshape(10, 3)
    edges = p[:, 1:4] - p[:, 0:1]
    rebuilt = p[:, 0:1] + param @ edges
    check(np.max(np.abs(rebuilt - p)) < EPS, "存在曲边单元，不适用角点逆变换")
    low, high = p.min(axis=1) - EPS, p.max(axis=1) + EPS
    inverse = np.linalg.inv(edges)
    order = np.argsort(sites[:, 0])
    sorted_x = sites[order, 0]
    bounds = np.searchsorted(sorted_x, np.column_stack((low[:, 0], high[:, 0])))
    found = np.zeros(len(sites), dtype=bool)
    output = np.zeros((len(sites), 3, 6))
    for cell, (l, r) in enumerate(bounds):
        candidates = order[l:r]
        within = (sites[candidates, 1:] >= low[cell, 1:]) & (
            sites[candidates, 1:] <= high[cell, 1:]
        )
        indices = candidates[within.all(axis=1)]
        if not indices.size:
            continue
        xyz = (sites[indices] - p[cell, 0]) @ inverse[cell]
        keep = (xyz.min(axis=1) >= -EPS) & (xyz.sum(axis=1) <= 1 + EPS)
        indices = indices[keep]
        if not indices.size:
            continue
        weights = np.empty((len(indices), 10))
        for row, uvw in enumerate(xyz[keep]):
            tetra.InterpolationFunctions(uvw, weights[row])
        check(
            np.max(np.abs(weights @ p[cell] - sites[indices])) < EPS,
            "实际采样坐标偏离指定位置",
        )
        values = np.einsum("ij,jkl->ikl", weights, fields[cells[cell]])
        seen = indices[found[indices]]
        if seen.size:
            check(
                np.max(np.abs(output[seen] - values[found[indices]])) < EPS,
                "单元界面场值不连续",
            )
        output[indices] = values
        found[indices] = True
    check(found.all(), f"未覆盖 {int((~found).sum())} 个位置")
    check(np.isfinite(output).all(), "非有限位移")
    return output


def sample(root: Path, run: Obj, sites: np.ndarray, n: int) -> tuple[np.ndarray, float]:
    refs = [(k, v) for k, v in run["result_sha256"].items() if k.endswith(".vtu")]
    check(len(refs) == 1, "须有唯一场文件")
    key, expected = refs[0]
    file = root / "jobs" / run["job_id"] / key
    grid = pv.read(file)
    check(digest(file) == expected, "复算期间场文件变化")
    fields = np.stack([grid.point_data[f"MODE_{i}"] for i in range(1, 7)], axis=-1)
    values = volume_sample(grid, fields, sites)
    bottom = interpolate(
        sample_points(), grid.points, grid.cell_connectivity.reshape(-1, 10), fields
    )
    err = float(np.max(np.abs(bottom - values[:n])))
    check(err < EPS, "独立体单元插值与工作台底面插值不符")
    return values, err


def matches(rows: list[Obj]) -> list[tuple[Any, ...]]:
    return [(g["modes04"], g["modes05"], g["status"]) for g in rows]


def verify(args: argparse.Namespace) -> Obj:
    left, right = args.r04.resolve(strict=True), args.r05.resolve(strict=True)
    out = args.out.resolve()
    check(
        not any(
            out.is_relative_to(root)
            for root in (left.parent, right.parent, DEFAULT.resolve())
        ),
        "输出须在原运行、默认工作区之外",
    )
    check(not out.exists() and not args.out.is_symlink(), "只允许新报告")
    report = compare(left, args.sha04, args.run04, right, args.sha05, args.run05)
    setup = [(0, 0), (0, 1), (0, 3), (0, 5), (0, 6), (1, 0)]
    planes = [coordinates(dx, z) for dx, z in setup]
    check(np.array_equal(planes[0][:, :2], sample_points()), "独立格点与工作台不同")
    sites = np.concatenate(planes)
    n = len(planes[0])
    a, err_a = sample(left, report["r04"], sites, n)
    b, err_b = sample(right, report["r05"], sites, n)
    slices = []
    start = 0
    for (offset, z), points in zip(setup, planes, strict=True):
        end = start + len(points)
        result = pairing(
            report["r04"]["frequencies_hz"],
            report["r05"]["frequencies_hz"],
            a[start:end].reshape(-1, 6),
            b[start:end].reshape(-1, 6),
        )
        groups = result["groups"]
        if start == 0:
            check(
                np.max(np.abs(np.array(result["mac_matrix"]) - report["mac_matrix"]))
                < EPS,
                "共同底面 MAC 复算不符",
            )

        slices.append(
            {
                "z_mm": z,
                "offset_xy_mm": offset,
                "points": len(points),
                "unchanged_pairing": matches(groups) == matches(report["groups"]),
                "groups": groups,
            }
        )
        start = end
    return {
        "scope": "事后采样敏感性检查，仅验证同一对既有位移场。未重算、未签署，不构成独立工程参照。",
        "run_ids": [args.run04, args.run05],
        "review_sha256": [args.sha04, args.sha05],
        "vtu_sha256": [
            next(
                value
                for key, value in report[r]["result_sha256"].items()
                if key.endswith(".vtu")
            )
            for r in ("r04", "r05")
        ],
        "interpolation": "C3D10 straight tetrahedra, VTK 10-node shape functions",
        "absolute_numerical_tolerance": EPS,
        "versions": {
            "numpy": np.__version__,
            "pyvista": pv.__version__,
            "vtk": ".".join(map(str, pv.vtk_version_info)),
        },
        "bottom_max_abs_error": {"R04": err_a, "R05": err_b},
        "slices": slices,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("04", "05"):
        parser.add_argument("--r" + key, type=Path, required=True)
        parser.add_argument("--sha" + key, required=True)
        parser.add_argument("--run" + key, required=True)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    checked = verify(args)
    with args.out.open("x", encoding="utf-8") as stream:
        json.dump(checked, stream, ensure_ascii=False, indent=2, allow_nan=False)
    print(checked["bottom_max_abs_error"])
    for row in checked["slices"]:
        print(
            row["z_mm"],
            row["offset_xy_mm"],
            row["points"],
            row["unchanged_pairing"],
            [g["score"] for g in row["groups"]],
        )
    if not all(row["unchanged_pairing"] for row in checked["slices"]):
        parser.exit(2, "切片配对有变化，请检查报告。\n")
