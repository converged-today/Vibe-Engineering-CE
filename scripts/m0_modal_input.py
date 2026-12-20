"""公开 R04、R05 端盖的 C3D10 网格、八孔支承与 CalculiX 输入检查。"""

import math
from collections import Counter
from hashlib import sha256
from itertools import pairwise
from typing import Any

from m0_geometry import REVISIONS, TOL_MM, axis, theoretical_volume

HOLES = {
    f"H{i + 1:02}": (50 * math.sin(i * math.pi / 4), 50 * math.cos(i * math.pi / 4))
    for i in range(8)
}
EDGES = ((0, 1), (1, 2), (2, 0), (0, 3), (1, 3), (2, 3))
FACES = ((0, 1, 2), (0, 1, 3), (1, 2, 3), (2, 0, 3))
UNITS = "mm-N-MPa"
MATERIAL = {"E_MPa": 70000, "nu": 0.33, "rho_kg_m3": 2700, "rho_t_mm3": 2.7e-9}
type Point = tuple[float, float, float]
type Nodes = dict[int, Point]
type Face = tuple[int, ...]


def check(ok: object, reason: str) -> None:
    if not ok:
        raise ValueError(reason)


def checked_revision(value: object) -> str:
    """仅允许已知的固定修订名参与文件路径构造。"""
    if not isinstance(value, str) or value not in REVISIONS:
        raise ValueError("端盖修订必须为 R04 或 R05")
    return value


def number(value: Any) -> float:
    check(type(value) in (int, float) and math.isfinite(value), "预期有限数值")
    return float(value)


def label(value: Any) -> int:
    check(type(value) is int and 0 < value < 100_000_000, "非法节点或单元编号")
    return int(value)


def require(doc: Any, keys: str, name: str) -> None:
    check(isinstance(doc, dict), f"{name} 不是记录")
    absent = [key for key in keys.split() if key not in doc]
    check(not absent, f"{name} 缺少 {', '.join(absent)}")


def check_coverage(mesh: dict[str, Any]) -> None:
    require(mesh, "case status coverage missing ambiguous faces", "孔位记录")
    if mesh["ambiguous"]:
        raise ValueError(
            f"支承覆盖 {mesh['coverage']}，孔位歧义待确认 {mesh['ambiguous']}"
        )
    faces = mesh["faces"]
    supports = mesh.get("supports", {})
    check(
        isinstance(faces, dict) and isinstance(supports, dict), "缺少 CAD 面或支承映射"
    )
    missing = [
        h
        for h in HOLES
        if h in mesh["missing"]
        or not faces.get(h)
        or ("supports" in mesh and not supports.get(h))
    ]
    check(not missing, f"支承覆盖 {8 - len(missing)}/8，缺少 {', '.join(missing)}")
    check(mesh["case"] == "nominal", "仅允许 nominal 正常安装样本，禁止使用反例")
    check(
        mesh["status"] == "已生成"
        and mesh["coverage"] == "8/8"
        and mesh["missing"] == []
        and mesh["ambiguous"] == [],
        "网格未生成或孔位记录异常",
    )
    check(
        set(faces) == set(supports) == set(HOLES), "须提供 H01–H08 的 CAD 面及支承节点"
    )
    tags: set[int] = set()
    for name, center in HOLES.items():
        group = faces[name]
        check(len(group) == 1, f"{name} 非 nominal 单孔壁，请复核")
        face = group[0]
        require(face, "tag axis_xy_mm z_mm area_mm2 sides", name)
        tag = label(face["tag"])
        check(tag not in tags, f"{name} CAD 面重复")
        tags.add(tag)
        check(
            math.dist(center, face["axis_xy_mm"]) <= 1e-5
            and math.dist((0, 6), face["z_mm"]) <= 1e-5
            and math.isclose(number(face["area_mm2"]), math.tau * 4 * 6, rel_tol=1e-5),
            f"{name} CAD 孔壁位置、范围或面积不符",
        )


