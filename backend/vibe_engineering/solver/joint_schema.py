"""B7 连接器线性静力。实体量采用 mm、N、MPa，连接器设置沿用 B6 的 SI。"""

from typing import Annotated, Literal, Self

from pydantic import Field, field_serializer, model_validator

from .connector import Connector, ConnectorSet, Selection
from .contact_geometry import Digest, Label, MeshRef, Strict

type XYZ = Annotated[list[float], Field(min_length=3, max_length=3)]


class Plane(Strict):
    id: Label
    body: Label
    kind: Literal["Plane"] = "Plane"
    side_count: Label
    node_count: Label
    area_mm2: float = Field(gt=0)
    center_mm: XYZ


class Candidate(MeshRef):
    mesh_sha256: Digest
    topology_sha256: Digest
    candidate_sha256: Digest
    bodies: list[Label]
    faces: list[Plane]


class Conditions(MeshRef):
    candidate_sha256: Digest
    young_mpa: float = Field(ge=100, le=1e6)
    poisson: float = Field(ge=0, le=0.45)
    support_face: Label | None
    load_face: Label
    force_n: XYZ
    connectors: list[Connector] = Field(min_length=1, max_length=256)
    confirmed: bool

    @field_serializer("connectors")
    def _serialize(self, items: list[Connector]) -> list[dict[str, object]]:
        # B6 按 fields_set 拒绝隐藏参数，不能将未填的值转成显式 null。
        return [item.model_dump(exclude_none=True) for item in items]

    @model_validator(mode="after")
    def _check(self) -> Self:
        ConnectorSet(mesh_id=self.mesh_id, connectors=self.connectors)
        if not self.confirmed:
            raise ValueError("请先确认连接器、材料、支承与载荷。")
        return self


class Link(Strict):
    """两端在同一中点处的广义相对位移。刚度依次为 xyz 平动、xyz 转动。"""

    id: str
    origin_mm: XYZ
    axis: XYZ
    first: list[Label]  # 接地时为空
    second: list[Label]
    stiffness: list[float | None] = Field(
        min_length=6, max_length=6
    )  # None 刚性、0 自由
    spring_nodes: list[Label] = Field(default_factory=list)


class Frozen(Candidate):
    model_id: str = Field(pattern=r"^joint-[a-f0-9]{64}$")
    settings: Conditions
    input_sha256: Digest
    nodes: Label
    elements: Label
    constrained_dofs: int = Field(ge=0)
    auxiliary_nodes: int = Field(ge=0)
    spring_elements: int = Field(ge=0)
    equations: Label
    active: list[Selection]
    links: list[Link]


class Transfer(Strict):
    id: str
    type: Literal["pin", "bolt"]
    behavior: Literal["RBE2", "RBE3"]
    axial_force_n: float
    shear_force_n: float = Field(ge=0)
    axial_displacement_mm: float
    rotation_rad: float
    torque_nmm: float
    axial_stiffness_n_mm: float | None


class Results(Strict):
    max_displacement_mm: float = Field(gt=0)
    balance_error: float = Field(ge=0, le=0.001)
    reaction_n: XYZ
    connectors: list[Transfer] = Field(min_length=1)
