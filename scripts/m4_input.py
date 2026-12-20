"""公开端盖四孔固定模板。沿用完整网格，独立核对冻结输入，不签署或求解。"""

import argparse
import json
import math
from hashlib import sha256
from pathlib import Path
from typing import Any

from m0_modal_input import HOLES, check
from m0_modal_results import FOUR_HOLES, digest

type Record = dict[str, Any]

CONSTRAINTS = "H01、H03、H05、H07 整孔壁，含中间节点，固定平移 1–3"

# 分别从已核对的 R04、R05 公开 INP 独立去掉偶数孔的四条边界。
# 只剔除每次导出的 geometry.json 摘要注释，完整文件仍逐个核对。
PHYSICAL = {
    "R04": "11abacd8d2da201a56ca809f0edd9bd6996d89c4b94f1bcce78b89fcc8c50a10",
    "R05": "7e2ae074b10d22dae34d2b06690639193b340dea2f5b5827e5d066f8491eda87",
}


def build_four(files: dict[str, bytes], revision: str) -> tuple[bytes, Record]:
    """先按八孔模板核对全部安装区域、网格拓扑和实体，再只改有效支承。"""
    from m0_modal import inputs

    original, summary = inputs(files, revision)
    before = "".join(f"{name},1,3\n" for name in HOLES).encode("ascii")
    after = "".join(f"{name},1,3\n" for name in FOUR_HOLES).encode("ascii")
    prefix, marker, tail = original.partition(b"*Boundary\n")
    check(
        marker
        and original.upper().count(b"*BOUNDARY") == 1
        and tail == before + b"*Node File\nU\n*End Step\n",
        "八孔模板边界或输出请求异常",
    )
    deck = prefix + marker + after + tail[len(before) :]
    holes = summary["mesh"]["holes"]
    check(set(holes) == set(HOLES), "四孔工况仍需完整八孔网格")
    summary["condition"] = "four"
    summary["constraints"] = CONSTRAINTS
    summary["mesh"]["holes"] = {name: holes[name] for name in FOUR_HOLES}
    summary["source_sha256"][f"{revision}.inp"] = sha256(deck).hexdigest()
    return deck, summary


def _frozen(path: Path, expected: str) -> Record:
    raw = path.read_bytes()
    check(sha256(raw).hexdigest() == expected, f"核验期间 {path.name} 已变化")
    data = json.loads(raw)
    if not isinstance(data, dict):
        raise TypeError(f"{path.name} 格式不符")
    return data


def _precheck_model(root: Path, record: Record) -> Record:
    """从写入工作版本时的独立日志核对预检结果及转换前后的摘要。"""
    pre = _frozen(root / "precheck.json", record["precheck_sha256"])
    target = record["target"]
    sub = target["submission"]
    log = root / "jobs" / target["job_id"] / "log.jsonl"
    events = (json.loads(line) for line in log.read_bytes().splitlines())
    matches = [
        event["details"]
        for event in events
        if event["tool"] == "precheck"
        and event["details"].get("entry") == target["version"]
    ]
    check(len(matches) == 1, "缺少唯一对应的预检日志")
    details = matches[0]
    outcome = details["precheck"]
    check(
        details["outcome"] == "passed"
        and outcome["solver"] == sub["solver"] == "calculix"
        and outcome["unsupported"] is False
        and outcome["errors"] == []
        and details["units"] == record["units"]
        and details["input_file_hashes"] == details["file_hashes"] == sub["sources"]
        and details["submission_sha256"] == sub["files"]["model.inp"]
        and all(details[key] == value for key, value in pre.items()),
        "预检日志与四孔输入或提交物不符",
    )
    model: Record = pre["conversion"]["scopes"]["MODEL"]
    return model


def _boundaries(deck: bytes) -> None:
    """预检转换清单只列集合，另从实际提交物读取边界和自由度。"""
    lines = deck.decode("ascii").upper().splitlines()
    blocks = [i for i, line in enumerate(lines) if line.strip().startswith("*BOUNDARY")]
    check(len(blocks) == 1 and lines[blocks[0]] == "*BOUNDARY", "边界块异常")
    start = blocks[0] + 1
    expected = ["H01,1,3", "H03,1,3", "H05,1,3", "H07,1,3"]
    check(
        lines[start:] == [*expected, "*NODE FILE", "U", "*END STEP"],
        "实际四孔约束、自由度或振型输出不符",
    )


