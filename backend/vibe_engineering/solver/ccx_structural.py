"""AC-046/047 · CalculiX 2.24 的 S05 单轴卸载、S06 铰支柱算例。"""

import math
from collections.abc import Iterator
from hashlib import sha256
from pathlib import Path
from typing import Any

from . import archive_files, model_frd, r05
from . import structural_bench as bench
from .trial_models import digest

type Data = dict[str, Any]
type Points = list[tuple[float, float, float]]
type Lines = Iterator[str]
KINDS = frozenset({"plastic", "buckling"})
_U = "displacements (vx,vy,vz) for set ALL and time"
_RF = "forces (fx,fy,fz) for set ALL and time"
_S = "stresses (elem, integ.pnt.,sxx,syy,szz,sxy,sxz,syz) for set BAR and time"
_PE = "equivalent plastic strain (elem, integ.pnt.,pe)for set BAR and time"
_RIGHT = (2, 3, 6, 7)


def _require(ok: bool, message: str) -> None:
    if not ok:
        raise ValueError(message)


def _points(kind: str, p: Data) -> Points:
    length = p["length_m"]
    if kind == "buckling":
        n = 2 * p["elements"]
        return [(length * i / n, 0.0, 0.0) for i in range(n + 1)]
    side = math.sqrt(p["area_m2"])
    return [
        (x, y, z)
        for z in (0.0, side)
        for x, y in ((0.0, 0.0), (length, 0.0), (length, side), (0.0, side))
    ]


def _plastic_cards(p: Data) -> list[str]:
    # 三个坐标零面只约束各自法向，允许均匀横向收缩。保留全部八个积分点。
    rows = [
        "*ELEMENT,TYPE=C3D8,ELSET=BAR",
        "1,1,2,3,4,5,6,7,8",
        "*NSET,NSET=RIGHT",
        "2,3,6,7",
        "*NSET,NSET=LEFT",
        "1,4,5,8",
        "*NSET,NSET=FRONT",
        "1,2,5,6",
        "*NSET,NSET=BOTTOM",
        "1,2,3,4",
        "*MATERIAL,NAME=SOLID",
        "*ELASTIC",
        f"{p['young_pa']:.13g},0.3",
        "*PLASTIC",
        f"{p['yield_pa']:.13g},0",
        "*SOLID SECTION,ELSET=BAR,MATERIAL=SOLID",
        "*BOUNDARY",
        "LEFT,1,1",
        "FRONT,2,2",
        "BOTTOM,3,3",
        "*AMPLITUDE,NAME=HISTORY,TIME=TOTAL TIME",
        "0,0",
    ]
    # 每次位移控制目标占一个伪时间单位，包括恰好到达屈服点的附加增量。
    counts = [0, 0, 0]
    previous = 0.0
    for index, (step, _, u) in enumerate(bench.plastic_steps(p), 1):
        _require(f"{u:.6e}" != f"{previous:.6e}", "相邻位移超出 DAT 可分辨精度。")
        rows.append(f"{index},{u:.13g}")
        counts[step - 1] += 1
        previous = u
    for count in counts:
        rows.extend(
            [
                f"*STEP,INC={count + 1}",
                "*STATIC,DIRECT",
                f"1,{count}",
                "*BOUNDARY,AMPLITUDE=HISTORY",
                "RIGHT,1,1,1",
                "*NODE PRINT,NSET=ALL",
                "U,RF",
                "*EL PRINT,ELSET=BAR",
                "S,PEEQ",
                "*NODE FILE",
                "U",
                "*END STEP",
            ]
        )
    return rows


def _buckling_cards(p: Data) -> list[str]:
    # B32R 平面弯曲。限制面外位移及刚体扭转，保留两端面内转角。
    # *BUCKLE 先建立单位倍率下的参考内力，禁止另加初应力重复加载。
    n, side = p["elements"], p["side_m"]
    return [
        "*ELEMENT,TYPE=B32R,ELSET=COLUMN",
        *(f"{i + 1},{2 * i + 1},{2 * i + 2},{2 * i + 3}" for i in range(n)),
        "*MATERIAL,NAME=SOLID",
        "*ELASTIC",
        f"{p['young_pa']:.13g},0",
        "*BEAM SECTION,SECTION=RECT,ELSET=COLUMN,MATERIAL=SOLID",
        f"{side:.13g},{side:.13g}",
        "0,1,0",
        "*BOUNDARY",
        "1,1,2",
        "1,4,4",
        f"{2 * n + 1},2,2",
        "ALL,3,3",
        "*STEP",
        "*BUCKLE",
        "2,0.00001",
        "*CLOAD",
        f"{2 * n + 1},1,{-p['reference_load_n']:.13g}",
        "*NODE PRINT,NSET=ALL",
        "U,RF",
        "*NODE FILE,OUTPUT=2D",
        "U",
        "*END STEP",
    ]


