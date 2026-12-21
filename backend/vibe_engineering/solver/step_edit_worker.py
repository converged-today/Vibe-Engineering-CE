"""固定受限进程。用已核验的 OCC 平面连同内环构造扫掠体，再并入或切去。"""

import json
import math
import sys
from itertools import batched
from pathlib import Path
from typing import Any

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from vibe_engineering.solver.step_limits import restrict_worker
from vibe_engineering.solver.step_replay_worker import _export, _snapshot
from vibe_engineering.solver.step_worker import _load_gmsh

FAILURES = {
    "missing": "选区缺失或面号与本次网格不符。请在原网格上重新选面。",
    "curved": "孔壁或曲面不能直接偏移。请选择相邻侧壁垂直的平面。",
    "ambiguous": "选区未与原实体唯一相交，或重放后面已分裂、消失。请重新选面。",
    "evidence": "面边界与网格单元侧证据不符，请重新划分并选面。",
    "neighbor": "相邻侧壁不垂直或轮廓不受支持。请选择直边或圆孔端面。",
    "through": "偏移将压穿实体或切除整块材料。请减小向内偏移。",
    "wall": "偏移会触及孔壁、其他边界或改变选区轮廓。请减小偏移。",
    "collision": "扫掠区域接触或穿过其他实体。请调整偏移或重新选面。",
    "intersection": "扫掠区域未与选定实体正确相交，无法完成移面。",
    "limits": "结果超过实体数、尺寸或 STEP 文件预算，请调整参数。",
    "geometry": "移面后实体、选区或 STEP 回读校验失败，请调整参数。",
}

type Tag = tuple[int, int]
type Row = dict[str, Any]
TOL = 1e-5


class _Blocked(Exception):
    pass


def _shift(point: list[float], vector: list[float]) -> list[float]:
    return [x + y for x, y in zip(point, vector, strict=True)]


def _plane(model: Any, solid: Tag, normal: list[float], point: list[float]) -> Tag:
    # 每次 STEP 回读都重新定位。相同实体上同向共面的多片区域不按序号猜测。
    hits = []
    for face in model.getBoundary([solid], oriented=False):
        if model.getType(*face) != "Plane":
            continue
        n = model.getNormal(face[1], [0, 0])
        center = model.occ.getCenterOfMass(*face)
        if (
            math.dist(normal, n) <= 1e-6
            and abs(math.sumprod(normal, center) - math.sumprod(normal, point)) <= TOL
        ):
            hits.append(face)
    if len(hits) != 1:
        raise _Blocked("ambiguous")
    return tuple(hits[0])


def _check_rim(model: Any, face: Tag, rim: list[list[float]]) -> None:
    # 全部网格边界角点须落在修剪后的实际边线上，反向检查每条边及其端点。
    points = [v for p in rim for v in p]
    seen = set()
    for edge in model.getBoundary([face], oriented=False):
        if model.getType(*edge) not in ("Line", "Circle"):
            raise _Blocked("neighbor")
        lo, hi = model.getParametrizationBounds(*edge)
        projected, params = model.getClosestPoint(*edge, points)
        hits = {
            i
            for i, p in enumerate(batched(projected, 3))
            if math.dist(rim[i], p) <= TOL and lo[0] - TOL <= params[i] <= hi[0] + TOL
        }
        if len(hits) < 2:
            raise _Blocked("evidence")
        seen.update(hits)
        for vertex in model.getBoundary([edge], combined=False, oriented=False):
            corner = model.getValue(*vertex, [])
            if not any(math.dist(rim[i], corner) <= TOL for i in hits):
                raise _Blocked("evidence")
    if len(seen) != len(rim):
        raise _Blocked("evidence")


