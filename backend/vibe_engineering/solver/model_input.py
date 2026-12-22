"""自包含 INP 子集。只导出重新编号的数值、内部标识和固定卡片。"""

import math
import re
from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import Literal

MAX_INPUT = 2 * 1024 * 1024
MAX_NODES = 12000
MAX_ELEMENTS = 30000
MAX_MODES = 24
TYPES = {"C3D4": 4, "C3D8": 8, "C3D10": 10}
# 每张卡的必需参数和可选参数。没有命令前缀匹配或透传参数。
CARDS = {
    "HEADING": ((), ()),
    "NODE": ((), ("NSET",)),
    "ELEMENT": (("TYPE",), ("ELSET",)),
    "NSET": (("NSET",), ("GENERATE",)),
    "ELSET": (("ELSET",), ("GENERATE",)),
    "MATERIAL": (("NAME",), ()),
    "DENSITY": ((), ()),
    "ELASTIC": ((), ("TYPE",)),
    "SOLID SECTION": (("ELSET", "MATERIAL"), ()),
    "BOUNDARY": ((), ()),
    "STEP": ((), ()),
    "FREQUENCY": ((), ()),
    "STATIC": ((), ()),
    "CLOAD": ((), ()),
    "NODE FILE": ((), ()),
    "EL FILE": ((), ()),
    "END STEP": ((), ()),
}
type Analysis = Literal["frequency", "static"]
type Dof = tuple[int, int]
type Vector = tuple[float, float, float]


class InvalidModel(ValueError):
    """可以直接呈现的导入诊断。"""


@dataclass(frozen=True)
class StressLabels:
    """显式请求静力应力时保留源 INP 编号，顺序与规范化的连续编号一致。"""

    nodes: tuple[int, ...]
    elements: tuple[int, ...]


@dataclass
class Deck:
    normalized: bytes
    analysis: Analysis
    modes: int
    points: list[Vector]
    cells: list[tuple[str, list[int]]]
    fixed: set[Dof]
    loads: dict[Dof, float]
    ignored_materials: tuple[str, ...] = field(default=(), kw_only=True)
    stress_labels: StressLabels | None = field(default=None, kw_only=True)


def _number(token: str) -> float:
    if not re.fullmatch(
        r"[+-]?(?:[0-9]+\.?[0-9]*|\.[0-9]+)(?:[ED][+-]?[0-9]{1,3})?", token
    ):
        raise InvalidModel("需要十进制实数。")
    value = float(token.replace("D", "E"))
    if value == 0 and not re.search("[1-9]", re.split("[DE]", token)[0]):
        return 0.0
    if not 1e-30 <= abs(value) <= 1e30:
        raise InvalidModel("非零实数绝对值须在 1e-30 至 1e30 之间。")
    # CCX 数值字段宽度有限，几何和约束检查使用实际导出精度。
    return float(_fmt(value))


def _fmt(value: float) -> str:
    return format(value, ".14g").upper()


def _id(token: str) -> int:
    if not re.fullmatch(r"[0-9]{1,9}", token) or int(token) == 0:
        raise InvalidModel("编号或阶数须为不超过 9 位的正整数。")
    return int(token)


def _columns(row: str, low: int, high: int) -> list[str]:
    fields = [v.strip() for v in row.removesuffix(",").split(",")]
    if not low <= len(fields) <= high:
        raise InvalidModel("数据列数不符。")
    return fields


