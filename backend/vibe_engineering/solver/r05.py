"""仅运行两份已核对的 R05 八孔输入。二者仅 geometry.json 来源注释不同。"""

import math
import os
import stat
import subprocess
import sys
from collections.abc import Callable
from hashlib import file_digest, sha256
from pathlib import Path

from . import job_stop

SOLVER_SHA256 = "169fd8aa08231db949e8e68ab7cbf84c3b6d477638bf154593ab085936270f71"
INPUTS = {
    "5c2d22475f2bb77862f67494e6e4c71f112789415aec1138cad4aa4e7df2dc47",
    "98aa7ed59f2044779e77c6b114c277d2e88bd8d7ee2284877e13589ff6f6eaba",
}
OUTPUTS = ("ccx.log", "R05.dat", "R05.frd")
LOG_TAIL_BYTES = 4096
NODES = 10647
MODES = 6


class RunPathTooLong(ValueError):
    """此目录没有可供固定版本 CCX 使用的短路径。"""


def _fits_ccx(run: Path) -> bool:
    # multistages.f 在求解前会打开此临时文件。Win32 的 260 个 UTF-16 单元包含末尾 NUL。
    name = run / "R05_WarnNodeMissMultiStage.nam"
    return len(str(name).encode("utf-16-le")) < 260 * 2


def _short_name(path: Path) -> Path:
    import ctypes

    if sys.platform != "win32":
        raise RunPathTooLong
    buffer = ctypes.create_unicode_buffer(32768)
    size = ctypes.windll.kernel32.GetShortPathNameW(str(path), buffer, len(buffer))
    if not 0 < size < len(buffer):
        raise RunPathTooLong
    return Path(buffer.value.removeprefix("\\\\?\\"))


def _ccx_directory(run: Path) -> Path:
    if os.name != "nt" or _fits_ccx(run):
        return run
    # 只给子进程传同一目录的 8.3 名称。短名称可能被禁用或仍超长。
    alias = _short_name(run)
    if not alias.is_absolute() or not _fits_ccx(alias) or not alias.samefile(run):
        raise RunPathTooLong
    return alias


def check_path(path: Path, *, directory: bool = False) -> os.stat_result:
    info = path.lstat()
    if (
        getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
        or (directory and not stat.S_ISDIR(info.st_mode))
        or (not directory and (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1))
    ):
        raise OSError("作业路径异常")
    return info


def digest(path: Path) -> str:
    check_path(path)
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def check_solver(solver: Path) -> None:
    if solver.name.lower() != "ccx.exe" or digest(solver) != SOLVER_SHA256:
        raise ValueError("请核对 CalculiX 2.24 程序及摘要。")


def read_input(deck: Path, expected: str) -> bytes:
    if expected not in INPUTS or check_path(deck).st_size > 1024 * 1024:
        raise ValueError("请使用已核对的 R05 八孔输入。")
    data = deck.read_bytes()
    if sha256(data).hexdigest() != expected:
        raise ValueError("R05 八孔输入已变更。")
    return data


def solve(
    solver: Path, folder: Path, expected: str, started: Callable[[int], None]
) -> int:
    # 从已冻结的字节创建全新工作目录。拒绝复用残留的输出或脚本。
    check_path(folder, directory=True)
    data = read_input(folder / "R05.inp", expected)
    run = folder / "run"
    run.mkdir()
    cwd = _ccx_directory(run)
    with (run / "R05.inp").open("xb") as stream:
        stream.write(data)
    if digest(run / "R05.inp") != expected:
        raise ValueError("求解输入回读不一致。")
    env = {
        key: os.environ[key] for key in ("SystemRoot", "WINDIR") if key in os.environ
    }
    env.update(
        TEMP=str(cwd), TMP=str(cwd), OMP_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1"
    )
    check_solver(solver)
    with (
        (run / "ccx.log").open("xb", buffering=0) as log,
        subprocess.Popen(
            [str(solver), "-i", "R05"],
            cwd=cwd,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=log,
            stderr=subprocess.STDOUT,
            creationflags=job_stop.creation_flags(started),
        ) as process,
    ):
        return job_stop.wait(process, started, run / "R05.inp", log.fileno())


def _frequencies(dat: bytes) -> list[float]:
    # DAT 第四列为 cycles/time。只接收本算例唯一分析步的完整六阶实频率表。
    heading = b"E I G E N V A L U E   O U T P U T"
    if dat.count(heading) != 1:
        raise ValueError
    table, end, _ = dat.split(heading)[1].partition(b"P A R T I C I P A T I O N")
    if not end or b"(CYCLES/TIME" not in table:
        raise ValueError
    values: list[float] = []
    for row in table.split(b"(CYCLES/TIME", 1)[1].splitlines()[1:]:
        if not row.strip():
            continue
        mode, eigenvalue, omega, hz, imag = row.split()
        value = float(hz)
        if (
            int(mode) != len(values) + 1
            or not math.isfinite(value)
            or value <= 0
            or float(imag) != 0
            or (values and value < values[-1])
            or not math.isclose(float(omega), math.tau * value, rel_tol=2e-6)
            or not math.isclose(float(eigenvalue), float(omega) ** 2, rel_tol=2e-6)
        ):
            raise ValueError
        values.append(value)
    if len(values) != MODES:
        raise ValueError
    return values