def _locate(model: Any, targets: dict[str, Row], bodies: list[Tag]) -> None:
    # 在首次布尔运算之前验证所有原始选区，诊断留到对应步骤再显示。
    # 同一导入顺序下另核对 step_topology 写入的实体和面序。
    ordered = [
        (i, face)
        for i, solid in enumerate(bodies, 1)
        for face in sorted(model.getBoundary([solid], oriented=False))
    ]
    for key, target in targets.items():
        if "error" in target:
            continue
        try:
            owner = bodies[target["body"] - 1]
            face = _plane(model, owner, target["normal"], target["rim"][0])
            if int(key) > len(ordered) or ordered[int(key) - 1] != (
                target["body"],
                face,
            ):
                raise _Blocked("evidence")
            _check_rim(model, face, target["rim"])
            target["point"] = list(model.occ.getCenterOfMass(*face))
            # 工程 JSON 重开会把 -0 写成 0，回执也按相同规则规范化。
            target["normal"] = [v or 0.0 for v in model.getNormal(face[1], [0, 0])]
        except _Blocked as exc:
            target["error"] = str(exc)


def _outline(model: Any, face: Tag) -> list[tuple[str, float, list[float]]]:
    return [
        (
            model.getType(*edge),
            model.occ.getMass(*edge),
            list(model.occ.getCenterOfMass(*edge)),
        )
        for edge in model.getBoundary([face], oriented=False)
    ]


def _check_outline(
    model: Any,
    face: Tag,
    outline: list[tuple[str, float, list[float]]],
    move: list[float],
) -> None:
    actual = _outline(model, face)
    for kind, length, center in outline:
        moved = _shift(center, move)
        match = [
            item
            for item in actual
            if item[0] == kind
            and math.isclose(item[1], length, rel_tol=1e-7, abs_tol=1e-7)
            and math.dist(item[2], moved) <= TOL
        ]
        if len(match) != 1:
            raise _Blocked("wall")
        actual.remove(match[0])
    if actual:
        raise _Blocked("wall")


def _sweep(
    model: Any,
    bodies: list[Tag],
    owner: Tag,
    face: Tag,
    normal: list[float],
    move: list[float],
    distance: float,
) -> None:
    occ = model.occ
    edges = set(model.getBoundary([face], oriented=False))
    holes = []
    for other in model.getBoundary([owner], oriented=False):
        if other == face:
            continue
        kind = model.getType(*other)
        common = edges.intersection(model.getBoundary([other], oriented=False))
        if not common:
            if kind == "Cylinder":
                holes.append(other)
            continue
        # 仅沿直母线延长侧壁。斜面、倒圆等需额外的求交与修补，禁止做出台阶。
        if kind not in ("Plane", "Cylinder"):
            raise _Blocked("neighbor")
        for edge in common:
            if model.getType(*edge) != ("Line" if kind == "Plane" else "Circle"):
                raise _Blocked("neighbor")
            p = (
                occ.getCenterOfMass(*edge)
                if kind == "Plane"
                else model.getValue(*edge, model.getParametrizationBounds(*edge)[0])
            )
            uv = model.getParametrization(*other, p)
            if abs(math.sumprod(normal, model.getNormal(other[1], uv))) > 1e-7:
                raise _Blocked("neighbor")
    tool = [s for s in occ.extrude(occ.copy([face]), *move) if s[0] == 3]
    if len(tool) != 1:
        raise _Blocked("intersection")
    if distance < 0 and occ.getMass(*tool[0]) >= occ.getMass(*owner) - 1e-8:
        raise _Blocked("through")
    for solid in bodies:
        if solid != owner and occ.getDistance(*tool[0], *solid)[0] <= TOL:
            raise _Blocked("collision")
    for wall in holes:
        gap, *coords = occ.getDistance(*tool[0], *wall)
        if gap <= TOL:
            # 允许轴向延续的同一通孔存在接缝，禁止从侧面切入或擦过孔壁。
            uv = model.getParametrization(*wall, coords[3:])
            if abs(math.sumprod(model.getNormal(wall[1], uv), normal)) > 1e-7:
                raise _Blocked("wall")
    result, _ = (occ.fuse if distance > 0 else occ.cut)([owner], tool)
    occ.synchronize()
    if len(result) != 1 or result[0][0] != 3:
        raise _Blocked("intersection" if distance > 0 else "through")


