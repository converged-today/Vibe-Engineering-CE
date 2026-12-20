"""只读核对 M0 两版 SolidCraft 导出件、网格及五类选面试验。"""

import argparse
import json
import math
import sys
from hashlib import sha256
from pathlib import Path
from typing import Any

if __name__ == "__main__":
    sys.dont_write_bytecode = True

from m0_geometry import REVISIONS, TOL_MM, axis, check_step_unit, theoretical_volume
from m0_modal_input import (
    EDGES,
    HOLES,
    Nodes,
    check,
    label,
    number,
    topology,
    wall_nodes,
)
from m0_native_check import verify_files

type Record = dict[str, Any]
CASES = (
    "nominal",
    "same-name",
    "split-h01",
    "symmetric",
    "missing-h04",
    "split-missing-h04",
)
MIRRORS = {"H02": "H08", "H03": "H07", "H04": "H06"}
MIRRORS.update({b: a for a, b in MIRRORS.items()})


def check_native(folder: Path) -> Record:
    raw = (folder / "native.json").read_bytes()
    meta = json.loads(raw)
    geometry: Record = json.loads((folder / "geometry.json").read_bytes())
    check(
        geometry["solidcraft_verified"] is True
        and geometry["native_design"] == meta
        and geometry["native_report_sha256"] == sha256(raw).hexdigest()
        and set(meta["revisions"]) == set(geometry["revisions"]) == set(REVISIONS),
        "原生报告与几何回读清单不一致",
    )
    for name, width in REVISIONS.items():
        native = meta["revisions"][name]
        rev = geometry["revisions"][name]
        verify_files(folder, name, width, native)
        step = (folder / f"{name}.step").read_bytes()
        check(
            rev["native"] == f"{name}.native.json"
            and rev["step"] == f"{name}.step"
            and rev["native_sha256"] == native["native_sha256"]
            and rev["step_sha256"] == native["step_sha256"] == sha256(step).hexdigest()
            and rev["unit"] == check_step_unit(step) == "mm"
            and rev["solids"] == 1
            and rev["rib_mm"] == width,
            f"{name} 原生件、STEP 或回读修订不一致",
        )
        for volume in (rev["volume_mm3"], native["reopened"]["volume_mm3"]):
            check(
                abs(number(volume) - theoretical_volume(width)) <= 1e-5,
                f"{name} 体积不符",
            )
        for hole, center in HOLES.items():
            check(
                math.dist(rev["cylinders_x_y_radius_mm"][hole], (*center, 4)) <= TOL_MM,
                f"{name} {hole} STEP 回读孔位不符",
            )
    return geometry


def check_faces(report: Record, case: str) -> None:
    """以安装位置和轴向分段核对覆盖，镜像候选必须保留两个真实位置。"""
    missing = ["H04"] if case.endswith("missing-h04") else []
    ambiguous = sorted(MIRRORS) if case == "symmetric" else []
    expected = "缺失" if missing else "待确认" if ambiguous else "已生成"
    coverage = f"{8 - len(missing) - len(ambiguous)}/8"
    check(
        report["status"] == expected
        and report["coverage"] == coverage
        and report["missing"] == missing
        and sorted(report["ambiguous"]) == ambiguous,
        f"预期{expected} {coverage}，缺少 {missing}，歧义 {ambiguous}",
    )
    blocked = expected != "已生成"
    if blocked:
        check(
            not {"supports", "elements", "nodes"} & report.keys(),
            "存在缺失或歧义却输出了网格",
        )
    groups = report["faces"]
    check(set(groups) == set(HOLES), "CAD 孔位清单不完整")
    tags: dict[tuple[str, int, int], int] = {}
    for hole in HOLES:
        expected_faces = [(hole, 0, 6)]
        if hole in missing:
            expected_faces = []
        elif hole in ambiguous:
            expected_faces.append((MIRRORS[hole], 0, 6))
        elif case.startswith("split-") and hole == "H01":
            expected_faces = [(hole, 0, 3), (hole, 3, 6)]
        group = groups[hole]
        check(len(group) == len(expected_faces), f"{hole} 面片数不符")
        for position, low, high in expected_faces:
            matches = [
                face
                for face in group
                if math.dist(face["axis_xy_mm"], HOLES[position]) <= TOL_MM
                and math.dist(face["z_mm"], (low, high)) <= TOL_MM
            ]
            check(
                len(matches) == 1, f"{hole} 缺少 {position} 在 {low}–{high} mm 的孔壁"
            )
            face = matches[0]
            tag = label(face["tag"])
            check(
                tags.setdefault((position, low, high), tag) == tag,
                f"{hole} 镜像候选不一致",
            )
            check(
                abs(number(face["area_mm2"]) - math.tau * 4 * (high - low)) < 1e-5,
                f"{hole} 面积不符",
            )
            if case == "same-name":
                check(face["name"] == "Mount", f"{hole} 未使用同名面")
            if blocked:
                check("sides" not in face, f"{hole} 未确认却绑定单元侧")
    check(len(set(tags.values())) == len(tags), "不同安装区域使用了同一 CAD 面")


