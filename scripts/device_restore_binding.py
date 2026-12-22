"""AC-033 · 依据原始 INP 离线重建用户明确选定的冻结输入，不登记模型或派发作业。"""

import math
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from device_restore_elements import SIDES, norm, quadrature
from vibe_engineering.workspace.portable import Invalid

type Row = dict[str, Any]
_COMMON = {
    "schema",
    "source_sha256",
    "unit",
    "analysis",
    "fixed",
    "model",
}


@dataclass
class Mesh:
    points: dict[int, list[float]]
    cells: dict[int, list[int]]
    groups: dict[str, list[int | str]]


def _check(ok: object) -> None:
    if not ok:
        raise Invalid("外部网格手动绑定与原件、选集或冻结输入不一致。")


def _number(value: Any) -> str:
    """与 external-mesh-deck.js 的 Number 字符串形式一致，同一负载须逐字节复现。"""
    _check(type(value) in (int, float))
    x = float(value)
    if not x:
        return "0"
    _check(1e-30 <= abs(x) <= 1e30)
    raw = repr(x)
    if 1e-6 <= abs(x) < 1e21:
        return format(Decimal(raw), "f").removesuffix(".0")
    return raw.replace("e-0", "e-")


def _area(p: list[float], q: list[float], r: list[float]) -> float:
    x, y, z = (a - b for a, b in zip(q, p, strict=True))
    u, v, w = (a - b for a, b in zip(r, p, strict=True))
    return norm(y * w - z * v, z * u - x * w, x * v - y * u) / 2


def _topology(mesh: Mesh) -> tuple[set[tuple[int, ...]], dict[int, list[int]]]:
    _check(max(mesh.cells) <= 999999999 and max(mesh.points) <= 999999999)
    _check({n for cell in mesh.cells.values() for n in cell} == mesh.points.keys())
    owners: dict[tuple[int, ...], int] = {}
    links: dict[int, list[int]] = {label: [] for label in mesh.cells}
    for label, cell in mesh.cells.items():
        for side in SIDES[len(cell)]:
            face = tuple(sorted(cell[i] for i in side))
            other = owners.get(face)
            _check(other != 0)
            if other:
                links[label].append(other)
                links[other].append(label)
            owners[face] = 0 if other else label
    return {face for face, label in owners.items() if label}, links


def _support(mesh: Mesh, links: dict[int, list[int]], fixed: dict[int, float]) -> None:
    # 仅共面单元构成同一连通体，点接触或边接触不能借用另一实体的支承。
    seen = set()
    for first in mesh.cells:
        if first in seen:
            continue
        todo = [first]
        supported: dict[int, None] = {}
        while todo:
            label = todo.pop()
            if label in seen:
                continue
            seen.add(label)
            for n in mesh.cells[label]:
                if n in fixed:
                    supported[n] = None
            todo.extend(links[label])
        _check(len(supported) >= 3)
        anchor, *rest = (mesh.points[n] for n in supported)
        far = max(rest, key=lambda x: math.dist(x, anchor))
        span = math.dist(far, anchor)
        _check(
            any(
                2 * _area(anchor, far, p) > 1e-10 * span * math.dist(anchor, p)
                for p in rest
                if p != far
            )
        )


def _region(
    mesh: Mesh, choice: str, boundary: set[tuple[int, ...]]
) -> dict[int, float]:
    _check(choice in mesh.groups)
    items = mesh.groups[choice]
    if choice.startswith("NSET:"):
        return {int(n): 1.0 for n in items}
    _check(choice.startswith("SURFACE:"))
    weights: dict[int, float] = {}
    used = set()
    for item in items:
        target, side = str(item).split(",")
        ids = [int(target)] if target.isdigit() else mesh.groups["ELSET:" + target]
        for label in ids:
            cell = mesh.cells[int(label)]
            ids_on_face = [cell[i] for i in SIDES[len(cell)][int(side[1]) - 1]]
            key = tuple(sorted(ids_on_face))
            _check(key in boundary and key not in used)
            used.add(key)
            points = [mesh.points[n] for n in ids_on_face]
            if len(points) == 4:
                values = quadrature(points)
            else:
                value = _area(*points[:3]) / 3
                _check(value > 0 and math.isfinite(value))
                # 二次三角形的角点权重为零，但仍须核对支承和加载是否重叠。
                values = ([0.0] * 3 if len(points) == 6 else []) + [value] * 3
            for n, value in zip(ids_on_face, values, strict=True):
                weights[n] = weights.get(n, 0.0) + value
    return weights


