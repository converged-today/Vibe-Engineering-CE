"""只读比较同一 R05 网格的八孔与四孔运行。频差为四孔减八孔。

按节点标签对齐所有 C3D10 节点的三向位移，含中间节点和固定零分量。
采用等权位移 MAC，不做质量加权或跨网格插值。沿用 M0 的双向配对和
近频簇保护，簇内或未配对的单阶不报频差。两工况独立保留各自证据。
"""

import argparse
import json
import os
import re
from hashlib import sha256
from pathlib import Path
from typing import Any

from m0_modal import baseline, load_review
from m0_modal_input import HOLES, check
from m0_modal_results import FOUR_HOLES, MODES, digest, read, readback

type Record = dict[str, Any]
DEFAULT = Path(__file__).resolve().parents[1] / "workspace"


def compatible(eight: Record, four: Record) -> None:
    check(eight["revision"] == four["revision"] == "R05", "只接受同一 R05 的运行")
    check(
        "condition" not in eight and four.get("condition") == "four",
        "八孔和四孔工况不符",
    )
    a, b = eight["source_sha256"], four["source_sha256"]
    for name in ("R05.step", "mesh.json"):
        check(a[name] == b[name], f"两次运行的 {name} 不一致")
    check(a["R05.inp"] != b["R05.inp"], "四孔不能借用八孔输入")
    for key in ("material", "units", "loads", "request", "ccx"):
        check(eight[key] == four[key], f"两工况的 {key} 不一致")
    left, right = eight["mesh"], four["mesh"]
    check(
        left["element_type"] == right["element_type"] == "C3D10"
        and left["nodes"] == right["nodes"] > 0
        and left["elements"] == right["elements"] > 0,
        "两工况的实体网格不一致",
    )
    check(
        set(left["holes"]) == set(HOLES)
        and right["holes"] == {name: left["holes"][name] for name in FOUR_HOLES},
        "固定孔位或孔壁节点不符",
    )


def _check_deck(root: Path, record: Record, holes: tuple[str, ...]) -> None:
    # load_review 和 readback 已将重建的 INP 与实际运行的 model.inp 逐字节核对。
    deck = (root / "source/R05.inp").read_bytes()
    check(
        sha256(deck).hexdigest() == record["source_sha256"]["R05.inp"], "冻结 INP 变化"
    )
    rows = deck.decode("ascii").upper().splitlines()
    blocks = [i for i, row in enumerate(rows) if row.startswith("*BOUNDARY")]
    check(
        len(blocks) == 1
        and rows[blocks[0] :]
        == [
            "*BOUNDARY",
            *(f"{name},1,3" for name in holes),
            "*NODE FILE",
            "U",
            "*END STEP",
        ],
        "实际固定孔、平移自由度或振型请求不符",
    )


def aligned(grid: Any, labels: list[int]) -> Any:
    """从各自 VTU 的存储顺序映射到相同节点次序，保留原始位移精度。"""
    import numpy as np

    ids = np.asarray(grid.point_data["node_label"])
    check(ids.ndim == 1 and ids.dtype.kind in "iu", "VTU 节点编号格式错误")
    order = np.argsort(ids)
    check(np.array_equal(ids[order], labels), "VTU 全节点编号不符")
    modes = np.stack([grid.point_data[f"MODE_{i}"] for i in MODES], axis=-1)
    check(modes.shape == (len(labels), 3, 6), "需要全节点三向六阶位移")
    vectors = modes[order].reshape(-1, 6)
    check(
        np.isfinite(vectors).all() and np.all(np.linalg.norm(vectors, axis=0) > 0),
        "振型含非有限值或零向量",
    )
    return vectors


def _fields(root: Path, result: Record, labels: list[int]) -> Any:
    import pyvista as pv

    (name,) = [key for key in result["sha256"] if key.endswith(".vtu")]
    check(re.fullmatch(r"results/[0-9a-f]{24}\.vtu", name), "场文件路径异常")
    path = root / "jobs" / result["job_id"] / name
    check(digest(path) == result["sha256"][name], "VTU 摘要不符")
    fields = aligned(pv.read(path), labels)
    check(digest(path) == result["sha256"][name], "读取期间 VTU 变化")
    return fields


