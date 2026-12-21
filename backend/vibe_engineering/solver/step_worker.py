"""固定 Gmsh 子进程入口。只在空白作业目录读写固定文件，不解释脚本或路径。"""

import importlib.util
import json
import math
import sys
from itertools import batched
from pathlib import Path
from typing import Any, NamedTuple

if __name__ == "__main__":
    # -I -S 禁止工作目录、用户包、.pth 和 PYTHONPATH。仅补回本程序的包目录。
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from vibe_engineering.solver.model_input import (
    MAX_ELEMENTS,
    MAX_INPUT,
    MAX_NODES,
    InvalidModel,
    Vector,
    _fmt,
    _geometry,
)
from vibe_engineering.solver.step_cone import find_cones, seed_cones
from vibe_engineering.solver.step_limits import restrict_worker
from vibe_engineering.solver.step_source import InvalidStep
from vibe_engineering.solver.step_topology import element_bodies, topology_bytes

_EDGES = ((0, 1), (1, 2), (2, 0), (0, 3), (1, 3), (2, 3))
_TOO_FINE = f"网格预计或实际超过 {MAX_NODES} 节点或 {MAX_ELEMENTS} 单元预算，请增大尺寸或降低精细度。"


class _BadCells(InvalidStep):
    """保留一次实际划分的单元，不与重试得到的另一套编号混用。"""

    report: dict[str, Any] | None = None


class _OverBudget(InvalidStep):
    """首轮已超过规模限制时不再加密。"""


class _Strategy(NamedTuple):
    name: str
    algorithm: int
    divisor: int
    curvature: int


_DEFAULT = _Strategy("default", 6, 6, 18)
_CONE = _Strategy("cone-rings", 6, 6, 18)
_LOCAL = _Strategy("local-curvature", 5, 64, 20)
_DENSE = _Strategy("dense-curvature", 5, 6, 48)


def _load_gmsh() -> Any:
    package = Path(sys.executable).parent.parent / "Lib/site-packages/gmsh.py"
    spec = importlib.util.spec_from_file_location("gmsh", package)
    if not spec or not spec.loader:
        raise ImportError
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _size(model: Any, volume: float, requested: float, fineness: int) -> float:
    box = model.getBoundingBox(-1, -1)
    spans = [box[i + 3] - box[i] for i in range(3)]
    if (
        not all(1e-6 < d <= 1e9 for d in spans)
        or not 0 < volume <= math.prod(spans) * 1.00001
    ):
        raise InvalidStep("STEP 尺度、实体体积或单位异常。")
    # 默认沿最长边约 7 段，最高档约 11 段，为二阶中间节点留出预算。
    # 六位有效数字抑制 OCC 包围盒的容差膨胀。
    size = requested or float(format(max(spans) / (3 + 0.8 * fineness), ".6g"))
    area = math.fsum(model.occ.getMass(*face) for face in model.getEntities(2))
    length = math.fsum(model.occ.getMass(*edge) for edge in model.getEntities(1))
    if (
        size < 1e-6
        or not math.isfinite(area + length)
        or length / size > MAX_NODES
        or area / size**2 > MAX_NODES
        or volume / size**3 > MAX_ELEMENTS / 3
    ):
        raise _OverBudget(_TOO_FINE)
    return size


def _check_count(mesh: Any) -> None:
    if mesh.getMaxNodeTag() > MAX_NODES:
        raise _OverBudget(_TOO_FINE)


def _generate(gmsh: Any, size: float, order: int, strategy: _Strategy) -> None:
    mesh = gmsh.model.mesh
    for option, value in (
        ("Mesh.MeshSizeMax", size),
        ("Mesh.Algorithm", strategy.algorithm),
        ("Mesh.MeshSizeMin", size / strategy.divisor),
        ("Mesh.MeshSizeFromCurvature", strategy.curvature),
        ("Mesh.MinimumCirclePoints", strategy.curvature),
        ("Mesh.MeshSizeExtendFromBoundary", 0),
        ("Mesh.SecondOrderLinear", 1),
    ):
        gmsh.option.setNumber(option, value)
    for dim in (1, 2, 3):
        try:
            if dim == 2 and strategy == _CONE:
                seed_cones(gmsh.model, find_cones(gmsh.model))
                gmsh.option.setNumber("Mesh.MeshOnlyEmpty", 1)
            mesh.generate(dim)
            if dim == 3 and strategy != _DEFAULT:
                _check_count(mesh)
                mesh.optimize("Netgen")
        except InvalidStep:
            raise
        except Exception as exc:
            # Python 绑定的所有 Gmsh 错误均为 Exception，不向客户端透传内核原文。
            if "overlapping facets" in str(exc):
                raise InvalidStep(
                    "曲面三角形重叠，请检查尖点、相交面或调整网格尺寸。"
                ) from exc
            raise InvalidStep(f"Gmsh 的 {dim} 维划分失败，请核对几何和尺寸。") from exc
        _check_count(mesh)
    kinds, tags, _ = mesh.getElements(3)
    if list(kinds) != [4] or not tags[0]:
        raise InvalidStep("无法生成纯四面体实体网格，请检查几何。")
    if len(tags[0]) > MAX_ELEMENTS:
        raise _OverBudget(_TOO_FINE)
    if order == 2:
        mesh.setOrder(2)
        _check_count(mesh)


