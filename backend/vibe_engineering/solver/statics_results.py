"""核对同一冻结输入的 FRD 场、DAT 位移反力与退出记录，重建工作台外表面。"""

import math
from collections import defaultdict
from hashlib import sha256
from pathlib import Path

from . import model_run, r05
from .contact_geometry import _cross, _minus
from .model_input import Deck, InvalidModel, Vector
from .statics_materials import Bodies, resolve, separate
from .statics_schema import FieldData, Frozen, Results, StaticDeck

OUTPUTS = {"ccx.log": 4, "mod.dat": 8, "mod.frd": 32, "mod.sta": 1, "mod.cvg": 1}
# 与 step-geometry.ts 一致。按单元序号、侧号排列，朝外，三条中边依次为 01、12、20。
_OFFSETS = (
    (0, 2, 1, 6, 5, 4),
    (0, 1, 3, 4, 8, 7),
    (1, 2, 3, 5, 9, 8),
    (2, 0, 3, 6, 7, 9),
)


def _check(run: Path, model: Frozen, deck: StaticDeck) -> dict[str, bytes]:
    r05.check_path(run, directory=True)
    raw = deck.normalized
    if (
        r05.check_path(run / "mod.inp").st_size != len(raw)
        or (run / "mod.inp").read_bytes() != raw
        or sha256(raw).hexdigest() != model.input_sha256
        or model.model_id
        != "statics-"
        + sha256(model.settings.model_dump_json().encode() + raw).hexdigest()
        or model.mesh_id != model.settings.mesh_id
        or model.candidate_sha256 != model.settings.candidate_sha256
        or (len(deck.points), len(deck.cells), len(deck.fixed))
        != (model.nodes, model.elements, model.constrained_dofs)
        or len(deck.face_ids) != sum(f.side_count for f in model.faces)
        or model.element_type != deck.cells[0][0]
        or model.bodies != sorted(set(deck.node_bodies))
        or model.resolved_materials
        != (
            resolve(
                model.settings,
                Bodies(deck.node_bodies, deck.element_bodies, deck.volumes),
            )
            or None
        )
    ):
        raise ValueError("静力原始输入与冻结版本不一致。")
    files = {}
    for name, limit in OUTPUTS.items():
        path = run / name
        size = r05.check_path(path).st_size
        if not 0 < size <= limit * 1024**2:
            raise ValueError("静力输出文件为空或超过限制。")
        files[name] = path.read_bytes()
        if len(files[name]) != size:
            raise ValueError("读取中静力文件发生变更。")
    log = files["ccx.log"]
    sta = files["mod.sta"].splitlines()
    cvg = files["mod.cvg"].splitlines()
    if (
        b"CalculiX Version 2.24," not in log
        or log.count(b"Static analysis was selected") != 1
        or log.count(b"Job finished") != 1
        or b"*ERROR" in log.upper()
        or b"*WARNING" in log.upper()
        or len(sta) != 3
        or b"SUMMARY OF JOB INFORMATION" not in sta[0]
        or list(map(float, sta[2].split())) != [1.0] * 7
        or len(cvg) != 4
        or b"SUMMARY OF C0NVERGENCE INFORMATION" not in cvg[0]
        or b"1U" + raw.splitlines()[1] not in files["mod.frd"][:100]
    ):
        raise ValueError("静力运行身份、日志或终态异常。")
    return files


def _rows(
    frame: bytes, index: int, nodes: int, name: bytes, components: list[bytes]
) -> list[list[float]]:
    lines = frame.splitlines()
    count = len(components)
    if (
        len(lines) != nodes + count + 4
        or lines[0].split() != [str(index).encode(), b"1", b"1"]
        or lines[1].split()
        != [b"100CL", b"101", b"1.000000000", str(nodes).encode(), b"0", b"1", b"1"]
        or lines[2].split() != [b"-4", name, str(count).encode(), b"1"]
        or lines[-1].strip() != b"-3"
    ):
        raise ValueError("静力场步骤、节点数或分量数量不匹配。")
    for line, component in zip(lines[3 : 3 + count], components, strict=True):
        if line.split()[:2] != [b"-5", component]:
            raise ValueError("静力场分量顺序不一致。")
    values = []
    for n, line in enumerate(lines[3 + count : -1], 1):
        if len(line) != 13 + 12 * count or line[:3] != b" -1" or int(line[3:13]) != n:
            raise ValueError("静力场节点编号不连续。")
        row = [float(line[i : i + 12]) for i in range(13, len(line), 12)]
        if not all(map(math.isfinite, row)):
            raise ValueError("静力场存在非有限值。")
        values.append(row)
    return values


