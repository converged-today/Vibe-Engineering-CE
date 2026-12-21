r"""AC-034 真实 STEP 低质量拒绝件。用固定 Gmsh 4.15.2 环境运行。

在仓根用 gmsh-local\Scripts\python.exe -ISB scripts\make_quality_sliver.py 输出.step
生成到新路径。手动尺寸 2 mm，精细度 5，C3D4 和 C3D10 均应触发 minSICN 拒绝。
"""

import argparse
import importlib.util
import re
import sys
from pathlib import Path
from tempfile import TemporaryDirectory


def generate(output: Path) -> None:
    binding = Path(sys.executable).parent.parent / "Lib/site-packages/gmsh.py"
    spec = importlib.util.spec_from_file_location("gmsh", binding)
    if not spec or not spec.loader:
        raise ImportError("请使用已有的 gmsh-local 运行环境。")
    gmsh = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(gmsh)
    if gmsh.__version__ != "4.15.2":
        raise RuntimeError("复现本样件需要 Gmsh 4.15.2。")
    with TemporaryDirectory(dir=output.parent) as folder:
        source = Path(folder) / "quality-sliver.step"
        gmsh.initialize([], readConfigFiles=False)
        try:
            gmsh.option.setNumber("General.Terminal", 0)
            occ = gmsh.model.occ
            # 20 × 12 × 8 mm 块体上的 5 μm 薄肋。几何闭合，强制局部高长宽比。
            block = occ.addBox(0, 0, 0, 20, 12, 8)
            rib = occ.addBox(10, 6, 8, 0.005, 2, 2)
            occ.fuse([(3, block)], [(3, rib)])
            occ.synchronize()
            [solid] = gmsh.model.getEntities(3)
            if abs(occ.getMass(*solid) - 1920.02) > 1e-8:
                raise ValueError("带肋试件体积不符。")
            gmsh.write(str(source))
        finally:
            gmsh.finalize()
        # 固定 Open CASCADE 导出时间，保留相同的原件摘要。
        raw = re.sub(
            rb"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}",
            b"2026-01-01T00:00:00",
            source.read_bytes(),
            count=1,
        )
    with output.open("xb") as stream:
        stream.write(b"\n".join(line.rstrip() for line in raw.splitlines()) + b"\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    generate(parser.parse_args().output.resolve())