def _constraints(mesh: Record, model: Record, holes: Record) -> Record:
    """按四个实际安装中心定位角点，再按 C3D10 边序独立补齐直边中点。"""
    centers = {"H01": (0, 50), "H03": (50, 0), "H05": (0, -50), "H07": (-50, 0)}
    check(set(holes) == set(centers), "复核包的有效支承与四孔工况不符")
    sets = model["nsets"]
    check(set(sets) == set(mesh["supports"]) == set(HOLES), "八个命名集不全")
    for name, group in sets.items():
        check(
            group["size"] == len(group["members"])
            and sorted(group["members"]) == sorted(mesh["supports"][name]),
            f"{name} 预检节点集不符",
        )
    nodes = {n: (x, y, z) for n, x, y, z in mesh["nodes"]}
    elements = mesh["elements"]
    corners = {n for row in elements for n in row[1:5]}
    fixed: set[int] = set()
    counts = {}
    for name, (cx, cy) in centers.items():
        wall = {
            n
            for n in corners
            if -1e-6 <= nodes[n][2] <= 6 + 1e-6
            and abs(math.hypot(nodes[n][0] - cx, nodes[n][1] - cy) - 4) < 1e-6
        }
        mid = set()
        for _, a, b, c, d, ab, bc, ca, ad, bd, cd in elements:
            for u, v, m in (
                (a, b, ab),
                (b, c, bc),
                (c, a, ca),
                (a, d, ad),
                (b, d, bd),
                (c, d, cd),
            ):
                if u in wall and v in wall:
                    midpoint = tuple(
                        (x + y) / 2 for x, y in zip(nodes[u], nodes[v], strict=True)
                    )
                    check(
                        math.dist(nodes[m], midpoint) < 1e-5, f"{name} 中间节点位置错误"
                    )
                    mid.add(m)
        members = wall | mid
        check(
            wall
            and mid
            and not mid & corners
            and not members & fixed
            and sorted(members) == sorted(sets[name]["members"])
            and len(members) == holes[name]["node_count"],
            f"{name} 孔壁角点和中间节点与有效支承不符",
        )
        fixed.update(members)
        counts[name] = {"corners": len(wall), "midpoints": len(mid)}
    return counts


def audit_four(review: Path, sha: str) -> Record:
    """只读核对指定复核包、执行程序、预检转换和准备提交的实际 INP。"""
    from m0_audit import fixture_for, physical_digest
    from m0_compare import _design_summary
    from m0_modal import baseline, load_review
    from m3_native_check import NATIVE

    baseline()
    root = review.resolve(strict=True)
    record = load_review(root, sha)
    check(record.get("condition") == "four", "复核包不是四孔工况")
    fixture = fixture_for(record, None)
    revision = record["revision"]
    hashes = record["source_sha256"]
    submission = record["target"]["submission"]
    check(
        digest(Path(submission["executable"])) == submission["executable_sha256"],
        "求解器已变",
    )
    deck = (root / record["submission_path"]).read_bytes()
    check(
        sha256(deck).hexdigest() == hashes[f"{revision}.inp"],
        "四孔提交物与冻结输入摘要不符",
    )
    _boundaries(deck)
    physical = physical_digest(deck, hashes["geometry.json"])
    check(physical == PHYSICAL[revision], "与公开四孔有效输入不符")
    geo = _frozen(root / "source/geometry.json", hashes["geometry.json"])
    check(geo["solidcraft_verified"] is True, "缺少 SolidCraft 原生重开记录")
    design = _design_summary(geo, record)
    check(
        design["native_sha256"] == NATIVE[revision]
        and design["step_sha256"] == fixture.step,
        "原生件或 STEP 与公开端盖不符",
    )
    mesh = _frozen(root / "source/mesh.json", hashes["mesh.json"])
    model = _precheck_model(root, record)
    counts = _constraints(mesh, model, record["mesh"]["holes"])
    volume = 19968 * math.pi + 1056 * fixture.rib_mm
    quality = mesh["quality"]
    check(abs(record["design_mass_kg"] - volume * 2700 / 1e9) < 1e-10, "设计质量不符")
    check(quality["minSICN"] > 0 and quality["minDetJac"] > 0, "网格质量异常")
    return {
        "scope": "公开端盖四孔固定技术核验，不代表人工签署或独立工程参照",
        "condition": "four",
        "revision": revision,
        "review_sha256": sha.lower(),
        "source_sha256": hashes,
        "physical_digest": physical,
        "units": record["units"],
        "materials": record["material"],
        "loads": record["loads"],
        "constraints": counts,
        "mesh_quality": quality,
        "mesh_volume_delta_percent": 100 * (quality["mesh_volume_mm3"] / volume - 1),
        "conversion": {"submitted": submission["files"], "request": record["request"]},
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--review", type=Path, required=True)
    parser.add_argument("--sha256", required=True)
    args = parser.parse_args()
    try:
        report = audit_four(args.review, args.sha256)
        print(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False))
    except (OSError, ValueError, TypeError, KeyError, ImportError) as error:
        parser.error(f"四孔技术核验失败，{error}")