def pair_fields(hz8: list[float], hz4: list[float], v8: Any, v4: Any) -> Record:
    from m0_pairing import MIN_MARGIN, MIN_SCORE, pairing

    # 复用原算法，左右两列对应同一修订的两种支承，不能标成 R04/R05。
    result = pairing(hz8, hz4, v8, v4)
    for row in result["pairs"]:
        row["mode8"] = row.pop("mode04")
        row["mode4"] = row.pop("mode05")
    for group in result["groups"]:
        group["modes8"] = group.pop("modes04")
        group["modes4"] = group.pop("modes05")
    result["groups4"] = result.pop("groups05")
    result["matching"] = {
        "min_score": MIN_SCORE,
        "min_margin": MIN_MARGIN,
        "near_gap": 0.005,
    }
    return result


def compare(
    eight: Path, four: Path, run8: str, run4: str, sha8: str, sha4: str
) -> Record:
    eight, four = Path(os.path.abspath(eight)), Path(os.path.abspath(four))
    sha8, sha4 = sha8.lower(), sha4.lower()
    check(eight != four and run8 != run4 and sha8 != sha4, "需要两次独立运行的复核包")
    for root, run, sha in ((eight, run8, sha8), (four, run4, sha4)):
        check(
            root.resolve(strict=True) == root and not root.is_relative_to(DEFAULT),
            "禁止读取重定向目录或默认工程",
        )
        check(re.fullmatch(r"R[A-Za-z0-9_-]+", run), "运行号无效")
        check(re.fullmatch(r"[0-9a-f]{64}", sha), "复核摘要无效")
    baseline()
    a, b = load_review(eight, sha8), load_review(four, sha4)
    compatible(a, b)
    _check_deck(eight, a, tuple(HOLES))
    _check_deck(four, b, FOUR_HOLES)
    mesh = read(eight / "source/mesh.json")
    labels = sorted(row[0] for row in mesh["nodes"])
    check(
        len(labels) == len(set(labels)) == a["mesh"]["nodes"]
        and set(mesh["supports"]) == set(HOLES),
        "源网格缺少节点或未保留全部八个孔壁集合",
    )
    left, right = readback(eight, a, run8), readback(four, b, run4)
    check(left["solver_version"] == right["solver_version"], "求解器版本不符")
    hz8 = [float(row["dat_hz"]) for row in left["fields"]]
    hz4 = [float(row["dat_hz"]) for row in right["fields"]]
    report = pair_fields(
        hz8, hz4, _fields(eight, left, labels), _fields(four, right, labels)
    )
    for root, result, run, sha in (
        (eight, left, run8, sha8),
        (four, right, run4, sha4),
    ):
        check(
            result["run_id"] == run
            and digest(root / "review.json") == result["review_sha256"] == sha,
            "运行或复核摘要不匹配",
        )
        for name in ("mesh.json", "R05.step"):
            check(
                digest(root / "source" / name) == a["source_sha256"][name],
                f"对比期间 {name} 变化",
            )
    return {
        "revision": "R05",
        "run8": run8,
        "run4": run4,
        "sha8": sha8,
        "sha4": sha4,
        "nodes": len(labels),
        "step_sha256": a["source_sha256"]["R05.step"],
        "mesh_sha256": a["source_sha256"]["mesh.json"],
        "supports8": list(HOLES),
        "supports4": list(FOUR_HOLES),
        "frequencies8_hz": hz8,
        "frequencies4_hz": hz4,
        "scope": "全节点三向等权位移 MAC，行八孔、列四孔。频差为四孔减八孔，近频簇仅比较子空间。未作工程验收或采信。",
        **report,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--eight", required=True, type=Path)
    parser.add_argument("--four", required=True, type=Path)
    for key in ("run8", "run4", "sha8", "sha4"):
        parser.add_argument("--" + key, required=True)
    args = parser.parse_args()
    try:
        report = compare(
            args.eight, args.four, args.run8, args.run4, args.sha8, args.sha4
        )
        print(
            json.dumps(
                report, ensure_ascii=False, allow_nan=False, separators=(",", ":")
            )
        )
    except (
        ValueError,
        OSError,
        KeyError,
        TypeError,
        IndexError,
        ArithmeticError,
        RuntimeError,
        ImportError,
    ) as exc:
        parser.exit(1, f"八孔与四孔振型核对失败，{exc}\n")


if __name__ == "__main__":
    main()
