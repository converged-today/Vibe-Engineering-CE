"""个人工作台工程。仅 SQLite 已提交的登记可见，读取历史不会执行会话内容。"""

import json
import sqlite3
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import NamedTuple, Self
from uuid import UUID, uuid4

from vibe_engineering.workspace.project_activity import check_available
from vibe_engineering.workspace.project_events import (
    EventLog,
    ResyncRequired,
    SessionChanges,
    changed_scope,
)
from vibe_engineering.workspace.project_files import (
    MAX_BODY_BYTES,
    MAX_CHECKPOINT_BYTES,
    ProjectFiles,
    entry,
    publish_path,
    sync_directory,
    transaction,
    write_file,
)
from vibe_engineering.workspace.project_objects import (
    ObjectIndex,
    describe,
    resolve_nodes,
)
from vibe_engineering.workspace.project_state import (
    Conflict,
    SessionPatch,
    decode,
    encode_state,
)

__all__ = [
    "Checkpoint",
    "CheckpointTooLarge",
    "Conflict",
    "MissingCheckpoint",
    "ProjectStore",
    "ResyncRequired",
]


class MissingCheckpoint(Exception):
    pass


class CheckpointTooLarge(Exception):
    pass


class Checkpoint(NamedTuple):
    revision: int
    sha256: str
    size: int
    created_at: str
    request_id: str | None
    patch_sha256: str | None = None

    def digest(self, project_id: str) -> bytes:
        # 原 PUT 和迁入保存点沿用原始校验格式，PATCH 另核对请求摘要。
        fields = self[:-1] if self.patch_sha256 is None else self
        return sha256(json.dumps([project_id, *fields]).encode()).digest()

    @classmethod
    def verified(
        cls,
        row: tuple[int, str, int, str, str | None, str | None, bytes],
        project_id: str,
        db: sqlite3.Connection,
    ) -> Self:
        point = cls(*row[:-1])
        if point.digest(project_id) != row[-1]:
            raise OSError("工程保存点登记损坏")
        # 仅回读主键可能看不到部分回滚后丢失的唯一索引项。
        if point.request_id is not None and db.execute(
            "SELECT revision FROM checkpoint WHERE request_id=?", (point.request_id,)
        ).fetchall() != [(point.revision,)]:
            raise OSError("工程保存点请求号索引损坏")
        return point

    def summary(self) -> dict[str, object]:
        return {
            "revision": self.revision,
            "sha256": self.sha256,
            "created_at": self.created_at,
        }


def _manifest(project_id: str) -> bytes:
    return json.dumps(
        {
            "formatVersion": "1.0",
            "projectId": project_id,
            "metadata": "data/project.sqlite",
        },
        sort_keys=True,
    ).encode()


