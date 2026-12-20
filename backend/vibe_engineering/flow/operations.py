"""可由 CLI 和本机界面调用的单步工程操作。"""

from datetime import UTC, datetime
from typing import Annotated

from pydantic import Field, StrictInt

from vibe_engineering.core.errors import Refused

from .models import Action, Decision, Hz, InputRef, Key, Project, Record, Role, Run
from .verification import evaluate


class Command(Record):
    expected_revision: Annotated[StrictInt, Field(ge=0)]


class Accept(Command):
    run_id: Key
    reason: str = Field(default="", max_length=500)


class Return(Command):
    run_id: Key
    reason: str = Field(min_length=1, max_length=500)


class SetLimit(Command):
    limit_hz: Hz


class SetRole(Command):
    condition_id: Key
    role: Role


class ChangeInput(Command):
    condition_id: Key
    source: InputRef
    reason: str = Field(min_length=1, max_length=500)


class RecordRun(Command):
    run: Run


type Change = Accept | Return | SetLimit | SetRole | ChangeInput | RecordRun


def check_revision(project: Project, command: Command) -> None:
    if project.revision != command.expected_revision:
        raise Refused("STALE", "工程已在其他窗口更新。", "请刷新并重新核对证据和判据。")


def apply(project: Project, command: Change) -> Project:
    check_revision(project, command)
    before = evaluate(project)
    changed = project
    action: Action
    run_id = condition_id = None
    previous_source = new_source = None
    reason = ""

    if isinstance(command, Accept | Return):
        run_id = command.run_id
        result = next((s for s in before.items if run_id in s.candidate_ids), None)
        if result is None:
            raise Refused(
                "NOT_CANDIDATE",
                "该运行不是当前输入的待采信候选。",
                "请查看当前工况的运行记录。",
            )
        condition_id = result.condition_id
        reason = command.reason
        action = "accept" if isinstance(command, Accept) else "return"
        if run_id in result.conflict_ids and not reason:
            raise Refused(
                "CONFLICT",
                "候选与已采信证据结论相反。",
                "请核对原始输入并填写改采理由。",
            )
    elif isinstance(command, SetLimit):
        if project.limit_hz == command.limit_hz:
            raise Refused("UNCHANGED", "频率下限没有变化。", "请修改下限后重试。")
        action = "set_limit"
        changed = project.model_copy(
            update={
                "limit_hz": command.limit_hz,
                "target_version": project.target_version + 1,
            }
        )
    elif isinstance(command, SetRole):
        condition_id = command.condition_id
        items = tuple(
            item.model_copy(update={"role": command.role})
            if item.source.condition_id == condition_id
            else item
            for item in project.items
        )
        if items == project.items:
            raise Refused(
                "UNCHANGED", "工况不存在或验证范围未改变。", "请核对工况和必验范围。"
            )
        action = "set_role"
        changed = project.model_copy(update={"items": items})
    elif isinstance(command, ChangeInput):
        condition_id = command.condition_id
        previous_source = next(
            (
                item.source
                for item in project.items
                if item.source.condition_id == condition_id
            ),
            None,
        )
        new_source = command.source
        if previous_source is None or not previous_source.same_scope(new_source):
            raise Refused(
                "INPUT_MISMATCH",
                "新输入与所选工况的归属不符。",
                "请核对工程、分支、装配位置、分析、工况和方案。",
            )
        known = project.input_versions(condition_id).get(new_source.input_version)
        if known is not None and known != new_source:
            raise Refused(
                "INPUT_VERSION_CONFLICT",
                "该输入版本已绑定其他修订或摘要。",
                "请提供独立输入版本或使用原始引用。",
            )
        if previous_source.input_digest == new_source.input_digest:
            raise Refused(
                "UNCHANGED", "有效输入摘要未改变。", "请核对新输入的实际内容与摘要。"
            )
        action = "change_input"
        reason = command.reason
        changed = project.model_copy(
            update={
                "items": tuple(
                    item.model_copy(update={"source": new_source})
                    if item.source.condition_id == condition_id
                    else item
                    for item in project.items
                )
            }
        )
    else:
        run_id = command.run.run_id
        condition_id = command.run.source.condition_id
        if any(run.run_id == run_id for run in project.runs):
            raise Refused(
                "DUPLICATE_RUN", "运行编号已存在。", "请为重跑结果提供独立编号。"
            )
        source = command.run.source
        if project.input_versions(condition_id).get(source.input_version) != source:
            raise Refused(
                "INPUT_MISMATCH",
                "该运行未匹配当前输入或已留存的历史输入。",
                "请核对原始修订、工况、输入版本和摘要。",
            )
        action = "record_run"
        changed = project.model_copy(update={"runs": (*project.runs, command.run)})

    # 先用新采信关系求值，再把该时刻的结果与操作一起固化。
    event = Decision(
        action=action,
        revision=project.revision + 1,
        at=datetime.now(UTC),
        actor="human",
        run_id=run_id,
        condition_id=condition_id,
        reason=reason,
        previous_source=previous_source,
        new_source=new_source,
        summary=before,
    )
    pending = changed.model_copy(update={"history": (*project.history, event)})
    event = event.model_copy(update={"summary": evaluate(pending)})
    return changed.model_copy(update={"history": (*project.history, event)})
