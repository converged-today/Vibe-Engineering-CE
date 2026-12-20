"""在独立 Gmsh 进程构造公开固定件，逐版重新导入 STEP 核对几何。"""

import argparse
import importlib
import json
import math
import platform
import re
from contextlib import chdir
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter
from types import ModuleType

SCRIPT = Path(__file__).resolve()
REVISIONS = {"R04": 4, "R05": 5}
DENSITY = 2700
TOL_MM = 1e-5
TOL_MM2 = 1e-5
TOL_MM3 = 1e-5


def axis(i: int, *, rib: bool = False) -> tuple[float, float]:
    """从正 Y 轴顺时针计角，筋位于相邻两孔中间。"""
    theta = math.radians(45 * i + (22.5 if rib else 0))
    return math.sin(theta), math.cos(theta)


def theoretical_volume(width: int) -> float:
    return math.pi * (60**2 - 12**2 - 8 * 4**2) * 6 + 8 * 22 * width * 6


def check(actual: float, expected: float, name: str, tolerance: float = TOL_MM) -> None:
    if not math.isclose(actual, expected, rel_tol=0, abs_tol=tolerance):
        raise ValueError(f"{name} 回读 {actual}，预期 {expected}，允差 {tolerance}")


def check_step_unit(payload: bytes) -> str:
    # 限于本脚本的 OCC 单件导出格式，追到几何上下文引用的长度单位。
    compact = b"".join(payload.upper().split())
    unit = re.search(
        rb"(#\d+)=\(LENGTH_UNIT\(\)NAMED_UNIT\(\*\)SI_UNIT\(\.MILLI\.,\.METRE\.\)\);",
        compact,
    )
    contexts = re.findall(rb"GLOBAL_UNIT_ASSIGNED_CONTEXT\(\(([^)]+)\)\)", compact)
    if (
        not unit
        or compact.count(b"LENGTH_UNIT(") != 1
        or len(contexts) != 1
        or unit[1] not in contexts[0].split(b",")
    ):
        raise ValueError("STEP 长度单位缺失、未被引用或非单一毫米制")
    return "mm"


def export_step(gmsh: ModuleType, path: Path, width: int) -> None:
    gmsh.clear()
    gmsh.model.add(path.stem)
    occ = gmsh.model.occ
    disk = occ.addCylinder(0, 0, 0, 0, 0, 6, 60)
    holes = [(3, occ.addCylinder(0, 0, -1, 0, 0, 8, 12))]
    ribs = []
    for i in range(8):
        x, y = axis(i)
        holes.append((3, occ.addCylinder(50 * x, 50 * y, -1, 0, 0, 8, 4)))
        rib = (3, occ.addBox(-width / 2, 18, 6, width, 22, 6))
        occ.rotate([rib], 0, 0, 0, 0, 0, 1, -math.radians(22.5 + i * 45))
        ribs.append(rib)
    plate, _ = occ.cut([(3, disk)], holes)
    occ.fuse(plate, ribs)
    occ.synchronize()
    gmsh.write(str(path))


type Point = tuple[float, float, float]


def measure_rib(points: list[Point], width: int) -> tuple[int, float]:
    """用回读顶面四个角点在局部径向、切向的投影核对位置和实测宽度。"""
    if len(points) != 4:
        raise ValueError("筋顶面须有四个角点")
    cx = sum(x for x, _, _ in points) / 4
    cy = sum(y for _, y, _ in points) / 4
    i = round((math.degrees(math.atan2(cx, cy)) - 22.5) / 45) % 8
    dx, dy = axis(i, rib=True)
    corners = set()
    offsets = []
    for x, y, z in points:
        radial = x * dx + y * dy
        offset = x * dy - y * dx
        end = 18 if radial < 29 else 40
        side = math.copysign(width / 2, offset)
        check(radial, end, "筋径向端点")
        check(offset, side, "筋切向位置")
        check(z, 12, "筋顶高度")
        corners.add((end, side))
        offsets.append(offset)
    if len(corners) != 4:
        raise ValueError("筋顶角点不完整")
    return i, max(offsets) - min(offsets)


