"""仅在固定的受限进程内对隔离 STEP 执行几何准备，逐步重读闭合实体。"""

import json
import math
import re
import sys
from hashlib import sha256
from pathlib import Path
from typing import Any

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from vibe_engineering.solver.step_limits import restrict_worker
from vibe_engineering.solver.step_source import MAX_STEP, InvalidStep, inspect_source
from vibe_engineering.solver.step_worker import _import_solids, _load_gmsh

_FAILURES = {
    "scale": "非等比缩放后体积校验超差。请调整比例或改用等比缩放。",
    "intersection": "指定平面未切开实体，请调整轴向或截面坐标。",
    "limits": "结果超过实体数、尺寸或 STEP 文件预算，请调整参数。",
    "geometry": "变换后实体、体积或 STEP 回读未通过校验，请调整参数。",
}


def _snapshot(gmsh: Any, index: int) -> dict[str, Any]:
    source = Path("source.step").read_bytes()
    if inspect_source(source) != "mm" and index:
        raise InvalidStep("派生件须以毫米记录。")
    if not index:
        # 保留原始摘要，进入 OCC 的临时副本与 STEP 划分使用同一清理规则。
        Path("source.step").write_bytes(source.removeprefix(b"\xef\xbb\xbf").strip())
    gmsh.clear()
    volumes = _import_solids(gmsh)
    model = gmsh.model
    boxes = [model.occ.getBoundingBox(*solid) for solid in model.getEntities(3)]
    bounds = [(min if i < 3 else max)(b[i] for b in boxes) for i in range(6)]
    if not all(abs(v) <= 1e8 for v in bounds):
        raise OverflowError
    return {
        "sha256": sha256(source).hexdigest(),
        "volume_mm3": math.fsum(volumes),
        "bounds_mm": bounds,
        "solids": len(volumes),
    }


def _split(model: Any, axis: int, value: float, bounds: list[float]) -> bool:
    # 由真实实体包围盒构建足够大的矩形，生成平面分割面后丢弃外部残面。
    if not bounds[axis] < value < bounds[axis + 3]:
        return False
    occ = model.occ
    solids = model.getEntities(3)
    span = max(1.0, *(bounds[i + 3] - bounds[i] for i in range(3)))
    center = [(bounds[i] + bounds[i + 3]) / 2 for i in range(3)]
    center[axis] = value
    sheet = (2, occ.addRectangle(-span, -span, 0, 2 * span, 2 * span))
    if axis != 2:
        occ.rotate([sheet], 0, 0, 0, int(axis == 1), int(axis == 0), 0, math.pi / 2)
    occ.translate([sheet], *center)
    _, mapped = occ.fragment(solids, [sheet])
    occ.synchronize()
    result = model.getEntities(3)
    if len(result) > 64:
        raise OverflowError
    if len(result) <= len(solids):
        return False
    # 不容许重叠体相互切割或合并后被误报为指定平面切开。
    pieces = [part for group in mapped[:-1] for part in group if part[0] == 3]
    if sorted(pieces) != sorted(result):
        raise InvalidStep("多体分割存在歧义。")
    used = set(model.getBoundary(result, combined=False, oriented=False))
    outside = sorted(set(model.getEntities(2)) - used)
    if outside:
        occ.remove(outside, recursive=True)
        occ.synchronize()
    return True


def _operate(gmsh: Any, step: dict[str, Any], before: dict[str, Any]) -> bool:
    model = gmsh.model
    solids = model.getEntities(3)
    occ = model.occ
    operation = step["operation"]
    if operation == "scale":
        # 等比缩放走 OCC 原生相似变换，保留圆柱等解析曲面。通用 dilate
        # 会将曲面变成样条，部分弯曲实体的 OCC 体积积分误差会超差。
        if len(set(step["factors"])) == 1:
            gmsh.clear()
            gmsh.option.setNumber("Geometry.OCCScaling", step["factors"][0])
            try:
                _import_solids(gmsh)
            finally:
                gmsh.option.setNumber("Geometry.OCCScaling", 1)
            return True
        occ.dilate(solids, 0, 0, 0, *step["factors"])
    else:
        axis = "XYZ".index(step["axis"])
        direction = [int(i == axis) for i in range(3)]
        if operation == "rotate":
            occ.rotate(solids, 0, 0, 0, *direction, math.radians(step["angle_deg"]))
        elif operation == "translate":
            occ.translate(solids, *(v * step["value_mm"] for v in direction))
        elif operation == "split":
            return _split(model, axis, step["value_mm"], before["bounds_mm"])
        else:
            raise InvalidStep("未知操作。")
    occ.synchronize()
    return True


def _export(gmsh: Any, index: int) -> dict[str, Any]:
    if len(gmsh.model.getEntities()) > 30000:
        raise OverflowError
    path = Path(f"step{index}.step")
    gmsh.write(str(path))
    if not 0 < path.stat().st_size <= MAX_STEP:
        raise OverflowError
    data = re.sub(
        rb"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}",
        b"2026-01-01T00:00:00",
        path.read_bytes(),
        count=1,
    ).replace(b"\r\n", b"\n")
    path.write_bytes(data)
    Path("source.step").write_bytes(data)
    return _snapshot(gmsh, index)


def _prepare(gmsh: Any) -> None:
    steps = json.loads(Path("history.json").read_bytes())
    states = [_snapshot(gmsh, 0)]
    reason = None
    for i, step in enumerate(steps, 1):
        try:
            if not _operate(gmsh, step, states[-1]):
                reason = "intersection"
                break
            state = _export(gmsh, i)
            expected = states[-1]["volume_mm3"] * math.prod(step.get("factors", []))
            increase = state["solids"] - states[-1]["solids"]
            if not math.isclose(state["volume_mm3"], expected, rel_tol=1e-5):
                reason = (
                    "scale" if len(set(step.get("factors", []))) > 1 else "geometry"
                )
                break
            if increase <= 0 if step["operation"] == "split" else increase != 0:
                raise InvalidStep("实体数不符。")
            states.append(state)
        except OverflowError:
            reason = "limits"
            break
        except OSError:
            raise
        except Exception:  # noqa: BLE001
            # OCC 包装层对布尔失败抛出通用异常。仅向调用方返回固定诊断。
            reason = "geometry"
            break
    Path("report.json").write_text(
        json.dumps({"states": states, "failure": reason}, allow_nan=False),
        encoding="ascii",
    )


def main() -> int:
    try:
        restrict_worker()
        gmsh = _load_gmsh()
        gmsh.initialize([], readConfigFiles=False)
    except (ImportError, OSError):
        return 3
    try:
        _prepare(gmsh)
        return 0
    except OSError:
        return 3
    finally:
        gmsh.finalize()


if __name__ == "__main__":
    raise SystemExit(main())
