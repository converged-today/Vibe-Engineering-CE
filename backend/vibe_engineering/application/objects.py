"""工作区对象只读查询。对象版本与设计版本、工程保存点序号分别返回。"""

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

ProjectId = Annotated[
    str, Field(pattern=r"^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$")
]


Identifier = Annotated[str, Field(min_length=1, max_length=1024, pattern=r"\S")]
Change = Literal["created", "updated", "deleted", "baseline"]


class ObjectsQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")
    system_id: Identifier
    revision: int | None = Field(default=None, gt=0, lt=2**63)


class HistoryQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")
    system_id: Identifier
    object_id: Identifier
    after: int = Field(default=0, ge=0, lt=2**63)
    limit: int = Field(default=50, ge=1, le=100)


class ObjectChange(BaseModel):
    system_id: str
    object_id: str
    version: int
    change: Change


class RelationChange(BaseModel):
    system_id: str
    source_id: str
    target_id: str
    kind: Literal["reference", "data"]
    change: Literal["created", "updated", "deleted"]


class Movement(BaseModel):
    system_id: str
    object_id: str
    kind: Literal["parent", "position"]


class ObjectInfo(BaseModel):
    object_id: str
    name: str | None
    type: str | None
    parent: str | None
    rev: str | None
    sha256: str
    version: int | None
    changed_revision: int | None


class ObjectsPage(BaseModel):
    project_id: ProjectId | None
    revision: int
    system_id: str
    indexed: bool
    objects: list[ObjectInfo]


class HistoryEntry(BaseModel):
    revision: int
    version: int
    change: Change
    sha256: str | None


class HistoryPage(BaseModel):
    project_id: ProjectId | None
    revision: int
    system_id: str
    object_id: str
    cursor: int
    has_more: bool
    history: list[HistoryEntry]
