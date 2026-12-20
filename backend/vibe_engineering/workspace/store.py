"""本地工程读写。每个工作区独立保存，写入前重读并校验调用方版本。"""

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from pydantic import ValidationError

from vibe_engineering.core.errors import Refused
from vibe_engineering.flow.demo import example_project
from vibe_engineering.flow.models import Project
from vibe_engineering.flow.operations import Change, apply
from vibe_engineering.flow.verification import evaluate


class FlowStore:
    def __init__(self, root: Path) -> None:
        self.root = root.resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self.path = self.root / "flow.sqlite3"
        with self._transaction() as db:
            # 在同一写锁下检查并初始化空库。已有库缺项目记录时由 _read 拒绝。
            db.execute("BEGIN IMMEDIATE")
            if db.execute("PRAGMA schema_version").fetchone()[0] != 0:
                return
            db.execute(
                "CREATE TABLE project(id INTEGER PRIMARY KEY CHECK(id=1), body TEXT NOT NULL)"
            )
            db.execute(
                "INSERT INTO project VALUES(1, ?)",
                (example_project().model_dump_json(),),
            )

    @contextmanager
    def _transaction(self) -> Iterator[sqlite3.Connection]:
        if not self.path.resolve().is_relative_to(self.root):
            raise Refused(
                "INVALID_PATH", "工程文件指向工作区外。", "请使用独立的本地工作区。"
            )
        db = sqlite3.connect(self.path)
        try:
            with db:
                yield db
        finally:
            db.close()

    @staticmethod
    def _read(db: sqlite3.Connection) -> Project:
        row = db.execute("SELECT body FROM project WHERE id=1").fetchone()
        try:
            if row is not None:
                project = Project.model_validate_json(row[0])
                if not project.history or project.history[-1].summary == evaluate(
                    project
                ):
                    return project
        except ValidationError:
            pass
        raise Refused(
            "INVALID_PROJECT",
            "工程记录缺失或与最新判定不符。",
            "请核对工作区或恢复备份。",
        )

    def read(self) -> Project:
        with self._transaction() as db:
            return self._read(db)

    def commit(self, command: Change) -> Project:
        with self._transaction() as db:
            db.execute("BEGIN IMMEDIATE")
            changed = apply(self._read(db), command)
            db.execute(
                "UPDATE project SET body=? WHERE id=1", (changed.model_dump_json(),)
            )
            saved = self._read(db)
            if saved != changed:
                raise Refused(
                    "MISMATCH", "写入回读不一致，已回滚。", "请检查磁盘和工作区。"
                )
            return saved