def _connectivity(nodes: tuple[int, ...], points: dict[int, Vector]) -> list[int]:
    ids = list(nodes)
    if len(ids) == 10:
        # Gmsh 的最后两条边为 34、24，CalculiX 需要 24、34。
        ids[8], ids[9] = ids[9], ids[8]
        for (i, j), mid in zip(_EDGES, ids[4:], strict=True):
            a, b = points[ids[i]], points[ids[j]]
            center = tuple((x + y) / 2 for x, y in zip(a, b, strict=True))
            if math.dist(points[mid], center) > 1e-7 * math.dist(a, b):
                raise InvalidStep("C3D10 中间节点与直边不匹配，请检查几何尺度。")
    _geometry("C3D10" if len(ids) == 10 else "C3D4", [points[i] for i in ids])
    return ids


def _quality(mesh: Any, tags: list[int], volume: float) -> dict[str, float | int]:
    result: dict[str, float | int] = {}
    for metric in ("minSICN", "minDetJac", "volume"):
        values = mesh.getElementQualities(tags, metric)
        if len(values) != len(tags):
            raise InvalidStep("缺少单元质量指标。")
        for number, value in enumerate(values, 1):
            if not math.isfinite(value) or value <= 0:
                raise _BadCells(f"单元 {number} 退化或倒置，{metric} 无效。")
        if metric == "minSICN":
            worst = min(values)
            index = values.index(worst) + 1
            if worst < 0.01:
                raise _BadCells(
                    f"单元 {index} 的 minSICN 低于 0.01，请调整几何或网格尺寸。"
                )
            result.update(min_quality=worst, worst_element=index)
        elif metric == "minDetJac":
            result["min_det_jac"] = min(values)
        else:
            measured = math.fsum(values)
            if abs(measured / volume - 1) > 0.1:
                raise InvalidStep("网格与几何体积偏差超过 10%，请减小尺寸并核对模型。")
            result["mesh_volume_mm3"] = measured
    return result


