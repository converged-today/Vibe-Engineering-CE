"""空间装配接触。长度 mm、合力 N、应力 MPa，向量均为全局 XYZ。"""

from typing import Literal

from pydantic import Field

from .assembly_schema import MAX_PAIRS, Direction, Interface, Review
from .contact_geometry import Digest, Label, Strict


class Face(Strict):
    face: Label
    body: Label
    area_mm2: float = Field(gt=0)


class Pair(Interface):
    master_body: Label
    slave_body: Label
    area_mm2: float = Field(gt=0)
    gap_mm: float
    curved: bool
    facets: Label


class Candidate(Strict):
    mesh_id: Digest
    mesh_sha256: Digest
    topology_sha256: Digest
    candidate_sha256: Digest
    bodies: list[Label]
    pairs: list[Pair]
    support_face: Label
    load_face: Label
    faces: list[Face]


class Conditions(Strict):
    mesh_id: Digest
    candidate_sha256: Digest
    pairs: list[Review] = Field(min_length=1, max_length=MAX_PAIRS)
    support_face: Label
    load_face: Label
    mode: Literal["force", "displacement"]
    vector: Direction
    young_mpa: float = Field(ge=100, le=1e6)
    poisson: float = Field(ge=0, le=0.45)
    confirmed: bool


class Frozen(Candidate):
    model_id: str = Field(pattern=r"^spatial-[a-f0-9]{64}$")
    settings: Conditions
    input_sha256: Digest
    nodes: Label
    elements: Label
    constrained_dofs: Label
    origin_mm: Direction
    penalty_n_mm3: float = Field(gt=0)


class Transfer(Interface):
    force_n: Direction
    contact_force_n: float = Field(gt=0)
    contact_area_mm2: float = Field(gt=0)
    contact_points: Label
    max_pressure_mpa: float = Field(gt=0)
    max_overclosure_mm: float = Field(gt=0)


class Results(Strict):
    max_displacement_mm: float = Field(gt=0)
    balance_error: float = Field(ge=0, le=0.001)
    reaction_n: Direction
    applied_n: Direction
    iterations: Label
    contact_points: Label
    max_overclosure_mm: float = Field(gt=0)
    pairs: list[Transfer] = Field(min_length=1)
