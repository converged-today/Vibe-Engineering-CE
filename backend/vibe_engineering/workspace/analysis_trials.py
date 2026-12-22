"""AC-044–051 的本机合成试验。归档与正式作业、工程证据及其数据库分离。"""

import re
import sqlite3
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from copy import deepcopy
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any
from uuid import uuid4

from vibe_engineering.core.trial_kinds import NAMES

from .project_files import (
    MAX_BODY_BYTES,
    entry,
    publish_path,
    sync_directory,
    transaction,
)
from .project_state import _canonical, _check_depth, decode

type Data = dict[str, Any]
_OWNER = {"project_id", "system_id", "object_id", "analysis_id", "analysis", "case_id"}
_CORRUPT = "模拟试验归档损坏，已拒绝读取。"


def _require(text: str, pattern: str) -> None:
    if not isinstance(text, str) or not re.fullmatch(pattern, text):
        raise ValueError("模拟试验标识或摘要无效。")


def _owner(scope: Data) -> bytes:
    if (
        not isinstance(scope, dict)
        or scope.keys() != _OWNER | {"revision", "snapshot_id"}
        or any(
            not isinstance(v, str) or (k in _OWNER and not v.strip())
            for k, v in scope.items()
        )
        or scope["analysis"] not in NAMES
    ):
        raise ValueError("模拟试验所属对象或工况无效。")
    return _canonical({k: scope[k] for k in _OWNER})


def _encode(record: Data) -> bytes:
    try:
        _check_depth(record)
        body = _canonical(record)
        if (
            isinstance(record, dict)
            and len(body) <= MAX_BODY_BYTES
            and decode(body) == record
        ):
            return body
    except (ValueError, TypeError, RecursionError):
        pass
    raise ValueError("模拟试验原件无效或超过大小限制。")


def _init(folder: Path) -> None:
    # 单独发布已建好的非空目录，避免读取半建库，或误创建工程的 data/。
    folder.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=folder.parent, prefix=".trial-init-") as tmp:
        staging = Path(tmp) / folder.name
        staging.mkdir()
        with transaction(staging / "archive.sqlite", mode="rwc") as db:
            db.execute(
                "CREATE TABLE frozen(freeze_id TEXT PRIMARY KEY, "
                "body BLOB NOT NULL,digest BLOB NOT NULL) STRICT"
            )
            db.execute(
                "CREATE TABLE ticket(ticket_id TEXT PRIMARY KEY,request_id TEXT NOT NULL UNIQUE,"
                "run_id TEXT NOT NULL UNIQUE,freeze_id TEXT NOT NULL,raw BLOB NOT NULL,"
                "digest BLOB NOT NULL,request_hash BLOB NOT NULL UNIQUE, "
                "owner BLOB NOT NULL,scope BLOB NOT NULL) STRICT"
            )
            db.execute("CREATE INDEX by_owner ON ticket(owner, scope)")
        sync_directory(staging)
        try:
            publish_path(staging, folder)
        except OSError:
            if entry(folder, directory=True) is None:
                raise
        sync_directory(folder.parent)


def _frozen(db: sqlite3.Connection, key: str) -> Data:
    row = db.execute(
        "SELECT body,digest FROM frozen WHERE freeze_id=?", (key,)
    ).fetchone()
    if row is None:
        raise KeyError("模拟试验冻结记录不存在。")
    body, digest = row
    try:
        if sha256(body).digest() != digest:
            raise ValueError
        data = decode(body)
        if (
            not isinstance(data, dict)
            or data.keys() != {"freeze_id", "scope", "params", "input_sha256"}
            or data["freeze_id"] != key
            or not isinstance(data["params"], dict)
            or _encode(data) != body
        ):
            raise ValueError
        _require(data["input_sha256"], r"[0-9a-f]{64}")
        _owner(data["scope"])
        return data
    except (TypeError, ValueError, RecursionError) as exc:
        raise OSError(_CORRUPT) from exc


def _ticket(db: sqlite3.Connection, key: str, *, summary: bool = False) -> Data:
    row = db.execute(
        "SELECT request_id,run_id,freeze_id,raw,digest,request_hash,owner,scope FROM ticket WHERE ticket_id=?",
        (key,),
    ).fetchone()
    if row is None:
        raise KeyError("模拟试验票据不存在。")
    request, run, freeze, body, digest, request_hash, owner, scope = row
    try:
        _require(key, r"ticket-[0-9a-f]{32}")
        _require(run, r"run-[0-9a-f]{32}")
        _require(request, r"[!-~]{1,128}")
        _require(freeze, r"freeze-[0-9a-f]{32}")
        receipt = dict(
            _frozen(db, freeze),
            ticket_id=key,
            run_id=run,
            request_id=request,
            output_sha256=sha256(body).hexdigest(),
        )
        if (
            sha256(_canonical(receipt)).digest() != digest
            or sha256(request.encode()).digest() != request_hash
            or _owner(receipt["scope"]) != owner
            or _canonical(receipt["scope"]) != scope
        ):
            raise ValueError
        if summary:
            del receipt["params"]
            return receipt
        raw = decode(body)
        if not isinstance(raw, dict) or _encode(raw) != body:
            raise ValueError
        return dict(receipt, raw=raw)
    except (TypeError, ValueError, KeyError, RecursionError) as exc:
        raise OSError(_CORRUPT) from exc


