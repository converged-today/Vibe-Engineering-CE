"""独立进程读取 M0 毫米制单件 STEP，复核八孔支承并导出 C3D10 网格。"""

import argparse
import importlib
import json
import math
import re
import sys
from hashlib import sha256
from itertools import batched
from pathlib import Path
from typing import Any

type Point = tuple[float, ...]
type Row = tuple[int, ...]
type Record = dict[str, Any]

CENTERS = {
    f"H{i + 1:02}": (50 * math.sin(i * math.pi / 4), 50 * math.cos(i * math.pi / 4))
    for i in range(8)
}
RADIUS, HEIGHT, TOL = 4.0, 6.0, 1e-5
GLOBAL_SIZE, WALL_SIZE = 6.0, 2.5
# CalculiX C3D10 的 5..10 号节点所在边，和 S1..S4 各自的角点、边中点。
EDGES = ((0, 1), (1, 2), (2, 0), (0, 3), (1, 3), (2, 3))
SIDES = (
    (0, 1, 2, 4, 5, 6),
    (0, 3, 1, 7, 8, 4),
    (1, 3, 2, 8, 9, 5),
    (2, 3, 0, 9, 7, 6),
)


def cylinder(model: Any, tag: int) -> Record | None:
    """用内壁外法向从曲面反推轴心，允许沿高度或圆周拆面。"""
    if model.getType(2, tag) != "Cylinder":
        return None
    low, high = model.getParametrizationBounds(2, tag)
    uv = [
        low[i] + (high[i] - low[i]) * t
        for u, v in ((0.17, 0.25), (0.5, 0.5), (0.83, 0.75))
        for i, t in enumerate((u, v))
    ]
    xyz = model.getValue(2, tag, uv)
    normals = model.getNormal(tag, uv)
    if any(abs(k * RADIUS - 1) > TOL for k in model.getCurvature(2, tag, uv)):
        return None
    centers = []
    for p, n in zip(batched(xyz, 3), batched(normals, 3), strict=True):
        if abs(n[2]) > TOL:
            return None
        centers.append((p[0] + RADIUS * n[0], p[1] + RADIUS * n[1]))
    if any(math.dist(c, centers[0]) > TOL for c in centers):
        return None
    box = model.getBoundingBox(2, tag)
    return {
        "tag": tag,
        "name": model.getEntityName(2, tag),
        "axis_xy_mm": centers[0],
        "z_mm": [box[2], box[5]],
        "area_mm2": model.occ.getMass(2, tag),
    }


def coverage(faces: list[Record], symmetric: bool = False) -> Record:
    groups: dict[str, list[Record]] = {hole: [] for hole in CENTERS}
    missing, ambiguous = [], []
    for hole, (x, y) in CENTERS.items():
        # 对称反例故意移除左右基准，必须保留镜像候选供人工确认。
        targets = [(x, y), (-x, y)] if symmetric else [(x, y)]
        group = groups[hole]
        for face in faces:
            if any(math.dist(face["axis_xy_mm"], xy) <= TOL for xy in targets):
                group.append(face)
        if not group:
            missing.append(hole)
            continue
        area = sum(f["area_mm2"] for f in group)
        if (
            len({f["tag"] for f in group}) != len(group)
            or not math.isclose(area, math.tau * RADIUS * HEIGHT, rel_tol=1e-6)
            or abs(min(f["z_mm"][0] for f in group)) > TOL
            or abs(max(f["z_mm"][1] for f in group) - HEIGHT) > TOL
            or any(math.dist(f["axis_xy_mm"], (x, y)) > TOL for f in group)
        ):
            ambiguous.append(hole)
    return {
        "coverage": f"{len(groups) - len(missing) - len(ambiguous)}/{len(groups)}",
        "missing": missing,
        "ambiguous": ambiguous,
        "faces": groups,
    }


def c3d10(raw: Row, points: dict[int, Point]) -> Row:
    """直边二次单元。对每条边用网格实际坐标唯一定位中点。"""
    if len(raw) != 10 or len(set(raw)) != 10:
        raise ValueError("十节点单元的节点缺失或重复")
    mids = []
    for i, j in EDGES:
        p, q = points[raw[i]], points[raw[j]]
        mid = tuple((a + b) / 2 for a, b in zip(p, q, strict=True))
        matches = [n for n in raw[4:] if math.dist(points[n], mid) < 1e-7]
        if len(matches) != 1:
            raise ValueError(f"边 {raw[i]}–{raw[j]} 无法唯一核实中点")
        mids.append(matches[0])
    if len(set(mids)) != 6:
        raise ValueError("边中点发生重复")
    return (*raw[:4], *mids)


