"""核对同一步的 FRD 位移、DAT 支反力与 CCX 接触积分点及合力。"""

import math
from pathlib import Path

from . import model_run, r05
from .contact import Frozen
from .contact_geometry import Side, Stack, Strict
from .model_input import Deck

# 各文件大小上限，单位 MiB。
OUTPUTS = {"ccx.log": 4, "mod.sta": 1, "mod.cvg": 1, "mod.dat": 32, "mod.frd": 16}


class Results(Strict):
    max_displacement_mm: float
    reaction_z_n: float
    balance_error: float
    contact_force_n: float
    shear_force_n: float
    contact_area_mm2: float
    max_overclosure_mm: float
    contact_points: int
    iterations: int


def _vectors(block: bytes, expected: int) -> list[float]:
    values = list(map(float, block.split()))
    if len(values) != expected or not all(map(math.isfinite, values)):
        raise ValueError
    return values


def _convergence(log: bytes, sta: bytes, cvg: bytes) -> tuple[int, int]:
    if (
        any(
            s not in log
            for s in (
                b"CalculiX Version 2.24,",
                b"Static analysis was selected",
                b"Newton-Raphson iterative procedure is active",
                b"Job finished",
            )
        )
        or b"convergence" not in (row.strip() for row in log.splitlines())
        or b"*ERROR" in log.upper()
        or b"*WARNING" in log.upper()
    ):
        raise ValueError
    # 仅验收一步单增量完整收敛，拒绝截断和部分增量。
    status = _vectors(b" ".join(sta.splitlines()[2:]), 7)
    rows = cvg.splitlines()[4:]
    if (
        not rows
        or status[:3] != [1, 1, 1]
        or status[3] != len(rows)
        or status[4:] != [1, 1, 1]
    ):
        raise ValueError
    for i, row in enumerate(rows, 1):
        info = _vectors(row, 9)
        if info[:4] != [1, 1, 1, i] or info[4] <= 0 or not info[4].is_integer():
            raise ValueError
    return len(rows), int(info[4])


def _contact_table(block: bytes, count: int) -> list[tuple[Side, float]]:
    time, *rows = block.strip().splitlines()
    rows = [row for row in rows if row.strip()]
    if float(time) != 1 or len(rows) != count:
        raise ValueError
    data = []
    for row in rows:
        e, s, normal, t1, t2 = _vectors(row, 5)
        if not e.is_integer() or not s.is_integer() or t1 or t2:
            raise ValueError
        data.append(((int(e), int(s)), normal))
    return data


def extract(run: Path, model: Frozen, stack: Stack, deck: Deck) -> Results:
    r05.check_path(run, directory=True)
    data = {}
    for name, limit in OUTPUTS.items():
        path = run / name
        if not 0 < r05.check_path(path).st_size <= limit * 1024**2:
            raise ValueError
        data[name] = path.read_bytes()
    iterations, count = _convergence(data["ccx.log"], data["mod.sta"], data["mod.cvg"])
    disp = model_run._fields(data["mod.frd"], deck, [])
    nodal, contact = data["mod.dat"].split(
        b"contact stress (slave element+face,press,tang1,tang2) for all contact elements and time"
    )
    peak, reaction = model_run._static(nodal, deck, disp)
    balance = abs(reaction[2] - model.force_n) / model.force_n
    stresses, rest = contact.split(
        b"relative contact displacement (slave element+face,normal,tang1,tang2) for all contact elements and time"
    )
    openings, stats = rest.split(
        b"statistics for slave set SLAB, master set BASE and time"
    )
    pressure = _contact_table(stresses, count)
    separation = _contact_table(openings, count)
    if {side for side, _ in pressure} != stack.regions[
        model.slave_face
    ].triangles.keys():
        raise ValueError
    for (a, p), (b, gap) in zip(pressure, separation, strict=True):
        if (
            a != b
            or p <= 0
            or gap >= 0
            or not math.isclose(p, -gap * model.penalty_n_mm3, rel_tol=2e-5)
        ):
            raise ValueError
    # CF 是 CCX 原生接触积分合力。它与固定底面的 RF 总和分别读取。
    time, force, center, moment, total = [
        line.strip()
        for line in stats.splitlines()
        if line.strip() and line.strip()[:1] in b"+-0123456789."
    ]
    fx, fy, fz, *_ = _vectors(force, 6)
    nx, ny, nz = _vectors(center, 6)[3:]
    _vectors(moment, 3)
    area, normal, shear = _vectors(total, 3)
    if (
        float(time) != 1
        or b"normal force (+ = tension)" not in stats
        or (nx, ny, nz) != (0.0, 0.0, -1.0)
        or not math.isclose(area, model.area_mm2, rel_tol=0.005)
        or math.hypot(fx, fy, shear) > model.force_n * 1e-6
        or any(
            abs(f - model.force_n) > model.force_n * 0.001
            for f in (fz, -normal, reaction[2])
        )
        or any(disp[n - 1][2] >= 0 for n in stack.regions[model.load_face].nodes)
    ):
        raise ValueError
    return Results(
        max_displacement_mm=peak,
        reaction_z_n=reaction[2],
        balance_error=balance,
        contact_force_n=-normal,
        shear_force_n=shear,
        contact_area_mm2=area,
        max_overclosure_mm=max(-v for _, v in separation),
        contact_points=count,
        iterations=iterations,
    )
