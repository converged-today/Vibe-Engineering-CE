"""所有交互入口共用的命令表，判定始终来自领域层。"""

import sqlite3

from pydantic import ValidationError

from vibe_engineering.core.errors import Refused
from vibe_engineering.core.tool_result import ToolResult, View
from vibe_engineering.flow.models import Record
from vibe_engineering.flow.operations import (
    Accept,
    Change,
    ChangeInput,
    RecordRun,
    Return,
    SetLimit,
    SetRole,
    apply,
)
from vibe_engineering.flow.verification import evaluate
from vibe_engineering.workspace.store import FlowStore

WRITES: dict[str, type[Change]] = {
    "accept": Accept,
    "return": Return,
    "set_limit": SetLimit,
    "set_role": SetRole,
    "change_input": ChangeInput,
    "record_run": RecordRun,
}
COMMANDS = ("status", "preview_limit", *WRITES)


def execute(store: FlowStore, name: str, args: dict[str, object]) -> ToolResult:
    try:
        diff = None
        if name == "status":
            Record.model_validate(args)
            project = store.read()
            summary = evaluate(project)
        elif name == "preview_limit":
            command = SetLimit.model_validate(args)
            project = store.read()
            summary = apply(project, command).history[-1].summary
        elif name in WRITES:
            change = WRITES[name].model_validate(args)
            project = store.commit(change)
            diff = {
                "from_revision": change.expected_revision,
                "to_revision": project.revision,
            }
            summary = project.history[-1].summary
        else:
            return ToolResult.failure(
                "UNKNOWN_COMMAND", "找不到该工程命令。", "请检查命令名称。"
            )
        view = View(project=project, revision=project.revision, summary=summary)
        return ToolResult(ok=True, data=view, diff=diff)
    except Refused as exc:
        return ToolResult.failure(exc.code, str(exc), exc.suggestion)
    except ValidationError as exc:
        field = ".".join(map(str, exc.errors()[0]["loc"]))
        hint = {
            "limit_hz": "请填写非负的 Hz 数值，最多 9 位整数和 9 位小数。",
            "expected_revision": "请刷新工程并核对当前版本。",
            "reason": "请填写 1 至 500 字的复核理由。",
            "source": "请提供该工况的完整输入引用。",
            "run": "完成运行须提供频率和结果发布版。失败运行只填失败原因，频率和发布版留空。",
            "run.status": "运行状态应为 completed 或 failed。",
            "run.failure_reason": "失败运行须填写非空的失败原因。",
        }
        return ToolResult.failure(
            "INVALID_ARGUMENT",
            f"参数 {field} 不符合要求。",
            hint.get(field, "请核对命令参数和单位。"),
        )
    except (sqlite3.Error, OSError):
        return ToolResult.failure(
            "STORAGE_ERROR", "无法读写工作区。", "请检查本机磁盘、文件权限和占用情况。"
        )
