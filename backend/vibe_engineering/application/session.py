"""工作台会话命令与查询。只处理工程保存点，不执行会话中的作业或授权。"""

from collections.abc import Iterator
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field

from vibe_engineering.application.objects import (
    HistoryPage,
    HistoryQuery,
    Movement,
    ObjectChange,
    ObjectsPage,
    ObjectsQuery,
    ProjectId,
    RelationChange,
)
from vibe_engineering.workspace import project_activity
from vibe_engineering.workspace.portable import (
    BlobStore,
    CorruptBlob,
    Invalid,
    MissingBlob,
    checked_digest,
)
from vibe_engineering.workspace.project import Conflict, ProjectStore
from vibe_engineering.workspace.project_state import SessionPatch, decode, encode_state


class InvalidCommand(Exception):
    pass


class DamagedCAD(Exception):
    pass


class MissingReceipt(Exception):
    pass


RequestIdReused = project_activity.RequestIdReused
RequestId = Annotated[str, Field(pattern=r"^[!-~]{1,128}$")]


class EventQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")
    after: int = Field(default=0, ge=0, lt=2**63)
    limit: int = Field(default=50, ge=1, le=100)


class Receipt(BaseModel):
    model_config = ConfigDict(strict=True)
    project_id: ProjectId
    request_id: RequestId
    revision: int
    method: Literal["PUT", "PATCH"]
    event_seq: int | None


class DomainChange(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    kind: Literal[
        "design.promoted", "assembly.adopted", "result.accepted", "report.locked"
    ]
    system_id: str
    object_id: str
    reference_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    from_revision: str | None = Field(default=None, exclude_if=lambda v: v is None)
    to_revision: str | None = Field(default=None, exclude_if=lambda v: v is None)
    position: str | None = Field(default=None, exclude_if=lambda v: v is None)
    origin: Literal["demo", "external"] | None = Field(
        default=None, exclude_if=lambda v: v is None
    )
    source_id: str | None = Field(default=None, exclude_if=lambda v: v is None)


class SavedEvent(BaseModel):
    model_config = ConfigDict(strict=True)
    seq: int
    revision: int
    request_id: RequestId | None
    kind: Literal["session.saved"]
    created_at: str
    systems: list[str]
    metadata_changed: bool
    index_changed: bool
    object_changes: list[ObjectChange] = Field(default_factory=list)
    relation_changes: list[RelationChange] = Field(default_factory=list)
    movements: list[Movement] = Field(default_factory=list)
    domain_changes: list[DomainChange] = Field(default_factory=list)


class EventPage(BaseModel):
    model_config = ConfigDict(strict=True)
    project_id: ProjectId | None
    cursor: int
    has_more: bool
    events: list[SavedEvent]


@dataclass(frozen=True)
class SessionCommand:
    expected: int
    content: bytes | SessionPatch

    @classmethod
    def parse(cls, method: Literal["PUT", "PATCH"], data: bytearray) -> Self:
        try:
            if method == "PATCH":
                patch = SessionPatch.parse(data)
                return cls(patch.expected, patch)
            payload = decode(data)
            if not isinstance(payload, dict) or payload.keys() != {
                "expected_revision",
                "state",
            }:
                raise ValueError
            expected = payload["expected_revision"]
            if type(expected) is not int or not 0 <= expected < 2**63:
                raise ValueError
            return cls(expected, encode_state(payload["state"]))
        except (ValueError, RecursionError) as exc:
            raise InvalidCommand from exc

    def matches(self, receipt: Receipt, fingerprint: object) -> bool:
        if isinstance(self.content, SessionPatch):
            return receipt.method == "PATCH" and self.content.fingerprint == fingerprint
        return (
            receipt.method == "PUT"
            and receipt.revision == self.expected + 1
            and sha256(self.content).hexdigest() == fingerprint
        )


def _cad_refs(value: object) -> Iterator[str]:
    if isinstance(value, dict):
        if "blob_sha256" in value:
            yield checked_digest(value["blob_sha256"])
        for item in value.values():
            yield from _cad_refs(item)
    elif isinstance(value, list):
        for item in value:
            yield from _cad_refs(item)


@dataclass(frozen=True)
class Snapshot:
    revision: int
    state: object
    cad_damaged: bool
    project_id: str | None
    cursor: int | None


class SessionService:
    def __init__(self, workspace: Path) -> None:
        self._store = ProjectStore(workspace)
        self._cad = BlobStore(workspace)

    def _intact(self, state: object) -> bool:
        try:
            for digest in set(_cad_refs(state)):
                self._cad.verify(digest)
        except (MissingBlob, CorruptBlob, Invalid, OSError):
            return False
        return True

    def snapshot(self, revision: int | None = None) -> Snapshot:
        if revision is None:
            selected, body, project, position = self._store.snapshot()
            cursor: int | None = position
        else:
            selected, body = self._store.read(revision)
            project, cursor = None, None
        state = decode(body) if body else None
        return Snapshot(selected, state, not self._intact(state), project, cursor)

    def recovery(self) -> dict[str, object]:
        return self._store.recovery()

    def _validate(self, body: bytes) -> None:
        if b'"blob_sha256"' in body and not self._intact(decode(body)):
            raise DamagedCAD

    def execute(
        self, command: SessionCommand, request_id: str | None, project_id: str | None
    ) -> tuple[int, str | None]:
        try:
            if isinstance(command.content, SessionPatch):
                if request_id is None:
                    raise InvalidCommand
                revision = self._store.patch(
                    command.content, request_id, self._validate, project_id=project_id
                )
            else:
                self._validate(command.content)
                revision = self._store.save(
                    command.expected, command.content, request_id, project_id=project_id
                )
            # 首次保存前还没有工程 UUID。按原请求绑定后续读写，避免同路径换库。
            if project_id is None and request_id:
                try:
                    project_id = self.receipt(request_id, None, command).project_id
                except MissingReceipt as exc:
                    raise OSError("提交后找不到原请求回执") from exc
            return revision, project_id
        except Conflict:
            # 同号不同载荷和普通版本冲突需要不同的处理提示。
            if request_id:
                record = self._store.receipt(request_id, project_id)
                if record and not command.matches(
                    Receipt.model_validate(record), record["fingerprint"]
                ):
                    raise RequestIdReused from None
            raise

    def receipt(
        self,
        request_id: str,
        project_id: str | None,
        command: SessionCommand | None = None,
    ) -> Receipt:
        record = self._store.receipt(request_id, project_id)
        if record is None:
            raise MissingReceipt
        receipt = Receipt.model_validate(record)
        if command and not command.matches(receipt, record["fingerprint"]):
            raise RequestIdReused
        return receipt

    def events(self, query: EventQuery, project_id: str | None) -> EventPage:
        page = self._store.events(query.after, query.limit, project_id)
        return EventPage.model_validate(page)

    def objects(self, query: ObjectsQuery, project_id: str | None) -> ObjectsPage:
        page = self._store.objects(query.system_id, query.revision, project_id)
        return ObjectsPage.model_validate(page, strict=True)

    def object_history(
        self, query: HistoryQuery, project_id: str | None
    ) -> HistoryPage:
        page = self._store.object_history(
            query.system_id,
            query.object_id,
            project_id,
            after=query.after,
            limit=query.limit,
        )
        return HistoryPage.model_validate(page, strict=True)