def _cards(content: str) -> Iterator[tuple[int, str, dict[str, str], list[str]]]:
    if len(content.encode("utf-8")) > MAX_INPUT:
        raise InvalidModel("INP 超过 2 MiB。")
    key = ""
    line = 0
    options: dict[str, str] = {}
    rows: list[str] = []
    for index, raw in enumerate(
        content.removeprefix("\ufeff").replace("\r\n", "\n").split("\n"), 1
    ):
        if index > 50000 or len(raw) > 256 or not raw.replace("\t", " ").isprintable():
            raise InvalidModel(f"第 {index} 行含控制字符或超过 256 列、50000 行限制。")
        row = raw.strip(" \t")
        if not row or row.startswith("**"):
            continue
        if not row.startswith("*") and key == "HEADING":
            rows.append(row)
            continue
        if not row.isascii():
            raise InvalidModel(f"第 {index} 行仅标题和注释可使用非 ASCII 字符。")
        row = row.upper()
        if not row.startswith("*"):
            if not key:
                raise InvalidModel(f"第 {index} 行缺少关键字。")
            rows.append(row)
            continue
        if key:
            yield line, key, options, rows
        line, options, rows = index, {}, []
        key, *args = [part.strip() for part in row[1:].split(",")]
        if key not in CARDS:
            raise InvalidModel(f"第 {index} 行关键字不受支持，禁止外部引用或执行指令。")
        required, optional = CARDS[key]
        for arg in args:
            name, sep, value = arg.partition("=")
            name, value = name.strip(), value.strip()
            if (
                name not in (*required, *optional)
                or name in options
                or (name == "GENERATE" and sep)
                or (
                    name != "GENERATE"
                    and not re.fullmatch(r"[A-Z_][A-Z0-9_.-]{0,63}", value)
                )
            ):
                raise InvalidModel(f"第 {index} 行 *{key} 参数非法或重复。")
            options[name] = value
        if not all(k in options for k in required):
            raise InvalidModel(f"第 {index} 行 *{key} 缺少参数。")
    if key:
        yield line, key, options, rows


def _det(a: Vector, b: Vector, c: Vector) -> float:
    return (
        a[0] * (b[1] * c[2] - b[2] * c[1])
        + a[1] * (b[2] * c[0] - b[0] * c[2])
        + a[2] * (b[0] * c[1] - b[1] * c[0])
    )


# 在自然坐标中预计算形函数导数。同一单元族的角点、中心和积分点共用权重。
_HEX = (
    (-1, -1, -1),
    (1, -1, -1),
    (1, 1, -1),
    (-1, 1, -1),
    (-1, -1, 1),
    (1, -1, 1),
    (1, 1, 1),
    (-1, 1, 1),
)
_HEX_EDGES = tuple(
    (i, j)
    for i, a in enumerate(_HEX)
    for j, b in enumerate(_HEX)
    if j > i and sum(x != y for x, y in zip(a, b, strict=True)) == 1
)
_TET_EDGES = ((0, 1), (1, 2), (2, 0), (0, 3), (1, 3), (2, 3))
type Gradients = tuple[tuple[float, ...], ...]


def _hex_gradients(scale: float, corner: tuple[int, int, int]) -> Gradients:
    r, s, t = (v * scale for v in corner)
    return (
        tuple(a * (1 + b * s) * (1 + c * t) / 8 for a, b, c in _HEX),
        tuple(b * (1 + a * r) * (1 + c * t) / 8 for a, b, c in _HEX),
        tuple(c * (1 + a * r) * (1 + b * s) / 8 for a, b, c in _HEX),
    )


def _tet_gradients(high: float, i: int) -> Gradients:
    # L0 = 1 - L1 - L2 - L3。前四个基函数是 Li(2Li-1)，其余为 4LiLj。
    weights = [high if j == i else (1 - high) / 3 for j in range(4)]
    result = []
    for axis in (1, 2, 3):
        d = [-1, 0, 0, 0]
        d[axis] = 1
        row = [(4 * l - 1) * dl for l, dl in zip(weights, d, strict=True)]
        row.extend(4 * (d[a] * weights[b] + weights[a] * d[b]) for a, b in _TET_EDGES)
        result.append(tuple(row))
    return tuple(result)


_HEX_SAMPLES = [_hex_gradients(0, _HEX[0])] + [
    _hex_gradients(scale, c) for scale in (1, 1 / math.sqrt(3)) for c in _HEX
]
_TET_SAMPLES = [_tet_gradients(0.25, 0)] + [
    _tet_gradients(high, i)
    for high in (1, (5 + 3 * math.sqrt(5)) / 20)
    for i in range(4)
]


def _positive(a: Vector, b: Vector, c: Vector) -> None:
    det = _det(a, b, c)
    if not math.isfinite(det) or det <= 1e-12 * math.hypot(*a) * math.hypot(
        *b
    ) * math.hypot(*c):
        raise InvalidModel("单元方向错误或近似退化。")


