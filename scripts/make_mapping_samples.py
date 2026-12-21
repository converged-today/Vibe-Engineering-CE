r"""V1 AC-004，从已验证的 R05 原件生成 H01 拆分及另缺 H04 的 STEP。

用 gmsh-local\Scripts\python.exe -ISB scripts\make_mapping_samples.py R05.step 新目录
生成两个单实体，均用手动 10 mm、精细度 5、二次四面体复验。
"""

import argparse
import importlib.util
import math
import re
import sys
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

_SOURCE = "14d1fcdc13a462ad19a24eb3f6b04b3d4e6d9ec35d4b7384a25868ffb5072804"
_RAD = 4.0
_THICKNESS = 6.0


def _position(index: int) -> tuple[float, float]:
    # 与 tests/live/v1-surfaces.cjs 一致，H01 在 +Y，沿顺时针递增。
    theta = (index - 1) * math.pi / 4
    return 50 * math.sin(theta), 50 * math.cos(theta)


def _check(model: Any, *, split: bool, missing: bool) -> float:
    """复核整圆孔壁中心、深度和覆盖面积，拒绝将多片面计作不同位置。"""
    occ = model.occ
    occ.synchronize()
    [solid] = model.getEntities(3)
    walls = [
        (occ.getCenterOfMass(*face), occ.getMass(*face))
        for face in model.getEntities(2)
        if model.getType(*face) == "Cylinder"
    ]
    for index in range(1, 9):
        xy = _position(index)
        found = sorted(
            (center[2], area)
            for center, area in walls
            if math.dist(center[:2], xy) < 1e-6
        )
        depth = _THICKNESS / 2 if split and index == 1 else _THICKNESS
        expected = [(depth / 2, math.tau * _RAD * depth)]
        if split and index == 1:
            expected.append((1.5 * depth, math.tau * _RAD * depth))
        if missing and index == 4:
            expected = []
        if len(found) != len(expected) or any(
            math.dist(a, b) > 1e-6 for a, b in zip(found, expected, strict=True)
        ):
            raise ValueError(f"H{index:02d} 的孔壁分段或表面积与预期不符。")
    return float(occ.getMass(*solid))


def generate(source: Path, output: Path) -> None:
    if sha256(source.read_bytes()).hexdigest() != _SOURCE:
        raise ValueError("请指定 M0 公开件的原始 native/R05.step。")
    binding = Path(sys.executable).parent.parent / "Lib/site-packages/gmsh.py"
    spec = importlib.util.spec_from_file_location("gmsh", binding)
    if not spec or not spec.loader:
        raise ImportError("请使用已有的 gmsh-local 运行环境。")
    gmsh = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(gmsh)
    if gmsh.__version__ != "4.15.2":
        raise RuntimeError("复现本样件需要 Gmsh 4.15.2。")
    output.mkdir(parents=True, exist_ok=False)
    gmsh.initialize([], readConfigFiles=False)
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        model = gmsh.model
        occ = model.occ
        with TemporaryDirectory(dir=output) as folder:
            for missing in (False, True):
                gmsh.clear()
                shape = occ.importShapes(str(source))
                volume = _check(model, split=False, missing=False)
                if missing:
                    # 填孔柱与板厚齐平，半径多 0.01 mm 仅为保证布尔并集有重叠。
                    c = 50 / math.sqrt(2)
                    plug = occ.addCylinder(c, -c, 0, 0, 0, _THICKNESS, _RAD + 0.01)
                    shape = occ.fuse(shape, [(3, plug)])[0]
                    volume += math.pi * _RAD**2 * _THICKNESS
                ring = occ.addCircle(*_position(1), _THICKNESS / 2, _RAD)
                occ.fragment(shape, [(1, ring)])
                name = "R05-split-H01" + ("-missing-H04" if missing else "") + ".step"
                path = Path(folder) / name
                occ.synchronize()
                gmsh.write(str(path))
                gmsh.clear()
                occ.importShapes(str(path))
                actual = _check(model, split=True, missing=missing)
                if abs(actual - volume) > 1e-6:
                    raise ValueError(f"{name} 的 STEP 回读体积与预期不符。")
                raw = re.sub(
                    rb"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}",
                    b"2026-01-01T00:00:00",
                    path.read_bytes(),
                    count=1,
                ).replace(b"\r\n", b"\n")
                with (output / name).open("xb") as stream:
                    stream.write(raw)
                print(sha256(raw).hexdigest(), name)
    finally:
        gmsh.finalize()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    generate(args.source.resolve(), args.output.resolve())