def build(kind: str, p: Data) -> bytes:
    _require(type(kind) is str and kind in KINDS, "不支持该结构算例。")
    p = bench.validated_input(kind, p)
    title = "VE " + ("S05" if kind == "plastic" else "S06")
    rows = [
        "*HEADING",
        f"{title} {digest(p)[:48]}",
        "*NODE,NSET=ALL",
    ]
    for i, (x, y, z) in enumerate(_points(kind, p), 1):
        rows.append(f"{i},{x:.13g},{y:.13g},{z:.13g}")
    rows.extend(_plastic_cards(p) if kind == "plastic" else _buckling_cards(p))
    return ("\n".join(rows) + "\n").encode("ascii")


def _lines(data: bytes) -> Lines:
    return (
        " ".join(line.split())
        for line in data.decode("ascii").splitlines()
        if line.strip()
    )


def _table(lines: Lines, header: str, time: int, count: int) -> list[list[float]]:
    name, _, stamp = next(lines).rpartition(" ")
    _require(name == header and float(stamp) == time, "DAT 物理量、选区或时刻错位。")
    width = {_U: 3, _RF: 3, _S: 6, _PE: 1}[header]
    rows = []
    for i in range(1, count + 1):
        cols = next(lines).split()
        ids = ["1", str(i)] if header in (_S, _PE) else [str(i)]
        row = list(map(float, cols[len(ids) :]))
        _require(
            cols[: len(ids)] == ids
            and len(row) == width
            and all(map(math.isfinite, row)),
            "DAT 节点或积分点编号、分量不完整。",
        )
        rows.append(row)
    return rows


def _frames(frd: bytes, title: bytes, points: Points) -> Iterator[bytes]:
    _require(frd.rstrip().endswith(b" 9999"), "FRD 未完整写入。")
    mesh, *frames = frd.rstrip().removesuffix(b" 9999").split(b"    1PSTEP")
    heading, _, data = mesh.partition(b"    2C")
    nodes, _, cells = data.partition(b"    3C")
    _require(
        b"Version 2.24" in heading and b"1U" + title in heading,
        "FRD 与本次冻结参数或求解器不符。",
    )
    node_rows = nodes.splitlines()
    n = len(points)
    _require(
        int(node_rows[0].split()[0]) == n and node_rows[-1].strip() == b"-3",
        "节点数量不符。",
    )
    for i, (row, point) in enumerate(zip(node_rows[1:-1], points, strict=True), 1):
        for got, expected in zip(model_frd.vector(row, i), point, strict=True):
            _require(math.isclose(got, expected, rel_tol=6e-6), "FRD 节点坐标不符。")
    rows = cells.splitlines()
    count = 1 if n == 8 else (n - 1) // 2
    _require(
        int(rows[0].split()[0]) == count
        and len(rows) == 2 * count + 2
        and rows[-1].strip() == b"-3",
        "FRD 单元数量不符。",
    )
    for i in range(1, count + 1):
        # FRD 的二次梁先列两端节点，再列中间节点。
        conn = list(range(1, 9)) if n == 8 else [2 * i - 1, 2 * i + 1, 2 * i]
        code = 1 if n == 8 else 12
        _require(
            list(map(int, rows[2 * i - 1].split())) == [-1, i, code, 0, 1]
            and list(map(int, rows[2 * i].split())) == [-2, *conn],
            "FRD 单元类型或连接不符。",
        )
    return iter(frames)


def _frame(
    frame: bytes, index: int, inc: int, step: int, value: float, u: list[list[float]]
) -> None:
    rows = frame.splitlines()
    info = rows[1]
    _require(
        len(rows) == len(u) + 8
        and list(map(int, rows[0].split())) == [index, inc, step]
        and info[:12].split() == [b"100CL", str(100 + index).encode()]
        and math.isclose(float(info[12:24]), value, rel_tol=6e-7)
        and int(info[24:36]) == len(u)
        and list(map(int, info[36:].split())) == [0 if len(u) == 8 else 4, index, 1]
        and rows[2].split() == [b"-4", b"DISP", b"4", b"1"]
        and [r.split()[:2] for r in rows[3:7]]
        == [[b"-5", x] for x in b"D1 D2 D3 ALL".split()]
        and rows[-1].strip() == b"-3",
        "FRD 位移场、增量或倍率与 DAT 不符。",
    )
    for i, vector in enumerate(u, 1):
        for x, y in zip(model_frd.vector(rows[i + 6], i), vector, strict=True):
            _require(math.isclose(x, y, rel_tol=6e-6), "FRD 与 DAT 位移不一致。")