def _geometry(kind: str, points: list[Vector]) -> None:
    if len(set(points)) != len(points):
        raise InvalidModel("单元内有重合节点。")
    # 先减去原点，避免远离坐标原点的薄件在形函数累加时丢失有效位。
    x, y, z = points[0]
    local = [(a - x, b - y, c - z) for a, b, c in points]
    if kind != "C3D8":
        _positive(local[1], local[2], local[3])
        if kind == "C3D4":
            return
        if all(
            2 * local[4 + i][k] == local[a][k] + local[b][k]
            for i, (a, b) in enumerate(_TET_EDGES)
            for k in range(3)
        ):
            return
    for sample in _HEX_SAMPLES if kind == "C3D8" else _TET_SAMPLES:
        jac: list[Vector] = []
        for row in sample:
            a = b = c = 0.0
            for (u, v, w), weight in zip(local, row, strict=True):
                a += weight * u
                b += weight * v
                c += weight * w
            jac.append((a, b, c))
        _positive(*jac)


def _check_edges(cells: list[tuple[str, list[int]]]) -> None:
    """单元混用时，二阶共边必须共享同一个中间节点。允许真实曲边。"""
    mids: dict[tuple[int, int], int] = {}
    owners: dict[int, tuple[int, int]] = {}
    for kind, nodes in cells:
        if kind != "C3D10":
            continue
        for i, (a, b) in enumerate(_TET_EDGES):
            u, v = nodes[a], nodes[b]
            edge = (u, v) if u < v else (v, u)
            mid = nodes[i + 4]
            if (
                mids.setdefault(edge, mid) != mid
                or owners.setdefault(mid, edge) != edge
            ):
                raise InvalidModel("二阶共边与中间节点的对应关系不一致。")
    if not mids:
        return
    for kind, nodes in cells:
        if any(n in owners for n in (nodes[:4] if kind == "C3D10" else nodes)):
            raise InvalidModel("角点与二阶中间节点混用。")
        if kind == "C3D10":
            continue
        for a, b in _HEX_EDGES if kind == "C3D8" else _TET_EDGES:
            u, v = nodes[a], nodes[b]
            if ((u, v) if u < v else (v, u)) in mids:
                raise InvalidModel("一次与二阶单元共边，中间节点不匹配。")


