"""只读对比两份公开端盖运行，保留各自的原始阶序。"""

from __future__ import annotations

import argparse
import json
import math
import re
from hashlib import sha256
from pathlib import Path
from typing import Any

from m0_geometry import REVISIONS, TOL_MM, TOL_MM3, theoretical_volume
from m0_modal import baseline, load_review, save
from m0_modal_input import HOLES, MATERIAL, UNITS, check, checked_revision, number
from m0_modal_results import digest, read, readback

type Record = dict[str, Any]
DEFAULT = Path(__file__).resolve().parents[1] / "workspace"


def native_pair(geo: Record) -> Record:
    """每份冻结清单都须指向同一对原生件和 STEP，允许报告的生成时间不同。"""
    check(geo.get("solidcraft_verified") is True, "缺少 SolidCraft 原生件回读")
    refs: dict[str, dict[str, str]] = {}
    for revision in ("R04", "R05"):
        row = geo["revisions"][revision]
        native = geo["native_design"]["revisions"][revision]
        refs[revision] = {}
        for key in ("native_sha256", "step_sha256"):
            check(
                re.fullmatch("[0-9a-f]{64}", row[key]) and row[key] == native[key],
                f"{revision} 的 {key} 与原生回读不符",
            )
            refs[revision][key] = row[key]
    for key in ("native_sha256", "step_sha256"):
        check(refs["R04"][key] != refs["R05"][key], f"两版的 {key} 重复")
    return refs


def _design_summary(geo: Record, record: Record) -> Record:
    """从冻结的原生重开记录取值，与同版 STEP 及复核输入交叉检查。"""
    rev = record["revision"]
    width = REVISIONS[rev]
    report = geo["native_design"]
    # 本轮公开件由 m0_solidcraft.mjs 按双空格缩进、UTF-8 和末尾 LF 保存。
    raw = json.dumps(report, ensure_ascii=False, allow_nan=False, indent=2) + "\n"
    check(
        sha256(raw.encode()).hexdigest() == geo["native_report_sha256"]
        and report["build"] == "0.64.0-4eaee762965508a4"
        and record["source"] == geo["source"],
        f"{rev} 原生报告摘要、构建版本或几何来源不符",
    )
    native = report["revisions"][rev]
    step = geo["revisions"][rev]
    body = native["reopened"]
    param = body["parameter"]
    check(
        step["native"] == f"{rev}.native.json"
        and step["step"] == f"{rev}.step"
        and body == native["before"]
        and body["closed"] is True
        and body["units"] == param["unit"] == step["unit"] == "mm"
        and record["units"] == UNITS
        and param["name"] == "ribThickness"
        and param["expression"] == f"{width} mm"
        and param["error"] is None
        and number(param["value"]) == record["rib_mm"] == step["rib_mm"] == width,
        f"{rev} 原生件重开、单位或筋宽参数不符",
    )
    box = body["bbox"]
    check(
        type(body["feature_count"]) is int
        and body["feature_count"] == 13
        and type(body["faces"]) is int
        and body["faces"] == step["faces"] > 0
        and step["solids"] == 1
        and len(box["min"]) == len(box["max"]) == 3
        and len(step["bbox_mm"]) == 6
        and all(
            abs(number(actual) - number(measured)) <= TOL_MM
            and abs(actual - expected) <= TOL_MM
            for actual, measured, expected in zip(
                box["min"] + box["max"],
                step["bbox_mm"],
                (-60, -60, 0, 60, 60, 12),
                strict=True,
            )
        ),
        f"{rev} 原生特征、面数或包围盒不符",
    )
    volume = number(body["volume_mm3"])
    check(
        step["volume_mm3"] == record["volume_mm3"]
        and abs(volume - number(step["volume_mm3"])) <= TOL_MM3
        and abs(volume - theoretical_volume(width)) <= TOL_MM3,
        f"{rev} 原生体积与 STEP 或公开尺寸不符",
    )
    material = geo["material"]
    check(
        material == {"name": "示例铝", **MATERIAL}
        and record["material"] == MATERIAL
        and step["mass_kg"] == record["design_mass_kg"]
        and abs(number(step["mass_kg"]) - volume * material["rho_kg_m3"] / 1e9)
        <= TOL_MM3 * material["rho_kg_m3"] / 1e9,
        f"{rev} 设计质量与原生体积或示例材料不符",
    )
    return {
        "native_sha256": native["native_sha256"],
        "step_sha256": native["step_sha256"],
        "parameter": param["name"],
        "rib_mm": param["value"],
        "faces": body["faces"],
        "feature_count": body["feature_count"],
        "bbox": {"min": box["min"], "max": box["max"]},
        "volume_mm3": volume,
        "units": body["units"],
        "build": report["build"],
    }


