"""初始正间隙接触。单位 mm、N、MPa，向量均在全局 XYZ 坐标系。"""

from pydantic import Field

from .assembly_schema import MAX_PAIRS, Direction, Interface, Review
from .contact_geometry import Digest, Label, Strict
from .spatial_schema import Face

INCREMENTS = 10
PENALTY_FACTOR = 100.0


class Pair(Interface):
    master_body: Label
    slave_body: Label
    area_mm2: float = Field(gt=0)
    gap_mm: float = Field(gt=0)
    max_gap_mm: float = Field(gt=0)
    curved: bool
    facets: Label
    master_facets: Label
    slave_facets: Label


class Candidate(Strict):
    mesh_id: Digest
    mesh_sha256: Digest
    topology_sha256: Digest
    candidate_sha256: Digest
    bodies: list[Label]
    pairs: list[Pair] = Field(min_length=1, max_length=MAX_PAIRS)
    support_face: Label
    load_face: Label
    faces: list[Face]


class Conditions(Strict):
    mesh_id: Digest
    candidate_sha256: Digest
    pairs: list[Review] = Field(min_length=1, max_length=MAX_PAIRS)
    support_face: Label
    load_face: Label
    vector: Direction
    young_mpa: float = Field(ge=100, le=1e6)
    poisson: float = Field(ge=0, le=0.45)
    confirmed: bool


class Frozen(Candidate):
    model_id: str = Field(pattern=r"^gap-[a-f0-9]{64}$")
    settings: Conditions
    input_sha256: Digest
    nodes: Label
    elements: Label
    constrained_dofs: Label
    penalty_n_mm3: float = Field(gt=0)


class Transfer(Interface):
    closed: bool
    force_n: Direction
    contact_force_n: float = Field(ge=0)
    contact_area_mm2: float = Field(ge=0)
    contact_points: int = Field(ge=0)
    max_pressure_mpa: float = Field(ge=0)
    max_overclosure_mm: float = Field(ge=0)
    min_gap_mm: float


class State(Strict):
    max_displacement_mm: float = Field(gt=0)
    balance_error: float = Field(ge=0, le=0.001)
    reaction_n: Direction
    applied_n: Direction
    iterations: Label
    contact_points: int = Field(ge=0)
    max_overclosure_mm: float = Field(ge=0)
    pairs: list[Transfer] = Field(min_length=1)


class Increment(State):
    increment: Label
    time: float = Field(gt=0, le=1)
    vector: Direction
    residual_percent: float = Field(ge=0, le=0.5)


class Results(State):
    history: list[Increment] = Field(min_length=INCREMENTS, max_length=INCREMENTS)