def read_step(gmsh: ModuleType, path: Path, width: int) -> dict[str, object]:
    payload = path.read_bytes()
    unit = check_step_unit(payload)
    gmsh.clear()
    gmsh.model.add(path.stem + "_readback")
    model = gmsh.model
    occ = model.occ
    occ.importShapes(str(path))
    occ.synchronize()
    solids = model.getEntities(3)
    if len(solids) != 1:
        raise ValueError(f"{path.name} 含 {len(solids)} 个实体，要求单实体")
    box = list(occ.getBoundingBox(*solids[0]))
    for value, limit in zip(box, (-60, -60, 0, 60, 60, 12), strict=True):
        check(value, limit, "实体包围盒")
    volume = float(occ.getMass(*solids[0]))
    expected_volume = theoretical_volume(width)
    check(volume, expected_volume, "体积 mm³", TOL_MM3)
    mass = volume * DENSITY / 1e9
    expected_mass = expected_volume * DENSITY / 1e9
    check(mass, expected_mass, "质量 kg", TOL_MM3 * DENSITY / 1e9)
    cylinders: dict[str, list[float]] = {}
    ribs: dict[int, float] = {}
    faces = model.getEntities(2)
    for face in faces:
        x0, y0, z0, x1, y1, z1 = occ.getBoundingBox(*face)
        kind = model.getType(*face)
        if kind == "Cylinder":
            x, y = (x0 + x1) / 2, (y0 + y1) / 2
            radius = (x1 - x0) / 2
            if radius < 8:
                i = round(math.degrees(math.atan2(x, y)) / 45) % 8
                dx, dy = axis(i)
                name, ex, ey, er = f"H{i + 1:02}", dx * 50, dy * 50, 4
            else:
                name = "center" if radius < 36 else "outer"
                ex, ey, er = 0, 0, 12 if name == "center" else 60
            for actual, expected in zip(
                (x, y, radius, (y1 - y0) / 2, z0, z1),
                (ex, ey, er, er, 0, 6),
                strict=True,
            ):
                check(actual, expected, name)
            area = occ.getMass(*face)
            check(area, 2 * math.pi * er * 6, name + " 面积 mm²", TOL_MM2)
            # OCC 的包围盒含公差外扩，圆柱壁半径从实测面积反算。
            cylinders[name] = [x, y, area / (2 * math.pi * 6)]
        elif kind == "Plane" and abs(z0 - 12) < TOL_MM:
            vertices = model.getBoundary([face], oriented=False, recursive=True)
            points = [tuple(model.getValue(0, tag, [])) for _, tag in vertices]
            index, measured = measure_rib(points, width)
            ribs[index] = measured
        elif kind != "Plane":
            raise ValueError(f"出现未约定的曲面 {kind}")
    if len(faces) != 52 or len(cylinders) != 10 or len(ribs) != 8:
        raise ValueError("端盖表面、圆柱壁或八条加强筋不完整")
    if path.read_bytes() != payload:
        raise ValueError("回读期间 STEP 已变动")
    return {
        "step": path.name,
        "step_sha256": sha256(payload).hexdigest(),
        "unit": unit,
        "solids": len(solids),
        "faces": len(faces),
        "bbox_mm": box,
        "cylinders_x_y_radius_mm": dict(sorted(cylinders.items())),
        "rib_mm": round(sum(ribs.values()) / 8, 6),
        "measured_rib_widths_mm": [ribs[i] for i in range(8)],
        "nominal_rib_mm": width,
        "volume_mm3": volume,
        "theoretical_volume_mm3": expected_volume,
        "volume_error_mm3": volume - expected_volume,
        "mass_kg": mass,
        "theoretical_mass_kg": expected_mass,
        "mass_error_kg": mass - expected_mass,
    }


def generate(out: Path) -> None:
    if out.is_symlink() or out.is_junction():
        raise ValueError("输出目录不能是链接")
    out = out.resolve()
    if out.is_relative_to((SCRIPT.parents[1] / "workspace").resolve()):
        raise ValueError("请使用默认工作区之外的新目录")
    if out.exists():
        raise FileExistsError(f"输出目录已存在，拒绝覆盖 {out}")
    started = perf_counter()
    source = sha256(SCRIPT.read_bytes()).hexdigest()
    gmsh = importlib.import_module("gmsh")
    out.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=out.parent) as tmp:
        folder = Path(tmp) / "geometry"
        folder.mkdir()
        # OCC 仅接触相对 ASCII 文件名，输出目录可包含空格和中文。
        with chdir(folder):
            gmsh.initialize([], readConfigFiles=False)
            try:
                gmsh.option.setNumber("General.Terminal", 0)
                gmsh.option.setString("Geometry.OCCTargetUnit", "MM")
                build = gmsh.option.getString("General.BuildInfo")
                revisions = {}
                for name, width in REVISIONS.items():
                    path = Path(name + ".step")
                    export_step(gmsh, path, width)
                    revisions[name] = read_step(gmsh, path, width)
            finally:
                gmsh.finalize()
        metadata = {
            "source": "Gmsh OCC 公开固定样件，仅供 M0 联调",
            "native_design": None,
            "solidcraft_verified": False,
            "generator": SCRIPT.name,
            "generator_sha256": source,
            "created_utc": datetime.now(UTC).isoformat(),
            "elapsed_seconds": perf_counter() - started,
            "python": platform.python_version(),
            "gmsh": gmsh.__version__,
            "build": build,
            "material": {
                "name": "示例铝",
                "E_MPa": 70000,
                "nu": 0.33,
                "rho_kg_m3": DENSITY,
                "rho_t_mm3": DENSITY / 1e12,
            },
            "tolerance_mm": TOL_MM,
            "tolerance_mm2": TOL_MM2,
            "tolerance_mm3": TOL_MM3,
            "revisions": revisions,
        }
        (folder / "geometry.json").write_text(
            json.dumps(metadata, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
            encoding="utf-8",
        )
        folder.rename(out)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True, help="新的独立输出目录")
    args = parser.parse_args()
    try:
        generate(args.out)
    except (OSError, ValueError, ImportError) as exc:
        parser.error(str(exc))
    print(f"两版固定 STEP 已回读，记录见 {args.out / 'geometry.json'}")


if __name__ == "__main__":
    main()