def check_source(
    geometry: dict[str, Any], step: bytes, mesh: dict[str, Any], revision: str = "R04"
) -> None:
    width = REVISIONS[checked_revision(revision)]
    check_coverage(mesh)
    require(geometry, "source revisions material", "几何清单")
    require(geometry["revisions"], revision, "几何修订")
    rev = geometry["revisions"][revision]
    require(
        rev,
        "step_sha256 unit solids rib_mm volume_mm3 mass_kg cylinders_x_y_radius_mm",
        revision,
    )
    require(
        mesh,
        "step_sha256 units element_type volume_tag cad_volume_mm3 nodes elements quality fixed_dofs second_order_linear midside_edges gmsh_version",
        "网格",
    )
    require(mesh["quality"], "minSICN minDetJac mesh_volume_mm3", "网格质量")
    check(
        sha256(step).hexdigest() == rev["step_sha256"] == mesh["step_sha256"],
        f"geometry.json 的 {revision}、STEP 与网格摘要不一致",
    )
    if "step" in rev:
        check(rev["step"] == f"{revision}.step", "几何清单 STEP 修订不符")
    if geometry.get("solidcraft_verified") is True:
        native = geometry["native_design"]["revisions"][revision]
        check(
            native["step_sha256"] == rev["step_sha256"]
            and native["native_sha256"] == rev["native_sha256"]
            and rev["native"] == f"{revision}.native.json"
            and number(native["reopened"]["parameter"]["value"]) == width,
            f"{revision} 原生件重开记录与 STEP 来源不符",
        )
    check(
        rev["unit"] == mesh["units"] == "mm"
        and b"SI_UNIT(.MILLI.,.METRE.)" in b"".join(step.upper().split()),
        "STEP 和网格须为毫米",
    )
    check(
        mesh["element_type"] == "C3D10"
        and mesh["second_order_linear"] is True
        and mesh["midside_edges"] == [[i + 1, j + 1] for i, j in EDGES],
        "需要直边 C3D10 实体网格和正确的边序",
    )
    check(
        type(rev["solids"]) is int and rev["solids"] == 1 and label(mesh["volume_tag"]),
        f"{revision} 必须为单实体",
    )
    check(mesh["fixed_dofs"] == [1, 2, 3], "要求约束三个平移自由度")
    require(geometry["material"], " ".join(MATERIAL), "示例材料")
    for key, value in MATERIAL.items():
        check(
            math.isclose(number(geometry["material"][key]), value, rel_tol=1e-12),
            f"示例材料 {key} 不符",
        )
    cylinders = rev["cylinders_x_y_radius_mm"]
    require(cylinders, " ".join(HOLES), f"{revision} 几何孔位")
    for name, center in HOLES.items():
        check(math.dist((*center, 4), cylinders[name]) <= 1e-5, f"{name} 几何位置不符")
    check(number(rev["rib_mm"]) == width, f"需要 {revision} 的 {width} mm 筋")
    if "nominal_rib_mm" in rev:
        check(number(rev["nominal_rib_mm"]) == width, f"{revision} 标称筋宽不符")
    if "measured_rib_widths_mm" in rev:
        measured = rev["measured_rib_widths_mm"]
        check(
            len(measured) == 8
            and all(abs(number(w) - width) <= TOL_MM for w in measured),
            f"{revision} 实测筋宽不符",
        )
    volume = number(rev["volume_mm3"])
    check(
        math.isclose(number(mesh["cad_volume_mm3"]), volume, rel_tol=1e-6),
        "STEP 和划网体积不一致",
    )
    check(
        math.isclose(volume, theoretical_volume(width), rel_tol=1e-5),
        f"体积与公开 {revision} 尺寸不符",
    )
    check(
        math.isclose(number(rev["mass_kg"]), volume * 2.70e-6, rel_tol=1e-5),
        "设计质量与示例材料或单位不符",
    )


def check_ribs(nodes: Nodes, revision: str) -> None:
    """两版总体积接近，另由网格核对每条筋的实际范围和四个顶角。"""
    half = REVISIONS[checked_revision(revision)] / 2
    corners: set[tuple[int, int, bool]] = set()
    for n, (x, y, z) in nodes.items():
        if z <= 6 + TOL_MM:
            continue
        sector = int((math.atan2(x, y) % math.tau) / (math.pi / 4)) % 8
        dx, dy = axis(sector, rib=True)
        radial = x * dx + y * dy
        tangent = x * dy - y * dx
        check(
            18 - TOL_MM <= radial <= 40 + TOL_MM and abs(tangent) <= half + TOL_MM,
            f"节点 {n} 超出 {revision} 筋范围",
        )
        if abs(z - 12) <= TOL_MM and abs(abs(tangent) - half) <= TOL_MM:
            for end in (18, 40):
                if abs(radial - end) <= TOL_MM:
                    corners.add((sector, end, tangent > 0))
    check(len(corners) == 32, f"网格缺少 {revision} 加强筋顶角，核对筋宽")


