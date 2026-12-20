"""装配压紧的网格复核、显式选用与同次运行证据。单位 mm、N、MPa。"""

import math
from typing import Annotated, Literal

from pydantic import Field

from .contact_geometry import Digest, Label, Strict

type Direction = Annotated[list[float], Field(min_length=3, max_length=3)]
MAX_PAIRS = 128


class Interface(Strict):
    master_face: Label
    slave_face: Label


class Pair(Interface):
    master_body: Label
    slave_body: Label
    normal: Direction
    normal_dot: float
    gap_mm: float
    area_mm2: float
    master_area_mm2: float
    slave_area_mm2: float
    partial: bool


class Guide(Strict):
    body: Label
    xy_node: Label
    y_node: Label


class Candidate(Strict):
    mesh_id: Digest
    mesh_sha256: Digest
    topology_sha256: Digest
    candidate_sha256: Digest
    bodies: list[Label]
    pairs: list[Pair]
    support_face: Label
    load_face: Label
    axis: Direction
    guides: list[Guide]

    @property
    def inclined(self) -> bool:
        return any(
            abs(math.sumprod(p.normal, self.axis)) < 1 - 1e-12 for p in self.pairs
        )


class Review(Interface):
    confirmed: bool


class Conditions(Strict):
    mesh_id: Digest
    candidate_sha256: Digest
    pairs: list[Review] = Field(min_length=1, max_length=MAX_PAIRS)
    support_face: Label
    load_face: Label
    guide: Literal["two-point"]
    young_mpa: float = Field(ge=100, le=1e6)
    poisson: float = Field(ge=0, le=0.45)
    force_n: float = Field(gt=0)
    confirmed: bool


class Frozen(Candidate):
    model_id: str = Field(pattern=r"^assembly-[a-f0-9]{64}$")
    settings: Conditions
    input_sha256: Digest
    nodes: Label
    elements: Label
    constrained_dofs: Label
    penalty_n_mm3: float
    origin_mm: Direction
    x_axis: Direction
    y_axis: Direction


class ContactResult(Interface):
    contact_force_n: float
    contact_area_mm2: float
    contact_points: Label
    max_pressure_mpa: float
    max_overclosure_mm: float


class Results(Strict):
    max_displacement_mm: float
    balance_error: float
    reaction_n: float
    iterations: Label
    contact_points: Label
    max_overclosure_mm: float
    pairs: list[ContactResult]
