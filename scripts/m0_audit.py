"""只读核对公开 R04、R05 样件的六项技术条件，不生成签署。"""

import argparse
import json
import math
from hashlib import sha256
from pathlib import Path
from typing import Any, NamedTuple

from m0_modal import baseline, load_review
from m0_modal_input import check
from m0_modal_results import digest, read


class Fixture(NamedTuple):
    rib_mm: int
    step: str
    mesh: str
    physical: str


# 同一修订的三份摘要必须成套匹配，不能分别从两个版本中选择。
FIXTURES = {
    "R04": Fixture(
        4,
        "fee62ccb2a84cd143eaf54515682b0da2bac02edb36b434b6445f312a194ebe9",
        "78ae717e581896f4614862a4b8dc3b2c823443db0b56ef34c85778dd22a69536",
        "f219a90830867467c6a5bbf73f978ded51926800171d1befb34c26fb4a0b6369",
    ),
    "R05": Fixture(
        5,
        "14d1fcdc13a462ad19a24eb3f6b04b3d4e6d9ec35d4b7384a25868ffb5072804",
        "6033627a3847bff4fd7069c134248a62a650515483a950e1cc1a0ba002349563",
        "a7c2f96eb676bd0e16a0a25349118f7f789524d98d1361c497632db75e24dda2",
    ),
}


def fixture_for(review: dict[str, Any], revision: str | None) -> Fixture:
    name = review["revision"]
    check(name in FIXTURES, "非公开端盖修订")
    check(revision is None or revision == name, "复核包与指定修订不符")
    fixture = FIXTURES[name]
    hashes = review["source_sha256"]
    check(
        review["rib_mm"] == fixture.rib_mm
        and set(hashes) == {f"{name}.step", f"{name}.inp", "geometry.json", "mesh.json"}
        and hashes[f"{name}.step"] == fixture.step
        and hashes["mesh.json"] == fixture.mesh,
        f"{name} 筋厚、公开端盖或网格与基准不符",
    )
    check(
        review["target"]["submission"]["files"] == {"model.inp": hashes[f"{name}.inp"]},
        "提交文件与本版 INP 不符",
    )
    return fixture


def physical_digest(deck: bytes, geometry_sha: str) -> str:
    # 重放时几何清单含生成时间。load_review 仍逐字节核验完整 INP 和清单。
    lines = deck.splitlines()
    comment = b"** geometry.json " + geometry_sha.encode("ascii")
    check(lines.count(comment) == 1, "几何来源摘要不符")
    return sha256(b"\n".join(line for line in lines if line != comment)).hexdigest()


def audit(root: Path, expected: str, *, revision: str | None = None) -> dict[str, Any]:
    baseline()
    review = load_review(root, expected)
    fixture = fixture_for(review, revision)
    hashes = review["source_sha256"]
    submission = review["target"]["submission"]
    check(
        digest(Path(submission["executable"])) == submission["executable_sha256"],
        "求解器已变",
    )
    content = physical_digest(
        (root / review["submission_path"]).read_bytes(), hashes["geometry.json"]
    )
    check(content == fixture.physical, "与冻结公开样件的有效输入不符")
    geo = read(root / "source/geometry.json")
    check(geo["solidcraft_verified"] is True, "缺少原生重开记录")
    cells = read(root / "source/mesh.json")
    nodes = {n: (x, y, z) for n, x, y, z in cells["nodes"]}
    supports = cells["supports"]
    corners = {n for row in cells["elements"] for n in row[1:5]}
    # 按圆周与轴向高度独立定位角点，再从二次单元边补全固定区。
    counts = {}
    for i in range(8):
        angle = i * math.pi / 4
        cx, cy = 50 * math.sin(angle), 50 * math.cos(angle)
        name = f"H{i + 1:02}"
        wall = {
            n
            for n in corners
            if -1e-6 <= nodes[n][2] <= 6 + 1e-6
            and abs(math.hypot(nodes[n][0] - cx, nodes[n][1] - cy) - 4) < 1e-6
        }
        mid = set()
        for _, a, b, c, d, ab, bc, ca, ad, bd, cd in cells["elements"]:
            for n, m, j in (
                (a, b, ab),
                (b, c, bc),
                (c, a, ca),
                (a, d, ad),
                (b, d, bd),
                (c, d, cd),
            ):
                if n in wall and m in wall:
                    mid.add(j)
        check(wall | mid == set(supports[name]), f"{name} 孔壁节点不符")
        counts[name] = {"corners": len(wall), "midpoints": len(mid)}
    vol = 19968 * math.pi + fixture.rib_mm * 1056
    quality = cells["quality"]
    check(abs(review["design_mass_kg"] - vol * 2700 / 1e9) < 1e-10, "设计质量不符")
    check(quality["minSICN"] > 0 and quality["minDetJac"] > 0, "网格质量异常")
    return {
        "scope": "公开端盖六项技术核验，不代表人工签署或独立工程参照",
        "review_sha256": expected,
        "source_sha256": hashes,
        "physical_digest": content,
        "units": review["units"],
        "materials": review["material"],
        "loads": review["loads"],
        "constraints": counts,
        "mesh_quality": quality,
        "mesh_volume_delta_percent": 100 * (quality["mesh_volume_mm3"] / vol - 1),
        "conversion": {"submitted": submission["files"], "request": review["request"]},
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--review", type=Path, required=True)
    parser.add_argument("--sha256", required=True)
    parser.add_argument("--revision", choices=FIXTURES, help="额外限定要复核的修订")
    args = parser.parse_args()
    print(
        json.dumps(
            audit(
                args.review.resolve(strict=True), args.sha256, revision=args.revision
            ),
            ensure_ascii=False,
            indent=2,
        )
    )
