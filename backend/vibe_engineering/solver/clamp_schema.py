"""两体螺栓夹紧。连接器规范量沿用 B6 的 SI，其余量为 mm、N、MPa。"""

from hashlib import sha256
from typing import Self

from pydantic import Field, field_serializer, model_validator

from .assembly_schema import MAX_PAIRS, Interface, Review
from .connector import Connector, ConnectorSet, Selection
from .contact_geometry import Digest, Label, MeshRef, Strict
from .joint_schema import XYZ, Link, Transfer
from .spatial_schema import Candidate as SpatialCandidate


class EvidenceError(ValueError):
    """可呈现的夹紧结果核验诊断。"""


class Candidate(SpatialCandidate):
    def fingerprint(self) -> str:
        return sha256(
            b"clamp-v1:"
            + self.model_dump_json(
                include=set(Candidate.model_fields) - {"candidate_sha256"}
            ).encode()
        ).hexdigest()


class Conditions(MeshRef):
    candidate_sha256: Digest
    young_mpa: float = Field(ge=100, le=1e6)
    poisson: float = Field(ge=0, le=0.45)
    support_face: Label
    load_face: Label
    force_n: XYZ
    confirmed: bool
    pairs: list[Review] = Field(min_length=1, max_length=MAX_PAIRS)
    connectors: list[Connector] = Field(min_length=1, max_length=256)

    @field_serializer("connectors")
    def _serialize(self, items: list[Connector]) -> list[dict[str, object]]:
        # B6 禁止把未启用的字段作为显式 null 回传。
        return [item.model_dump(exclude_none=True) for item in items]

    @model_validator(mode="after")
    def _check(self) -> Self:
        ConnectorSet(mesh_id=self.mesh_id, connectors=self.connectors)
        if not self.confirmed or not all(p.confirmed for p in self.pairs):
            raise ValueError("请逐对复核接触并确认连接器、材料、支承和外载。")
        return self


class Frozen(Candidate):
    model_id: str = Field(pattern=r"^clamp-[a-f0-9]{64}$")
    settings: Conditions
    input_sha256: Digest
    nodes: Label
    elements: Label
    constrained_dofs: Label
    auxiliary_nodes: Label
    spring_elements: Label
    equations: Label
    active: list[Selection]
    links: list[Link]
    lock_nodes: dict[str, Label]
    penalty_n_mm3: float = Field(gt=0)

    def identity(self) -> str:
        # 输入摘要之外也封住作用区、局部坐标、刚度及调节节点的映射。
        return (
            "clamp-"
            + sha256(self.model_dump_json(exclude={"model_id"}).encode()).hexdigest()
        )


class Contact(Interface):
    force_n: XYZ
    contact_force_n: float = Field(ge=0)
    contact_area_mm2: float = Field(ge=0)
    contact_points: int = Field(ge=0)
    max_pressure_mpa: float = Field(ge=0)
    max_overclosure_mm: float = Field(ge=0)
    separated: bool


class ConnectorResult(Transfer):
    adjustment_mm: float | None
    elastic_extension_mm: float | None


class Stage(Strict):
    max_displacement_mm: float = Field(gt=0)
    balance_error: float = Field(ge=0, le=0.001)
    reaction_n: XYZ
    applied_n: XYZ
    iterations: Label
    contact_points: int = Field(ge=0)
    max_overclosure_mm: float = Field(ge=0)
    pairs: list[Contact] = Field(min_length=1)
    connectors: list[ConnectorResult] = Field(min_length=1)


class Results(Stage):
    preload: Stage
