"""个人工作台工程。仅 SQLite 已提交的登记可见，读取历史不会执行会话内容。"""

import json
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import NamedTuple, Self
from uuid import UUID, uuid4

from vibe_engineering.workspace.project_files import (
    MAX_BODY_BYTES,
    ProjectFiles,
    entry,
    publish_path,
    sync_directory,
    transaction,
    write_file,
)
from vibe_engineering.workspace.project_state import decode, encode_state


class Conflict(Exception):
    def __init__(self, revision: int) -> None:
        self.revision = revision


class MissingCheckpoint(Exception):
    pass


class Checkpoint(NamedTuple):
    revision: int
    sha256: str
    size: int
    created_at: str
    request_id: str | None

    def digest(self, project_id: str) -> bytes:
        return sha256(json.dumps([project_id, *self]).encode()).digest()

    @classmethod
    def verified(
        cls,
        row: tuple[int, str, int, str, str | None, bytes],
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

    _select = (
        "SELECT revision, sha256, size, created_at, request_id, digest FROM checkpoint"
    )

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
        self, revision: int, body: bytes, created_at: str, request_id: str | None
    ) -> None:
        fingerprint = self.files.publish(body)
        point = Checkpoint(revision, fingerprint, len(body), created_at, request_id)
        self.db.execute(
            "INSERT INTO checkpoint VALUES(?,?,?,?,?,?)",
            (*point, point.digest(self.project_id)),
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

    def save(self, expected: int, body: bytes, request_id: str | None) -> int:
        if self.revision:
            self.read(self.revision)
        if request_id:
            receipt = self.db.execute(
                "SELECT revision FROM checkpoint WHERE request_id=?", (request_id,)
            ).fetchone()
            if receipt:
                if receipt[0] != expected + 1 or self.read(receipt[0]) != body:
                    raise Conflict(self.revision)
                return expected + 1
        if expected != self.revision:
            raise Conflict(self.revision)
        self.register(expected + 1, body, datetime.now(UTC).isoformat(), request_id)
        return expected + 1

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
    def _open(self, *, write: bool = False) -> Iterator[_Project]:
        self.files.check()
        with transaction(self.files.database, mode="rw" if write else "query") as db:
            rows = db.execute("SELECT id, revision FROM project").fetchall()
            if len(rows) != 1:
                raise OSError("工程标识缺失")
            project_id, revision = rows[0]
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

    def save(self, expected: int, body: bytes, request_id: str | None = None) -> int:
        if not self._exists():
            previous = self._legacy()
            current = previous[0].revision if previous else 0
            if current != expected:
                raise Conflict(current)
            self._initialize(previous)
        with self._open(write=True) as project:
            return project.save(expected, body, request_id)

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
