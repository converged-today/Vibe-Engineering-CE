"""小变形无摩擦正间隙闭合。按固定增量核对原始场、接触状态与双体平衡。"""

import math
from collections.abc import Iterator
from hashlib import sha256
from pathlib import Path

from . import model_run, r05
from .contact_results import _vectors
from .friction import _Frame, _frd, _title
from .gap_contact import PressureRows, transfers
from .gap_geometry import Motion, fingerprint, motion
from .gap_input import build, detect, validate_settings
from .gap_precision import measure
from .gap_schema import (
    INCREMENTS,
    PENALTY_FACTOR,
    Candidate,
    Conditions,
    Frozen,
    Increment,
    Results,
    State,
)
from .model_input import Deck, Vector
from .spatial import _nodes, _wrench

__all__ = [
    "OUTPUTS",
    "Candidate",
    "Conditions",
    "Frozen",
    "Results",
    "build",
    "detect",
    "extract",
    "precision",
    "validate_settings",
]

OUTPUTS = {"ccx.log": 4, "mod.sta": 1, "mod.cvg": 1, "mod.dat": 64, "mod.frd": 16}


def _files(run: Path, m: Frozen, deck: Deck) -> dict[str, bytes]:
    r05.check_path(run, directory=True)
    inp = run / "mod.inp"
    data = deck.normalized
    base, load = _nodes(deck, b"BASE"), _nodes(deck, b"LOAD")
    if (
        not base
        or not load
        or base & load
        or deck.loads
        or deck.fixed != {(n, d) for n in base | load for d in (1, 2, 3)}
        or (m.nodes, m.elements, m.constrained_dofs)
        != (len(deck.points), len(deck.cells), len(deck.fixed))
        or r05.check_path(inp).st_size != len(data)
        or inp.read_bytes() != data
        or sha256(data).hexdigest() != m.input_sha256
        or m.candidate_sha256 != fingerprint(m)
        or m.settings.candidate_sha256 != m.candidate_sha256
        or m.settings.mesh_id != m.mesh_id
        or m.penalty_n_mm3
        != float(data.split(b"PRESSURE-OVERCLOSURE=LINEAR\n")[1].splitlines()[0])
        or m.model_id
        != "gap-" + sha256(m.settings.model_dump_json().encode() + data).hexdigest()
    ):
        raise ValueError("原始输入、边界条件或冻结摘要不一致。")
    files = {}
    for name, limit in OUTPUTS.items():
        path = run / name
        if not 0 < r05.check_path(path).st_size <= limit * 1024**2:
            raise ValueError(f"{name} 缺失、为空或过大。")
        files[name] = path.read_bytes()
    return files


def _convergence(files: dict[str, bytes]) -> list[_Frame]:
    log = files["ccx.log"]
    if (
        log.count(b"CalculiX Version 2.24,") != 1
        or log.count(b"Job finished") != 1
        or log.count(b"Static analysis was selected") != INCREMENTS
        or log.count(b"Newton-Raphson iterative procedure is active") != INCREMENTS
        or any(tag in log.upper() for tag in (b"*ERROR", b"*WARNING", b"SINGULAR"))
    ):
        raise ValueError("求解器版本、静力终态或日志异常。")
    lines = log.splitlines()
    status = iter(files["mod.sta"].splitlines()[2:])
    convergence = iter(files["mod.cvg"].splitlines()[4:])
    flags = iter(line.strip() for line in lines if b"convergence" in line)
    times = (
        float(line.split(b"=")[1]) for line in lines if b"actual total time=" in line
    )
    counts = (
        int(line.split(b"=")[1])
        for line in lines
        if b"Number of contact spring elements=" in line
    )
    frames = []
    for inc in range(1, INCREMENTS + 1):
        time = inc / INCREMENTS
        row = _vectors(next(status), 7)
        if (
            row[:3] != [inc, 1, 1]
            or next(times) != time
            or row[4:] != [time, 1 / INCREMENTS, 1 / INCREMENTS]
            or not row[3].is_integer()
            or not 1 <= row[3] <= 100
        ):
            raise ValueError(f"固定增量 {inc} 的时刻或迭代数不符。")
        iterations = int(row[3])
        for i in range(1, iterations + 1):
            record = _vectors(next(convergence), 9)
            if (
                record[:4] != [inc, 1, 1, i]
                or record[4] != next(counts)
                or min(record[4:]) < 0
                or next(flags)
                != (b"convergence" if i == iterations else b"no convergence")
            ):
                raise ValueError(f"增量 {inc} 的积分点计数或迭代收敛记录不符。")
        if record[5] > 0.5:
            raise ValueError(f"增量 {inc} 的迭代残差超过 0.5%。")
        frames.append(_Frame(inc, 1, time, iterations, int(record[4]), record[5]))
    if any(
        next(it, None) is not None for it in (status, convergence, flags, times, counts)
    ):
        raise ValueError("收敛记录含额外的增量或迭代。")
    return frames


