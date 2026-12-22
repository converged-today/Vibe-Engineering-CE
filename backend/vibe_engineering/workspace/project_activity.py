"""工程总序号 = 到该处的会话事件数 + 执行记录数。无需回填或重编号历史保存点。"""

import sqlite3
from datetime import UTC, datetime
from hashlib import sha256
from typing import Any

from .project_events import EventLog, ResyncRequired
from .project_state import Conflict, _canonical, decode

type Row = dict[str, Any]


class RequestIdReused(Exception):
    pass


def _enabled(db: sqlite3.Connection) -> bool:
    return any(
        r[1] == "activity_count" for r in db.execute("PRAGMA table_info(project)")
    )


def check_available(db: sqlite3.Connection, request_id: str | None) -> None:
    if (
        request_id
        and _enabled(db)
        and db.execute(
            "SELECT 1 FROM activity WHERE request_id=?", (request_id,)
        ).fetchone()
    ):
        raise RequestIdReused


class Activity:
    """调用方持有与会话相同的工程读事务或写锁。追加顺序不等于事件发生时间。"""

    def __init__(self, db: sqlite3.Connection, project: str, revision: int) -> None:
        self.db, self.project, self.revision = db, project, revision
        self.log = EventLog(db, project)
        self.saved = self.log.cursor(revision)
        self.count = 0
        if _enabled(db):
            self.count = db.execute("SELECT activity_count FROM project").fetchone()[0]
            last = db.execute(
                "SELECT * FROM activity ORDER BY seq DESC LIMIT 1"
            ).fetchone()
            if not last or last[1] != self.count or last[0] > self.head:
                raise OSError("工程执行记录游标损坏")
            self._checked(last)

    @property
    def head(self) -> int:
        return self.saved + self.count

    def _checked(self, row: tuple[Any, ...]) -> Row:
        seq, number, key, request, _slot, raw, checksum = row
        if (
            not 0 < number <= seq
            or sha256(_canonical([self.project, *row[:-1]])).digest() != checksum
        ):
            raise OSError("执行记录校验失败")
        data = decode(raw.encode())
        if (
            not isinstance(data, dict)
            or data["id"] != key
            or data["request_id"] != request
        ):
            raise OSError("执行记录身份错误")
        return {**data, "seq": seq}

    def _page(self, after: int, end: int) -> list[Row]:
        # 只读当前页，以及前一条执行记录确定的序号偏移。旧库无需创建表。
        before = 0
        extra: dict[int, Row] = {}
        if self.count:
            prior = self.db.execute(
                "SELECT * FROM activity WHERE seq<=? ORDER BY seq DESC LIMIT 1",
                (after,),
            ).fetchone()
            if prior:
                self._checked(prior)
                before = prior[1]
            for row in self.db.execute(
                "SELECT * FROM activity WHERE seq>? AND seq<=? ORDER BY seq",
                (after, end),
            ):
                if row[1] != before + len(extra) + 1:
                    raise OSError("工程执行记录不完整")
                extra[row[0]] = self._checked(row)
        need = end - after - len(extra)
        entries = self.log._entries(after - before, need) if need else []
        if len(entries) != need:
            raise OSError("工程保存记录不完整")
        saved = iter(entries)
        items: list[Row] = []
        for seq in range(after + 1, end + 1):
            if seq in extra:
                items.append(extra[seq])
            else:
                event = next(saved)
                items.append(
                    {
                        "seq": seq,
                        "kind": "session.saved",
                        "id": sha256(_canonical([self.project, event])).hexdigest(),
                        "request_id": event["request_id"],
                        "checkpoint": event["revision"],
                        "at": event["created_at"],
                        "systems": event["systems"],
                        "session_seq": event["seq"],
                    }
                )
        return items

    def page(
        self, after: int | None, limit: int, topic: str | None, anchor: str | None
    ) -> Row:
        if after is None:
            after = max(0, self.head - limit)
        if not 0 <= after <= self.head:
            raise ResyncRequired
        if anchor and (not after or self._page(after - 1, after)[0]["id"] != anchor):
            raise ResyncRequired
        end = min(after + limit, self.head)
        items = self._page(after, end)
        return {
            "project_id": self.project,
            "revision": self.revision,
            "session_cursor": self.saved,
            "head": self.head,
            "after": after,
            "cursor": end,
            "anchor": items[-1]["id"] if items else anchor,
            "has_more": end < self.head,
            "events": [
                e for e in items if not topic or e["kind"].startswith(topic + ".")
            ],
        }

    def preflight(self, request: str, expected: int) -> Row | None:
        if self.db.execute(
            "SELECT 1 FROM checkpoint WHERE request_id=?", (request,)
        ).fetchone():
            raise RequestIdReused
        if self.count:
            prior = self.db.execute(
                "SELECT * FROM activity WHERE request_id=? LIMIT 1", (request,)
            ).fetchone()
            if prior:
                item = self._checked(prior)
                if item["kind"] != "project.synced" or item["checkpoint"] != expected:
                    raise RequestIdReused
                return item
        if self.revision != expected:
            raise Conflict(self.revision)
        return None

    def _append(self, data: Row) -> None:
        request = data["request_id"]
        slot = data["kind"]
        if slot in {"job.completed", "job.canceled", "job.failed", "job.incomplete"}:
            slot = "job.terminal"
        if slot.startswith("result."):
            slot = data["extraction_id"]
        if slot == "mesh.target_canceled":
            slot += "." + data["target"]
        if slot.startswith("mesh."):
            # 一个准备计划可以由同一命令登记多个独立的网格任务。
            slot += "." + data["ticket_id"]
        prior = self.db.execute(
            "SELECT * FROM activity WHERE request_id=? AND slot=?", (request, slot)
        ).fetchone()
        if prior:
            if self._checked(prior) != {**data, "seq": prior[0]}:
                raise RequestIdReused
            return
        if self.db.execute(
            "SELECT 1 FROM checkpoint WHERE request_id=?", (request,)
        ).fetchone():
            raise RequestIdReused
        owner = self.db.execute(
            "SELECT * FROM activity WHERE request_id=? LIMIT 1", (request,)
        ).fetchone()
        if owner:
            item = self._checked(owner)
            identity = (
                ("plan_id", "system_id", "node_id", "catalog")
                if "plan_id" in data
                else ("ticket_id", "job_id")
            )
            if any(item.get(k) != data.get(k) for k in (*identity, "checkpoint")):
                raise RequestIdReused
        self.count += 1
        fields = (
            self.head,
            self.count,
            data["id"],
            request,
            slot,
            _canonical(data).decode(),
        )
        checksum = sha256(_canonical([self.project, *fields])).digest()
        self.db.execute(
            "INSERT INTO activity VALUES(?,?,?,?,?,?,?)", (*fields, checksum)
        )

    def sync(self, request: str, expected: int, records: list[Row]) -> Row:
        old = self.preflight(request, expected)
        if old:
            return old
        if not self.count:
            self.db.execute(
                "ALTER TABLE project ADD COLUMN activity_count INTEGER NOT NULL DEFAULT 0"
            )
            self.db.execute(
                "CREATE TABLE activity(seq INTEGER PRIMARY KEY, number INTEGER NOT NULL UNIQUE,"
                "event_id TEXT UNIQUE NOT NULL, request_id TEXT NOT NULL, slot TEXT NOT NULL,"
                "content TEXT NOT NULL, digest BLOB NOT NULL, UNIQUE(request_id,slot)) STRICT"
            )
        start = self.head
        for row in records:
            self._append(row)
        command = {
            "id": sha256(
                _canonical([self.project, "project.synced", request, expected])
            ).hexdigest(),
            "kind": "project.synced",
            "request_id": request,
            "checkpoint": expected,
            "at": datetime.now(UTC).isoformat(),
            "added": self.head - start,
        }
        self._append(command)
        self.db.execute("UPDATE project SET activity_count=?", (self.count,))
        saved = self.preflight(request, expected)
        if saved != {**command, "seq": self.head}:
            raise OSError("工程执行记录回读失败")
        return saved