def _frd(frd: bytes, deck: Deck) -> tuple[list[Vector], list[list[float]]]:
    if not frd.rstrip().endswith(b" 9999"):
        raise ValueError("静力结果未完整写入。")
    marker = b"    1PSTEP"
    mesh, disp, stress, error = frd.rstrip().removesuffix(b" 9999").split(marker)
    # 复用原生网格、节点位移和支承校验，完整应力帧与误差帧另行按 FRD 固定列读取。
    vectors = model_run._fields(mesh + marker + disp + b" 9999", deck, [])
    if [line.split()[1:2] for line in disp.splitlines()[3:7]] != [
        [b"D1"],
        [b"D2"],
        [b"D3"],
        [b"ALL"],
    ]:
        raise ValueError("位移场分量不符合 XYZ 约定。")
    tensors = _rows(
        stress, 2, len(vectors), b"STRESS", b"SXX SYY SZZ SXY SYZ SZX".split()
    )
    _rows(error, 3, len(vectors), b"ERROR", [b"STR(%)"])
    return vectors, tensors


def _balance(deck: StaticDeck, forces: list[Vector], vectors: list[Vector]) -> None:
    """逐体核对力和力矩，防止两体相反的伪反力在合计时抵消。"""
    groups: dict[int, list[int]] = defaultdict(list)
    for n, body in enumerate(deck.node_bodies, 1):
        groups[body].append(n)
    for body, nodes in groups.items():
        origin = deck.points[nodes[0] - 1]
        span = max(math.dist(deck.points[n - 1], origin) for n in nodes)
        scale = math.fsum(
            math.hypot(*(deck.loads.get((n, d), 0.0) for d in range(1, 4)))
            for n in nodes
        )
        if not scale and any(any(vectors[n - 1]) for n in nodes):
            raise ValueError(f"未加载的独立实体 {body} 存在非零位移。")
        net: list[Vector] = []
        moments: list[Vector] = []
        for n in nodes:
            force = forces[n - 1]
            if (n, 1) not in deck.fixed:
                load = (
                    deck.loads.get((n, 1), 0.0),
                    deck.loads.get((n, 2), 0.0),
                    deck.loads.get((n, 3), 0.0),
                )
                if math.dist(force, load) > scale * 1e-5:
                    raise ValueError(f"实体 {body} 自由节点力与外载不符。")
                force = load
            net.append(force)
            moments.append(_cross(_minus(deck.points[n - 1], origin), force))
        for rows, limit in ((net, scale), (moments, scale * span)):
            if (
                math.hypot(*(math.fsum(row) for row in zip(*rows, strict=True)))
                > limit * 0.001
            ):
                raise ValueError(f"实体 {body} 支反力或力矩不平衡。")


def _dat(
    dat: bytes, deck: StaticDeck, vectors: list[Vector], scale: float
) -> list[float]:
    # DAT 的 RF 在约束处是内力。相邻加载面可与支承共边，需扣除约束点自身的外载。
    stamp = deck.normalized.splitlines()[1].split()[-1]
    rows = iter(line.split() for line in dat.splitlines() if line.strip())
    if next(rows) != b"S T E P 1".split() or next(rows) != b"INCREMENT 1".split():
        raise ValueError("静力 DAT 步骤不匹配。")
    reaction = [0.0] * 3
    forces: list[Vector] = []
    for table in (b"displacements (vx,vy,vz)", b"forces (fx,fy,fz)"):
        header = next(rows)
        if (
            header[:-1] != (table + b" for set SOLID" + stamp + b" and time").split()
            or float(header[-1]) != 1
        ):
            raise ValueError("静力 DAT 节点集或时刻不匹配。")
        for n, expected in enumerate(vectors, 1):
            label, *row = next(rows)
            if int(label) != n:
                raise ValueError("静力 DAT 节点编号不连续。")
            x, y, z = map(float, row)
            if table.startswith(b"forces"):
                forces.append((x, y, z))
            for d, (v, u) in enumerate(zip((x, y, z), expected, strict=True), 1):
                if not math.isfinite(v):
                    raise ValueError("静力 DAT 存在非有限值。")
                if table.startswith(b"displacements"):
                    if not math.isclose(v, u, rel_tol=6e-6):
                        raise ValueError("静力 FRD 与 DAT 位移不一致。")
                elif (n, d) in deck.fixed:
                    reaction[d - 1] += v - deck.loads.get((n, d), 0.0)
                elif abs(v - deck.loads.get((n, d), 0.0)) > scale * 1e-5:
                    raise ValueError("静力 DAT 自由节点力与冻结载荷不一致。")
    if next(rows, None) is not None:
        raise ValueError("静力 DAT 存在额外记录。")
    if len(set(deck.element_bodies)) > 1:
        _balance(deck, forces, vectors)
        separate(deck.points, deck.cells, deck.element_bodies, vectors)
    return reaction


