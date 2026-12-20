"""合成工作台的真实保存边界和隔离回放。仅供 physical_power 独立进程调用。"""

import os
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Never

from physical_power_windows import Record, require, timestamp
from vibe_engineering.workspace import project, project_files, project_state
from vibe_engineering.workspace.project import (
    Conflict,
    ProjectStore,
    _manifest,
    _Project,
)
from vibe_engineering.workspace.project_files import ProjectFiles, entry, transaction

STAGES = ("write", "publish", "register", "committed")


def digest(data: bytes) -> str:
    return sha256(data).hexdigest()


@contextmanager
def _replace(obj: Any, name: str, value: Any) -> Iterator[None]:
    original = getattr(obj, name)
    setattr(obj, name, value)
    try:
        yield
    finally:
        setattr(obj, name, original)


@dataclass(frozen=True)
class Trial:
    token: str
    stage: str

    def body(self, revision: int) -> bytes:
        node = {"id": "sample", "revision": revision, "draft": self.token * 5000}
        return project_state.encode_state(
            {
                "catalog": [[self.token, "AC-016 隔离合成试验"]],
                "systems": [["s", self.token, "合成系统", "S", "model"]],
                "index": "s",
                "states": {"s": {"nodes": [node]}},
            }
        )

    def request(self, revision: int) -> str:
        return f"physical-{self.token}-{revision}"

    def inputs(self) -> dict[str, str]:
        return {self.request(i): digest(self.body(i)) for i in (1, 2, 3)}

    def save(self, store: ProjectStore, n: int) -> int:
        if n == 1 and os.name == "nt":
            # _initialize 从 TemporaryDirectory 返回的字符串重建 Path。
            # 仅在本进程首次建库时保持同一文件路径类型，事务与临时目录不变。
            with _replace(project, "Path", type(store.root)):
                receipt = store.save(0, self.body(1), self.request(1))
        else:
            receipt = store.save(n - 1, self.body(n), self.request(n))
        require(receipt == n, f"保存回执不符，预期 {n}，实际 {receipt}")
        return receipt

    def check_boundary(self, audit: Record) -> None:
        key = digest(self.body(2))
        expected: Record = {
            "expected": 1,
            "request_id": self.request(2),
            "sha256": key,
            "journal_mode": "delete",
            "synchronous": 2,
            "created_at": audit["created_at"],
        }
        timestamp(audit["created_at"])
        if self.stage == "write":
            expected.update(staged_bytes=len(self.body(2)), fsync_start=False)
        else:
            expected.update(published_sha256=key)
            if self.stage in ("register", "committed"):
                expected.update(uncommitted_revision=2)
            if self.stage == "committed":
                expected.update(committed_revision=2)
        require(self.stage in STAGES and expected == audit, "保存停点记录不符")

    def stop(self, store: ProjectStore, wait: Callable[[Record], Never]) -> Never:
        """真实写入路径。仅拦住本进程的第二次保存，不改变数据库配置。"""
        body = self.body(2)
        key = digest(body)
        staged = store.files.staging / f"session-{key}.part"
        target = store.files.location(key)
        audit: Record = {"expected": 1, "request_id": self.request(2), "sha256": key}
        publish, register = ProjectFiles.publish, _Project.register

        def before_sync(fd: int) -> Never:
            require(
                os.path.samestat(os.fstat(fd), staged.stat())
                and staged.read_bytes() == body
                and not target.exists(),
                "未命中暂存文件同步前边界",
            )
            audit.update(staged_bytes=os.fstat(fd).st_size, fsync_start=False)
            # ready.json 复用 write_file，此时仅让审计文件同步。
            with _replace(project_files, "os", os):
                wait(audit)

        def after_publish(files: ProjectFiles, data: bytes) -> str:
            result = publish(files, data)
            require(
                result == key and target.read_bytes() == body and not staged.exists(),
                "发布内容异常",
            )
            audit.update(published_sha256=result)
            if self.stage == "publish":
                wait(audit)
            return result

        def during_register(
            tx: _Project,
            revision: int,
            data: bytes,
            created_at: str,
            request_id: str | None,
        ) -> None:
            require(
                tx.db.in_transaction
                and revision == 2
                and request_id == self.request(2)
                and data == body,
                "登记上下文不符",
            )
            audit.update(
                journal_mode=tx.db.execute("PRAGMA journal_mode").fetchone()[0],
                synchronous=tx.db.execute("PRAGMA synchronous").fetchone()[0],
                created_at=created_at,
            )
            require(
                audit["journal_mode"] == "delete" and audit["synchronous"] >= 2,
                "SQLite 日志或同步模式不符",
            )
            register(tx, revision, data, created_at, request_id)
            require(
                tx.db.in_transaction
                and tx.db.execute("SELECT revision FROM project").fetchall() == [(2,)],
                "未命中提交前边界",
            )
            audit.update(uncommitted_revision=2)
            if self.stage == "register":
                wait(audit)

        # 仅替换 project_files 的 os 引用，审计文件仍独立执行真实 fsync。
        file_os = (
            SimpleNamespace(name=os.name, fsync=before_sync)
            if self.stage == "write"
            else os
        )
        with (
            _replace(project_files, "os", file_os),
            _replace(ProjectFiles, "publish", after_publish),
            _replace(_Project, "register", during_register),
        ):
            self.save(store, 2)
        require(self.stage == "committed" and store.read() == (2, body), "错过停点")
        audit.update(committed_revision=2)
        wait(audit)

    def image(self, source: Path, project_id: str) -> dict[str, bytes | None]:
        """白名单读取原始字节。禁止在原现场打开 SQLite，避免隐式回滚。"""
        first, second = (digest(self.body(i)) for i in (1, 2))
        old = f"data/objects/sha256/{first[:2]}/{first[2:]}"
        new = f"data/objects/sha256/{second[:2]}/{second[2:]}"
        allowed = {"project.vibe", "data/project.sqlite", old}
        if self.stage == "write":
            allowed.add(f"data/staging/session-{second}.part")
        else:
            allowed.add(new)
        if self.stage == "register":
            allowed.add("data/project.sqlite-journal")
        dirs = {
            "data/staging",
            *(p.as_posix() for name in allowed for p in Path(name).parents),
        }
        files: dict[str, bytes | None] = {}

        def scan(folder: Path) -> None:
            require(entry(folder, directory=True), "合成工程目录缺失")
            for path in folder.iterdir():
                name = path.relative_to(source).as_posix()
                if name in dirs:
                    files[name] = None
                    scan(path)
                    continue
                require(name in allowed, "工程包含非试验文件")
                info = entry(path)
                require(info and info.st_size <= 1024 * 1024, "工程文件大小异常")
                files[name] = path.read_bytes()

        scan(source)
        require(files.get("project.vibe") == _manifest(project_id), "合成工程入口不符")
        require(files.get(old) == self.body(1), "合成工程基线内容不符")
        require(files.get("data/project.sqlite"), "元数据库丢失")
        return files

    def inspect(self, store: ProjectStore, head: int, project_id: str) -> Record:
        report: Record = store.recovery()
        with transaction(store.files.database) as db:
            integrity = [r[0] for r in db.execute("PRAGMA integrity_check")]
            require(integrity == ["ok"], f"SQLite 完整性检查失败 {integrity[:2]}")
            require(
                db.execute("PRAGMA journal_mode").fetchone() == ("delete",),
                "日志模式改变",
            )
            require(
                db.execute("SELECT id, revision FROM project").fetchall()
                == [(project_id, head)],
                f"预期工程修订 {head}，实际 {report['revision']}",
            )
            rows = db.execute(
                "SELECT revision, request_id, sha256, size FROM checkpoint "
                "NOT INDEXED ORDER BY revision"
            ).fetchall()
            require(
                rows
                == [
                    (i, self.request(i), digest(self.body(i)), len(self.body(i)))
                    for i in range(1, head + 1)
                ],
                "登记有缺失、重复或载荷不符",
            )
        require(
            report["revision"] == head
            and report["damaged"] == []
            and [p["revision"] for p in report["checkpoints"]]
            == list(range(head, 0, -1)),
            "恢复清单损坏",
        )
        require(store.read() == (head, self.body(head)), "当前修订读取错误")
        for i in range(1, head + 1):
            require(store.read(i) == (i, self.body(i)), f"保存点 {i} 逐字节回读失败")
        report.update(sqlite_integrity_check=integrity, registrations=rows)
        return report

    def replay(self, root: Path, ready: Record, result: Record) -> None:
        """仅在新建副本上允许 SQLite 恢复及重送。原现场与回放前后摘要另行保留。"""
        source, copy = root / "project", root / "replay"
        project_id = ready["project_id"]
        files = self.image(source, project_id)
        result["original"] = {
            k: {"bytes": len(v), "sha256": digest(v)} if v is not None else "dir"
            for k, v in files.items()
        }
        copy.mkdir()
        for name, data in files.items():
            target = copy / name
            if data is None:
                target.mkdir()
            else:
                project_files.write_file(target, data)
        require(self.image(copy, project_id) == files, "回放副本与原现场不一致")
        store = ProjectStore(copy)
        head = 2 if self.stage == "committed" else 1
        result["reopened"] = opened = self.inspect(store, head, project_id)
        pending = {
            "staged": sum(k.endswith(".part") for k in files),
            "unreferenced": sum(
                k.startswith("data/objects/") and v is not None
                for k, v in files.items()
            )
            - head,
        }
        require(opened["pending"] == pending, "待回收清单与现场不一致")
        points = opened["checkpoints"]
        require(points[-1] == ready["baseline"], "原始保存点改变")
        if head == 2:
            require(
                points[0]["created_at"] == ready["boundary"]["created_at"],
                "已提交保存点改变",
            )
        result["receipts"] = [self.save(store, 2), self.save(store, 2)]
        try:
            store.save(1, self.body(3), self.request(2))
        except Conflict as conflict:
            require(conflict.revision == 2, "重送冲突修订异常")
            result["different_body_rejected"] = True
        else:
            raise ValueError("同号异内容未被阻断")
        result["new_receipt"] = self.save(store, 3)
        result["late_receipt"] = self.save(store, 2)
        result["resaved"] = final = self.inspect(ProjectStore(copy), 3, project_id)
        require(
            final["pending"] == {"staged": 0, "unreferenced": 0}
            and final["checkpoints"][-head:] == points,
            "保存后历史或残留文件异常",
        )
        require(self.image(source, project_id) == files, "原现场在核对期间改变")
        result["source_unchanged"] = True