def check_supports(report: Record, nodes: Nodes) -> tuple[int, int, float]:
    """从实际 C3D10 外表面反推孔壁，再与导出面、节点集逐孔双向比较。"""
    surface, mids, volume = topology(nodes, report["elements"])
    side_corners = {owner: face for face, owner in surface.items()}
    check(set(report["supports"]) == set(HOLES), "支承必须恰含 H01–H08")
    assigned: set[int] = set()
    for hole in HOLES:
        wall, sides = wall_nodes(hole, nodes, surface, mids)
        recorded: list[tuple[int, int]] = []
        for face in report["faces"][hole]:
            low, high = face["z_mm"]
            check(face["sides"], f"{hole} 孔壁缺少单元侧")
            for eid, side in face["sides"]:
                check(side in ("S1", "S2", "S3", "S4"), f"{hole} 单元侧编号无效")
                key = (label(eid), int(side[1]))
                check(
                    key in side_corners
                    and all(
                        low - TOL_MM <= nodes[n][2] <= high + TOL_MM
                        for n in side_corners[key]
                    ),
                    f"{hole} 单元侧与孔壁范围不符",
                )
                recorded.append(key)
        check(sorted(recorded) == sides, f"{hole} 单元侧与实际孔壁不符")
        ids = sorted(label(n) for n in report["supports"][hole])
        check(
            ids == sorted(wall) and not assigned.intersection(wall),
            f"{hole} 支承角点或中间节点不符",
        )
        assigned.update(wall)
    return len(assigned), len(assigned.intersection(mids.values())), volume


def check_mesh(report: Record, width: int) -> Record:
    check(
        report["element_type"] == "C3D10"
        and report["second_order_linear"] is True
        and report["midside_edges"] == [[i + 1, j + 1] for i, j in EDGES]
        and report["fixed_dofs"] == [1, 2, 3],
        "要求直边 C3D10 和三个平移约束",
    )
    nodes: Nodes = {}
    for n, x, y, z in report["nodes"]:
        check(label(n) not in nodes, f"重复节点 {n}")
        nodes[n] = number(x), number(y), number(z)
    count, mids, volume = check_supports(report, nodes)
    quality = report["quality"]
    check(
        number(quality["minSICN"]) > 0
        and number(quality["minDetJac"]) > 0
        and math.isclose(number(quality["mesh_volume_mm3"]), volume, rel_tol=1e-6)
        and abs(volume / report["cad_volume_mm3"] - 1) < 0.05,
        "体积或网格质量记录异常",
    )
    # 两版安装孔位置相同，单凭孔位无法发现其他版本的实体网格混入。
    top = [(x, y) for x, y, z in nodes.values() if abs(z - 12) < TOL_MM]
    for i in range(8):
        x, y = axis(i, rib=True)
        for r in (18, 40):
            for t in (-width / 2, width / 2):
                corner = (r * x + t * y, r * y - t * x)
                check(
                    any(math.dist(corner, p) < TOL_MM for p in top),
                    f"网格未覆盖 {width} mm 筋顶角点",
                )
    return {
        "nodes": len(nodes),
        "elements": len(report["elements"]),
        "support_nodes": count,
        "midside_nodes": mids,
    }


def verify(native: Path, mesh: Path) -> Record:
    workspace = (Path(__file__).resolve().parents[1] / "workspace").resolve()
    for folder in (native, mesh):
        check(
            not folder.resolve().is_relative_to(workspace),
            "请使用默认工作区外的隔离样件",
        )
    geometry = check_native(native)
    results: Record = {}
    for name, width in REVISIONS.items():
        rev = geometry["revisions"][name]
        cases: Record = {}
        summary = {"step_sha256": rev["step_sha256"], "cases": cases}
        for case in CASES:
            path = (
                mesh
                / name
                / case
                / ("mesh.json" if case == "nominal" else "check.json")
            )
            try:
                raw = path.read_bytes()
                report = json.loads(raw)
                check(
                    report["case"] == case
                    and report["step_sha256"] == rev["step_sha256"],
                    "试验类型或 STEP 摘要不符",
                )
                check(
                    report["units"] == "mm"
                    and report["gmsh_version"] == geometry["gmsh"],
                    "单位或 Gmsh 版本不符",
                )
                # 实缺孔用实体填满 H04，拆面缺孔只移除该孔的面映射。
                volume = rev["volume_mm3"] + (
                    math.pi * 4**2 * 6 if case == "missing-h04" else 0
                )
                check(
                    abs(number(report["cad_volume_mm3"]) - volume) <= 1e-5,
                    "试验几何体积不符",
                )
                check_faces(report, case)
                if report["status"] == "已生成":
                    counts = check_mesh(report, width)
                    if case == "nominal":
                        summary.update(mesh_sha256=sha256(raw).hexdigest(), **counts)
                cases[case] = f"{report['coverage']} {report['status']}"
            except (ValueError, KeyError, IndexError, TypeError, OverflowError) as exc:
                raise ValueError(f"{name}/{case} 核对失败，{exc}") from exc
        results[name] = summary
    return {"ok": True, "revisions": results}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--native", type=Path, required=True)
    parser.add_argument("--mesh", type=Path, required=True)
    args = parser.parse_args()
    try:
        result = verify(args.native, args.mesh)
    except (OSError, ValueError, KeyError, IndexError, TypeError, OverflowError) as exc:
        result = {"ok": False, "error": str(exc)}
    payload = json.dumps(result, ensure_ascii=False, allow_nan=False)
    sys.stdout.buffer.write((payload + "\n").encode("utf-8"))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
