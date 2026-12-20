"""只读回查公开 R05 两次实跑的 INP、孔壁节点与原始 FRD 六阶位移。"""

import argparse
import json
import math
import os
import re
from hashlib import sha256
from pathlib import Path
from typing import Any

from m0_audit import fixture_for
from m0_modal import baseline, load_review
from m0_modal_input import HOLES, check, topology, wall_nodes
from m0_modal_results import FOUR_HOLES, MODES, digest, read, readback
from m4_pair import DEFAULT, compatible

type Record = dict[str, Any]
type Walls = dict[str, set[int]]
type Modes = dict[int, tuple[float, dict[int, tuple[float, ...]]]]
RELEASED = tuple(h for h in HOLES if h not in FOUR_HOLES)


def _split(deck: bytes, fixed: tuple[str, ...]) -> tuple[bytes, bytes]:
    """只允许公开模板中的一个边界块，保留其前后全部字节。"""
    headers = re.findall(rb"(?im)^[ \t]*\*boundary[^\n]*", deck)
    before, marker, tail = deck.partition(b"*Boundary\n")
    rows, end, after = tail.partition(b"*Node File\n")
    expected = "".join(f"{h},1,3\n" for h in fixed).encode("ascii")
    check(
        headers == [b"*Boundary"] and marker and end and rows == expected,
        "实际 INP 的固定孔、边界数量或平移自由度不符",
    )
    return before, end + after


def compare_decks(eight: bytes, four: bytes) -> Record:
    left = _split(eight, tuple(HOLES))
    right = _split(four, FOUR_HOLES)
    check(left == right, "实际 INP 在边界块以外存在字节差异")
    return {
        "only_boundary_changed": True,
        "removed_rows": [f"{h},1,3" for h in RELEASED],
        "non_boundary_sha256": sha256(b"".join(left)).hexdigest(),
    }


def _nsets(deck: bytes) -> Walls:
    blocks = re.findall(rb"^\*Nset, nset=(\w+)\n([^*]+)", deck, re.MULTILINE)
    check(
        [name.decode("ascii") for name, _ in blocks] == list(HOLES)
        and len(re.findall(rb"(?im)^[ \t]*\*nset", deck)) == len(HOLES),
        "实际 INP 必须保留八个唯一的孔壁 NSET",
    )
    walls: Walls = {}
    seen: set[int] = set()
    for name, data in blocks:
        hole = name.decode("ascii")
        ids = [int(n) for row in data.splitlines() for n in row.split(b",")]
        labels = set(ids)
        check(
            ids and len(labels) == len(ids) and not seen & labels,
            f"{hole} 节点重复或跨孔",
        )
        walls[hole] = labels
        seen.update(labels)
    return walls


def hole_definitions(mesh: Record, walls: Walls) -> Record:
    # 两份实际 INP 的 NSET 已逐字节相同。再从共用网格外表面重建八孔。
    nodes = {n: (x, y, z) for n, x, y, z in mesh["nodes"]}
    surface, edge_mid, _ = topology(nodes, mesh["elements"])
    mids = set(edge_mid.values())
    holes = {}
    for hole, center in HOLES.items():
        ids, sides = wall_nodes(hole, nodes, surface, edge_mid)
        faces = mesh["faces"][hole]
        check(
            ids == walls[hole] and sorted(ids) == sorted(mesh["supports"][hole]),
            f"{hole} 实际 NSET 与孔壁角点或中间节点不符",
        )
        check(
            sorted((e, s) for face in faces for e, s in face["sides"])
            == [(e, f"S{s}") for e, s in sides],
            f"{hole} 实际孔壁与 CAD 面映射不符",
        )
        holes[hole] = {
            "center_xy_mm": [round(v, 12) or 0.0 for v in center],
            "radius_mm": 4,
            "z_mm": [0, 6],
            "cad_faces": [face["tag"] for face in faces],
            "side_count": len(sides),
            "corners": len(ids - mids),
            "midpoints": len(ids & mids),
            "node_count": len(ids),
            "fixed8": True,
            "fixed4": hole in FOUR_HOLES,
        }
    return holes