@dataclass
class _Project:
    files: ProjectFiles
    db: sqlite3.Connection
    project_id: str
    revision: int

    def __post_init__(self) -> None:
        self.objects = ObjectIndex(self.db, self.project_id)
        self._has_patch = any(
            row[1] == "patch_sha256"
            for row in self.db.execute("PRAGMA table_info(checkpoint)")
        )

    @property
    def _select(self) -> str:
        column = "patch_sha256" if self._has_patch else "NULL"
        return (
            "SELECT revision, sha256, size, created_at, request_id, "
            f"{column}, digest FROM checkpoint"
        )

    def receipt(self, request_id: str) -> Checkpoint | None:
        row = self.db.execute(
            self._select + " WHERE request_id=?", (request_id,)
        ).fetchone()
        return Checkpoint.verified(row, self.project_id, self.db) if row else None

    def read(self, revision: int) -> bytes:
        row = self.db.execute(
            self._select + " WHERE revision=?",
            (revision,),
        ).fetchone()
        if row is None:
            if revision == self.revision:
                raise OSError("当前修订缺少保存点")
            raise MissingCheckpoint
        point = Checkpoint.verified(row, self.project_id, self.db)
        return self.files.read(point.sha256, point.size)

    def register(
        self,
        revision: int,
        body: bytes,
        created_at: str,
        request_id: str | None,
        patch_sha256: str | None = None,
    ) -> None:
        if patch_sha256 is not None and not self._has_patch:
            # 旧库只在首次成功增量写入时扩展，列与回执一起提交或回滚。
            self.db.execute("ALTER TABLE checkpoint ADD COLUMN patch_sha256 TEXT")
            self._has_patch = True
        fingerprint = self.files.publish(body)
        point = Checkpoint(
            revision, fingerprint, len(body), created_at, request_id, patch_sha256
        )
        columns = "revision, sha256, size, created_at, request_id, digest"
        values = (*point[:-1], point.digest(self.project_id))
        if self._has_patch:
            self.db.execute(
                f"INSERT INTO checkpoint({columns}, patch_sha256) VALUES(?,?,?,?,?,?,?)",
                (*values, patch_sha256),
            )
        else:
            self.db.execute(
                f"INSERT INTO checkpoint({columns}) VALUES(?,?,?,?,?,?)", values
            )
        updated = self.db.execute(
            "UPDATE project SET revision=? WHERE id=? AND revision=?",
            (revision, self.project_id, self.revision),
        )
        if (
            updated.rowcount != 1
            or self.db.execute("SELECT id, revision FROM project").fetchall()
            != [(self.project_id, revision)]
            or self.read(revision) != body
        ):
            raise OSError("工程回读不一致")

    def commit_session(
        self,
        changes: SessionChanges,
        body: bytes,
        request_id: str | None,
        patch_sha256: str | None = None,
    ) -> int:
        revision = self.revision + 1
        check_available(self.db, request_id)
        stamp = datetime.now(UTC).isoformat()
        if patch_sha256 is None:
            self.register(revision, body, stamp, request_id)
        else:
            self.register(revision, body, stamp, request_id, patch_sha256)
        objects = self.objects.append(revision, changes.objects)
        EventLog(self.db, self.project_id).append(revision, changes.encode(objects))
        return revision

    def save(self, expected: int, body: bytes, request_id: str | None) -> int:
        head = self.read(self.revision) if self.revision else None
        if request_id:
            receipt = self.receipt(request_id)
            if receipt:
                if (
                    receipt.patch_sha256 is not None
                    or receipt.revision != expected + 1
                    or self.read(receipt.revision) != body
                ):
                    raise Conflict(self.revision)
                return expected + 1
        if expected != self.revision:
            raise Conflict(self.revision)
        changes = changed_scope(
            head, body, initial=self.objects.start() is None, project_id=self.project_id
        )
        return self.commit_session(changes, body, request_id)

    def recovery(self) -> dict[str, object]:
        points: list[dict[str, object]] = []
        damaged: list[int] = []
        referenced: set[str] = set()
        verified: set[tuple[str, int]] = set()
        head_found = self.revision == 0
        for row in self.db.execute(self._select + " ORDER BY revision DESC"):
            if row[0] == self.revision:
                head_found = True
            referenced.add(row[1])
            try:
                point = Checkpoint.verified(row, self.project_id, self.db)
                key = point.sha256, point.size
                if key not in verified:
                    self.files.read(*key)
                    verified.add(key)
            except OSError:
                damaged.append(row[0])
                continue
            points.append(point.summary())
        if not head_found:
            damaged.insert(0, self.revision)
        return {
            "revision": self.revision,
            "checkpoints": points,
            "damaged": damaged,
            "pending": self.files.pending(referenced),
        }