def boundary_sides(elements: list[Row]) -> dict[Row, tuple[int, str, Row]]:
    sides: dict[Row, tuple[int, str, Row]] = {}
    inside: set[Row] = set()
    ids: set[int] = set()
    cells: set[Row] = set()
    for eid, *nodes in elements:
        cell = tuple(sorted(nodes[:4]))
        if eid in ids or cell in cells:
            raise ValueError(f"四面体 {eid} 编号或实体单元重复")
        ids.add(eid)
        cells.add(cell)
        for number, indices in enumerate(SIDES, 1):
            side = tuple(nodes[i] for i in indices)
            key = tuple(sorted(side[:3]))
            if key in inside:
                raise ValueError("单元侧存在三个或更多实体归属")
            if key in sides:
                other = sides.pop(key)
                if set(side) != set(other[2]):
                    raise ValueError("共用单元侧的二次节点不一致")
                inside.add(key)
            else:
                sides[key] = (eid, f"S{number}", side)
    return sides


def map_supports(
    mesh: Any, groups: dict[str, list[Record]], elements: list[Row]
) -> dict[str, list[int]]:
    sides = boundary_sides(elements)
    supports = {}
    assigned: set[int] = set()
    for hole, group in groups.items():
        region: set[int] = set()
        for face in group:
            tag = face["tag"]
            kinds, ids, connectivity = mesh.getElements(2, tag)
            if (
                list(kinds) != [9]
                or not len(ids[0])
                or len(connectivity[0]) != 6 * len(ids[0])
            ):
                raise ValueError(f"{hole} 面 {tag} 缺少二次三角形")
            nodes: set[int] = set()
            face["sides"] = []
            for tri in batched(connectivity[0], 6):
                key = tuple(sorted(tri[:3]))
                owner = sides.pop(key, None)
                if owner is None or set(owner[2]) != set(tri):
                    raise ValueError(f"{hole} 面 {tag} 单元侧重复或不属于实体外边界")
                face["sides"].append(owner[:2])
                nodes.update(tri)
            actual, _, _ = mesh.getNodes(2, tag, includeBoundary=True)
            if not nodes or nodes != set(actual):
                raise ValueError(f"{hole} 面 {tag} 节点与实体单元侧不一致")
            region.update(nodes)
        if not region or region & assigned:
            raise ValueError(f"{hole} 支承为空或与其他孔重复")
        assigned.update(region)
        supports[hole] = sorted(region)
    return supports


def discretize(gmsh: Any, volume: int, groups: dict[str, list[Record]]) -> Record:
    mesh = gmsh.model.mesh
    tags = [f["tag"] for group in groups.values() for f in group]
    distance = mesh.field.add("Distance")
    mesh.field.setNumbers(distance, "FacesList", tags)
    threshold = mesh.field.add("Threshold")
    mesh.field.setNumber(threshold, "InField", distance)
    mesh.field.setNumber(threshold, "SizeMin", WALL_SIZE)
    mesh.field.setNumber(threshold, "SizeMax", GLOBAL_SIZE)
    mesh.field.setNumber(threshold, "DistMin", 1.0)
    mesh.field.setNumber(threshold, "DistMax", 7.0)
    mesh.field.setAsBackgroundMesh(threshold)
    gmsh.option.setNumber("Mesh.MeshSizeExtendFromBoundary", 0)
    gmsh.option.setNumber("Mesh.SecondOrderLinear", 1)
    mesh.generate(3)
    mesh.setOrder(2)
    types, ids, connectivity = mesh.getElements(3, volume)
    if list(types) != [11] or not len(ids[0]):
        raise ValueError("实体网格不是纯十节点四面体")
    quality = {}
    for key in ("minSICN", "minDetJac", "volume"):
        values = mesh.getElementQualities(ids[0], key)
        if len(values) != len(ids[0]) or any(
            not math.isfinite(v) or v <= 0 for v in values
        ):
            raise ValueError(f"网格质量异常，检查 {key}")
        if key == "volume":
            quality["mesh_volume_mm3"] = math.fsum(values)
        else:
            quality[key] = min(values)
    node_ids, coords, _ = mesh.getNodes()
    points = dict(zip(node_ids, batched(coords, 3), strict=True))
    elements = [
        (eid, *c3d10(raw, points))
        for eid, raw in zip(ids[0], batched(connectivity[0], 10), strict=True)
    ]
    used = {node for el in elements for node in el[1:]}
    return {
        "element_type": "C3D10",
        "second_order_linear": True,
        "midside_edges": [(i + 1, j + 1) for i, j in EDGES],
        "size_mm": {"global": GLOBAL_SIZE, "wall": WALL_SIZE},
        "quality": quality,
        "nodes": [(node, *points[node]) for node in sorted(used)],
        "elements": elements,
        "supports": map_supports(mesh, groups, elements),
        "fixed_dofs": [1, 2, 3],
    }