class TrialStore:
    def __init__(self, workspace: Path) -> None:
        self.folder = workspace.resolve() / "analysis-trials"

    @contextmanager
    def _open(
        self, *, create: bool = False, write: bool = False
    ) -> Iterator[sqlite3.Connection]:
        try:
            if entry(self.folder, directory=True) is None:
                if not create:
                    raise KeyError("尚无模拟试验归档。")
                _init(self.folder)
            with transaction(
                self.folder / "archive.sqlite", mode="rw" if write else "query"
            ) as db:
                db.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, 4 * MAX_BODY_BYTES)
                yield db
        except sqlite3.Error as exc:
            raise OSError("模拟试验归档不可用。") from exc

    def freeze(self, scope: Data, params: Data, input_sha256: str) -> Data:
        _require(input_sha256, r"[0-9a-f]{64}")
        _owner(scope)
        if not isinstance(params, dict):
            raise ValueError("模拟试验参数无效。")  # noqa: TRY004 - 接口统一按参数无效处理
        key = "freeze-" + uuid4().hex
        body = _encode(
            {
                "freeze_id": key,
                "scope": scope,
                "params": params,
                "input_sha256": input_sha256,
            }
        )
        with self._open(create=True, write=True) as db:
            db.execute(
                "INSERT INTO frozen VALUES(?,?,?)",
                (key, body, sha256(body).digest()),
            )
            return _frozen(db, key)

    def get(self, freeze_id: str) -> Data:
        _require(freeze_id, r"freeze-[0-9a-f]{32}")
        with self._open() as db:
            return _frozen(db, freeze_id)

    def submit(
        self,
        freeze_id: str,
        input_sha256: str,
        request_id: str,
        simulate: Callable[[Data], Data],
    ) -> Data:
        _require(freeze_id, r"freeze-[0-9a-f]{32}")
        _require(input_sha256, r"[0-9a-f]{64}")
        _require(request_id, r"[!-~]{1,128}")
        request_hash = sha256(request_id.encode()).digest()
        # 仅在专用库持写锁期间调用本机短小的合成函数，重送不重新模拟。
        with self._open(write=True) as db:
            existing = db.execute(
                "SELECT ticket_id FROM ticket WHERE request_id=? OR request_hash=?",
                (request_id, request_hash),
            ).fetchone()
            if existing:
                ticket = _ticket(db, existing[0])
                if (
                    ticket["freeze_id"] != freeze_id
                    or ticket["request_id"] != request_id
                    or ticket["input_sha256"] != input_sha256
                ):
                    raise ValueError("请求号已用于其他模拟试验。")
                return ticket
            frozen = _frozen(db, freeze_id)
            if frozen["input_sha256"] != input_sha256:
                raise ValueError("模拟试验输入摘要与冻结记录不一致。")
            raw = _encode(simulate(deepcopy(frozen)))
            key, run = "ticket-" + uuid4().hex, "run-" + uuid4().hex
            receipt = dict(
                frozen,
                ticket_id=key,
                run_id=run,
                request_id=request_id,
                output_sha256=sha256(raw).hexdigest(),
            )
            db.execute(
                "INSERT INTO ticket VALUES(?,?,?,?,?,?,?,?,?)",
                (
                    key,
                    request_id,
                    run,
                    freeze_id,
                    raw,
                    sha256(_canonical(receipt)).digest(),
                    request_hash,
                    _owner(frozen["scope"]),
                    _canonical(frozen["scope"]),
                ),
            )
            return _ticket(db, key)

    def read(self, ticket_id: str) -> Data:
        _require(ticket_id, r"ticket-[0-9a-f]{32}")
        with self._open() as db:
            return _ticket(db, ticket_id)

    def list_tickets(self, scope: Data, *, include_history: bool = False) -> list[Data]:
        owner = _owner(scope)
        if type(include_history) is not bool:
            raise ValueError("模拟试验历史筛选无效。")
        if entry(self.folder, directory=True) is None:
            return []
        with self._open() as db:
            # 先按票据筛选，逐条验原件。缺失冻结记录不能因联表查询而静默消失。
            rows = db.execute(
                "SELECT ticket_id FROM ticket "
                "WHERE owner=? AND (? OR scope=?) ORDER BY ticket.rowid DESC LIMIT 100",
                (owner, include_history, _canonical(scope)),
            )
            result = []
            for (key,) in rows:
                ticket = _ticket(db, key, summary=True)
                if (
                    _owner(ticket["scope"]) != owner
                    or not include_history
                    and ticket["scope"] != scope
                ):
                    raise OSError(_CORRUPT)
                result.append(ticket)
            return result
