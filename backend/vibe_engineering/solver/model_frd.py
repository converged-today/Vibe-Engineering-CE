"""自带 INP 与 STEP 实体共用的 CalculiX 2.24 FRD 场读取器。"""

import math
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from .model_input import Deck, Vector


def vector(row: bytes, node: int) -> Vector:
    if len(row) != 49 or row[:3] != b" -1" or int(row[3:13]) != node:
        raise ValueError
    xyz = float(row[13:25]), float(row[25:37]), float(row[37:49])
    if not all(map(math.isfinite, xyz)):
        raise ValueError
    return xyz


def check_mesh(mesh: bytes, deck: Deck) -> None:
    # FRD 的网格和位移场统一使用生成后的连续编号。
    header, _, rest = mesh.partition(b"    2C")
    points, _, cells = rest.partition(b"    3C")
    if b"1UVE personal solid" not in header or b"Version 2.24" not in header:
        raise ValueError
    lines = points.splitlines()
    if int(lines[0].split()[0]) != len(deck.points) or lines[-1].strip() != b"-3":
        raise ValueError
    for i, (row, point) in enumerate(zip(lines[1:-1], deck.points, strict=True), 1):
        for x, expected in zip(vector(row, i), point, strict=True):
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


def displacement_fields(
    frd: bytes, deck: Deck, frequencies: list[float]
) -> list[Vector]:
    if not frd.rstrip().endswith(b" 9999"):
        raise ValueError
    mesh, *frames = frd.rstrip().removesuffix(b" 9999").split(b"    1PSTEP")
    check_mesh(mesh, deck)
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
        vectors = [vector(row, n) for n, row in enumerate(lines[index + 6 : -1], 1)]
        if not any(any(v) for v in vectors) or any(
            vectors[n - 1][d - 1] for n, d in deck.fixed
        ):
            raise ValueError
    return vectors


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


def static_fields(frd: bytes, deck: Deck) -> tuple[list[Vector], list[list[float]]]:
    if not frd.rstrip().endswith(b" 9999"):
        raise ValueError("静力结果未完整写入。")
    marker = b"    1PSTEP"
    mesh, disp, stress, error = frd.rstrip().removesuffix(b" 9999").split(marker)
    # 复用原生网格、节点位移和支承校验，完整应力帧与误差帧另行按 FRD 固定列读取。
    vectors = displacement_fields(mesh + marker + disp + b" 9999", deck, [])
    if [line.split()[:2] for line in disp.splitlines()[3:7]] != [
        [b"-5", b"D1"],
        [b"-5", b"D2"],
        [b"-5", b"D3"],
        [b"-5", b"ALL"],
    ]:
        raise ValueError("位移场分量不符合 XYZ 约定。")
    tensors = _rows(
        stress, 2, len(vectors), b"STRESS", b"SXX SYY SZZ SXY SYZ SZX".split()
    )
    _rows(error, 3, len(vectors), b"ERROR", [b"STR(%)"])
    return vectors, tensors


def mises(t: list[float]) -> float:
    x, y, z, xy, yz, zx = t
    return math.sqrt(
        ((x - y) ** 2 + (y - z) ** 2 + (z - x) ** 2) / 2 + 3 * (xy**2 + yz**2 + zx**2)
    )


class StressPeak(BaseModel):
    """全域 FRD 节点平均张量的 Mises 峰值。相邻单元仅用于定位。"""

    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)

    max_mises: float = Field(ge=0)
    node_id: int = Field(gt=0)
    element_ids: list[int] = Field(min_length=1)
    normalized_node_id: int = Field(gt=0)
    normalized_element_ids: list[int] = Field(min_length=1)
    components: list[float] = Field(min_length=6, max_length=6)
    region: Literal["all_nodes"]
    averaging: Literal["ccx_nodal_components"]
    source: Literal["mod.frd"]
    frd_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")


def peak_stress(deck: Deck, tensors: list[list[float]], digest: str) -> StressPeak:
    labels = deck.stress_labels
    if (
        deck.analysis != "static"
        or labels is None
        or len(tensors) != len(deck.points)
        or len(labels.nodes) != len(deck.points)
        or len(labels.elements) != len(deck.cells)
    ):
        raise ValueError("应力场与输入编号不一致。")
    values = list(map(mises, tensors))
    peak = max(values)
    node = values.index(peak) + 1
    elements = [i for i, (_, conn) in enumerate(deck.cells, 1) if node in conn]
    return StressPeak(
        max_mises=peak,
        node_id=labels.nodes[node - 1],
        element_ids=[labels.elements[i - 1] for i in elements],
        normalized_node_id=node,
        normalized_element_ids=elements,
        components=tensors[node - 1],
        region="all_nodes",
        averaging="ccx_nodal_components",
        source="mod.frd",
        frd_sha256=digest,
    )