class ProjectStore:
    def __init__(self, workspace: Path) -> None:
        self.root = workspace.resolve()
        self.manifest = self.root / "project.vibe"
        self.files = ProjectFiles(self.root / "data")

    def _exists(self) -> bool:
        if entry(self.files.data, directory=True) is not None:
            return True
        if entry(self.manifest) is not None:
            # 建库竞争时目录可能刚刚发布。入口孤立则拒绝回退到旧会话。
            if entry(self.files.data, directory=True) is None:
                raise OSError("工程元数据库缺失")
            return True
        return False

    def _legacy(self) -> tuple[Checkpoint, bytes] | None:
        path = self.root / "personal.sqlite3"
        info = entry(path)
        if info is None:
            return None
        with transaction(path) as db:
            row = db.execute(
                "SELECT revision, body, digest FROM session WHERE id=1"
            ).fetchone()
        if (
            not row
            or type(row[0]) is not int
            or row[0] <= 0
            or not isinstance(row[1], bytes)
            or not 0 < len(row[1]) <= MAX_BODY_BYTES
            or row[2] != sha256(str(row[0]).encode() + b":" + row[1]).digest()
        ):
            raise OSError("旧会话完整性检查失败")
        revision, body, _ = row
        # 即使校验和匹配，未知结构也不能迁成有效的工程保存点。
        encode_state(decode(body))
        # 旧表未存保存时间，使用原 SQLite 文件的修改时间，保留原始字节及序号。
        date = datetime.fromtimestamp(info.st_mtime, UTC).isoformat()
        return Checkpoint(
            revision, sha256(body).hexdigest(), len(body), date, None
        ), body

    def _initialize(self, previous: tuple[Checkpoint, bytes] | None) -> None:
        # 先在私有同卷目录完整建库。并发创建者只会有一个成功发布非空 data。
        self.root.mkdir(parents=True, exist_ok=True)
        project_id = str(uuid4())
        with TemporaryDirectory(dir=self.root, prefix=".vibe-init-") as temp:
            files = ProjectFiles(Path(temp) / "data")
            files.staging.mkdir(parents=True)
            files.objects.mkdir(parents=True)
            write_file(files.staging / "project.vibe", _manifest(project_id))
            with transaction(files.database, mode="rwc") as db:
                db.execute(
                    "CREATE TABLE project(id TEXT PRIMARY KEY, revision INTEGER NOT NULL) STRICT"
                )
                db.execute("INSERT INTO project VALUES(?,0)", (project_id,))
                db.execute(
                    "CREATE TABLE checkpoint("
                    "revision INTEGER PRIMARY KEY CHECK(revision>0), "
                    "sha256 TEXT NOT NULL, size INTEGER NOT NULL, created_at TEXT NOT NULL, "
                    "request_id TEXT UNIQUE, digest BLOB NOT NULL) STRICT"
                )
                if previous:
                    point, body = previous
                    _Project(files, db, project_id, 0).register(
                        point.revision, body, point.created_at, None
                    )
            sync_directory(files.staging)
            sync_directory(files.objects.parent)
            sync_directory(files.data)
            try:
                publish_path(files.data, self.files.data)
            except OSError:
                if not self._exists():
                    raise
            sync_directory(self.root)

    @contextmanager
    def _open(
        self, *, write: bool = False, expected_id: str | None = None
    ) -> Iterator[_Project]:
        self.files.check()
        with transaction(self.files.database, mode="rw" if write else "query") as db:
            rows = db.execute("SELECT id, revision FROM project").fetchall()
            if len(rows) != 1:
                raise OSError("工程标识缺失")
            project_id, revision = rows[0]
            if expected_id is not None and expected_id != project_id:
                raise ResyncRequired
            pending = self.files.staging / "project.vibe"
            # 首次建库若在目录发布和入口改名之间退出，已同步的临时入口仍可验证。
            info = entry(pending)
            source = pending if info else self.manifest
            if info and entry(self.manifest):
                raise OSError("工程入口冲突")
            info = info or entry(source)
            if (
                not isinstance(project_id, str)
                or str(UUID(project_id)) != project_id
                or type(revision) is not int
                or revision < 0
                or info is None
                or info.st_size > 1024
                or source.read_bytes() != _manifest(project_id)
                or db.execute(
                    "SELECT coalesce(max(revision),0) FROM checkpoint"
                ).fetchone()[0]
                > revision
            ):
                raise OSError("工程入口或修订不符")
            if source == pending and write:
                publish_path(pending, self.manifest)
                sync_directory(self.root)
                sync_directory(self.files.staging)
            yield _Project(self.files, db, project_id, revision)

    def read(self, revision: int | None = None) -> tuple[int, bytes | None]:
        if self._exists():
            with self._open() as project:
                if revision is not None:
                    return revision, project.read(revision)
                current = project.revision
                return current, project.read(current) if current else None
        previous = self._legacy()
        if revision is not None and (not previous or previous[0].revision != revision):
            raise MissingCheckpoint
        return (previous[0].revision, previous[1]) if previous else (0, None)

    def snapshot(self) -> tuple[int, bytes | None, str | None, int]:
        if not self._exists():
            previous = self._legacy()
            return (
                (previous[0].revision, previous[1], None, 0)
                if previous
                else (0, None, None, 0)
            )
        with self._open() as project:
            revision = project.revision
            head = project.read(revision) if revision else None
            cursor = EventLog(project.db, project.project_id).cursor(revision)
            return revision, head, project.project_id, cursor

    def objects(
        self,
        system_id: str,
        revision: int | None = None,
        project_id: str | None = None,
    ) -> dict[str, object]:
        if not self._exists():
            if project_id is not None:
                raise ResyncRequired
            previous = self._legacy()
            current = previous[0].revision if previous else 0
            if revision is not None and revision != current:
                raise MissingCheckpoint
            return describe(system_id, current, previous[1] if previous else None, None)
        with self._open(expected_id=project_id) as project:
            selected = project.revision if revision is None else revision
            if selected == 0 and project.revision:
                raise MissingCheckpoint
            body = project.read(selected) if selected else None
            return describe(system_id, selected, body, project.objects)

    def object_history(
        self,
        system_id: str,
        object_id: str,
        project_id: str | None = None,
        *,
        after: int = 0,
        limit: int = 50,
    ) -> dict[str, object]:
        if type(after) is not int or after < 0:
            raise ResyncRequired
        if type(limit) is not int or limit <= 0:
            raise ValueError("对象历史分页数量必须为正整数")
        history: list[dict[str, object]]
        if not self._exists():
            if project_id is not None:
                raise ResyncRequired
            previous = self._legacy()
            current = previous[0].revision if previous else 0
            end, history = 0, []
        else:
            with self._open(expected_id=project_id) as project:
                project_id, current = project.project_id, project.revision
                end, history = project.objects.history(
                    system_id, object_id, after, limit
                )
        if after > end:
            raise ResyncRequired
        cursor = after + len(history)
        return {
            "project_id": project_id,
            "revision": current,
            "system_id": system_id,
            "object_id": object_id,
            "cursor": cursor,
            "has_more": cursor < end,
            "history": history,
        }

    def events(
        self, after: int, limit: int, project_id: str | None = None
    ) -> dict[str, object]:
        if type(after) is not int or after < 0:
            raise ResyncRequired
        if type(limit) is not int or limit <= 0:
            raise ValueError("事件分页数量必须为正整数")
        if not self._exists():
            if project_id is not None or after:
                raise ResyncRequired
            return {"project_id": None, "cursor": 0, "has_more": False, "events": []}
        with self._open(expected_id=project_id) as project:
            return EventLog(project.db, project.project_id).page(
                project.revision, after, limit
            )

    def receipt(
        self, request_id: str, project_id: str | None = None
    ) -> dict[str, object] | None:
        if not self._exists():
            if project_id is not None:
                raise ResyncRequired
            return None
        with self._open(expected_id=project_id) as project:
            point = project.receipt(request_id)
            if point is None:
                return None
            project.read(point.revision)
            log = EventLog(project.db, project.project_id)
            seq = log.sequence(point.revision) if log.cursor(project.revision) else None
            return {
                "project_id": project.project_id,
                "revision": point.revision,
                "request_id": request_id,
                "method": "PATCH" if point.patch_sha256 else "PUT",
                "event_seq": seq,
                "fingerprint": point.patch_sha256 or point.sha256,
            }

    def save(
        self,
        expected: int,
        body: bytes,
        request_id: str | None = None,
        *,
        project_id: str | None = None,
    ) -> int:
        if not self._exists():
            if project_id is not None:
                raise ResyncRequired
            previous = self._legacy()
            current = previous[0].revision if previous else 0
            if current != expected:
                raise Conflict(current)
            self._initialize(previous)
        with self._open(write=True, expected_id=project_id) as project:
            return project.save(expected, body, request_id)

    def patch(
        self,
        patch: SessionPatch,
        request_id: str,
        validate: Callable[[bytes], None],
        *,
        project_id: str | None = None,
    ) -> int:
        # 不在 SQLite 写锁下读取大型 CAD。核验期间若已有其它提交，重新合并并复核。
        for _ in range(8):
            existing = self._exists()
            if existing:
                with self._open(expected_id=project_id) as project:
                    project_id = project.project_id
                    initial = project.objects.start() is None
                    revision = project.revision
                    head = project.read(revision) if revision else None
                    receipt = project.receipt(request_id)
                    if receipt:
                        if receipt.patch_sha256 != patch.fingerprint:
                            raise Conflict(revision)
                        if receipt.revision != revision:
                            project.read(receipt.revision)
                        return receipt.revision
                    try:
                        resolved = resolve_nodes(
                            patch, revision, head, project.read, project.objects
                        )
                        body = resolved.merge(revision, head, project.read)
                    except MissingCheckpoint as exc:
                        raise Conflict(revision) from exc
                previous = None
            else:
                if project_id is not None:
                    raise ResyncRequired
                initial = True
                previous = self._legacy()
                revision = previous[0].revision if previous else 0
                head = previous[1] if previous else None
                if patch.expected != revision:
                    raise Conflict(revision)

                resolved = resolve_nodes(patch, revision, head)
                body = resolved.merge(revision, head)
            if len(body) > MAX_CHECKPOINT_BYTES:
                raise CheckpointTooLarge
            changes = changed_scope(
                head, resolved, initial=initial, project_id=project_id
            )
            validate(body)
            if not existing:
                self._initialize(previous)
            with self._open(write=True, expected_id=project_id) as project:
                if project.revision != revision:
                    continue
                if revision and project.read(revision) != head:
                    raise OSError("保存期间工程内容变更")
                return project.commit_session(
                    changes, body, request_id, patch.fingerprint
                )
        raise Conflict(project.revision)

    def recovery(self) -> dict[str, object]:
        if self._exists():
            with self._open() as project:
                return project.recovery()
        previous = self._legacy()
        return {
            "revision": previous[0].revision if previous else 0,
            "checkpoints": [previous[0].summary()] if previous else [],
            "damaged": [],
            "pending": {"staged": 0, "unreferenced": 0},
        }
