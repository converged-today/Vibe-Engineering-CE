"""CCX 2.24 的两步原始证据。每步须在一次尝试、一个增量内完整收敛。"""

import math
import re
from hashlib import sha256
from pathlib import Path

from . import model_run, r05
from .clamp_schema import EvidenceError, Frozen
from .contact_results import _vectors
from .joint_results import Field
from .model_input import Deck, Vector

OUTPUTS = {"ccx.log": 4, "mod.sta": 1, "mod.cvg": 1, "mod.dat": 64, "mod.frd": 16}


def read(run: Path, m: Frozen, deck: Deck) -> dict[str, bytes]:
    r05.check_path(run, directory=True)
    path = run / "mod.inp"
    raw = deck.normalized
    if (
        r05.check_path(path).st_size != len(raw)
        or path.read_bytes() != raw
        or sha256(raw).hexdigest() != m.input_sha256
        or m.identity() != m.model_id
        or m.fingerprint() != m.candidate_sha256
        or m.settings.candidate_sha256 != m.candidate_sha256
        or m.settings.mesh_id != m.mesh_id
        or (len(deck.points), len(deck.cells), len(deck.fixed))
        != (m.nodes, m.elements, m.constrained_dofs)
        or float(raw.split(b"PRESSURE-OVERCLOSURE=LINEAR\n")[1].splitlines()[0])
        != m.penalty_n_mm3
    ):
        raise EvidenceError("夹紧输入、网格或冻结摘要不一致。")
    files = {}
    for name, limit in OUTPUTS.items():
        p = run / name
        if not 0 < r05.check_path(p).st_size <= limit * 1024**2:
            raise EvidenceError(f"{name} 缺失、为空或过大。")
        files[name] = p.read_bytes()
    return files


def converged(files: dict[str, bytes]) -> list[tuple[int, int]]:
    log = files["ccx.log"]
    sta = files["mod.sta"].splitlines()
    cvg = files["mod.cvg"].splitlines()
    if (
        log.count(b"CalculiX Version 2.24,") != 1
        or log.count(b"Static analysis was selected") != 2
        or log.count(b"Newton-Raphson iterative procedure is active") != 2
        or log.count(b"Job finished") != 1
        or b"*ERROR" in log.upper()
        or b"*WARNING" in log.upper()
        or not sta[0].startswith(b"SUMMARY OF JOB INFORMATION")
        or not cvg[0].startswith(b"SUMMARY OF C0NVERGENCE INFORMATION")
        or len(sta) != 4
        or [
            float(row.partition(b"=")[2])
            for row in log.splitlines()
            if b"actual total time=" in row
        ]
        != [1.0, 2.0]
    ):
        raise EvidenceError("夹紧作业未完整结束或有告警，请查看两步增量日志。")
    history = re.findall(rb"Number of contact spring elements=\s*([0-9]+)", log)
    flags = [line.strip() for line in log.splitlines() if b"convergence" in line]
    rows = cvg[4:]
    if len(history) != len(rows) or len(flags) != len(rows):
        raise EvidenceError("夹紧日志与迭代统计不符。")
    stages = []
    index = 0
    for step, line in enumerate(sta[2:], 1):
        status = _vectors(line, 7)
        iters = int(status[3])
        if (
            status != [step, 1, 1, iters, step, 1, 1]
            or not 1 <= iters <= len(rows) - index
        ):
            raise EvidenceError("只接受预紧、外载各一步一个完整收敛增量。")
        for j in range(1, iters + 1):
            info = _vectors(rows[index], 9)
            count = int(history[index])
            if (
                info[:5] != [step, 1, 1, j, count]
                or min(info[5:]) < 0
                or flags[index] != (b"convergence" if j == iters else b"no convergence")
                or j == iters
                and (info[5] > 0.5 or info[6] > 1.0)
            ):
                raise EvidenceError(
                    f"第 {step} 步接触点数、迭代次序、残差或位移修正异常。"
                )
            index += 1
        stages.append((iters, int(history[index - 1])))
    if index != len(rows) or not stages[0][1]:
        raise EvidenceError("预紧后无接触点或出现额外迭代。")
    return stages


