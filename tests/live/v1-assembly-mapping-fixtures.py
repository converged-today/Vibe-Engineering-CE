"""用本机 Gmsh 4.15.2 生成 AC-025 的独立测试装配。参数为新输出目录。"""

import math
import re
import subprocess
import sys
from hashlib import sha256
from importlib import import_module
from pathlib import Path

SOURCE = [("A", -40, 0, 0), ("B", 40, 0, 0), ("C", 0, 35, 0)]
TARGET = [("C", -20, 35, 0), ("B", -48, 5, 0), ("A", 48, 5, 90)]
PARTS = {"A": (24, 14, 8), "B": (24, 14, 8), "C": (19, 12, 6)}


def generate(directory: Path, bores: bool) -> None:
    # 与 CE STEP worker 一样使用隔离解释器，避免读取用户配置。
    sys.path.insert(0, str(Path(sys.executable).parent.parent / "Lib/site-packages"))
    gmsh = import_module("gmsh")
    if gmsh.__version__ != "4.15.2":
        raise ValueError("请用 Gmsh 4.15.2 复现此版面号。")
    if not bores:
        directory.mkdir(parents=True, exist_ok=False)
    gmsh.initialize([], readConfigFiles=False)
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        occ = gmsh.model.occ
        for stem, parts in (
            ("source", SOURCE),
            ("target", TARGET),
            ("missing", TARGET[:2]),
            ("holes-source", SOURCE),
            ("holes-target", TARGET),
        ):
            holes = stem.startswith("holes-")
            if holes != bores:
                continue
            gmsh.clear()
            for name, x, y, angle in parts:
                a, b, h = PARTS[name]
                volume = [(3, occ.addBox(-a / 2, -b / 2, 0, a, b, h))]
                if holes and name != "C":
                    tool = [(3, occ.addCylinder(3, 0, -1, 0, 0, h + 2, 3))]
                    volume = occ.cut(volume, tool)[0]
                if angle:
                    occ.rotate(volume, 0, 0, 0, 0, 0, 1, math.radians(angle))
                occ.translate(volume, x, y, 0)
            occ.synchronize()
            path = directory / f"{stem}.step"
            if path.exists():
                raise FileExistsError(path)
            gmsh.write(str(path))
            data = re.sub(
                rb"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d",
                b"2026-01-01T00:00:00",
                path.read_bytes(),
                count=1,
            ).replace(b"\r\n", b"\n")
            path.write_bytes(data)
            gmsh.clear()
            occ.importShapes(str(path))
            occ.synchronize()
            for ent, (name, x, y, angle) in zip(
                gmsh.model.getEntities(3), parts, strict=True
            ):
                a, b, h = PARTS[name]
                if angle:
                    a, b = b, a
                bounds = (x - a / 2, y - b / 2, 0, x + a / 2, y + b / 2, h)
                assert math.dist(occ.getBoundingBox(*ent), bounds) < 1e-5
                removed = math.pi * 9 * h if holes and name != "C" else 0
                assert abs(occ.getMass(*ent) - (a * b * h - removed)) < 1e-6
            print(path.name, sha256(data).hexdigest())
    finally:
        gmsh.finalize()


if __name__ == "__main__":
    output = Path(sys.argv[1]).resolve()
    bore_only = sys.argv[2:] == ["--bores"]
    generate(output, bore_only)
    # OCC 的产品名和实例号在进程内递增。两组样件各自从初始编号生成。
    if not bore_only:
        subprocess.run(
            [sys.executable, "-ISB", __file__, str(output), "--bores"], check=True
        )
