"""本地工程读写。每个工作区独立保存，写入前重读并校验调用方版本。"""

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Literal

from pydantic import ValidationError

from vibe_engineering.core.errors import Refused
from vibe_engineering.flow.demo import example_project
from vibe_engineering.flow.models import Project
from vibe_engineering.flow.operations import Change, apply
from vibe_engineering.flow.verification import evaluate
from vibe_engineering.workspace.legacy_flow import imported, readonly


class FlowStore:
    def __init__(self, root: Path, *, initialize: bool = True) -> None:
        self.root = root.resolve()
        self.path = self.root / "flow.sqlite3"
        # 合成样本需要显式建库。服务与 CLI 仅在首次写入时创建旧库。
        self._opened = False
        if initialize and imported(self.root) is None:
            self._ensure_database()

    def _ensure_database(self) -> None:
        if not self._opened:
            # 初次建库独立提交。首条写命令被拒时也不会遗留空表或空文件。
            with self._transaction("rwc") as db:
                self._initialize(db)
            self._opened = True

    @staticmethod
    def _initialize(db: sqlite3.Connection) -> None:
        db.execute("BEGIN IMMEDIATE")
        if db.execute("PRAGMA schema_version").fetchone()[0] != 0:
            return
        db.execute(
            "CREATE TABLE project(id INTEGER PRIMARY KEY CHECK(id=1), body TEXT NOT NULL)"
        )
        db.execute(
            "INSERT INTO project VALUES(1, ?)", (example_project().model_dump_json(),)
        )

    @contextmanager
    def _transaction(
        self, mode: Literal["ro", "rw", "rwc"]
    ) -> Iterator[sqlite3.Connection]:
        if not self.path.resolve().is_relative_to(self.root):
            raise Refused(
                "INVALID_PATH", "工程文件指向工作区外。", "请使用独立的本地工作区。"
            )
        if mode == "rwc":
            self.root.mkdir(parents=True, exist_ok=True)
        db = sqlite3.connect(self.path.as_uri() + "?mode=" + mode, uri=True)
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
        legacy = imported(self.root)
        if legacy:
            return legacy.project
        if not self._opened and not self.path.exists() and not self.path.is_symlink():
            return example_project()
        with self._transaction("ro") as db:
            project = self._read(db)
            self._opened = True
            return project

    def commit(self, command: Change) -> Project:
        if imported(self.root):
            raise readonly()
        self._ensure_database()
        with self._transaction("rw") as db:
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