def _nodal(
    rows: Iterator[bytes],
    f: _Frame,
    disp: list[Vector],
    deck: Deck,
    vector: list[float],
    movement: Motion,
) -> tuple[list[Vector], float, list[float], list[float], float]:
    base, load = _nodes(deck, b"BASE"), _nodes(deck, b"LOAD")
    _title(rows, b"INCREMENT", f.inc)
    _title(rows, b"displacements (vx,vy,vz) for set ALL and time", f.time)
    peak = 0.0
    points = []
    for n, ref in enumerate(disp, 1):
        label, *u = _vectors(next(rows), 4)
        if (
            label != n
            or not all(
                # FRD 单精度下溢时允许一个最小非规格化数的绝对误差。
                math.isclose(v, w, rel_tol=6e-6, abs_tol=2e-45)
                for v, w in zip(u, ref, strict=True)
            )
            or (n in base and any(u))
            or (n in load and math.dist(u, vector) > 1e-6 * math.hypot(*vector))
        ):
            raise ValueError(f"节点 {n} 的 DAT、FRD 位移或规定边界不符。")
        if not f.count:
            expected = vector if n in movement.driven else [0.0] * 3
            if math.dist(u, expected) > 1e-6 * math.hypot(*vector):
                raise ValueError(f"未闭合时节点 {n} 偏离无载刚体运动。")
        peak = max(peak, math.hypot(*u))
        x, y, z = deck.points[n - 1]
        points.append((x + u[0], y + u[1], z + u[2]))
    if peak > movement.span * 0.015:
        raise ValueError("位移超出小变形范围，请检查失稳。")
    movement.check(deck, points)
    _title(rows, b"forces (fx,fy,fz) for set ALL and time", f.time)
    reaction = [0.0] * 6
    applied = [0.0] * 6
    free = 0.0
    for n, p in enumerate(deck.points, 1):
        label, *force = _vectors(next(rows), 4)
        if label != n:
            raise ValueError("节点反力次序、编号或数量错误。")
        if not f.count:
            free = max(free, math.hypot(*force))
        if n in base:
            total = reaction
        elif n in load:
            total = applied
        else:
            free = max(free, math.hypot(*force))
            continue
        for k, v in enumerate(_wrench(force, p)):
            total[k] += v
    return points, peak, reaction, applied, free


