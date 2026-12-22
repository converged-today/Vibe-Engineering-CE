"""第 08 章。迁入工程的旧版判定与合成运行独立只读，不映射到工作台系统。"""

import json
import re
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path

from vibe_engineering.core.errors import Refused
from vibe_engineering.flow.models import Project
from vibe_engineering.flow.verification import evaluate

from .project import ProjectStore
from .project_files import entry, sync_directory, write_file
from .project_state import decode

MAX_RECORD = 16 * 1024**2


def readonly() -> Refused:
    return Refused(
        "READ_ONLY_HISTORY",
        "迁入的旧版判定与运行只读。",
        "请在原工程的独立备份中核对。",
    )


def _stamp(project_id: str, source: str, body: bytes, index: bytes) -> bytes:
    values = [project_id, source, sha256(body).hexdigest(), sha256(index).hexdigest()]
    return sha256(json.dumps(values).encode()).hexdigest().encode()


def folder(store: ProjectStore) -> Path:
    return store.files.staging.parent / "flow-history"


@dataclass(frozen=True)
class ImportedFlow:
    root: Path
    project: Project
    source_sha256: str
    body: bytes
    manifests: dict[str, str]

    def asset(self, digest: str) -> Path:
        if not re.fullmatch("[a-f0-9]{64}", digest) or not entry(
            self.root, directory=True
        ):
            raise OSError("旧版历史文件位置异常。")
        return self.root / digest

    def manifest(self, run_id: str) -> bytes | None:
        digest = self.manifests.get(run_id)
        if digest is None:
            return None
        path = self.asset(digest)
        info = entry(path)
        if not info or not 0 < info.st_size <= MAX_RECORD:
            raise OSError("旧版证据清单缺失。")
        body = path.read_bytes()
        if sha256(body).hexdigest() != digest:
            raise OSError("旧版证据清单损坏。")
        return body


def register(
    store: ProjectStore, source: str, body: bytes, manifests: dict[str, str]
) -> None:
    """仅由离线升级工具在私有、已核验文件的暂存副本中调用。"""
    index = json.dumps(manifests, sort_keys=True).encode()
    with store._open(write=True) as project:
        stamp = _stamp(project.project_id, source, body, index)
        project.db.execute(
            "CREATE TABLE flow_history(project_id TEXT PRIMARY KEY REFERENCES project(id), "
            "source TEXT NOT NULL, body BLOB NOT NULL, manifests BLOB NOT NULL) STRICT"
        )
        project.db.execute(
            "INSERT INTO flow_history VALUES(?,?,?,?)",
            (project.project_id, source, body, index),
        )
        # 工程表或独立内容目录丢失时均须阻止退回到示例。
        write_file(folder(store) / "index.sha256", stamp)
        sync_directory(folder(store))
    sync_directory(store.files.data)


def imported(root: Path) -> ImportedFlow | None:
    store = ProjectStore(root)
    assets = folder(store)
    if not entry(store.files.data, directory=True):
        if entry(store.manifest):
            raise OSError("工程元数据缺失。")
        return None
    marker = entry(assets, directory=True)
    if not marker and not entry(store.manifest):
        return None
    with store._open() as project:
        if not project.db.execute(
            "SELECT 1 FROM sqlite_schema WHERE type='table' AND name='flow_history'"
        ).fetchone():
            if marker:
                raise OSError("迁入记录缺失。")
            return None
        rows = project.db.execute(
            "SELECT project_id,source,body,manifests FROM flow_history LIMIT 2"
        ).fetchall()
        if not marker or len(rows) != 1 or rows[0][0] != project.project_id:
            raise OSError("迁入记录与工程身份不一致。")
        if entry(store.root / "flow.sqlite3") or entry(
            store.root / "evidence", directory=True
        ):
            raise OSError("迁入记录与旧库并存，不能确定归属。")
        pid, source, body, index = rows[0]
    check = assets / "index.sha256"
    info = entry(check)
    if (
        not info
        or info.st_size != 64
        or not isinstance(body, bytes)
        or not isinstance(index, bytes)
        or not isinstance(source, str)
        or not re.fullmatch("[a-f0-9]{64}", source)
        or check.read_bytes() != _stamp(pid, source, body, index)
    ):
        raise OSError("迁入记录摘要不符。")
    try:
        model = Project.model_validate_json(body)
        manifests = decode(index)
        if (
            not isinstance(manifests, dict)
            or not manifests.keys() <= {r.run_id for r in model.runs}
            or any(
                not isinstance(v, str) or not re.fullmatch("[a-f0-9]{64}", v)
                for v in manifests.values()
            )
            or model.history
            and model.history[-1].summary != evaluate(model)
        ):
            raise ValueError
    except (ValueError, TypeError, RecursionError) as exc:
        raise OSError("迁入记录不完整。") from exc
    return ImportedFlow(assets, model, source, body, manifests)
