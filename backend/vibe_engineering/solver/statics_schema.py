"""独立实体线弹性静力。长度 mm，力 N，应力与弹性模量 MPa。"""

import math
from dataclasses import dataclass
from itertools import pairwise
from typing import Annotated, Literal, Self
from unicodedata import category

from pydantic import Field, model_validator

from .contact_geometry import Digest, Label, MeshRef, Strict
from .model_input import Deck

type XYZ = Annotated[list[float], Field(min_length=3, max_length=3)]
type IDs = Annotated[list[Label], Field(min_length=1)]
type Tet = Literal["C3D4", "C3D10"]
type Young = Annotated[float, Field(ge=100, le=1e6)]
type Poisson = Annotated[float, Field(ge=0, le=0.45)]
type Density = Annotated[float, Field(gt=0)]


def _absent(value: object) -> bool:
    return value is None


class _Elastic(Strict):
    young_mpa: Young
    poisson: Poisson
    density_kg_m3: Density | None = Field(default=None, exclude_if=_absent)

    @model_validator(mode="after")
    def _density(self) -> Self:
        if "density_kg_m3" in self.model_fields_set and self.density_kg_m3 is None:
            raise ValueError("不用密度时须省略该项。")
        return self


class _Origin(Strict):
    body: Label
    name: str
    source: str

    @model_validator(mode="after")
    def _text(self) -> Self:
        if any(
            not v.strip()
            or any(category(c) in {"Cc", "Cf", "Cs", "Zl", "Zp"} for c in v)
            for v in (self.name, self.source)
        ):
            raise ValueError("材料名称和来源须为非空可显示文字。")
        return self


class Constant(_Elastic, _Origin):
    pass


class Point(_Elastic):
    temperature_c: float


class Curve(_Origin):
    curve: list[Point] = Field(min_length=2)

    @model_validator(mode="after")
    def _check(self) -> Self:
        for left, right in pairwise(self.curve):
            if left.temperature_c >= right.temperature_c:
                raise ValueError("材料曲线温度须严格递增。")
            if (left.density_kg_m3 is None) != (right.density_kg_m3 is None):
                raise ValueError("材料曲线须全部填写密度或全部省略。")
        return self


class Gravity(Strict):
    acceleration_m_s2: float
    direction: XYZ

    @model_validator(mode="after")
    def _check(self) -> Self:
        if (
            not self.acceleration_m_s2
            or not any(self.direction)
            or not math.isfinite(math.hypot(*self.direction))
        ):
            raise ValueError("重力加速度和方向向量均须非零。")
        return self


class Resolved(_Elastic):
    body: Label
    volume_mm3: float = Field(gt=0)
    gravity_n: XYZ


class Face(Strict):
    id: Label
    body: Label
    kind: str
    side_count: Label
    node_count: Label
    area_mm2: float = Field(gt=0)
    center_mm: XYZ


class Candidate(MeshRef):
    mesh_sha256: Digest
    topology_sha256: Digest
    candidate_sha256: Digest
    bodies: list[Label]
    element_type: Tet
    faces: list[Face]


class Force(Strict):
    kind: Literal["force"]
    faces: IDs
    force_n: XYZ


class Pressure(Strict):
    kind: Literal["pressure"]
    faces: IDs
    pressure_mpa: float = Field(ge=1e-9, le=1e6)


type Load = Annotated[Force | Pressure, Field(discriminator="kind")]


class Conditions(MeshRef):
    candidate_sha256: Digest
    # 旧工况的键顺序、JSON 和输入摘要必须保持不变。
    young_mpa: Young | None = Field(default=None, exclude_if=_absent)
    poisson: Poisson | None = Field(default=None, exclude_if=_absent)
    materials: list[Constant | Curve] | None = Field(
        default=None, min_length=1, max_length=64, exclude_if=_absent
    )
    temperature_c: float | None = Field(default=None, exclude_if=_absent)
    gravity: Gravity | None = Field(default=None, exclude_if=_absent)
    support_faces: IDs
    loads: list[Load] = Field(max_length=64)
    confirmed: bool

    @model_validator(mode="after")
    def _verify(self) -> Self:
        if any(getattr(self, key) is None for key in self.model_fields_set):
            raise ValueError("未启用的静力字段须省略。")
        if not self.loads and not self.gravity:
            raise ValueError("请添加面载荷或重力。")
        if self.materials is None:
            if (
                self.young_mpa is None
                or self.poisson is None
                or self.temperature_c is not None
                or self.gravity is not None
            ):
                raise ValueError("请填写完整的材料参数，重力或温度需按实体分配材料。")
        else:
            if self.young_mpa is not None or self.poisson is not None:
                raise ValueError("按实体分配材料时不能再填写全局材料。")
            if len({m.body for m in self.materials}) != len(self.materials):
                raise ValueError("同一实体不能重复分配材料。")
            curves = [m for m in self.materials if isinstance(m, Curve)]
            if bool(curves) != (self.temperature_c is not None):
                raise ValueError("存在材料曲线时须填写温度，其余情况请省略。")
            for curve in curves:
                if (
                    self.temperature_c is None
                    or not curve.curve[0].temperature_c
                    <= self.temperature_c
                    <= curve.curve[-1].temperature_c
                ):
                    raise ValueError(f"实体 {curve.body} 的温度超出材料曲线范围。")
            if self.gravity and any(
                (m.curve[0] if isinstance(m, Curve) else m).density_kg_m3 is None
                for m in self.materials
            ):
                raise ValueError("重力要求全部实体均提供密度。")
        if not self.confirmed:
            raise ValueError("请先核对支承、材料和载荷。")
        fixed = set(self.support_faces)
        if len(fixed) != len(self.support_faces):
            raise ValueError("支承面不能重复。")
        for load in self.loads:
            if len(set(load.faces)) != len(load.faces) or fixed.intersection(
                load.faces
            ):
                raise ValueError("同组加载面不能重复，也不能与固定面相同。")
            if isinstance(load, Force) and not 1e-6 <= math.hypot(*load.force_n) <= 1e9:
                raise ValueError("合力大小须在 1e-6 到 1e9 N 之间。")
        return self


class Frozen(Candidate):
    model_id: str = Field(pattern=r"^statics-[a-f0-9]{64}$")
    settings: Conditions
    input_sha256: Digest
    nodes: Label
    elements: Label
    constrained_dofs: Label
    applied_n: XYZ
    support_nodes: Label
    loaded_nodes: Label
    resolved_materials: list[Resolved] | None = Field(default=None, exclude_if=_absent)


@dataclass
class StaticDeck(Deck):
    # 仅保存在由原始网格与拓扑重建的 deck 中，票据不携带大数组。
    face_ids: dict[tuple[int, int], int]
    node_bodies: list[int]
    element_bodies: list[int]
    volumes: list[float]


class Results(Strict):
    applied_n: XYZ
    reaction_n: XYZ
    balance_error: float = Field(ge=0, le=0.001)
    max_displacement_mm: float = Field(gt=0)
    max_displacement_node: Label
    max_mises_mpa: float = Field(ge=0)
    max_mises_node: Label
    strain_energy_j: float = Field(gt=0)
    frd_sha256: Digest


class FieldData(Strict):
    frd_sha256: Digest
    nodes: Label
    elements: Label
    element_type: Tet
    points: list[list[int | float]]
    cells: list[list[int]]
    triangles: list[list[int]]
    triangle_faces: list[int]
    triangle_sides: list[list[int]]
    displacement_mm: list[XYZ]
    stress_mpa: list[Annotated[list[float], Field(min_length=6, max_length=6)]]
    mises_mpa: list[float]