def _materials(
    data: Row, mesh: Mesh, modal: bool
) -> tuple[dict[int, str], list[str], list[str]]:
    keys = {"elset", "young_mpa", "poisson"}
    if modal:
        keys.add("density_kg_m3")
    legacy = data["schema"] == 1
    _check(
        data.keys()
        == _COMMON
        | (keys if legacy else {"materials"})
        | ({"modes"} if modal else {"load", "force_n"})
        | ({"stress"} if not modal and data.get("stress") is True else set())
    )
    rows = [{k: data[k] for k in keys}] if legacy else data["materials"]
    _check(isinstance(rows, list) and 1 <= len(rows) <= 64)
    _check(legacy == (len(rows) == 1 and all(len(c) == 4 for c in mesh.cells.values())))
    owners: dict[int, str] = {}
    comments = []
    sections = []
    for i, row in enumerate(rows, 1):
        _check(row.keys() == keys)
        tag = "" if legacy else str(i)
        elset = row["elset"]
        for key in mesh.groups["ELSET:" + elset]:
            _check(key not in owners)
            owners[int(key)] = tag
        young, poisson = _number(row["young_mpa"]), _number(row["poisson"])
        _check(row["young_mpa"] > 0 and -1 < row["poisson"] < 0.5)
        comment = "** ELSET " + elset
        sections.extend(["*MATERIAL,NAME=MAT" + tag, "*ELASTIC", young + "," + poisson])
        if modal:
            density = row["density_kg_m3"]
            encoded = _number(density)
            _check(density > 0)
            sections.extend(["*DENSITY", _number(density * 1e-12)])
            if not legacy:
                comment += " KG/M3 " + encoded
        sections.append(f"*SOLID SECTION,ELSET=BODY{tag},MATERIAL=MAT{tag}")
        comments.append(comment)
    _check(owners.keys() == mesh.cells.keys())
    return owners, comments, sections


def _deck(data: Row, mesh: Mesh, digest: str, unit: str) -> str:
    modal = data["analysis"] == "frequency"
    _check(
        (modal or data["analysis"] == "static")
        and type(data["schema"]) is int
        and data["schema"] in (1, 2)
        and data["source_sha256"] == digest
        and data["unit"] == unit
    )
    _check(len(mesh.points) <= 12000 and len(mesh.cells) <= 30000)
    owners, comments, sections = _materials(data, mesh, modal)
    fixed = data["fixed"]
    boundary, links = _topology(mesh)
    support = _region(mesh, fixed, boundary)
    _support(mesh, links, support)
    lines = [
        f"** VE EXTERNAL {data['schema']} {digest} {unit}",
        *comments,
        "** FIXED " + fixed,
    ]
    if modal:
        modes = data["modes"]
        if data["schema"] == 1:
            lines.append("** KG/M3 " + _number(data["density_kg_m3"]))
        _check(
            type(modes) is int
            and 1 <= modes <= 24
            and modes < (len(mesh.points) - len(support)) * 3
        )
    else:
        force = data["force_n"]
        _check(isinstance(force, list) and len(force) == 3 and any(force))
        load = data["load"]
        lines.append("** LOAD " + load + " N " + ",".join(map(_number, force)))
    lines.append("*NODE")
    lines.extend(
        str(n) + "," + ",".join(map(_number, xyz)) for n, xyz in mesh.points.items()
    )
    current = ""
    for n, ids in mesh.cells.items():
        header = f"*ELEMENT,TYPE=C3D{len(ids)},ELSET=BODY{owners[n]}"
        if header != current:
            lines.append(header)
            current = header
        lines.append(str(n) + "," + ",".join(map(str, ids)))
    lines.extend(sections)
    lines.append("*BOUNDARY")
    lines.extend(f"{n},1,3" for n in support)
    lines.append("*STEP")
    if modal:
        lines.extend(["*FREQUENCY", str(modes)])
    else:
        weights = _region(mesh, load, boundary)
        _check(not weights.keys() & support.keys())
        total = 0.0
        for w in weights.values():
            total += w
        _check(total > 0 and math.isfinite(total))
        lines.extend(["*STATIC", "*CLOAD"])
        for n, weight in weights.items():
            for i, f in enumerate(force, 1):
                if f and weight:
                    value = float(f) * (weight / total)
                    _check(value)
                    lines.append(f"{n},{i}," + _number(value))
    lines.extend(["*NODE FILE", "U"])
    if data.get("stress") is True:
        lines.extend(["*EL FILE", "S"])
    lines.extend(["*END STEP", ""])
    content = "\n".join(lines)
    _check(len(lines) <= 50000 and len(content) <= 2 * 1024 * 1024)
    return content


def inspect_binding(data: Row, mesh: Mesh, digest: str, unit: str) -> None:
    from vibe_engineering.solver.model_input import parse_model
    from vibe_engineering.solver.model_jobs import FrozenModel

    try:
        content = _deck(data, mesh, digest, unit)
        model = FrozenModel.model_validate(data["model"])
        name = f"外部网格-{digest[:12]}-{data['analysis']}.inp"
        _check(
            model
            == FrozenModel.describe(
                model.model_id, name, content.encode("ascii"), parse_model(content)
            )
        )
    except (
        KeyError,
        ValueError,
        TypeError,
        AttributeError,
        ArithmeticError,
        IndexError,
    ) as exc:
        raise Invalid("外部网格手动绑定未通过冻结输入复核。") from exc