def frames(raw: bytes, deck: Deck) -> list[list[Vector]]:
    if not raw.rstrip().endswith(b" 9999"):
        raise EvidenceError("夹紧 FRD 截断。")
    mesh, first, second = raw.rstrip().removesuffix(b" 9999").split(b"    1PSTEP")
    if mesh.splitlines()[1].strip() != b"1U" + deck.normalized.splitlines()[1]:
        raise EvidenceError("FRD 冻结工况标识不符。")
    model_run._check_mesh(mesh, deck)
    fields = []
    for step, frame in enumerate((first, second), 1):
        rows = frame.splitlines()
        label = str(step).encode()
        info = rows[1]
        if (
            len(rows) != len(deck.points) + 8
            or rows[0].split() != [label, b"1", label]
            or info[:12].split() != [b"100CL", str(100 + step).encode()]
            or float(info[12:24]) != step
            or int(info[24:36]) != len(deck.points)
            or info[36:].split() != [b"0", label, b"1"]
            or rows[2].split() != [b"-4", b"DISP", b"4", b"1"]
            or [row.split()[1] for row in rows[3:7]] != [b"D1", b"D2", b"D3", b"ALL"]
            or rows[-1].strip() != b"-3"
        ):
            raise EvidenceError("FRD 步号、增量、节点数或位移分量不符。")
        field = [model_run._vector(row, n) for n, row in enumerate(rows[7:-1], 1)]
        if any(field[n - 1][d - 1] for n, d in deck.fixed if n <= len(field)):
            raise EvidenceError("固定面位移不为零。")
        fields.append(field)
    return fields


def tables(
    m: Frozen, block: bytes, step: int, frame: list[Vector]
) -> tuple[Field, Field]:
    rows = iter(line.split() for line in block.splitlines() if line.strip())
    if next(rows) != [str(step).encode()] or next(rows) != [b"INCREMENT", b"1"]:
        raise EvidenceError("DAT 步号或增量不符。")
    stamp = (
        sha256(m.settings.model_dump_json().encode()).hexdigest()[:32].upper().encode()
    )
    aux = sorted(
        [n for link in m.links for n in link.spring_nodes] + list(m.lock_nodes.values())
    )
    if len(set(aux)) != m.spring_elements + len(m.lock_nodes):
        raise EvidenceError("弹簧或预紧调节节点重复。")
    u: Field = {}
    f: Field = {}
    for name, nodes in [
        (b"SOLID" + stamp, list(range(1, m.nodes + 1))),
        (b"SPRINGS", aux),
    ]:
        for table, label in [
            (u, b"displacements (vx,vy,vz)"),
            (f, b"forces (fx,fy,fz)"),
        ]:
            header = next(rows)
            if (
                header[:-1] != (label + b" for set " + name + b" and time").split()
                or float(header[-1]) != step
            ):
                raise EvidenceError("DAT 节点集标识或时刻不符。")
            for n in nodes:
                num, a, b, c = next(rows)
                x, y, z = float(a), float(b), float(c)
                if (
                    int(num) != n
                    or n in table
                    or not math.isfinite(math.hypot(x, y, z))
                    or n > m.nodes
                    and (y or z)
                ):
                    raise EvidenceError("DAT 节点编号、位移或力异常。")
                table[n] = (x, y, z)
    if next(rows, None) is not None:
        raise EvidenceError("DAT 存在额外节点记录。")
    for n, v in enumerate(frame, 1):
        if not all(
            math.isclose(x, y, rel_tol=6e-6) for x, y in zip(u[n], v, strict=True)
        ):
            raise EvidenceError("FRD 与 DAT 实体位移不符。")
    return u, f