def generate(gmsh: Any, step: Path, case: str) -> Record:
    model = gmsh.model
    model.add("cover")
    gmsh.option.setNumber("General.Terminal", 0)
    gmsh.option.setNumber("General.NumThreads", 1)
    gmsh.option.setString("Geometry.OCCTargetUnit", "MM")
    model.occ.importShapes(str(step))
    model.occ.synchronize()
    if len(model.getEntities(3)) != 1:
        raise ValueError("原始 STEP 必须恰好包含一个实体")
    if case == "missing-h04":
        # 在独立进程内用稍大一圈的实体填平通孔，不改动原 STEP。
        x, y = CENTERS["H04"]
        plug = model.occ.addCylinder(x, y, 0, 0, 0, HEIGHT, RADIUS + 0.1)
        model.occ.fuse(model.getEntities(3), [(3, plug)])
        model.occ.synchronize()
    if case.startswith("split"):
        circle = model.occ.addCircle(0, 50, HEIGHT / 2, RADIUS)
        model.occ.fragment(model.getEntities(3), [(1, circle)])
        model.occ.synchronize()
    solids = model.getEntities(3)
    if len(solids) != 1:
        raise ValueError(f"必须为单实体，实际 {len(solids)} 个")
    volume = solids[0][1]
    faces = []
    for _, tag in model.getBoundary(solids, oriented=False):
        if list(model.getAdjacencies(2, tag)[0]) != [volume]:
            raise ValueError(f"面 {tag} 无唯一实体归属")
        if case == "same-name":
            model.setEntityName(2, tag, "Mount")
        face = cylinder(model, tag)
        if face is None:
            continue
        if (
            case == "split-missing-h04"
            and math.dist(face["axis_xy_mm"], CENTERS["H04"]) < TOL
        ):
            continue
        faces.append(face)
    report = coverage(faces, symmetric=case == "symmetric")
    report.update(
        volume_tag=volume,
        cad_volume_mm3=model.occ.getMass(3, volume),
        template={
            "axis": [0, 0, 1],
            "centers_mm": CENTERS,
            "radius_mm": RADIUS,
            "height_mm": HEIGHT,
            "tolerance_mm": TOL,
        },
        gmsh_version=gmsh.__version__,
        units="mm",
    )
    if report["missing"] or report["ambiguous"]:
        report["status"] = "待确认" if report["ambiguous"] else "缺失"
    else:
        report.update(discretize(gmsh, volume, report["faces"]))
        report["status"] = "已生成"
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--step", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument(
        "--case",
        choices=(
            "nominal",
            "same-name",
            "symmetric",
            "missing-h04",
            "split-h01",
            "split-missing-h04",
        ),
        default="nominal",
    )
    args = parser.parse_args()
    step = args.step.resolve(strict=True)
    out = args.out.resolve()
    workspace = (Path(__file__).resolve().parents[1] / "workspace").resolve()
    if out.is_relative_to(workspace) or step.is_relative_to(workspace):
        raise ValueError("请在默认工作区之外使用独立样件和新目录")
    payload = step.read_bytes()
    units = re.findall(rb"LENGTH_UNIT\(\)([^;]*);", b"".join(payload.upper().split()))
    if not units or set(units) != {b"NAMED_UNIT(*)SI_UNIT(.MILLI.,.METRE.))"}:
        raise ValueError("仅接受 M0 样件的毫米制 STEP")
    digest = sha256(payload).hexdigest()
    out.mkdir(parents=True, exist_ok=False)
    gmsh = importlib.import_module("gmsh")

    gmsh.initialize(readConfigFiles=False)
    try:
        result = generate(gmsh, step, args.case)
        if sha256(step.read_bytes()).hexdigest() != digest:
            raise ValueError("读取期间 STEP 已变化")
    finally:
        gmsh.finalize()
    result.update(step_sha256=digest, case=args.case)
    ok = result["status"] == "已生成"
    output = out / ("mesh.json" if ok and args.case == "nominal" else "check.json")
    encoded = json.dumps(
        result, ensure_ascii=False, allow_nan=False, separators=(",", ":")
    )
    with output.with_suffix(".tmp").open("x", encoding="utf-8") as stream:
        stream.write(encoded)
    output.with_suffix(".tmp").rename(output)
    print(result["coverage"], result["status"], result["missing"], result["ambiguous"])
    if ok:
        print(
            len(result["nodes"]),
            "nodes",
            len(result["elements"]),
            "C3D10",
            result["quality"],
        )
    return 0 if ok else 2


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (ValueError, OSError) as exc:
        sys.exit(f"网格生成被阻止：{exc}")
