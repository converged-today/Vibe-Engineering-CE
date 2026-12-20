"""在独立 Gmsh 进程中生成公开端盖的毫米制 STEP 显示面，不产生求解输入。"""

import argparse
import importlib
import json
import math
from collections import Counter
from contextlib import chdir
from hashlib import sha256
from itertools import batched
from pathlib import Path
from tempfile import TemporaryDirectory
from types import ModuleType
from typing import Any

from m0_audit import FIXTURES
from m0_geometry import TOL_MM, read_step
from m0_mesh import HEIGHT, coverage, cylinder
from m0_modal_input import check, checked_revision

DEFAULT = Path(__file__).resolve().parents[1] / "workspace"
CHORD_ERROR_MM = 0.003
type Record = dict[str, Any]
type Triangle = tuple[int, int, int]


def segments(radius: float) -> int:
    """以最大弦高误差控制各圆周的取样数量。"""
    return 8 * math.ceil(math.pi / 8 / math.acos(1 - CHORD_ERROR_MM / radius))


def check_shell(triangles: list[Triangle], size: int) -> None:
    edges = Counter(
        (a, b) for tri in triangles for a, b in zip(tri, tri[1:] + tri[:1], strict=True)
    )
    check(
        {a for a, _ in edges} == set(range(size))
        and all(a != b and n == edges[b, a] == 1 for (a, b), n in edges.items()),
        "显示面存在裂缝、重复边或方向不一致",
    )


def surface(gmsh: ModuleType) -> Record:
    model = gmsh.model
    mesh = model.mesh
    walls = [
        face for face in model.getEntities(2) if model.getType(*face) == "Cylinder"
    ]
    mapping = coverage([row for _, tag in walls if (row := cylinder(model, tag))])
    check(mapping["coverage"] == "8/8", "安装孔壁缺失或存在歧义")
    # 仅剖分平面。圆柱是直纹面，按真实边界的两条圆环连接，避免粗疏的内部点造成折痕。
    gmsh.option.setNumber("Mesh.MeshOnlyVisible", 1)
    gmsh.option.setNumber("Mesh.MeshSizeExtendFromBoundary", 0)
    gmsh.option.setNumber("Mesh.MeshSizeMax", 7)
    gmsh.option.setNumber("Mesh.Algorithm", 5)
    model.setVisibility(walls, 0)
    for _, tag in model.getEntities(1):
        count = 1
        if model.getType(1, tag) == "Circle":
            count = segments(model.occ.getMass(1, tag) / math.tau)
        mesh.setTransfiniteCurve(tag, count + 1)
    mesh.generate(2)
    tags, xyz, _ = mesh.getNodes()
    points = [
        [int(tag), *(round(float(v), 8) for v in point)]
        for tag, point in zip(tags, batched(xyz, 3), strict=True)
    ]
    index = {int(tag): i for i, tag in enumerate(tags)}
    check(len(index) == len(points) > 0, "显示点为空或标签重复")

    def rows(kind: int, tag: int = -1) -> list[int]:
        return [index[int(n)] for n in mesh.getElementsByType(kind, tag)[1]]

    triangles = [(a, b, c) for a, b, c in batched(rows(2), 3)]
    edges = {
        (a, b) for tri in triangles for a, b in zip(tri, tri[1:] + tri[:1], strict=True)
    }
    wall_nodes = {}
    for face in walls:
        # 合并边界后圆柱自身的接缝消去。只接受本模板中上下两圆环逐点对应的圆柱。
        first, second = [
            rows(1, edge) for _, edge in model.getBoundary([face], oriented=False)
        ]
        check(
            first
            and all(
                math.dist(points[a][1:3], points[b][1:3]) <= TOL_MM
                and abs(abs(points[a][3] - points[b][3]) - HEIGHT) <= TOL_MM
                for a, b in zip(first, second, strict=True)
            ),
            "圆柱两端的显示边界未对齐",
        )
        wall_nodes[face[1]] = set(first + second)
        for (a, b), (c, d) in zip(batched(first, 2), batched(second, 2), strict=True):
            if (a, b) in edges:
                a, b, c, d = b, a, d, c
            triangles.extend(((a, b, d), (d, c, a)))
    check_shell(triangles, len(points))
    # 此处 supports 仅是视口高亮用的点行号，不是实体网格的支承节点集。
    supports = {
        hole: sorted({i for row in group for i in wall_nodes[row["tag"]]})
        for hole, group in mapping["faces"].items()
    }
    return {
        "points": points,
        "triangles": triangles,
        "supports": supports,
        "fields": [],
    }


def preview(step: Path, expected: str, revision: str, out: Path) -> Record:
    fixture = FIXTURES[checked_revision(revision)]
    step = step.resolve(strict=True)
    check(
        not out.exists() and not out.is_symlink() and not out.is_junction(),
        "仅写入新文件",
    )
    out = out.resolve()
    check(
        not any(p.is_relative_to(DEFAULT.resolve()) for p in (step, out)),
        "禁止使用默认工程",
    )
    payload = step.read_bytes()
    digest = sha256(payload).hexdigest()
    check(digest == expected.lower(), "指定 STEP 摘要不符")
    check(digest == fixture.step, f"不是公开固定端盖 {revision} 的 STEP")
    gmsh = importlib.import_module("gmsh")
    with TemporaryDirectory() as folder, chdir(folder):
        local = Path(revision + ".step")
        local.write_bytes(payload)
        gmsh.initialize([], readConfigFiles=False)
        try:
            gmsh.option.setNumber("General.Terminal", 0)
            gmsh.option.setNumber("General.NumThreads", 1)
            gmsh.option.setString("Geometry.OCCTargetUnit", "MM")
            measured = read_step(gmsh, local, fixture.rib_mm)
            check(measured["step_sha256"] == digest, "STEP 回读摘要不符")
            data = {"revision": revision, "step_sha256": digest, **surface(gmsh)}
        finally:
            gmsh.finalize()
    check(payload == step.read_bytes(), "生成显示面期间 STEP 已变")
    encoded = json.dumps(data, allow_nan=False, separators=(",", ":"))
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("x", encoding="utf-8") as stream:
        stream.write(encoded)
    return data


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--step", type=Path, required=True)
    parser.add_argument("--sha256", required=True)
    parser.add_argument("--revision", choices=FIXTURES, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    try:
        data = preview(args.step, args.sha256, args.revision, args.out)
    except (ValueError, OSError, RuntimeError, ImportError, KeyError, TypeError) as exc:
        parser.exit(1, f"几何预览未生成，{exc}\n")
    print(
        json.dumps(
            {
                "revision": args.revision,
                "points": len(data["points"]),
                "triangles": len(data["triangles"]),
            }
        )
    )


if __name__ == "__main__":
    main()
