"""AC-025。用固定 Gmsh 环境在新目录生成三份装配和独立的几何核对表。"""

import json
import math
import re
import sys
from hashlib import sha256
from importlib import import_module
from pathlib import Path
from typing import Any, NamedTuple

type Vec = tuple[float, float, float]
type Matrix = tuple[Vec, Vec, Vec]


class Pose(NamedTuple):
    name: str
    origin: Vec
    axis: Vec = (0, 0, 1)
    angle: float = 0


SOURCE = (Pose("A", (-40, 0, 0)), Pose("B", (40, 0, 0)), Pose("C", (0, 35, 0)))
TARGET = (
    Pose("C", (-12, 38, 3), angle=-25),
    Pose("A", (42, 7, 6), (1, 2, 3), 37),
    Pose("B", (-42, 5, -3), angle=90),
)

# 6 × 6 三次样条控制网。外圈等高，内圈起伏。A、B 共用一种形状。
# C 绕局部 z 轴转 180° 不变。沿 x 镜像后曲面内部不同，轮廓和质心不变。
AB = ((2, 3, -2, -1), (1, -1, -3, -2), (-2, 1, 2, 1), (-1, 3, 1, -1))
C = ((3, 2, -1, -2), (1, 3, -3, -1), (-1, -3, 3, 1), (-2, -1, 2, 3))


def rotation(pose: Pose) -> Matrix:
    x, y, z = (v / math.hypot(*pose.axis) for v in pose.axis)
    angle = math.radians(pose.angle)
    c, s = math.cos(angle), math.sin(angle)
    t = 1 - c
    return (
        (c + t * x * x, t * x * y - s * z, t * x * z + s * y),
        (t * y * x + s * z, c + t * y * y, t * y * z - s * x),
        (t * z * x - s * y, t * z * y + s * x, c + t * z * z),
    )


def build(model: Any, pose: Pose, target: bool, wrong: bool) -> None:
    occ = model.occ
    length, width, height, grid = (
        (20, 15, 7, C) if pose.name == "C" else (25, 15, 8, AB)
    )
    mirror = wrong and pose.name == "C"
    box = (3, occ.addBox(-length / 2, -width / 2, 0, length, width, height))
    occ.synchronize()
    boundary = model.getBoundary([box], oriented=False)
    top = max(boundary, key=lambda e: occ.getCenterOfMass(*e)[2])
    sides = [tag for dim, tag in boundary if (dim, tag) != top]
    occ.remove([box])
    occ.remove([top])
    poles = []
    for j in range(6):
        for i in range(6):
            dz = (
                grid[j - 1][4 - i if mirror else i - 1]
                if 0 < i < 5 and 0 < j < 5
                else 0
            )
            poles.append(
                occ.addPoint((i - 2.5) * length / 5, (j - 2.5) * width / 5, height + dz)
            )
    # 让选区在源和目标中的面编号集合也不同。
    sides.insert(0 if target else 5, occ.addBSplineSurface(poles, 6))
    solid = [(3, occ.addVolume([occ.addSurfaceLoop(sides, sewing=True)]))]
    if pose.angle:
        occ.rotate(solid, 0, 0, 0, *pose.axis, math.radians(pose.angle))
    occ.translate(solid, *pose.origin)
    occ.synchronize()
    # 缝合后删除游离构造面、线、控制点，确保 STEP 仅含三件实体。
    for dim in (2, 1, 0):
        used = model.getBoundary(
            model.getEntities(dim + 1), combined=False, oriented=False
        )
        unused = sorted(set(model.getEntities(dim)).difference(used))
        if unused:
            occ.remove(unused)
            occ.synchronize()