def _status_header(sta: Lines) -> None:
    _require(
        next(sta, "") == "SUMMARY OF JOB INFORMATION"
        and next(sta, "") == "STEP INC ATT ITRS TOT TIME STEP TIME INC TIME",
        "缺少 STA 收敛记录。",
    )


def _converged(sta: Lines, i: int, step: int, inc: int) -> bool:
    status = next(sta, "").split()
    try:
        return (
            len(status) == 7
            and list(map(int, status[:3])) == [step, inc, 1]
            and int(status[3]) > 0
            and list(map(float, status[4:])) == [i, inc, 1]
        )
    except ValueError:
        return False


def last_converged(run: Path, p: Data, deck: bytes) -> Data | None:
    """失败时只报告 STA 从第一步起连续可核验的位置，不推算缺失的场。"""
    try:
        r05.check_path(run.parent, directory=True)
        r05.check_path(run, directory=True)
        if archive_files.read(run / "mod.inp", 4 * 1024**2) != deck:
            return None
        raw = archive_files.read(run / "mod.sta", 1024**2)
        sta = _lines(raw)
        _status_header(sta)
    except (ValueError, OSError):
        return None
    last = None
    for i, (step, inc, _) in enumerate(bench.plastic_steps(p), 1):
        if not _converged(sta, i, step, inc):
            break
        last = {"step": step, "increment": inc}
    if not last:
        return None
    return {**last, "sta_sha256": sha256(raw).hexdigest()}


def _plastic(p: Data, dat: Lines, frames: Iterator[bytes], sta: Lines) -> Data:
    length, area = p["length_m"], p["area_m2"]
    limit = p["yield_pa"]
    curve: list[Data] = []
    _status_header(sta)
    for i, (step, inc, target) in enumerate(bench.plastic_steps(p), 1):
        if inc == 1:
            _require(next(dat) == f"S T E P {step}", "加载步次序不符。")
        _require(
            _converged(sta, i, step, inc) and next(dat, "") == f"INCREMENT {inc}",
            f"加载步 {step}/{inc} 缺失或未收敛。",
        )
        u = _table(dat, _U, i, 8)
        _frame(next(frames), i, inc, step, i, u)
        rf = _table(dat, _RF, i, 8)
        stress = _table(dat, _S, i, 8)
        plastic = _table(dat, _PE, i, 8)
        # DAT 仅有七位有效数字。核对所有端点后沿用冻结的位移控制横坐标。
        for node, (x, _, _) in enumerate(u, 1):
            expected = target if node in _RIGHT else 0.0
            _require(
                math.isclose(x, expected, rel_tol=6e-7),
                "端面位移与加载历程不符。",
            )
        force = math.fsum(rf[j - 1][0] for j in _RIGHT)
        axial, pe = stress[0][0], plastic[0][0]
        # 此单调拉伸后弹性卸载路径上，等效塑性应变等于轴向塑性应变。
        _require(
            all(
                abs(s[0] - axial) < 1e-5 * limit
                and max(map(abs, s[1:])) < 1e-4 * limit
                for s in stress
            )
            and all(
                row[0] >= 0
                and abs(row[0] - pe) < 1e-5 * p["displacements_m"][1] / length
                for row in plastic
            ),
            "积分点未满足均匀单轴应力和塑性应变条件。",
        )
        residual = max(
            abs(math.fsum(row[0] for row in rf)),
            abs(force - axial * area),
            *(abs(v) for row in rf for v in row[1:]),
        )
        _require(residual < 0.001 * area * limit, f"加载步 {step}/{inc} 力不平衡。")
        curve.append(
            {
                "step": step,
                "increment": inc,
                "displacement_m": target,
                "strain": target / length,
                "stress_pa": axial,
                "plastic_strain": pe,
                "force_n": force,
                "residual_n": residual,
                "converged": True,
            }
        )
    _require(next(sta, None) is None, "STA 含额外增量。")
    n = p["increments_per_step"]
    elastic, top, end = curve[n - 1], curve[-1 - n], curve[-1]
    peak = max(row["force_n"] for row in curve)
    _require(elastic["force_n"] > 0, "弹性段未建立轴力。")
    return {
        "curve": curve,
        "yield_displacement_m": peak * elastic["displacement_m"] / elastic["force_n"],
        "peak_force_n": peak,
        "permanent_extension_m": end["plastic_strain"] * length,
        "unloading_modulus_pa": (top["stress_pa"] - end["stress_pa"])
        / (top["strain"] - end["strain"]),
        "final_force_n": end["force_n"],
    }