def summary(geo: Record, result: Record) -> Record:
    record = result["input"]
    rev = checked_revision(record["revision"])
    mesh = record["mesh"]
    refs = native_pair(geo)
    hashes = record["source_sha256"]
    check(refs[rev]["step_sha256"] == hashes[f"{rev}.step"], "冻结 STEP 来源不符")
    cylinders = geo["revisions"][rev]["cylinders_x_y_radius_mm"]
    check(set(mesh["holes"]) == set(HOLES), "缺少八孔支承")
    for name, center in HOLES.items():
        check(math.dist(cylinders[name], (*center, 4)) <= 1e-5, f"{name} 孔位异常")
    return {
        "revision": rev,
        "run_id": result["run_id"],
        "job_id": result["job_id"],
        "ticket_id": result["ticket_id"],
        "review_sha256": result["review_sha256"],
        "source_sha256": hashes,
        "result_sha256": result["sha256"],
        "native_pair": refs,
        "design": _design_summary(geo, record),
        "rib_mm": record["rib_mm"],
        "volume_mm3": record["volume_mm3"],
        "mesh_volume_mm3": mesh["corner_volume_mm3"],
        "mesh_quality": mesh["quality"],
        "design_mass_kg": record["design_mass_kg"],
        "mesh_mass_kg": 1000 * result["metrics"]["mass"]["value"],
        "nodes": mesh["nodes"],
        "elements": mesh["elements"],
        "holes": mesh["holes"],
        "support_nodes": sum(hole["node_count"] for hole in mesh["holes"].values()),
        "frequencies_hz": [float(row["dat_hz"]) for row in result["fields"]],
        "dat_hz": [row["dat_hz"] for row in result["fields"]],
        "warnings": result["warnings"],
        "condition": {
            "units": record["units"],
            "material": record["material"],
            "material_name": geo["material"]["name"],
            "loads": record["loads"],
            "constraints": record["constraints"],
            "request": record["request"],
            "solver": record["ccx"],
            "solver_version": result["solver_version"],
            "element_type": mesh["element_type"],
            "holes_x_y_radius_mm": {h: [*xy, 4] for h, xy in HOLES.items()},
        },
    }


def compatible(a: Record, b: Record) -> None:
    check((a["revision"], b["revision"]) == ("R04", "R05"), "修订顺序不符")
    check(a["native_pair"] == b["native_pair"], "两次运行没有引用同一对原生件与 STEP")
    check(a["condition"] == b["condition"], "工况、材料、孔位、单位或求解方案不符")


def load_run(root: Path, sha: str, run_id: str, revision: str) -> tuple[Record, Any]:
    import numpy as np
    import pyvista as pv
    from m0_pairing import interpolate, sample_points

    record = load_review(root, sha)
    check(record["revision"] == revision, f"指定复核包并非 {revision}")
    result = readback(root, record, run_id)
    geo = root / "source/geometry.json"
    data = summary(read(geo), result)
    check(digest(geo) == data["source_sha256"]["geometry.json"], "几何清单变化")
    (name,) = [k for k in result["sha256"] if k.endswith(".vtu")]
    check(re.fullmatch(r"results/[0-9a-f]{24}\.vtu", name), "场文件引用无效")
    path = root / "jobs" / result["job_id"] / name
    grid = pv.read(path)
    check(digest(path) == result["sha256"][name], "回读后场文件发生变化")
    fields = np.stack(
        [grid.point_data[row["field"]] for row in result["fields"]], axis=-1
    )
    sampled = interpolate(
        sample_points(), grid.points, grid.cell_connectivity.reshape(-1, 10), fields
    )
    return data, sampled.reshape(-1, 6)


def compare(
    r04: Path, sha04: str, run04: str, r05: Path, sha05: str, run05: str
) -> Record:
    from m0_pairing import MIN_MARGIN, MIN_SCORE, pairing

    check(r04 != r05, "须指定两个独立复核目录")
    check(
        not any(root.is_relative_to(DEFAULT) for root in (r04, r05)), "禁止读取默认工程"
    )
    baseline()
    a, u = load_run(r04, sha04, run04, "R04")
    b, v = load_run(r05, sha05, run05, "R05")
    compatible(a, b)
    return {
        "scope": "公开联调件。复核由测试模拟，无工程师签署、独立工程参照或产品判定。CAD 质量待发布。",
        "r04": a,
        "r05": b,
        "sampling": {
            "z_mm": 0,
            "spacing_mm": 2,
            "points": len(u) // 3,
            "method": "C3D10 底面二次插值",
        },
        "matching": {
            "min_score": MIN_SCORE,
            "min_margin": MIN_MARGIN,
            "near_gap": 0.005,
        },
        **pairing(a["frequencies_hz"], b["frequencies_hz"], u, v),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("04", "05"):
        parser.add_argument("--r" + key, required=True, type=Path)
        parser.add_argument("--sha" + key, required=True)
        parser.add_argument("--run" + key, required=True)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    try:
        r04, r05 = args.r04.resolve(strict=True), args.r05.resolve(strict=True)
        out = args.out.resolve()
        check(not args.out.is_symlink() and not out.exists(), "仅允许新输出文件")
        check(
            not any(out.is_relative_to(p) for p in (DEFAULT, r04, r05)),
            "禁止写入复核包或默认工程",
        )
        report = compare(r04, args.sha04, args.run04, r05, args.sha05, args.run05)
        save(out, report)
        print(
            json.dumps(
                {"out": str(out), "groups": report["groups"]}, ensure_ascii=False
            )
        )
    except (
        OSError,
        ValueError,
        KeyError,
        TypeError,
        IndexError,
        ArithmeticError,
        RuntimeError,
        ImportError,
    ) as exc:
        parser.exit(1, f"对比未完成，{type(exc).__name__} {exc}\n")


if __name__ == "__main__":
    main()
