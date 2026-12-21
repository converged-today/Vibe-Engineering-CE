"""仅在受限工作进程中执行固定的端盖孔壁分割，逐步回读 STEP。"""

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
from vibe_engineering.solver.step_source import InvalidStep, inspect_source
from vibe_engineering.solver.step_worker import _import_solids, _load_gmsh

CENTERS = {
    f"H{i + 1:02}": (50 * math.sin(i * math.pi / 4), 50 * math.cos(i * math.pi / 4))
    for i in range(8)
}
RADIUS = 4.0
Z = 3.0
_TOL = 1e-6


def _walls(model: Any) -> dict[str, list[int]]:
    """核对整圆半径、内法向、两端边界、柱面覆盖与拆面共同边。"""
    occ = model.occ
    rows: dict[str, list[tuple[int, int, set[int]]]] = {key: [] for key in CENTERS}
    for dim, face in model.getEntities(2):
        if model.getType(dim, face) != "Cylinder":
            continue
        x, y, z = occ.getCenterOfMass(dim, face)
        key = next(
            (k for k, xy in CENTERS.items() if math.dist((x, y), xy) < _TOL), None
        )
        if not key:
            continue
        lo, hi = model.getParametrizationBounds(dim, face)
        uv = [(a + b) / 2 for a, b in zip(lo, hi, strict=True)]
        px, py, _ = model.getValue(dim, face, uv)
        normal = model.getNormal(face, uv)
        edges = model.getBoundary([(dim, face)], oriented=False)
        bounds = sorted(occ.getCenterOfMass(*e)[2] for e in edges)
        bottom, top = round(bounds[0]), round(bounds[-1])
        if (
            (bottom, top) not in ((0, 6), (0, 3), (3, 6))
            or abs(z - (bottom + top) / 2) > _TOL
            or abs(occ.getMass(dim, face) - math.tau * RADIUS * (top - bottom)) > _TOL
            or math.dist([(x - px) / RADIUS, (y - py) / RADIUS, 0], normal) > _TOL
            or any(min(abs(v - bottom), abs(v - top)) > _TOL for v in bounds)
            or any(model.getType(*e) != "Circle" for e in edges)
            or abs(math.fsum(occ.getMass(*e) for e in edges) - 2 * math.tau * RADIUS)
            > _TOL
        ):
            raise InvalidStep("端盖孔壁覆盖异常。")
        rows[key].append((bottom, face, {tag for _, tag in edges}))
    result: dict[str, list[int]] = {}
    for key, parts in rows.items():
        parts.sort()
        if len(parts) == 2:
            joint = parts[0][2] & parts[1][2]
            if (
                parts[0][0] != 0
                or parts[1][0] != Z
                or abs(
                    math.fsum(occ.getMass(1, tag) for tag in joint) - math.tau * RADIUS
                )
                > _TOL
            ):
                raise InvalidStep("孔壁拆分的两片未共享完整边界。")
        elif parts and (
            len(parts) != 1
            or abs(occ.getMass(2, parts[0][1]) - math.tau * RADIUS * 6) > _TOL
        ):
            raise InvalidStep("目标孔存在歧义。")
        result[key] = [tag for _, tag, _ in parts]
    return result


def _load(gmsh: Any, index: int) -> dict[str, list[int]]:
    source = Path("source.step").read_bytes()
    if inspect_source(source) != "mm":
        raise InvalidStep("端盖须使用毫米。")
    gmsh.clear()
    [volume] = _import_solids(gmsh)
    faces = _walls(gmsh.model)
    record = {
        "sha256": sha256(source).hexdigest(),
        "volume_mm3": volume,
        "face_count": len(gmsh.model.getEntities(2)),
        "faces": faces,
    }
    Path(f"state{index}.json").write_text(
        json.dumps(record, allow_nan=False), encoding="ascii"
    )
    return faces


def _replay(gmsh: Any, targets: list[str]) -> None:
    faces = _load(gmsh, 0)
    model = gmsh.model
    occ = model.occ
    for index, key in enumerate(targets, 1):
        if not faces[key]:
            break
        if len(faces[key]) == 2:
            continue
        ring = occ.addCircle(*CENTERS[key], Z, RADIUS)
        occ.fragment(model.getEntities(3), [(1, ring)])
        occ.synchronize()
        out = Path(f"step{index}.step")
        gmsh.write(str(out))
        # 导出时间不属于分析输入，固定此字段保证同一前缀重放可逐字节比较。
        data = re.sub(
            rb"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}",
            b"2026-01-01T00:00:00",
            out.read_bytes(),
            count=1,
        ).replace(b"\r\n", b"\n")
        out.write_bytes(data)
        Path("source.step").write_bytes(data)
        faces = _load(gmsh, index)


def main() -> int:
    try:
        restrict_worker()
        gmsh = _load_gmsh()
        gmsh.initialize([], readConfigFiles=False)
    except (ImportError, OSError):
        return 3
    try:
        _replay(gmsh, sys.argv[1:])
        return 0
    finally:
        gmsh.finalize()


if __name__ == "__main__":
    raise SystemExit(main())