def volume6(a: Point, b: Point, c: Point, d: Point) -> float:
    x, y, z = (u - v for u, v in zip(b, a, strict=True))
    p, q, r = (u - v for u, v in zip(c, a, strict=True))
    i, j, k = (u - v for u, v in zip(d, a, strict=True))
    return x * (q * k - r * j) + y * (r * i - p * k) + z * (p * j - q * i)


def topology(
    nodes: Nodes, elements: list[list[int]]
) -> tuple[dict[Face, tuple[int, int]], dict[Face, int], float]:
    """检查全局共边的二次节点和共享三角面，留下实体外表面。"""
    edge_mid: dict[Face, int] = {}
    corners: set[int] = set()
    surface: dict[Face, tuple[int, int]] = {}
    interior: set[Face] = set()
    seen: set[int] = set()
    cells: set[Face] = set()
    volume = 0.0
    for eid, *ids in elements:
        check(label(eid) not in seen, f"重复单元 {eid}")
        seen.add(eid)
        check(len(ids) == len(set(ids)) == 10, f"C3D10 单元 {eid} 节点数或编号重复")
        check(all(label(n) in nodes for n in ids), f"单元 {eid} 引用未知节点")
        cell = tuple(sorted(ids[:4]))
        check(cell not in cells, f"重复四面体 {eid}")
        cells.add(cell)
        corners.update(cell)
        det = volume6(*(nodes[n] for n in ids[:4]))
        check(det > 1e-10, f"单元 {eid} 角点体积为零或次序反向")
        volume += det / 6
        for (i, j), mid in zip(EDGES, ids[4:], strict=True):
            edge = tuple(sorted((ids[i], ids[j])))
            if edge in edge_mid:
                check(edge_mid[edge] == mid, f"单元 {eid} 共边中间节点不一致")
                continue
            edge_mid[edge] = mid
            a, b = nodes[edge[0]], nodes[edge[1]]
            center = tuple((u + v) / 2 for u, v in zip(a, b, strict=True))
            # 本次网格使用直边二次单元，不能交换最后两条边。
            check(
                math.dist(center, nodes[mid]) <= 1e-5,
                f"单元 {eid} 中间节点 {mid} 不在对应边上，检查 C3D10 次序",
            )
        for side, face in enumerate(FACES, 1):
            key = tuple(sorted(ids[i] for i in face))
            if key in surface:
                del surface[key]
                interior.add(key)
            else:
                check(key not in interior, f"单元 {eid} 的面有三个以上相邻单元")
                surface[key] = (eid, side)
    mids = set(edge_mid.values())
    check(len(mids) == len(edge_mid) and not corners & mids, "中间节点重复或兼作角点")
    check(seen and corners | mids == nodes.keys(), "网格为空或存在未使用的节点")
    return surface, edge_mid, volume