def _write_mesh(model: Any, order: int, volumes: list[float]) -> dict[str, Any]:
    mesh = model.mesh
    kinds, element_ids, connectivity = mesh.getElements(3)
    width = 4 if order == 1 else 10
    if list(kinds) != [4 if order == 1 else 11] or not element_ids[0]:
        raise InvalidStep("实体单元阶次或类型不符。")
    tags, flat = element_ids[0], connectivity[0]
    labels, coords, _ = mesh.getNodes()
    if len(tags) > MAX_ELEMENTS or len(labels) > MAX_NODES:
        raise _OverBudget(_TOO_FINE)
    if len(tags) * width != len(flat) or len(set(tags)) != len(tags):
        raise InvalidStep("单元数量或编号异常。")
    bodies = element_bodies(model, tags)
    try:
        quality = _quality(mesh, tags, math.fsum(volumes))
    except _BadCells as exc:
        from vibe_engineering.solver.mesh_quality import from_worker

        try:
            exc.report = from_worker(
                labels,
                coords,
                flat,
                bodies,
                width,
                mesh.getElementQualities(tags, "minSICN"),
            )
        except (ValueError, ArithmeticError, TypeError, IndexError, KeyError):
            # 坐标或连接关系不足以形成独立报告，仍按原始错误拒绝生成。
            pass
        raise
    if len(volumes) > 1:
        # 小实体的体积偏差不能被总成中较大的实体掩盖。
        measures: list[list[float]] = [[] for _ in volumes]
        for body, value in zip(
            bodies, mesh.getElementQualities(tags, "volume"), strict=True
        ):
            measures[body - 1].append(value)
        for body, (values, volume) in enumerate(zip(measures, volumes, strict=True), 1):
            if abs(math.fsum(values) / volume - 1) > 0.1:
                raise InvalidStep(f"实体 {body} 网格与几何体积偏差超过 10%。")
    raw = dict(zip(labels, batched(coords, 3), strict=True))
    if len(raw) != len(labels) or not raw.keys() >= set(flat):
        raise InvalidStep("节点编号重复或引用缺失。")
    # 同一 OCC 节点若被不同体引用，在 INP 中分别编号。单体保持 B4 的编号顺序。
    used = {
        (body, node)
        for body, cell in zip(bodies, batched(flat, width), strict=True)
        for node in cell
    }
    if len(used) > MAX_NODES:
        raise _OverBudget(_TOO_FINE)
    ids = {key: i for i, key in enumerate(sorted(used), 1)}
    points: dict[int, Vector] = {}
    lines = ["*NODE"]
    for (_, label), number in ids.items():
        fields = [_fmt(v if abs(v) >= 1e-30 else 0.0) for v in raw[label]]
        x, y, z = map(float, fields)
        if not all(math.isfinite(v) and abs(v) <= 1e30 for v in raw[label]):
            raise InvalidStep("节点坐标无效。")
        points[label] = x, y, z
        lines.append(f"{number}," + ",".join(fields))

    lines.append(f"*ELEMENT,TYPE=C3D{width},ELSET=SOLID")
    seen: set[tuple[int, ...]] = set()
    cells = []
    for i, (body, cell) in enumerate(zip(bodies, batched(flat, width), strict=True), 1):
        key = (body, *sorted(cell[:4]))
        if key in seen:
            raise InvalidStep(f"单元 {i} 角点连接重复。")
        seen.add(key)
        try:
            ordered = _connectivity(cell, points)
        except (InvalidModel, InvalidStep) as exc:
            raise InvalidStep(f"单元 {i}：{exc}") from exc
        cells.append(ordered)
        lines.append(f"{i}," + ",".join(str(ids[body, n]) for n in ordered))
    data = ("\n".join(lines) + "\n").encode("ascii")
    if len(data) > MAX_INPUT - 65536:
        raise _OverBudget("网格过大，添加分析设置后可能超过 INP 限制，请增大尺寸。")
    topology = topology_bytes(model, order, bodies, cells, data)
    with Path("topology.json").open("xb") as out:
        out.write(topology)
    with Path("mesh.inp").open("xb") as out:
        out.write(data)
    axes = list(zip(*points.values(), strict=True))
    return {
        "nodes": len(ids),
        "elements": len(tags),
        "bounds_mm": [min(a) for a in axes] + [max(a) for a in axes],
        **quality,
    }


def _import_solids(gmsh: Any) -> list[float]:
    gmsh.option.setNumber("General.Terminal", 0)
    gmsh.option.setNumber("General.NumThreads", 1)
    gmsh.option.setString("Geometry.OCCTargetUnit", "MM")
    model = gmsh.model
    model.add("solid")
    model.occ.importShapes("source.step", format="step")
    model.occ.synchronize()
    solids = model.getEntities(3)
    if not solids or len(solids) > 64 or len(model.getEntities()) > 30000:
        raise InvalidStep("需要 1 至 64 个闭合实体，请检查开放曲面或简化拓扑。")
    faces = model.getEntities(2)
    used = set()
    volumes = []
    for solid in solids:
        boundary = model.getBoundary([solid], oriented=False)
        volume = model.occ.getMass(*solid)
        # 球面极点和锥顶的参数边退化为一个点，OCC 会把它们列为零长的单侧边。
        open_edges = model.getBoundary(boundary, oriented=False) if boundary else []
        if (
            not boundary
            or any(
                model.getType(dim, edge) != "Unknown"
                or not 0 <= model.occ.getMass(dim, edge) <= 1e-7
                for dim, edge in open_edges
            )
            or not math.isfinite(volume)
            or volume <= 0
        ):
            raise InvalidStep("STEP 实体未闭合或体积异常。")
        used.update(boundary)
        volumes.append(volume)
    if used != set(faces):
        raise InvalidStep("STEP 含未归属闭合实体的曲面。")
    return volumes