def _buckling(p: Data, dat: Lines, frames: Iterator[bytes]) -> Data:
    count, load = 2 * p["elements"] + 1, p["reference_load_n"]
    _require(next(dat) == "S T E P 1", "屈曲分析步不符。")
    pre = _table(dat, _U, 0, count)
    _frame(next(frames), 1, 1, 1, 0, pre)
    forces = _table(dat, _RF, 0, count)
    # 以单位倍率预压步逐节点核对轴力平衡，压应力为截面合力除以面积。
    for i, (x, y, z) in enumerate(forces, 1):
        expected = load if i == 1 else -load if i == count else 0.0
        _require(
            math.hypot(x - expected, y, z) < 1e-4 * load,
            "预压轴力与参考载荷不平衡。",
        )
    _require(
        pre[-1][0] < 0
        and math.isclose(
            forces[-1][0] / p["side_m"] ** 2, p["prestress_pa"], rel_tol=1e-6
        )
        and next(dat) == "B U C K L I N G F A C T O R O U T P U T"
        and next(dat) == "MODE NO BUCKLING"
        and next(dat) == "FACTOR",
        "预应力或屈曲倍率表不符。",
    )
    factors: list[float] = []
    for i in (1, 2):
        number, value = next(dat).split()
        factor = float(value)
        _require(
            number == str(i)
            and math.isfinite(factor)
            and factor > (factors[-1] if factors else 0),
            "屈曲倍率无效。",
        )
        factors.append(factor)
    curve = []
    for i, factor in enumerate(factors, 1):
        _require(next(dat) == f"E I G E N V A L U E N U M B E R {i}", "屈曲阶次错位。")
        u = _table(dat, _U, 0, count)
        _frame(next(frames), i + 1, 1, 1, factor, u)
        _table(dat, _RF, 0, count)
        shape = [v[1] for v in u[::2]]
        amplitude = max(map(abs, shape))
        _require(
            amplitude > 0
            and max(abs(shape[0]), abs(shape[-1]), *(abs(v[2]) for v in u))
            < 1e-6 * amplitude,
            "缺少有效平面铰支振型。",
        )
        # 工作页按各阶采样位置的最大绝对横移归一化。原矢量留在 DAT 和 FRD。
        curve.append(
            {
                "mode": i,
                "factor": factor,
                "critical_load_n": factor * load,
                "shape": [y / amplitude for y in shape],
            }
        )
    return {
        "curve": curve,
        "inertia_m4": p["side_m"] ** 4 / 12,
        "positions_m": [point[0] for point in _points("buckling", p)[::2]],
    }


def read(kind: str, p: Data, run: Path) -> Data:
    expected = build(kind, p)
    p = bench.validated_input(kind, p)
    r05.check_path(run, directory=True)

    def output(name: str) -> bytes:
        return archive_files.read(run / name, 4 * 1024 * 1024)

    _require(output("mod.inp") == expected, "原始输入与冻结参数不符。")
    log = output("ccx.log")
    _require(
        b"CalculiX Version 2.24," in log
        and log.count(b"Job finished") == 1
        and b"*ERROR" not in log.upper()
        and b"*WARNING" not in log.upper()
        and (
            log.count(b"Nonlinear material laws are taken into account") == 3
            if kind == "plastic"
            else log.count(b"Buckling analysis was selected") == 1
        ),
        "求解日志缺失完成标志、分析类型不符或含警告与错误。",
    )
    try:
        dat = _lines(output("mod.dat"))
        frames = _frames(output("mod.frd"), expected.splitlines()[1], _points(kind, p))
        if kind == "plastic":
            observed = _plastic(p, dat, frames, _lines(output("mod.sta")))
        else:
            observed = _buckling(p, dat, frames)
        _require(
            next(dat, None) is None and next(frames, None) is None,
            "存在多余的结果帧。",
        )
    except (IndexError, StopIteration) as exc:
        raise ValueError("结构算例原始场或增量不完整。") from exc
    return {
        "kind": kind,
        "revision": 1,
        "model": bench.MODELS[kind],
        "input": p,
        "converged": True,
        **observed,
    }