def wall_nodes(
    name: str,
    nodes: Nodes,
    surface: dict[Face, tuple[int, int]],
    edge_mid: dict[Face, int],
) -> tuple[set[int], list[tuple[int, int]]]:
    """由外表面角点重建孔壁并纳入每条边的中间节点，独立于输入节点集。"""
    cx, cy = HOLES[name]
    angles = {
        n: math.atan2(y - cy, x - cx)
        for n, (x, y, z) in nodes.items()
        if -1e-5 <= z <= 6.00001 and abs(math.hypot(x - cx, y - cy) - 4) < 1e-5
    }
    sides = []
    wall: set[int] = set()
    perimeter: Counter[Face] = Counter()
    area = 0.0
    for face, owner in surface.items():
        if not all(n in angles for n in face):
            continue
        a, b, c = face
        # 按圆柱周向弧长展开，消除穿越 ±π 接缝的跳变。
        ab = math.remainder(angles[b] - angles[a], math.tau)
        ac = math.remainder(angles[c] - angles[a], math.tau)
        area += 2 * abs(
            ab * (nodes[c][2] - nodes[a][2]) - ac * (nodes[b][2] - nodes[a][2])
        )
        sides.append(owner)
        wall.update(face)
        for pair in pairwise((*face, a)):
            edge = tuple(sorted(pair))
            perimeter[edge] += 1
            wall.add(edge_mid[edge])
    check(math.isclose(area, math.tau * 4 * 6, rel_tol=1e-5), f"{name} 缺完整孔壁")
    for edge, count in perimeter.items():
        if count != 2:
            check(
                count == 1
                and any(all(abs(nodes[n][2] - z) < 1e-5 for n in edge) for z in (0, 6)),
                f"{name} 孔壁开裂或重叠",
            )
    return wall, sorted(sides)


def build(
    geometry: dict[str, Any],
    step: bytes,
    mesh: dict[str, Any],
    hashes: dict[str, str],
    revision: str = "R04",
) -> tuple[bytes, dict[str, Any]]:
    check_source(geometry, step, mesh, revision)
    supports = mesh["supports"]
    nodes: Nodes = {}
    for n, x, y, z in mesh["nodes"]:
        check(label(n) not in nodes, f"重复节点 {n}")
        nodes[n] = number(x), number(y), number(z)
        check(
            math.hypot(x, y) <= 60.00001 and -1e-5 <= z <= 12.00001,
            f"节点 {n} 超出 {revision}",
        )
    check_ribs(nodes, revision)
    elements = mesh["elements"]
    surface, mid, volume = topology(nodes, elements)
    quality = mesh["quality"]
    check(
        math.isclose(volume, number(quality["mesh_volume_mm3"]), rel_tol=1e-6),
        "网格体积与上游记录不符",
    )
    check(
        all(number(quality[k]) > 0 for k in ("minSICN", "minDetJac")),
        "网格质量记录异常",
    )
    rev = geometry["revisions"][revision]
    # 角点线性体积仅作错版、截断和尺度筛查，不是工程质量验收容差。
    check(abs(volume / rev["volume_mm3"] - 1) < 0.05, f"网格体积与 {revision} 不符")
    lines = [
        "*Heading",
        f"M0 {revision} public fixture / mm N MPa t s / constrained modal",
        *(f"** {name} {digest}" for name, digest in sorted(hashes.items())),
        "*Node",
        *(f"{n},{x:.12f},{y:.12f},{z:.12f}" for n, (x, y, z) in sorted(nodes.items())),
        "*Element, type=C3D10, elset=COVER",
        *(",".join(map(str, row)) for row in elements),
    ]
    mapping = {}
    for name in HOLES:
        wall, sides = wall_nodes(name, nodes, surface, mid)
        ids = sorted(label(n) for n in supports[name])
        check(ids == sorted(wall), f"{name} 节点集与孔壁不符，检查角点和中间节点")
        faces = mesh["faces"][name]
        recorded = sorted((e, s) for face in faces for e, s in face["sides"])
        check(
            recorded == [(e, f"S{s}") for e, s in sides], f"{name} CAD 面与单元侧不符"
        )
        mapping[name] = {
            "node_count": len(ids),
            "side_count": len(sides),
            "cad_faces": [face["tag"] for face in faces],
        }
        lines.append(f"*Nset, nset={name}")
        for i in range(0, len(ids), 12):
            lines.append(",".join(map(str, ids[i : i + 12])))
    lines.extend(
        [
            "*Material, name=EXAMPLE_AL",
            "*Elastic",
            "70000.,0.33",
            "*Density",
            "2.70e-9,",
            "*Solid Section, elset=COVER, material=EXAMPLE_AL",
            "*Step",
            "*Frequency",
            "6,",
            "*Boundary",
            *(f"{name},1,3" for name in HOLES),
            "*Node File",
            "U",
            "*End Step",
            "",
        ]
    )
    return "\n".join(lines).encode("ascii"), {
        "nodes": len(nodes),
        "elements": len(elements),
        "corner_volume_mm3": volume,
        "holes": mapping,
    }