def discretize(
    gmsh: Any, requested: float, order: int, fineness: int, profile: str | None = None
) -> dict[str, Any]:
    volumes = _import_solids(gmsh)
    volume = math.fsum(volumes)
    size = _size(gmsh.model, volume, requested, fineness)
    if profile is not None:
        if order != 1 or not requested or len(volumes) != 2:
            raise InvalidStep("局部加密只支持双实体、手动尺寸和一次四面体。")
        if profile == "gap-refined":
            from vibe_engineering.solver.gap_meshing import generate as refine_gap

            refine = refine_gap
        elif profile == "clamp-refined":
            from vibe_engineering.solver.clamp_meshing import generate as refine_clamp

            refine = refine_clamp
        elif profile == "gap-graded":
            from vibe_engineering.solver.gap_graded import generate as grade_gap

            refine = grade_gap
        elif profile == "clamp-graded":
            from vibe_engineering.solver.clamp_graded import generate as grade_clamp

            refine = grade_clamp
        elif profile == "clamp-balanced":
            from vibe_engineering.solver.clamp_balanced import generate as balance_clamp

            refine = balance_clamp
        else:
            raise InvalidStep("未知的网格设置。")
        try:
            refine(gmsh, size)
        except InvalidStep:
            raise
        except Exception as exc:
            raise InvalidStep("局部加密失败，请核对曲面、圆边和网格尺寸。") from exc
        mesh = gmsh.model.mesh
        _check_count(mesh)
        kinds, tags, _ = mesh.getElements(3)
        if list(kinds) != [4] or not tags[0] or len(tags[0]) > MAX_ELEMENTS:
            raise InvalidStep("局部加密未生成符合预算的一次四面体网格。")
        return {
            "strategy": profile,
            "size_mm": size,
            "solids": len(volumes),
            "volume_mm3": volume,
            **_write_mesh(gmsh.model, order, volumes),
        }
    # 首轮沿用 B4。小孔允许更小的局部边长，薄壁曲面增加圆周分段。
    # 各次使用同一子进程的 60 秒总预算，设置的最大边长和质量阈值不变。
    strategies = [_DEFAULT, _LOCAL, _DENSE]
    if find_cones(gmsh.model):
        strategies.insert(1, _CONE)
    failures: list[str] = []
    diagnostic: tuple[int, dict[str, Any]] | None = None
    for strategy in strategies:
        if failures:
            # Gmsh 抛出 overlapping facets 后，仅 mesh.clear() 仍可能产生空网格。
            gmsh.finalize()
            gmsh.initialize([], readConfigFiles=False)
            if _import_solids(gmsh) != volumes:
                raise InvalidStep("重新读取 STEP 时实体体积发生变化。")
        try:
            _generate(gmsh, size, order, strategy)
            return {
                "strategy": strategy.name,
                "size_mm": size,
                "solids": len(volumes),
                "volume_mm3": volume,
                **_write_mesh(gmsh.model, order, volumes),
            }
        except InvalidStep as exc:
            if not failures and isinstance(exc, _OverBudget):
                raise
            failures.append(str(exc))
            if isinstance(exc, _BadCells) and exc.report is not None:
                diagnostic = len(failures), exc.report
    reasons = " ".join(dict.fromkeys(failures))
    message = f"已尝试 {len(strategies)} 种网格策略。{reasons}"
    if diagnostic:
        attempt, report = diagnostic
        error = _BadCells(
            f"已尝试 {len(strategies)} 种网格策略。"
            f"以下为第 {attempt} 次划分。{failures[attempt - 1]}"
        )
        error.report = report
        raise error
    raise InvalidStep(message)


def main() -> int:
    try:
        restrict_worker()
        gmsh = _load_gmsh()
        gmsh.initialize([], readConfigFiles=False)
    except (ImportError, OSError):
        return 3
    try:
        result = discretize(
            gmsh,
            float(sys.argv[1]),
            int(sys.argv[2]),
            int(sys.argv[3]),
            sys.argv[4] if len(sys.argv) > 4 else None,
        )
    except InvalidStep as exc:
        Path("error.txt").write_text(str(exc), encoding="utf-8")
        if isinstance(exc, _BadCells) and exc.report is not None:
            with Path("rejected.json").open("x", encoding="ascii") as out:
                json.dump(exc.report, out, allow_nan=False, separators=(",", ":"))
        return 2
    finally:
        gmsh.finalize()
    with Path("result.json").open("x", encoding="ascii") as out:
        json.dump(result, out, allow_nan=False)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
