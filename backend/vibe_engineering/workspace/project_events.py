"""会话变更日志。与保存点共享事务，日志只保留变更范围，不复制系统内容。"""

import sqlite3
from dataclasses import dataclass
from hashlib import sha256
from typing import Any

from vibe_engineering.workspace import project_domain, project_transactions
from vibe_engineering.workspace.project_objects import ObjectDelta, prepare_objects
from vibe_engineering.workspace.project_state import (
    SessionPatch,
    _canonical,
    _metadata,
    decode,
)


class ResyncRequired(Exception):
    """工程已切换或游标无效，需要重新获取完整快照。"""


@dataclass(frozen=True)
class SessionChanges:
    systems: list[str]
    metadata_changed: bool
    index_changed: bool
    objects: list[ObjectDelta]
    relations: list[dict[str, Any]]
    movements: list[dict[str, Any]]
    domain_changes: list[dict[str, Any]]

    def encode(self, changes: list[dict[str, object]]) -> str:
        return _canonical(
            {
                "systems": self.systems,
                "metadata_changed": self.metadata_changed,
                "index_changed": self.index_changed,
                "object_changes": changes,
                "relation_changes": self.relations,
                "movements": self.movements,
                "domain_changes": self.domain_changes,
            }
        ).decode()


def changed_scope(
    before: bytes | None,
    after: bytes | SessionPatch,
    *,
    initial: bool,
    project_id: str | None = None,
) -> SessionChanges:
    old = decode(before) if before else {}
    if not isinstance(old, dict):
        raise OSError("工作台保存点结构损坏")
    previous = old.get("states", {})
    if isinstance(after, SessionPatch):
        # PATCH 已完成合并校验，只有显式传入的部分可能变化。
        current = after.states
        keys = current.keys()
        metadata, index = after.metadata, after.index
    else:
        new = decode(after)
        if not isinstance(new, dict):
            raise OSError("工作台保存点结构损坏")
        current = new["states"]
        keys = previous.keys() | current.keys()
        metadata, index = _metadata(new), new["index"]
    systems = sorted(
        key
        for key in keys
        if _canonical(previous.get(key)) != _canonical(current.get(key))
    )
    relations = []
    movements = []
    domain: list[dict[str, Any]] = []
    for key in systems:
        links, moves = project_transactions.changes(
            key, previous.get(key), current.get(key)
        )
        relations.extend(links)
        movements.extend(moves)
        domain.extend(
            project_domain.changes(key, previous.get(key), current.get(key), project_id)
        )
    return SessionChanges(
        systems,
        metadata is not None and _canonical(_metadata(old)) != _canonical(metadata),
        index is not None and old.get("index") != index,
        prepare_objects(
            previous,
            current,
            systems,
            initial=initial,
            patch=isinstance(after, SessionPatch),
        ),
        relations,
        movements,
        domain,
    )


@dataclass(frozen=True)
class EventLog:
    db: sqlite3.Connection
    project_id: str

    def cursor(self, revision: int) -> int:
        # 旧库的读操作不建表。首次新保存时游标从 1 开始，与历史修订号无关。
        if not any(
            row[1] == "event_cursor"
            for row in self.db.execute("PRAGMA table_info(project)")
        ):
            return 0
        cursor = self.db.execute("SELECT event_cursor FROM project").fetchone()[0]
        last = self.db.execute(
            "SELECT seq, revision FROM session_event ORDER BY seq DESC LIMIT 1"
        ).fetchone()
        if (
            cursor <= 0
            or last != (cursor, revision)
            or not self._entries(cursor - 1, 1)
        ):
            raise OSError("工程事件游标损坏")
        return int(cursor)

    def append(self, revision: int, changes: str) -> None:
        cursor = self.cursor(revision - 1)
        if cursor == 0:
            self.db.execute(
                "ALTER TABLE project ADD COLUMN event_cursor INTEGER NOT NULL DEFAULT 0"
            )
            self.db.execute(
                "CREATE TABLE session_event("
                "seq INTEGER PRIMARY KEY CHECK(seq>0), revision INTEGER UNIQUE NOT NULL, "
                "changes TEXT NOT NULL, digest BLOB NOT NULL) STRICT"
            )
        request_id, created_at = self.db.execute(
            "SELECT request_id, created_at FROM checkpoint WHERE revision=?",
            (revision,),
        ).fetchone()
        seq = cursor + 1
        digest = self._digest(seq, revision, request_id, created_at, changes)
        self.db.execute(
            "INSERT INTO session_event VALUES(?,?,?,?)",
            (seq, revision, changes, digest),
        )
        self.db.execute("UPDATE project SET event_cursor=?", (seq,))
        if self.cursor(revision) != seq:
            raise OSError("工程事件回读不一致")

    def _digest(
        self,
        seq: int,
        revision: int,
        request_id: str | None,
        created_at: str,
        changes: str,
    ) -> bytes:
        return sha256(
            _canonical(
                [self.project_id, seq, revision, request_id, created_at, changes]
            )
        ).digest()

    def _entries(self, after: int, limit: int) -> list[dict[str, object]]:
        rows = self.db.execute(
            "SELECT e.seq, e.revision, c.request_id, c.created_at, e.changes, e.digest "
            "FROM session_event e JOIN checkpoint c ON c.revision=e.revision "
            "WHERE e.seq>? ORDER BY e.seq LIMIT ?",
            (after, limit),
        )
        events: list[dict[str, object]] = []
        for seq, revision, request_id, created_at, changes, digest in rows:
            if (
                seq != after + len(events) + 1
                or self._digest(seq, revision, request_id, created_at, changes)
                != digest
            ):
                raise OSError("工程事件登记损坏")
            details = decode(changes.encode())
            if not isinstance(details, dict):
                raise OSError("工程事件内容损坏")
            events.append(
                {
                    "seq": seq,
                    "revision": revision,
                    "request_id": request_id,
                    "kind": "session.saved",
                    "created_at": created_at,
                    "systems": details["systems"],
                    "metadata_changed": details["metadata_changed"],
                    "index_changed": details["index_changed"],
                    "object_changes": details.get("object_changes", []),
                    "relation_changes": details.get("relation_changes", []),
                    "movements": details.get("movements", []),
                    "domain_changes": details.get("domain_changes", []),
                }
            )
        return events

    def sequence(self, revision: int) -> int | None:
        first = self.db.execute(
            "SELECT revision FROM session_event WHERE seq=1"
        ).fetchone()
        if not first:
            raise OSError("缺少首条工程事件")
        if revision < first[0]:
            return None
        row = self.db.execute(
            "SELECT seq FROM session_event WHERE revision=?", (revision,)
        ).fetchone()
        if not row or not self._entries(row[0] - 1, 1):
            raise OSError("缺少保存点事件")
        return int(row[0])

    def page(self, revision: int, after: int, limit: int) -> dict[str, object]:
        end = self.cursor(revision)
        if not 0 <= after <= end:
            raise ResyncRequired
        count = min(end - after, limit)
        events = self._entries(after, count) if count else []
        if len(events) != count:
            raise OSError("工程事件序列不完整")
        return {
            "project_id": self.project_id,
            "cursor": after + count,
            "has_more": after + count < end,
            "events": events,
        }
