"""本机 CalculiX 2.24 单步实体求解及 DAT/FRD 交叉检查。"""

import math
import os
import subprocess
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path

from . import job_stop, r05
from .model_input import Deck, Vector

TIMEOUT = 180


def solve(
    solver: Path, folder: Path, deck: Deck, started: Callable[[int], None]
) -> int:
    r05.check_path(folder.parent, directory=True)
    r05.check_path(folder, directory=True)
    run = folder / "run"
    run.mkdir()
    cwd = r05._ccx_directory(run)
    with (run / "mod.inp").open("xb") as stream:
        stream.write(deck.normalized)
    if r05.digest(run / "mod.inp") != sha256(deck.normalized).hexdigest():
        raise ValueError
    env = {
        key: os.environ[key] for key in ("SystemRoot", "WINDIR") if key in os.environ
    }
    env.update(
        TEMP=str(cwd), TMP=str(cwd), OMP_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1"
    )
    r05.check_solver(solver)
    with (
        (run / "ccx.log").open("xb", buffering=0) as log,
        subprocess.Popen(
            [str(solver), "-i", "mod"],
            cwd=cwd,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=log,
            stderr=subprocess.STDOUT,
            creationflags=job_stop.creation_flags(started),
        ) as process,
    ):
        try:
            return job_stop.wait(
                process, started, run / "mod.inp", log.fileno(), TIMEOUT
            )
        except BaseException:
            process.kill()
            process.wait()
            raise


@dataclass
class Result:
    frequencies: list[float]
    displacement: float | None
    reaction: list[float]
    digests: dict[str, str]
    message: str


def _frequencies(dat: bytes, count: int) -> list[float]:
    heading = b"E I G E N V A L U E   O U T P U T"
    table, end, _ = dat.partition(heading)[2].partition(b"P A R T I C I P A T I O N")
    if dat.count(heading) != 1 or not end or b"(CYCLES/TIME" not in table:
        raise ValueError
    values: list[float] = []
    max_imag = 0.0
    for row in table.partition(b"(CYCLES/TIME")[2].splitlines()[1:]:
        if not row.strip():
            continue
        mode, eigenvalue, omega, hz, imag = map(float, row.split())
        if (
            mode != len(values) + 1
            or not all(map(math.isfinite, (eigenvalue, omega, hz, imag)))
            or min(hz, imag) < 0
            or (hz and imag)
            or (values and hz < values[-1])
            or not math.isclose(omega, math.tau * hz, rel_tol=2e-6)
            or not math.isclose(eigenvalue, omega**2 - imag**2, rel_tol=2e-6)
        ):
            raise ValueError
        values.append(hz)
        max_imag = max(max_imag, imag)
    # 自由体零模态附近可能出现负的数值残差。仅保留 DAT 实部并提示复核。
    if len(values) != count or max_imag > 1e-4 * math.tau * values[-1]:
        raise ValueError
    return values


def _vector(row: bytes, node: int) -> Vector:
    if len(row) != 49 or row[:3] != b" -1" or int(row[3:13]) != node:
        raise ValueError
    xyz = float(row[13:25]), float(row[25:37]), float(row[37:49])
    if not all(map(math.isfinite, xyz)):
        raise ValueError
    return xyz


def _check_mesh(mesh: bytes, deck: Deck) -> None:
    # FRD 的网格和位移场统一使用生成后的连续编号。
    header, _, rest = mesh.partition(b"    2C")
    points, _, cells = rest.partition(b"    3C")
    if b"1UVE personal solid" not in header or b"Version 2.24" not in header:
        raise ValueError
    lines = points.splitlines()
    if int(lines[0].split()[0]) != len(deck.points) or lines[-1].strip() != b"-3":
        raise ValueError
    for i, (row, point) in enumerate(zip(lines[1:-1], deck.points, strict=True), 1):
        for x, expected in zip(_vector(row, i), point, strict=True):
            if not math.isclose(x, expected, rel_tol=6e-6):
                raise ValueError
    lines = cells.splitlines()
    if (
        int(lines[0].split()[0]) != len(deck.cells)
        or len(lines) != 2 * len(deck.cells) + 2
        or lines[-1].strip() != b"-3"
    ):
        raise ValueError
    codes = {"C3D8": 1, "C3D4": 3, "C3D10": 6}
    for i, (kind, conn) in enumerate(deck.cells, 1):
        if list(map(int, lines[2 * i - 1].split()))[:3] != [-1, i, codes[kind]] or list(
            map(int, lines[2 * i].split())
        ) != [-2, *conn]:
            raise ValueError


