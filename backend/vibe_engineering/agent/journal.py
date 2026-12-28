"""本机助手记录与工程隔离。只存活动摘要、确认过的经验和请求索引，不存授权。"""

import json
import sqlite3
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field

from vibe_engineering.workspace.project_files import entry, transaction
from vibe_engineering.workspace.project_state import decode


class Memory(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", str_strip_whitespace=True)
    id: str = Field(default="", max_length=64)
    revision: int = Field(ge=0, lt=2**31)
    title: str = Field(min_length=1, max_length=160)
    condition: str = Field(min_length=1, max_length=1000)
    evidence: str = Field(min_length=1, max_length=2000)
    content: str = Field(min_length=1, max_length=4000)
    active: bool


class Journal:
    @staticmethod
    def lookup(
        root: Path, scope: str, request: str
    ) -> tuple[bool, dict[str, Any] | None]:
        """只读原请求。缺库或损坏不能当作未登记，禁止在此创建助手目录和表。"""
        path = root / "assistant.sqlite3"
        if not entry(root, directory=True) or not entry(path):
            raise OSError("无法核对原请求。")
        if any(
            entry(path.with_name(path.name + suffix))
            for suffix in ("-journal", "-wal", "-shm")
        ):
            raise OSError("助手数据库正在变更或尚待恢复。")
        with transaction(path) as db:
            row = db.execute(
                "SELECT result FROM calls WHERE scope=? AND request=?",
                (scope, request),
            ).fetchone()
            if not row or row[0] is None:
                return bool(row), None
            result = decode(row[0].encode())
            if (
                not isinstance(result, dict)
                or not db.execute(
                    "SELECT 1 FROM calls WHERE scope=? AND request=? AND result IS NULL",
                    (scope, result.get("message_id")),
                ).fetchone()
            ):
                raise ValueError("原请求缺少来源消息。")
            return True, result

    def __init__(self, root: Path):
        self.path = root / "assistant.sqlite3"
        with closing(sqlite3.connect(self.path)) as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS activity(
                    scope TEXT, time TEXT, id TEXT, action TEXT, status TEXT, detail TEXT);
                CREATE INDEX IF NOT EXISTS recent ON activity(scope);
                CREATE TABLE IF NOT EXISTS defaults(
                    scope TEXT, kind TEXT, id TEXT, digest TEXT, PRIMARY KEY(scope,kind));
                CREATE TABLE IF NOT EXISTS memory(
                    scope TEXT, id TEXT, revision INTEGER, data TEXT,
                    PRIMARY KEY(scope,id,revision));
                CREATE TABLE IF NOT EXISTS calls(
                    scope TEXT, request TEXT, fingerprint TEXT, result TEXT,
                    PRIMARY KEY(scope,request));
            """)

    def record(
        self, scope: str, plugin: str, action: str, status: str, detail: str = ""
    ) -> None:
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute(
                "INSERT INTO activity VALUES(?,?,?,?,?,?)",
                (
                    scope,
                    datetime.now(UTC).isoformat(timespec="seconds"),
                    plugin,
                    action,
                    status,
                    detail,
                ),
            )

    def recent(self, scope: str) -> list[dict[str, Any]]:
        with closing(sqlite3.connect(self.path)) as db:
            db.row_factory = sqlite3.Row
            return [
                dict(row)
                for row in db.execute(
                    "SELECT time,id,action,status,detail FROM activity WHERE scope=? ORDER BY rowid DESC LIMIT 40",
                    (scope,),
                )
            ]

    def defaults(self, scope: str) -> set[tuple[str, str]]:
        with closing(sqlite3.connect(self.path)) as db:
            return set(
                db.execute("SELECT id,digest FROM defaults WHERE scope=?", (scope,))
            )

    def connection_revision(self, scope: str) -> int:
        # A prior confirmation must not survive a disconnect and reinstall,
        # even when all current switches are back in their original positions.
        with closing(sqlite3.connect(self.path)) as db:
            row = db.execute(
                """SELECT coalesce(max(rowid),0) FROM activity
                WHERE scope=? AND status='成功'
                AND action IN ('enable','disable','uninstall','default','codex-connect')""",
                (scope,),
            ).fetchone()
            return int(row[0])

    def select(
        self,
        scope: str,
        plugin: str,
        digest: str,
        kind: str | None = None,
        *,
        preserve: bool = False,
    ) -> None:
        with closing(sqlite3.connect(self.path)) as db, db:
            if kind:
                if preserve:
                    db.execute("BEGIN IMMEDIATE")
                    existing = db.execute(
                        "SELECT id,digest FROM defaults WHERE scope=? AND kind=?",
                        (scope, kind),
                    ).fetchone()
                    if existing and existing != (plugin, digest):
                        raise ValueError("项目默认 CLI 已变化，请在插件中核对。")
                db.execute(
                    "INSERT OR REPLACE INTO defaults VALUES(?,?,?,?)",
                    (scope, kind, plugin, digest),
                )
            else:
                db.execute(
                    "DELETE FROM defaults WHERE scope=? AND id=? AND digest=?",
                    (scope, plugin, digest),
                )

    def remember(self, scope: str, item: Memory) -> dict[str, Any]:
        if bool(item.id) != bool(item.revision):
            raise ValueError("请核对经验标识和基版。")
        entry = item.model_dump()
        key = item.id or uuid4().hex
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            current = db.execute(
                "SELECT MAX(revision) FROM memory WHERE scope=? AND id=?", (scope, key)
            ).fetchone()[0]
            if (current or 0) != item.revision:
                raise ValueError("经验已更新或来源不匹配，请重新打开。")
            entry.update(id=key, revision=item.revision + 1)
            db.execute(
                "INSERT INTO memory VALUES(?,?,?,?)",
                (scope, key, entry["revision"], json.dumps(entry)),
            )
        return entry

    def memories(self, scope: str, active_only: bool) -> list[dict[str, Any]]:
        with closing(sqlite3.connect(self.path)) as db:
            rows = db.execute(
                """SELECT data FROM memory m WHERE scope=? AND revision=(
                SELECT MAX(revision) FROM memory WHERE scope=m.scope AND id=m.id)
                ORDER BY rowid DESC""",
                (scope,),
            )
            return [
                entry
                for (data,) in rows
                if (entry := json.loads(data))["active"] or not active_only
            ]

    def reserve(
        self, scope: str, request: str, fingerprint: str
    ) -> tuple[bool, dict[str, Any] | None]:
        """执行前占号。上次退出前未收回执时禁止重新调用。"""
        with closing(sqlite3.connect(self.path)) as db, db:
            inserted = db.execute(
                "INSERT OR IGNORE INTO calls VALUES(?,?,?,NULL)",
                (scope, request, fingerprint),
            ).rowcount
            previous, result = db.execute(
                "SELECT fingerprint,result FROM calls WHERE scope=? AND request=?",
                (scope, request),
            ).fetchone()
            if previous != fingerprint:
                raise ValueError("此请求号已用于其他操作。")
            return bool(inserted), json.loads(result) if result else None

    def finish(self, scope: str, request: str, result: dict[str, Any]) -> None:
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute(
                "UPDATE calls SET result=? WHERE scope=? AND request=?",
                (json.dumps(result), scope, request),
            )