def mode_peaks(
    modes: Modes, labels: set[int], walls: Walls, fixed: tuple[str, ...]
) -> Record:
    """按 FRD 节点标签读取原始三分量。先检验固定节点严格为零，再归一化。"""
    check(sorted(modes) == MODES, "FRD 必须含完整六阶")
    fixed_peaks: dict[str, list[float]] = {h: [] for h in fixed}
    released: dict[str, list[float]] = {h: [] for h in walls if h not in fixed}
    global_peaks = []
    for mode in MODES:
        _, disp = modes[mode]
        check(disp.keys() == labels, f"第 {mode} 阶 FRD 节点不全或错配")
        norms = {n: math.hypot(*u) for n, u in disp.items() if len(u) == 3}
        check(
            len(norms) == len(labels) and all(map(math.isfinite, norms.values())),
            f"第 {mode} 阶 FRD 三向位移无效",
        )
        peak = max(norms.values())
        check(peak > 0, f"第 {mode} 阶 FRD 全场为零")
        global_peaks.append(peak)
        for hole, ids in walls.items():
            local = max(norms[n] for n in ids)
            if hole in fixed:
                check(local == 0, f"第 {mode} 阶 {hole} 固定孔有非零位移")
                fixed_peaks[hole].append(local)
            else:
                released[hole].append(local / peak)
    count = sum(len(walls[h]) for h in fixed)
    return {
        "fixed_holes": list(fixed),
        "fixed_nodes": count,
        "fixed_dofs": 3 * count,
        "fixed_max_raw_by_mode": fixed_peaks,
        "global_max_raw_by_mode": global_peaks,
        "released_max_relative": released,
    }


def _actual(
    root: Path, record: Record, run: str, sha: str
) -> tuple[bytes, Modes, Record]:
    from vibecae.solvers.calculix.results import _frd_modes

    result = readback(root, record, run)
    check(result["run_id"] == run and result["review_sha256"] == sha, "运行归属不符")
    job = root / "jobs" / result["job_id"]
    directory = f"run/{run}/ccx"
    inp = (job / directory / "model.inp").read_bytes()
    frd = job / directory / "model.frd"
    inp_sha = sha256(inp).hexdigest()
    frd_sha = result["sha256"][f"{directory}/model.frd"]
    check(
        inp_sha
        == result["sha256"][f"{directory}/model.inp"]
        == record["source_sha256"]["R05.inp"]
        and inp == (root / record["submission_path"]).read_bytes(),
        "实际 INP 与复核提交物不符",
    )
    check(digest(frd) == frd_sha, "FRD 摘要不符")
    modes, _ = _frd_modes(frd)
    check(digest(frd) == frd_sha, "回读期间 FRD 已变化")
    return (
        inp,
        modes,
        {
            "run_id": run,
            "review_sha256": sha,
            "solver_version": result["solver_version"],
            "inp_sha256": inp_sha,
            "frd_sha256": frd_sha,
            "frequencies_hz": [float(row["dat_hz"]) for row in result["fields"]],
        },
    )


def compare(
    eight: Path, four: Path, run8: str, run4: str, sha8: str, sha4: str
) -> Record:
    eight, four = Path(os.path.abspath(eight)), Path(os.path.abspath(four))
    sha8, sha4 = sha8.lower(), sha4.lower()
    check(eight != four and run8 != run4 and sha8 != sha4, "需要两次独立运行")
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
    fixture_for(a, "R05")
    fixture_for(b, "R05")
    hashes = a["source_sha256"]
    check(
        hashes["geometry.json"] == b["source_sha256"]["geometry.json"], "几何清单不同"
    )
    inp8, modes8, left = _actual(eight, a, run8, sha8)
    inp4, modes4, right = _actual(four, b, run4, sha4)
    check(left["solver_version"] == right["solver_version"], "求解器版本不符")
    proof = compare_decks(inp8, inp4)
    walls = _nsets(inp8)
    mesh = read(eight / "source/mesh.json")
    labels = {row[0] for row in mesh["nodes"]}
    holes = hole_definitions(mesh, walls)
    left.update(mode_peaks(modes8, labels, walls, tuple(HOLES)))
    right.update(mode_peaks(modes4, labels, walls, FOUR_HOLES))
    for root, sha in ((eight, sha8), (four, sha4)):
        check(digest(root / "review.json") == sha, "复核记录已变")
        for name in ("R05.step", "geometry.json", "mesh.json"):
            check(
                digest(root / "source" / name) == hashes[name], f"对比期间 {name} 已变"
            )
    return {
        "revision": "R05",
        "nodes": len(labels),
        "elements": len(mesh["elements"]),
        "mesh_sha256": hashes["mesh.json"],
        "geometry_sha256": hashes["geometry.json"],
        "step_sha256": hashes["R05.step"],
        "inp_comparison": proof,
        "holes": holes,
        "modes": MODES,
        "eight": left,
        "four": right,
        "normalization": "逐阶取孔壁节点三向位移欧氏范数最大值，除以该阶全模型所有节点的最大范数。",
        "scope": "无量纲振型比值仅供同次运行回归。未跨工况配阶、推断实际位移或作工程归因与采信。",
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--eight", type=Path, required=True)
    parser.add_argument("--four", type=Path, required=True)
    for name in ("run8", "run4", "sha8", "sha4"):
        parser.add_argument(f"--{name}", required=True)
    args = parser.parse_args()
    report = compare(**vars(args))
    print(json.dumps(report, ensure_ascii=False, allow_nan=False, indent=2))


if __name__ == "__main__":
    main()