def _fields(frd: bytes, deck: Deck, frequencies: list[float]) -> list[Vector]:
    if not frd.rstrip().endswith(b" 9999"):
        raise ValueError
    mesh, *frames = frd.rstrip().removesuffix(b" 9999").split(b"    1PSTEP")
    _check_mesh(mesh, deck)
    vectors: list[Vector] = []
    for i, (frame, value) in enumerate(
        zip(frames, frequencies or [1.0], strict=True), 1
    ):
        lines = frame.splitlines()
        label = str(i).encode()
        index = 6 if frequencies else 1
        if (
            len(lines) != len(deck.points) + index + 7
            or lines[0].split() != [label, b"1", b"1"]
            or (frequencies and lines[5].split() != [b"1PMODE", label])
            or lines[index + 1].split() != [b"-4", b"DISP", b"4", b"1"]
            or lines[-1].strip() != b"-3"
        ):
            raise ValueError
        info = lines[index]
        tail = [b"2", label + b"MODAL", b"1"] if frequencies else [b"0", b"1", b"1"]
        if (
            info[:12].split() != [b"100CL", str(100 + i).encode()]
            or not math.isclose(float(info[12:24]), value, rel_tol=6e-6)
            or int(info[24:36]) != len(deck.points)
            or info[36:].split() != tail
        ):
            raise ValueError
        vectors = [_vector(row, n) for n, row in enumerate(lines[index + 6 : -1], 1)]
        if not any(any(v) for v in vectors) or any(
            vectors[n - 1][d - 1] for n, d in deck.fixed
        ):
            raise ValueError
    return vectors


def _static(dat: bytes, deck: Deck, vectors: list[Vector]) -> tuple[float, list[float]]:
    # 同一运行 DAT 提取位移和支承反力，逐节点对照 FRD，检查三方向合力。
    start = b"displacements (vx,vy,vz) for set ALL and time"
    end = b"forces (fx,fy,fz) for set ALL and time"
    if dat.count(start) != 1 or dat.count(end) != 1:
        raise ValueError
    displacements, _, forces = dat.partition(start)[2].partition(end)
    tables = [block.strip().split() for block in (displacements, forces)]
    if any(
        len(values) != 1 + 4 * len(vectors) or float(values[0]) != 1
        for values in tables
    ):
        raise ValueError
    disp, force = tables
    peak = 0.0
    reaction = [0.0, 0.0, 0.0]
    for node, vector in enumerate(vectors, 1):
        k = 4 * node - 3
        if int(disp[k]) != node or int(force[k]) != node:
            raise ValueError
        xyz = list(map(float, disp[k + 1 : k + 4]))
        for axis, (u, ref) in enumerate(zip(xyz, vector, strict=True), 1):
            f = float(force[k + axis])
            if not math.isfinite(f) or not math.isclose(u, ref, rel_tol=6e-6):
                raise ValueError
            if (node, axis) in deck.fixed:
                reaction[axis - 1] += f
        peak = max(peak, math.hypot(*xyz))
    scale = sum(map(abs, deck.loads.values()))
    for axis in range(1, 4):
        applied = sum(f for (_, d), f in deck.loads.items() if d == axis)
        if abs(applied + reaction[axis - 1]) > scale * 0.001:
            raise ValueError
    return peak, reaction


def _output_files(folder: Path) -> Iterator[Path]:
    run = folder / "run"
    for path in (folder.parent, folder, run):
        r05.check_path(path, directory=True)
    for name, limit in (("mod.dat", 8), ("mod.frd", 32), ("ccx.log", 4)):
        path = run / name
        if not 0 < r05.check_path(path).st_size <= limit * 1024 * 1024:
            raise ValueError("原始求解文件为空或超出读取上限。")
        yield path


def output_digests(folder: Path) -> dict[str, str]:
    """独立于 DAT/FRD 解析，先固定有界原始产物的完整摘要。"""
    return {path.name: r05.digest(path) for path in _output_files(folder)}


class ExtractionError(ValueError):
    """只向票据写入固定的阶段诊断，不带出模型原文或本地路径。"""


def extract(folder: Path, deck: Deck) -> Result:
    outputs = {path.name: path.read_bytes() for path in _output_files(folder)}
    log = outputs["ccx.log"]
    if (
        b"CalculiX Version 2.24," not in log
        or deck.analysis.capitalize().encode() + b" analysis was selected" not in log
        or b"Job finished" not in log
        or b"*ERROR" in log.upper()
        or b"*WARNING" in log.upper()
    ):
        raise ExtractionError(
            "求解日志版本、分析类型或完成标志不符，或存在警告与错误。"
        )
    hashes = {key: sha256(value).hexdigest() for key, value in outputs.items()}
    dat = outputs["mod.dat"]
    try:
        values = _frequencies(dat, deck.modes) if deck.modes else []
    except (ValueError, ArithmeticError, LookupError) as exc:
        raise ExtractionError("DAT 频率表或模态阶次校验失败。") from exc
    try:
        vectors = _fields(outputs["mod.frd"], deck, values)
    except (ValueError, ArithmeticError, LookupError) as exc:
        raise ExtractionError("FRD 网格、位移场或振型校验失败。") from exc
    if values:
        message = f"已核对 {len(values)} 阶频率与位移场，未采信。"
        if not deck.fixed or values[0] <= 1e-4 * values[-1]:
            message += "频率列为实部，须结合振型复核刚体运动及近零阶。"
        return Result(values, None, [], hashes, message)
    try:
        peak, reaction = _static(dat, deck, vectors)
    except (ValueError, ArithmeticError, LookupError) as exc:
        raise ExtractionError("DAT 与 FRD 位移或支承反力平衡校验失败。") from exc
    return Result([], peak, reaction, hashes, "位移场和反力平衡已核对，未采信。")