def inspect(model: Any, poses: tuple[Pose, ...]) -> list[dict[str, Any]]:
    occ = model.occ
    parts = []
    offset = 0
    for body, (solid, pose) in enumerate(
        zip(model.getEntities(3), poses, strict=True), 1
    ):
        faces = sorted(model.getBoundary([solid], oriented=False))
        assert len(faces) == 6 and not model.getBoundary(faces, oriented=False)
        (patch,) = [f for f in faces if model.getType(*f) == "BSpline surface"]
        low, high = model.getParametrizationBounds(*patch)

        uv_mid = [(a + b) / 2 for a, b in zip(low, high, strict=True)]
        uv_inside = [a + 0.3 * (b - a) for a, b in zip(low, high, strict=True)]
        k1, k2, _, _ = model.getPrincipalCurvatures(patch[1], uv_mid)
        assert k1[0] > 0.01 and k2[0] < -0.01
        parts.append(
            {
                "name": pose.name,
                "body": body,
                "face": offset + faces.index(patch) + 1,
                "kind": model.getType(*patch),
                "bounds_mm": occ.getBoundingBox(*solid),
                "volume_mm3": occ.getMass(*solid),
                "area_mm2": occ.getMass(*patch),
                "center_mm": occ.getCenterOfMass(*patch),
                "corners_mm": [
                    list(model.getValue(*patch, [u[0], v[1]]))
                    for u in (low, high)
                    for v in (low, high)
                ],
                "mid_normal": list(model.getNormal(patch[1], uv_mid)),
                "mid_curvatures_per_mm": [k1[0], k2[0]],
                "interior_mm": list(model.getValue(*patch, uv_inside)),
            }
        )
        offset += len(faces)
    assert offset == len(model.getEntities(2))
    return parts


def validate(manifest: dict[str, Any]) -> None:
    target = {p["name"]: p for p in manifest["target"]["parts"]}
    pairs = []
    for pose, old in zip(SOURCE, manifest["source"]["parts"], strict=True):
        new = target[pose.name]
        dest = TARGET[new["body"] - 1]
        r = rotation(dest)
        t = [
            origin - math.sumprod(row, pose.origin)
            for row, origin in zip(r, dest.origin, strict=True)
        ]
        for a, b in zip(
            old["corners_mm"] + [old["interior_mm"]],
            new["corners_mm"] + [new["interior_mm"]],
            strict=True,
        ):
            assert (
                math.dist(
                    [math.sumprod(row, a) + d for row, d in zip(r, t, strict=True)], b
                )
                < 1e-7
            )
        pairs.append(
            {
                "name": pose.name,
                "source_body": old["body"],
                "target_body": new["body"],
                "source_face": old["face"],
                "target_face": new["face"],
                "rotation": r,
                "translation_mm": t,
            }
        )
    manifest["pairs"] = pairs
    expected = target["C"]
    wrong = manifest["wrong"]["parts"][0]
    assert wrong["name"] == "C"
    for key in ("bounds_mm", "center_mm", "mid_normal", "mid_curvatures_per_mm"):
        assert math.dist(expected[key], wrong[key]) < 1e-7
    for a, b in zip(expected["corners_mm"], wrong["corners_mm"], strict=True):
        assert math.dist(a, b) < 1e-7
    for key in ("area_mm2", "volume_mm3"):
        assert abs(expected[key] - wrong[key]) < 1e-7
    assert math.dist(expected["interior_mm"], wrong["interior_mm"]) > 1


def generate(directory: Path) -> None:
    sys.path.insert(0, str(Path(sys.executable).parent.parent / "Lib/site-packages"))
    gmsh = import_module("gmsh")
    if gmsh.__version__ != "4.15.2":
        raise ValueError("请用 Gmsh 4.15.2 复现此版面号。")
    directory.mkdir(parents=True, exist_ok=False)
    gmsh.initialize([], readConfigFiles=False)
    manifest: dict[str, Any] = {"unit": "mm", "gmsh": gmsh.__version__}
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        gmsh.option.setString("Geometry.OCCTargetUnit", "MM")
        for stem, poses in (("source", SOURCE), ("target", TARGET), ("wrong", TARGET)):
            gmsh.clear()
            for pose in poses:
                build(gmsh.model, pose, stem != "source", stem == "wrong")
            path = directory / f"{stem}.step"
            gmsh.write(str(path))
            data = re.sub(
                rb"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d",
                b"2026-01-01T00:00:00",
                path.read_bytes(),
                count=1,
            ).replace(b"\r\n", b"\n")
            path.write_bytes(data)
            gmsh.clear()
            gmsh.model.occ.importShapes(str(path))
            gmsh.model.occ.synchronize()
            parts = inspect(gmsh.model, poses)
            manifest[stem] = {
                "file": path.name,
                "sha256": sha256(data).hexdigest(),
                "size": 4 if stem == "source" else 3,
                "order": 2 if stem == "source" else 1,
                "ids": [part["face"] for part in parts],
                "parts": parts,
            }
            print(path.name, manifest[stem]["sha256"], manifest[stem]["ids"])
    finally:
        gmsh.finalize()
    validate(manifest)
    (directory / "manifest.json").write_text(
        json.dumps(manifest, indent=2) + "\n", encoding="utf-8", newline="\n"
    )


if __name__ == "__main__":
    generate(Path(sys.argv[1]).resolve())
