"""将工程命令作为可复现的本地操作提供给脚本。"""

import argparse
import json
import sqlite3
from pathlib import Path

from pydantic import BaseModel, ConfigDict, ValidationError

from .application.objects import HistoryQuery, ObjectsQuery, ProjectId
from .application.session import (
    EventQuery,
    MissingReceipt,
    RequestId,
    SessionService,
)
from .tools.registry import COMMANDS, execute
from .workspace.project import MissingCheckpoint, ResyncRequired
from .workspace.store import FlowStore


class _Events(EventQuery):
    project_id: ProjectId | None = None


class _Objects(ObjectsQuery):
    project_id: ProjectId | None = None


class _History(HistoryQuery):
    project_id: ProjectId | None = None


class _Receipt(BaseModel):
    model_config = ConfigDict(extra="forbid")
    project_id: ProjectId | None = None
    request_id: RequestId


def _session_query(workspace: Path, command: str, params: dict[str, object]) -> None:
    service = SessionService(workspace)
    try:
        if command == "session.events":
            query = _Events.model_validate(params, strict=True)
            result = service.events(query, query.project_id).model_dump()
        elif command == "session.objects":
            objects = _Objects.model_validate(params, strict=True)
            result = service.objects(objects, objects.project_id).model_dump()
        elif command == "session.history":
            history = _History.model_validate(params, strict=True)
            result = service.object_history(history, history.project_id).model_dump()
        else:
            lookup = _Receipt.model_validate(params)
            result = service.receipt(lookup.request_id, lookup.project_id).model_dump()
    except ValidationError:
        code = "INVALID_ARGUMENT"
    except MissingCheckpoint:
        code = "CHECKPOINT_NOT_FOUND"
    except MissingReceipt:
        code = "RECEIPT_NOT_FOUND"
    except ResyncRequired:
        code = "RESYNC_REQUIRED"
    except (sqlite3.Error, OSError, ValueError, RecursionError):
        code = "STORAGE_ERROR"
    else:
        print(json.dumps({"ok": True, "data": result}, ensure_ascii=False))
        return
    print(json.dumps({"ok": False, "error": {"code": code}}))
    raise SystemExit(1)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Vibe Engineering CE · 工程查询与合成示例命令"
    )
    parser.add_argument("--workspace", type=Path, default=Path("workspace"))
    parser.add_argument(
        "command",
        choices=(
            *COMMANDS,
            "session.events",
            "session.receipt",
            "session.objects",
            "session.history",
        ),
    )
    parser.add_argument("params", nargs="?", default="{}", help="JSON 参数对象")
    args = parser.parse_args()
    try:
        params = json.loads(args.params)
    except json.JSONDecodeError:
        parser.error("参数必须是 JSON 对象。")
    if not isinstance(params, dict):
        parser.error("参数必须是 JSON 对象。")
    if args.command.startswith("session."):
        _session_query(args.workspace, args.command, params)
        return
    result = execute(FlowStore(args.workspace, initialize=False), args.command, params)
    print(result.model_dump_json(indent=2, exclude_none=False))
    if not result.ok:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