def _rebind(model: Any, expected: list[tuple[float, list[float]]]) -> list[Tag]:
    remaining = list(model.getEntities(3))
    result = []
    for mass, center in expected:
        matches = [
            s
            for s in remaining
            if math.isclose(model.occ.getMass(*s), mass, rel_tol=1e-7)
            and math.dist(model.occ.getCenterOfMass(*s), center) <= TOL
        ]
        if len(matches) != 1:
            raise _Blocked("ambiguous")
        result.append(matches[0])
        remaining.remove(matches[0])
    if remaining:
        raise _Blocked("geometry")
    return result


def _offset(
    gmsh: Any, bodies: list[Tag], target: Row, distance: float, index: int, before: Row
) -> tuple[Row, Row]:
    if "error" in target:
        raise _Blocked(target["error"])
    model = gmsh.model
    occ = model.occ
    body = target["body"] - 1
    owner = bodies[body]
    normal = target["normal"]
    face = _plane(model, owner, normal, target["point"])
    area = occ.getMass(*face)
    center = list(occ.getCenterOfMass(*face))
    selection = {
        "body": body + 1,
        "area_mm2": area,
        "center_mm": center,
        "normal": normal,
    }
    move = [distance * v for v in normal]
    outline = _outline(model, face)
    expected = [(occ.getMass(*s), list(occ.getCenterOfMass(*s))) for s in bodies]
    mass, c = expected[body]
    delta = area * distance
    if mass + delta <= 1e-8:
        raise _Blocked("through")
    # 闭合棱柱的有符号体积与一阶矩均须正确，防止误并入别体或切到孔隙。
    expected[body] = (
        mass + delta,
        [
            (mass * c[k] + delta * (center[k] + move[k] / 2)) / (mass + delta)
            for k in range(3)
        ],
    )
    _sweep(model, bodies, owner, face, normal, move, distance)
    state = _export(gmsh, index)
    change = state["volume_mm3"] - before["volume_mm3"]
    if change * distance <= 0:
        raise _Blocked("intersection")
    if not math.isclose(change, delta, rel_tol=1e-5, abs_tol=1e-7):
        raise _Blocked("wall" if distance < 0 else "intersection")
    bodies[:] = _rebind(model, expected)
    point = _shift(center, move)
    moved = _plane(model, bodies[body], normal, point)
    if math.dist(occ.getCenterOfMass(*moved), point) > TOL or not math.isclose(
        occ.getMass(*moved), area, rel_tol=1e-7
    ):
        raise _Blocked("wall")
    _check_outline(model, moved, outline, move)
    target["point"] = point
    return state, selection


def _prepare(gmsh: Any) -> None:
    plan = json.loads(Path("history.json").read_bytes())
    states = [_snapshot(gmsh, 0)]
    bodies = list(gmsh.model.getEntities(3))
    _locate(gmsh.model, plan["targets"], bodies)
    selections = []
    reason = None
    for index, step in enumerate(plan["steps"], 1):
        try:
            state, selection = _offset(
                gmsh,
                bodies,
                plan["targets"][str(step["face_id"])],
                step["offset_mm"],
                index,
                states[-1],
            )
            states.append(state)
            selections.append(selection)
        except _Blocked as exc:
            reason = str(exc)
            break
        except OverflowError:
            reason = "limits"
            break
        except OSError:
            raise
        except Exception:  # noqa: BLE001
            # Gmsh 的 Python 绑定仅抛出通用异常，禁止透传路径。
            reason = "geometry"
            break
    Path("report.json").write_text(
        json.dumps(
            {"states": states, "selections": selections, "failure": reason},
            allow_nan=False,
        ),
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
