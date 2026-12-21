"""本机个人材料库。修订只能追加，工程赋材与库版本分开保存。"""

import secrets
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import Field, TypeAdapter, field_validator

from vibe_engineering.solver.contact_geometry import Strict
from vibe_engineering.solver.statics_schema import Constant, Curve
from vibe_engineering.workspace.project_files import (
    MAX_BODY_BYTES,
    entry,
    publish_path,
    sync_directory,
    transaction,
)
from vibe_engineering.workspace.project_state import decode

_MAX_BYTES = 4 * MAX_BODY_BYTES
_MAX_REVISIONS = 2048
_SCHEMA = (
    "CREATE TABLE library_v1(id INTEGER PRIMARY KEY CHECK(id=1), "
    "body BLOB NOT NULL, digest BLOB NOT NULL) STRICT"
)


class _Copy(Strict):
    material: dict[str, object]

    @field_validator("material")
    @classmethod
    def _check(cls, value: dict[str, object]) -> dict[str, object]:
        # 库条目不绑定实体。用临时编号复用求解器的常量、曲线和单位范围检查。
        if "body" in value:
            raise ValueError("请在工程中指定实体。")
        model = Curve if "curve" in value else Constant
        checked = model.model_validate({**value, "body": 1})
        return checked.model_dump(mode="json", exclude={"body"})


class _Item(_Copy):
    id: str = Field(pattern="^[0-9a-f]{16}$")
    revision: int = Field(gt=0, le=_MAX_REVISIONS)


_HISTORY = TypeAdapter(list[_Item])


async def _request(request: Request) -> _Copy:
    if (
        request.headers.get("content-type", "").partition(";")[0].strip().lower()
        != "application/json"
    ):
        raise HTTPException(422, "请以 JSON 保存个人材料。")
    data = bytearray()
    async for chunk in request.stream():
        if len(data) + len(chunk) > MAX_BODY_BYTES:
            raise HTTPException(413, "单次个人材料请求超过 1 MiB。")
        data.extend(chunk)
    try:
        raw = decode(data)
        if isinstance(raw, dict) and raw.keys() == {"material"}:
            return _Copy.model_validate(raw)
        return _Item.model_validate(raw)
    except (ValueError, ArithmeticError, RecursionError) as exc:
        raise HTTPException(
            422, "请核对材料版本、名称、来源、物性和温度曲线。"
        ) from exc


def _initialize(folder: Path) -> None:
    # 先在同卷私有目录建好完整空库。并发首次创建只有一方能发布。
    folder.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=folder.parent, prefix=".materials-") as temp:
        staged = Path(temp) / folder.name
        staged.mkdir()
        with transaction(staged / "library.sqlite", mode="rwc") as db:
            db.execute(_SCHEMA)
            db.execute(
                "INSERT INTO library_v1 VALUES(1,?,?)", (b"[]", sha256(b"[]").digest())
            )
        sync_directory(staged)
        try:
            publish_path(staged, folder)
        except OSError:
            if entry(folder, directory=True) is None:
                raise
        sync_directory(folder.parent)


@contextmanager
def _storage(workspace: Path) -> Iterator[None]:
    try:
        entry(workspace, directory=True)
        yield
    except (sqlite3.Error, OSError, ValueError, ArithmeticError, RecursionError) as exc:
        raise HTTPException(503, "个人材料库不可用，请检查本机存储和备份。") from exc


def _read(db: sqlite3.Connection) -> list[_Item]:
    # 在同一事务中核对完整记录、顺序和各条目连续修订，异常时禁止覆盖。
    if db.execute("SELECT sql FROM sqlite_schema LIMIT 2").fetchall() != [(_SCHEMA,)]:
        raise ValueError("材料库结构异常")
    row = db.execute(
        "SELECT body,digest FROM library_v1 WHERE id=1 AND length(body) BETWEEN 2 AND ? AND length(digest)=32",
        (_MAX_BYTES,),
    ).fetchone()
    if not row or not isinstance(row[0], bytes) or sha256(row[0]).digest() != row[1]:
        raise ValueError("材料库摘要不符")
    data = decode(row[0])
    if not isinstance(data, list) or len(data) > _MAX_REVISIONS:
        raise ValueError("材料库容量异常")
    items = _HISTORY.validate_python(data)
    latest: dict[str, int] = {}
    for item in items:
        if item.revision != latest.get(item.id, 0) + 1:
            raise ValueError("材料修订不连续")
        latest[item.id] = item.revision
    return items


def _append(db: sqlite3.Connection, request: _Copy) -> _Item:
    items = _read(db)
    latest = {item.id: item.revision for item in items}
    if isinstance(request, _Item):
        if latest.get(request.id) != request.revision:
            raise HTTPException(409, "个人材料版本已变更，请重新打开材料库核对。")
        key = request.id
    else:
        key = secrets.token_hex(8)
        if key in latest:
            raise HTTPException(409, "个人材料编号冲突，请重试。")
    if len(items) >= _MAX_REVISIONS:
        raise HTTPException(413, "个人材料库已达修订数上限。")
    item = _Item(material=request.material, id=key, revision=latest.get(key, 0) + 1)
    items.append(item)
    body = _HISTORY.dump_json(items)
    if len(body) > _MAX_BYTES:
        raise HTTPException(413, "个人材料库已达容量上限。")
    db.execute(
        "UPDATE library_v1 SET body=?,digest=? WHERE id=1",
        (body, sha256(body).digest()),
    )
    return item


def material_library_router(workspace: Path) -> APIRouter:
    router = APIRouter(prefix="/api/personal")
    folder = workspace / "personal-materials"
    database = folder / "library.sqlite"

    def check(request: Request) -> None:
        if request.query_params:
            raise HTTPException(422, "材料库不接受查询参数。")

    @router.get("/materials", dependencies=[Depends(check)])
    def list_materials() -> dict[str, list[_Item]]:
        with _storage(workspace):
            if entry(folder, directory=True) is None:
                return {"items": []}
            with transaction(database, mode="query") as db:
                return {"items": _read(db)}

    @router.post("/materials", dependencies=[Depends(check)])
    def save_material(request: Annotated[_Copy, Depends(_request)]) -> _Item:
        with _storage(workspace):
            if entry(folder, directory=True) is None:
                if isinstance(request, _Item):
                    raise HTTPException(
                        409, "本机没有该个人材料，请重新打开材料库核对。"
                    )
                _initialize(folder)
            with transaction(database, mode="rw") as db:
                return _append(db, request)

    return router