def _support(
    points: list[Vector], cells: list[tuple[str, list[int]]], fixed: set[Dof]
) -> None:
    """每个连通体的支承必须限制三平移、三转动。数量足够也可能全部共线。"""
    parent = list(range(len(points) + 1))

    def root(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for _, nodes in cells:
        first = root(nodes[0])
        for node in nodes[1:]:
            parent[root(node)] = first
    bodies = {root(i) for i in range(1, len(parent))}
    constraints: dict[int, list[Dof]] = {body: [] for body in bodies}
    for node, axis in fixed:
        constraints[root(node)].append((node, axis))
    for body, supports in constraints.items():
        origin = points[body - 1]
        scale = max(
            (math.dist(points[n - 1], origin) for n, _ in supports), default=0.0
        )
        if scale == 0:
            raise InvalidModel("静力模型含缺少独立支承的连通体。")
        basis: list[list[float]] = []
        for node, axis in supports:
            x, y, z = [
                (a - b) / scale for a, b in zip(points[node - 1], origin, strict=True)
            ]
            # 节点刚体位移为 t + ω × r，取被约束的分量并做正交化。
            row = [
                [1.0, 0.0, 0.0, 0.0, z, -y],
                [0.0, 1.0, 0.0, -z, 0.0, x],
                [0.0, 0.0, 1.0, y, -x, 0.0],
            ][axis - 1]
            for v in basis:
                projection = math.sumprod(row, v)
                row = [a - projection * b for a, b in zip(row, v, strict=True)]
            length = math.hypot(*row)
            if length > 1e-10:
                basis.append([a / length for a in row])
            if len(basis) == 6:
                break
        else:
            raise InvalidModel("静力支承仍允许刚体平移或转动。")


def _members(rows: list[str], generate: bool, limit: int) -> Iterator[int]:
    for row in rows:
        values = [_id(token) for token in _columns(row, 1, 32)]
        if generate:
            if len(values) not in (2, 3):
                raise InvalidModel("GENERATE 需要首号、末号和可选步长。")
            first, last, *step = values
            span = range(first, last + 1, step[0] if step else 1)
            if not span or span[-1] != last or len(span) > limit:
                raise InvalidModel("GENERATE 范围无效或过大。")
            yield from span
        else:
            yield from values


@dataclass
class _Material:
    elastic: tuple[float, float] | None = None
    density: float | None = None


class _Input:
    def __init__(self) -> None:
        self.nodes: dict[int, Vector] = {}
        self.elements: dict[int, tuple[str, list[int]]] = {}
        self.nsets: dict[str, set[int]] = {}
        self.elsets: dict[str, set[int]] = {}
        self.sections: dict[str, str] = {}
        self.materials: dict[str, _Material] = {}
        self.material: _Material | None = None
        self.fixed: set[Dof] = set()
        self.loads: dict[Dof, float] = {}
        self.members = 0
        self.phase = "model"
        self.analysis: Analysis = "frequency"
        self.modes = 0
        self.output = False
        self.stress = False

    def card(self, key: str, args: dict[str, str], rows: list[str]) -> None:
        if key not in ("ELASTIC", "DENSITY"):
            self.material = None
        if self.phase == "end":
            raise InvalidModel("只支持单个分析步。")
        if key == "HEADING" and self.phase == "model" and len(rows) <= 1:
            return
        if key == "STEP" and self.phase == "model" and not rows:
            self.phase = "procedure"
            return
        if self.phase == "procedure":
            if key == "FREQUENCY" and len(rows) == 1:
                self.modes = _id(_columns(rows[0], 1, 1)[0])
            elif key == "STATIC" and (
                not rows
                or (
                    len(rows) == 1
                    and list(map(_number, _columns(rows[0], 2, 2))) == [1, 1]
                )
            ):
                self.analysis = "static"
            else:
                raise InvalidModel("STEP 后需要 FREQUENCY 和阶数，或单增量 STATIC。")
            self.phase = "step"
            return
        if key == "BOUNDARY" or (
            key == "CLOAD" and self.phase == "step" and self.analysis == "static"
        ):
            self._conditions(rows, key == "BOUNDARY")
            return
        if self.phase == "step":
            if key == "END STEP" and not rows:
                self.phase = "end"
            elif key == "NODE FILE" and rows in (["U"], ["U,"]) and not self.output:
                self.output = True
            elif (
                key == "EL FILE"
                and self.analysis == "static"
                and rows in (["S"], ["S,"])
                and not self.stress
            ):
                self.stress = True
            else:
                raise InvalidModel(
                    "分析步只支持零位移、NODE FILE 的 U，静力另支持 CLOAD 和 EL FILE 的 S。"
                )
            return
        if key == "MATERIAL" and not rows:
            if args["NAME"] in self.materials or len(self.materials) >= 64:
                raise InvalidModel("材料重复或超过 64 种。")
            self.material = _Material()
            self.materials[args["NAME"]] = self.material
        elif key == "SOLID SECTION" and rows in ([], [","]):
            if args["ELSET"] in self.sections:
                raise InvalidModel("实体截面重复。")
            self.sections[args["ELSET"]] = args["MATERIAL"]
        elif key in ("DENSITY", "ELASTIC") and self.material and len(rows) == 1:
            mat = self.material
            if key == "DENSITY" and mat.density is None:
                mat.density = _number(_columns(rows[0], 1, 1)[0])
                if mat.density <= 0:
                    raise InvalidModel("密度必须为正。")
            elif (
                key == "ELASTIC"
                and mat.elastic is None
                and args.get("TYPE", "ISO") == "ISO"
            ):
                young, nu = map(_number, _columns(rows[0], 2, 2))
                if young <= 0 or not -1 < nu < 0.5:
                    raise InvalidModel("弹性模量必须为正，泊松比须在 -1 与 0.5 之间。")
                mat.elastic = young, nu
            else:
                raise InvalidModel("材料属性重复或类型不受支持。")
        elif key in ("NODE", "ELEMENT", "NSET", "ELSET") and rows:
            self._mesh(key, args, rows)
        else:
            raise InvalidModel("关键字位置错误，数据为空或超出支持范围。")

    def _mesh(self, key: str, args: dict[str, str], rows: list[str]) -> None:
        if key == "NODE":
            for row in rows:
                label, *xyz = _columns(row, 4, 4)
                node = _id(label)
                if node in self.nodes or len(self.nodes) >= MAX_NODES:
                    raise InvalidModel(f"节点号 {node} 重复或超过 {MAX_NODES} 个节点。")
                x, y, z = map(_number, xyz)
                self.nodes[node] = x, y, z
                if "NSET" in args:
                    self.nsets.setdefault(args["NSET"], set()).add(node)
        elif key == "ELEMENT":
            kind = args["TYPE"]
            if kind not in TYPES:
                raise InvalidModel("仅支持 C3D4、C3D8、C3D10 实体单元。")
            n = 1 + TYPES[kind]
            for row in rows:
                number, *nodes = map(_id, _columns(row, n, n))
                if (
                    number in self.elements
                    or len(self.elements) >= MAX_ELEMENTS
                    or len(set(nodes)) != n - 1
                ):
                    raise InvalidModel(
                        f"单元 {number} 编号或连接重复，或超过 {MAX_ELEMENTS} 个单元。"
                    )
                self.elements[number] = kind, nodes
                if "ELSET" in args:
                    self.elsets.setdefault(args["ELSET"], set()).add(number)
        else:
            table = self.nsets if key == "NSET" else self.elsets
            group = table.setdefault(args[key], set())
            for number in _members(
                rows, "GENERATE" in args, MAX_NODES if key == "NSET" else MAX_ELEMENTS
            ):
                self.members += 1
                if self.members > 100000:
                    raise InvalidModel("展开后集合成员总数超过 100000。")
                group.add(number)

    def _conditions(self, rows: list[str], boundary: bool) -> None:
        if not rows:
            raise InvalidModel("约束或载荷为空。")
        for row in rows:
            fields = _columns(row, 2, 4) if boundary else _columns(row, 3, 3)
            target, direction = fields[:2]
            nodes = self.nsets[target] if target in self.nsets else {_id(target)}
            first = last = _id(direction)
            if boundary:
                if len(fields) > 2 and fields[2]:
                    last = _id(fields[2])
                if len(fields) == 4 and _number(fields[3]) != 0:
                    raise InvalidModel("仅支持零位移约束。")
            else:
                force = _number(fields[2])
                if not force:
                    raise InvalidModel("集中力不能为零。")
            if not first <= last <= 3:
                raise InvalidModel("自由度只允许 1 至 3。")
            for node in nodes:
                if node not in self.nodes:
                    raise InvalidModel(f"节点 {node} 不存在。")
                for axis in range(first, last + 1):
                    dof = node, axis
                    if dof in self.fixed or dof in self.loads:
                        raise InvalidModel(
                            f"节点 {node} 自由度 {axis} 约束或载荷重复、冲突。"
                        )
                    if boundary:
                        self.fixed.add(dof)
                    else:
                        self.loads[dof] = force

    def build(self) -> Deck:
        if self.phase != "end" or not self.elements or not self.nodes:
            raise InvalidModel("缺少节点、单元或完整的分析步。")
        if self.analysis == "frequency":
            free_dofs = len(self.nodes) * 3 - len(self.fixed)
            if not 1 <= self.modes <= MAX_MODES or self.modes >= free_dofs:
                raise InvalidModel(
                    f"阶数需在 1 至 {MAX_MODES} 之间且小于剩余自由度数。"
                )
        elif not self.loads or len(self.fixed) < 6:
            raise InvalidModel("静力分析需要集中载荷与充分支承。")
        for groups, mesh in ((self.nsets, self.nodes), (self.elsets, self.elements)):
            for group in groups.values():
                if any(index not in mesh for index in group):
                    raise InvalidModel("集合含未定义的节点或单元。")
        applied: dict[int, str] = {}
        for group_name, material in self.sections.items():
            if group_name not in self.elsets or material not in self.materials:
                raise InvalidModel("实体截面引用未知单元集或材料。")
            for element in self.elsets[group_name]:
                if element in applied:
                    raise InvalidModel(f"单元 {element} 重复赋材。")
                applied[element] = material
        if len(applied) != len(self.elements):
            raise InvalidModel("存在未赋予实体截面的单元。")

        # 规范化编号避免大而稀疏的标签造成求解器按最大号分配内存。
        ids = {node: i for i, node in enumerate(self.nodes, 1)}
        lines = ["*HEADING", "VE personal solid", "*NODE,NSET=ALL"]
        for node, point in self.nodes.items():
            lines.append(f"{ids[node]}," + ",".join(map(_fmt, point)))
        materials = {name: f"M{i}" for i, name in enumerate(self.materials, 1)}
        cells: list[tuple[str, list[int]]] = []
        seen: set[tuple[int, ...]] = set()
        used: set[int] = set()
        previous = ""
        for label, (kind, nodes) in self.elements.items():
            if any(n not in ids for n in nodes):
                raise InvalidModel(f"单元 {label} 引用了缺失节点。")
            signature = tuple(sorted(nodes[:4] if kind == "C3D10" else nodes))
            if signature in seen:
                raise InvalidModel(f"单元 {label} 连接与已有单元重复。")
            seen.add(signature)
            used.update(nodes)
            _geometry(kind, [self.nodes[n] for n in nodes])
            header = f"*ELEMENT,TYPE={kind},ELSET=E{materials[applied[label]]}"
            if header != previous:
                lines.append(header)
                previous = header
            conn = [ids[n] for n in nodes]
            cells.append((kind, conn))
            lines.append(",".join(map(str, [len(cells), *conn])))
        _check_edges(cells)
        if len(used) != len(ids):
            raise InvalidModel("存在未连接到实体单元的孤立节点。")
        # V1 第 04 章只要求已赋给实体的材料具备本分析必需的物性。
        # 完整的未赋材料沿用原编号和导出，以便重建旧作业的字节与摘要。
        assigned = set(applied.values())
        ignored = tuple(name for name in self.materials if name not in assigned)
        for name, mat in self.materials.items():
            if mat.elastic is None or (
                self.analysis == "frequency" and mat.density is None
            ):
                if name not in assigned:
                    continue
                element = next(i for i, material in applied.items() if material == name)
                missing = "各向同性弹性参数" if mat.elastic is None else "模态密度"
                raise InvalidModel(f"单元 {element} 的材料 {name} 缺少{missing}。")
            tag = materials[name]
            lines.extend(
                [f"*MATERIAL,NAME={tag}", "*ELASTIC", ",".join(map(_fmt, mat.elastic))]
            )
            if mat.density is not None:
                lines.extend(["*DENSITY", _fmt(mat.density)])
            if name in assigned:
                lines.append(f"*SOLID SECTION,ELSET=E{tag},MATERIAL={tag}")
        fixed = {(ids[node], axis) for node, axis in self.fixed}
        loads = {(ids[node], axis): f for (node, axis), f in self.loads.items()}
        if fixed:
            lines.append("*BOUNDARY")
            lines.extend(f"{node},{axis},{axis}" for node, axis in sorted(fixed))
        lines.append("*STEP")
        if self.analysis == "frequency":
            lines.extend(["*FREQUENCY", str(self.modes)])
        else:
            _support(list(self.nodes.values()), cells, fixed)
            lines.extend(["*STATIC", "*CLOAD"])
            lines.extend(
                f"{node},{axis},{_fmt(f)}" for (node, axis), f in sorted(loads.items())
            )
            lines.extend(["*NODE PRINT,NSET=ALL", "U,RF"])
        lines.extend(["*NODE FILE", "U"])
        labels = None
        if self.stress:
            lines.extend(["*EL FILE", "S"])
            labels = StressLabels(tuple(self.nodes), tuple(self.elements))
        lines.extend(["*END STEP", ""])
        return Deck(
            "\n".join(lines).encode("ascii"),
            self.analysis,
            self.modes,
            list(self.nodes.values()),
            cells,
            fixed,
            loads,
            ignored_materials=ignored,
            stress_labels=labels,
        )


def parse_model(content: str) -> Deck:
    deck = _Input()
    for line, key, args, rows in _cards(content):
        try:
            deck.card(key, args, rows)
        except InvalidModel as exc:
            raise InvalidModel(f"第 {line} 行 *{key}：{exc}") from exc
    return deck.build()