def _mises(t: list[float]) -> float:
    x, y, z, xy, yz, zx = t
    return math.sqrt(
        ((x - y) ** 2 + (y - z) ** 2 + (z - x) ** 2) / 2 + 3 * (xy**2 + yz**2 + zx**2)
    )


def _surface(deck: StaticDeck) -> tuple[list[list[int]], list[int], list[list[int]]]:
    triangles = []
    faces = []
    sides = []
    for (e, s), face in sorted(deck.face_ids.items()):
        conn = deck.cells[e - 1][1]
        row = [conn[i] - 1 for i in _OFFSETS[s - 1] if i < len(conn)]
        if len(row) == 6:
            a, b, c, ab, bc, ca = row
            pieces = [[a, ab, ca], [ab, b, bc], [ca, bc, c], [ab, bc, ca]]
        else:
            pieces = [row]
        triangles.extend(pieces)
        faces.extend([face] * len(pieces))
        sides.extend([[e, s] for _ in pieces])
    return triangles, faces, sides


def _read(
    run: Path, model: Frozen, deck: Deck, *, full: bool
) -> tuple[Results, FieldData | None]:
    if not isinstance(deck, StaticDeck):
        raise InvalidModel("请从原始 STEP 网格和拓扑重新核对静力输入。")
    try:
        files = _check(run, model, deck)
        raw = files["mod.frd"]
        vectors, tensors = _frd(raw, deck)
        # 采用各节点合力模长之和作分母，纯力偶和闭合面压力的总合力可以为零。
        scale = math.fsum(
            math.hypot(*(deck.loads.get((n, d), 0.0) for d in range(1, 4)))
            for n in sorted({n for n, _ in deck.loads})
        )
        reaction = _dat(files["mod.dat"], deck, vectors, scale)
        applied = [
            math.fsum(v for (_, d), v in deck.loads.items() if d == axis)
            for axis in range(1, 4)
        ]
        error = (
            math.hypot(*(x + y for x, y in zip(applied, reaction, strict=True))) / scale
        )
        if applied != model.applied_n or error > 0.001:
            raise ValueError("静力载荷与支承反力不平衡。")
        energy = (
            math.fsum(v * vectors[n - 1][d - 1] for (n, d), v in deck.loads.items())
            / 2000
        )
        mises = list(map(_mises, tensors))
        displacement = [math.hypot(*v) for v in vectors]
        peak = max(displacement)
        stress = max(mises)
        result = Results(
            applied_n=applied,
            reaction_n=reaction,
            balance_error=error,
            max_displacement_mm=peak,
            max_displacement_node=displacement.index(peak) + 1,
            max_mises_mpa=stress,
            max_mises_node=mises.index(stress) + 1,
            strain_energy_j=energy,
            frd_sha256=sha256(raw).hexdigest(),
        )
        if not full:
            return result, None
        triangles, faces, sides = _surface(deck)
        field = FieldData(
            frd_sha256=result.frd_sha256,
            nodes=model.nodes,
            elements=model.elements,
            element_type=model.element_type,
            points=[[n, *p] for n, p in enumerate(deck.points, 1)],
            cells=[conn for _, conn in deck.cells],
            triangles=triangles,
            triangle_faces=faces,
            triangle_sides=sides,
            displacement_mm=[list(u) for u in vectors],
            stress_mpa=tensors,
            mises_mpa=mises,
        )
        return result, field
    except (StopIteration, LookupError, ArithmeticError) as exc:
        raise ValueError("静力场数据不完整或数值异常。") from exc


def read_field(run: Path, model: Frozen, deck: Deck) -> FieldData:
    _, field = _read(run, model, deck, full=True)
    assert field is not None
    return field


def extract(run: Path, model: Frozen, deck: Deck) -> Results:
    return _read(run, model, deck, full=False)[0]