def _increment(
    rows: Iterator[bytes],
    f: _Frame,
    field: bytes,
    m: Frozen,
    deck: Deck,
    movement: Motion,
    pressure_rows: PressureRows | None,
) -> Increment:
    disp = _frd(field, f.step, f, m.nodes)
    vector = [v * f.time for v in m.settings.vector]
    span = movement.span
    points, peak, reaction, applied, free = _nodal(
        rows, f, disp, deck, vector, movement
    )
    results = transfers(rows, f, m, deck, points, peak, span, pressure_rows)
    owners = {face.face: face.body for face in m.faces}
    sums = {
        owners[m.settings.support_face]: reaction.copy(),
        owners[m.settings.load_face]: applied.copy(),
    }
    for pair, (_, wrench) in zip(m.pairs, results, strict=True):
        for k, v in enumerate(wrench):
            sums[pair.slave_body][k] += v
            sums[pair.master_body][k] -= v
    sums[0] = [a + b for a, b in zip(reaction, applied, strict=True)]
    # 未接触时没有归一化载荷。只允许舍入残差，另查两端不能存在自平衡的虚假加载。
    scale = math.hypot(*applied[:3])
    if f.count:
        if math.sumprod(applied[:3], vector) <= 0:
            raise ValueError("受压时加载面未做正功。")
        if free > 1e-5 * scale:
            raise ValueError("自由节点残余力过大。")
    else:
        scale = (
            max(1e-7, 1e-10 * m.settings.young_mpa * span * math.hypot(*vector)) / 0.001
        )
        if free > 0.001 * scale:
            raise ValueError("未接触时节点残余力过大。")
    error = 0.0
    for body, total in sums.items():
        error = max(
            error,
            math.hypot(*total[:3]) / scale,
            math.hypot(*total[3:]) / (scale * span),
        )
        if error > 0.001:
            raise ValueError(
                (f"实体 {body}" if body else "整体") + "合力或力矩不平衡。"
            )
    pairs = [p for p, _ in results]
    return Increment(
        increment=f.step,
        time=f.time,
        vector=vector,
        iterations=f.iterations,
        residual_percent=f.residual,
        max_displacement_mm=peak,
        balance_error=error,
        reaction_n=reaction[:3],
        applied_n=applied[:3],
        pairs=pairs,
        contact_points=f.count,
        max_overclosure_mm=max(p.max_overclosure_mm for p in pairs),
    )


def extract(run: Path, model: Frozen, deck: Deck) -> Results:
    return _extract(run, model, deck, None)


def precision(run: Path, model: Frozen, deck: Deck) -> dict[str, object]:
    """逐步复核同一批原始字节，仅保留末步的已核实 CSTR 行用于定位。"""
    if len(model.pairs) != 1:
        raise ValueError("间隙局部压力对比仅支持单个接触对。")
    pressure_rows: PressureRows = []
    results = _extract(run, model, deck, pressure_rows)
    return measure(model, deck, results, pressure_rows)


def _extract(
    run: Path, model: Frozen, deck: Deck, pressure_rows: PressureRows | None
) -> Results:
    try:
        files = _files(run, model, deck)
        frames = _convergence(files)
        frd = files["mod.frd"].rstrip()
        mesh, *fields = frd.removesuffix(b" 9999").split(b"    1PSTEP")
        if (
            not frd.endswith(b" 9999")
            or mesh.splitlines()[1].strip() != b"1U" + deck.normalized.splitlines()[1]
        ):
            raise ValueError("FRD 截断或冻结工况标识不符。")
        model_run._check_mesh(mesh, deck)
        rows = (line.strip() for line in files["mod.dat"].splitlines() if line.strip())
        span = PENALTY_FACTOR * model.settings.young_mpa / model.penalty_n_mm3
        movement = motion(deck, _nodes(deck, b"LOAD"), len(model.pairs), span)
        history = []
        for f, field in zip(frames, fields, strict=True):
            if next(rows).split() != [b"S", b"T", b"E", b"P", str(f.step).encode()]:
                raise ValueError(f"DAT 第 {f.step} 个静力步缺失。")
            samples = pressure_rows if f.step == INCREMENTS else None
            history.append(_increment(rows, f, field, model, deck, movement, samples))
        if next(rows, None) is not None:
            raise ValueError("DAT 含多余输出。")
        data = history[-1].model_dump(include=set(State.model_fields))
        data["iterations"] = sum(i.iterations for i in history)
        data["balance_error"] = max(i.balance_error for i in history)
        return Results(**data, history=history)
    except (
        ValueError,
        OSError,
        IndexError,
        KeyError,
        ArithmeticError,
        StopIteration,
    ) as exc:
        reason = (
            str(exc)
            if isinstance(exc, ValueError) and str(exc)
            else "原始输出缺失或格式错误"
        )
        raise ValueError("间隙结果未通过完整性、收敛或平衡核验。" + reason) from exc