def _check_fields(frd: bytes, frequencies: list[float], deck: bytes) -> None:
    """核对 FRD 帧与 DAT 的阶次和显示精度，逐节点检查位移及固定孔壁。"""
    fixed = {
        int(node)
        for group in deck.split(b"*Nset, nset=")[1:]
        for row in group.partition(b"*")[0].splitlines()[1:]
        for node in row.split(b",")
        if node
    }
    mesh, *frames = frd.rstrip().removesuffix(b" 9999").split(b"    1PSTEP")
    if (
        not frd.rstrip().endswith(b" 9999")
        or b"1UM0 R05 public fixture" not in mesh
        or not mesh.rstrip().endswith(b" -3")
    ):
        raise ValueError
    for mode, (frame, hz) in enumerate(zip(frames, frequencies, strict=True), 1):
        lines = frame.splitlines()
        label = str(mode).encode()
        if (
            len(lines) != NODES + 13
            or lines[0].split() != [label, b"1", b"1"]
            or lines[5].split() != [b"1PMODE", label]
            or lines[7].split() != [b"-4", b"DISP", b"4", b"1"]
            or lines[-1].strip() != b"-3"
        ):
            raise ValueError
        kind, _, frequency, count, _, step, _ = lines[6].split()
        if (
            kind != b"100CL"
            or step != label + b"MODAL"
            or int(count) != NODES
            or not math.isclose(float(frequency), hz, rel_tol=1e-6)
        ):
            raise ValueError
        nonzero = False
        for node, row in enumerate(lines[12:-1], 1):
            if len(row) != 49 or row[:3] != b" -1" or int(row[3:13]) != node:
                raise ValueError
            xyz = float(row[13:25]), float(row[25:37]), float(row[37:49])
            if not all(map(math.isfinite, xyz)) or (node in fixed and any(xyz)):
                raise ValueError
            nonzero |= any(xyz)
        if not nonzero:
            raise ValueError


def _output(path: Path) -> bytes:
    if not 0 < check_path(path).st_size <= 8 * 1024 * 1024:
        raise ValueError
    return path.read_bytes()


def log_tail(folder: Path, expected: str) -> str:
    check_path(folder, directory=True)
    check_path(folder / "run", directory=True)
    raw = _output(folder / "run" / "ccx.log")
    # 返回内容与摘要取自同一份字节，不能先校验再重新打开。
    if sha256(raw).hexdigest() != expected:
        raise ValueError
    return raw[-LOG_TAIL_BYTES:].decode("utf-8", errors="replace")


class ExtractionError(ValueError):
    """可写入票据的阶段诊断，不携带路径或原文。"""


def extract(folder: Path, expected: str) -> tuple[list[float], dict[str, str]]:
    run = folder / "run"
    check_path(folder, directory=True)
    check_path(run, directory=True)
    deck = read_input(folder / "R05.inp", expected)
    read_input(run / "R05.inp", expected)
    outputs = {name: _output(run / name) for name in OUTPUTS}
    log = outputs["ccx.log"]
    if (
        b"CalculiX Version 2.24," not in log
        or b"Frequency analysis was selected" not in log
        or b"Job finished" not in log
        or b"*ERROR" in log.upper()
    ):
        raise ExtractionError("R05 求解日志版本、分析类型或完成状态不符。")
    try:
        values = _frequencies(outputs["R05.dat"])
    except (ValueError, ArithmeticError, LookupError) as exc:
        raise ExtractionError("R05 DAT 六阶频率表校验失败。") from exc
    try:
        _check_fields(outputs["R05.frd"], values, deck)
    except (ValueError, ArithmeticError, LookupError) as exc:
        raise ExtractionError("R05 FRD 振型、节点或约束校验失败。") from exc
    return values, {key: sha256(data).hexdigest() for key, data in outputs.items()}


def output_digests(folder: Path, expected: str) -> dict[str, str]:
    """解析前独立固定同一次求解的原始文件，缺件或超限时不生成清单。"""
    run = folder / "run"
    check_path(folder.parent, directory=True)
    check_path(folder, directory=True)
    check_path(run, directory=True)
    read_input(folder / "R05.inp", expected)
    read_input(run / "R05.inp", expected)
    return {name: sha256(_output(run / name)).hexdigest() for name in OUTPUTS}


def verify(folder: Path, expected: str, outputs: dict[str, str]) -> None:
    """重开只认登记的同一次输入和产物，禁止用同名文件或历史值兜底。"""
    if outputs != output_digests(folder, expected):
        raise ValueError
