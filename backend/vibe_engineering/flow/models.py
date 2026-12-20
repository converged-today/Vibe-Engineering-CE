"""单条安装模态需求的持久化记录。候选运行、采信和判定分别留存。"""

from decimal import Decimal
from typing import Annotated, Literal, Self

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    TypeAdapter,
    ValidationInfo,
    field_validator,
    model_validator,
)

type Key = Annotated[str, Field(min_length=1, max_length=128)]
type Hz = Annotated[
    Decimal, Field(ge=0, max_digits=18, decimal_places=9, allow_inf_nan=False)
]
type Role = Literal["required", "reference"]
type Verdict = Literal["passed", "failed", "pending", "conflict"]
type Action = Literal[
    "accept", "return", "set_limit", "set_role", "change_input", "record_run"
]


class Record(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, str_strip_whitespace=True)


class InputRef(Record):
    model_config = ConfigDict(revalidate_instances="always")

    project_id: Key
    branch: Key
    position: Key
    design_revision: Key
    analysis_id: Key
    condition_id: Key
    scheme_id: Key
    input_version: Key
    input_digest: str = Field(pattern=r"^[0-9a-f]{64}$")

    def same_scope(self, other: Self) -> bool:
        changing = {"design_revision", "input_version", "input_digest"}
        return self.model_dump(exclude=changing) == other.model_dump(exclude=changing)


class VerificationItem(Record):
    name: Key
    role: Role
    source: InputRef
    legacy_verdict: Literal["passed", "failed"] | None = None


class Run(Record):
    """合成运行的完成结果或失败记录。旧版只有完成结果。"""

    # Python 调用方也会用 model_copy 派生重跑，登记时重新检查其字段。
    model_config = ConfigDict(revalidate_instances="always")

    run_id: Key
    source: InputRef
    result_version: Key | None = None
    origin: Literal["synthetic"]
    metric: Literal["first_frequency"]
    unit: Literal["Hz"]
    value: Hz | None = None
    status: Literal["completed", "failed"] = "completed"
    failure_reason: Annotated[str, Field(min_length=1)] | None = None

    @model_validator(mode="after")
    def check_outcome(self) -> Self:
        if self.status == "failed":
            if self.value is not None or self.result_version is not None:
                raise ValueError("失败运行不能带频率或结果发布版")
            if not self.failure_reason:
                raise ValueError("失败运行须填写失败原因")
        elif (
            self.value is None
            or self.result_version is None
            or self.failure_reason is not None
        ):
            raise ValueError("完成运行须有频率和结果发布版，不能带失败原因")
        return self


class CandidateCheck(Record):
    run_id: Key
    margin: Decimal


_IDS = TypeAdapter(tuple[Key, ...])
_LIMIT = TypeAdapter(Hz)


def _restore_item(item: object, limit: object, runs: dict[str, Run]) -> object:
    """早期 schema 1 只存候选号。只按该条历史的门限与明确的运行号还原。"""
    if not isinstance(item, dict) or "candidate_ids" not in item:
        return item
    if "candidates" in item:
        raise ValueError("历史候选格式重复")
    row = item.copy()
    ids = _IDS.validate_python(row.pop("candidate_ids"))
    threshold = _LIMIT.validate_python(limit)
    candidates = []
    for key in ids:
        run = runs.get(key)
        if run is None or run.status != "completed" or run.value is None:
            raise ValueError("历史候选缺少对应运行的完成结果")
        candidates.append(CandidateCheck(run_id=key, margin=run.value - threshold))
    row["candidates"] = candidates
    return row


class ItemResult(Record):
    condition_id: Key
    role: Role
    verdict: Verdict
    accepted_run_id: Key | None
    value: Hz | None
    margin: Decimal | None
    candidates: tuple[CandidateCheck, ...]
    conflict_ids: tuple[Key, ...]
    reason: str

    @property
    def candidate_ids(self) -> tuple[str, ...]:
        return tuple(candidate.run_id for candidate in self.candidates)

    @staticmethod
    def outcome(
        margin: Decimal | None, candidates: tuple[CandidateCheck, ...]
    ) -> tuple[Verdict, tuple[str, ...]]:
        if margin is None:
            return "pending", ()
        conflicts = tuple(
            c.run_id for c in candidates if (c.margin >= 0) != (margin >= 0)
        )
        if conflicts:
            return "conflict", conflicts
        return ("passed" if margin >= 0 else "failed"), ()


class Summary(Record):
    target_version: int = Field(ge=1)
    limit_hz: Hz
    items: tuple[ItemResult, ...]
    verdict: Verdict
    satisfied: int
    total: Literal[1] = 1

    @staticmethod
    def aggregate(items: tuple[ItemResult, ...]) -> Verdict:
        required = {item.verdict for item in items if item.role == "required"}
        if "conflict" in required:
            return "conflict"
        if "failed" in required:
            return "failed"
        if required == {"passed"}:
            return "passed"
        return "pending"

    def check_references(
        self,
        sources: dict[str, InputRef],
        candidates: dict[str, Run],
        accepted: dict[InputRef, Run],
    ) -> None:
        """只查该修订时可用的运行，不用当前工况配置重算历史。"""
        if (
            len(self.items) != len(sources)
            or {row.condition_id for row in self.items} != sources.keys()
        ):
            raise ValueError("历史判定须逐一列出全部工况且不得重复")
        available: dict[InputRef, set[str]] = {}
        for key, run in candidates.items():
            available.setdefault(run.source, set()).add(key)
        for row in self.items:
            source = sources[row.condition_id]
            evidence = accepted.get(source)
            if row.accepted_run_id != (evidence.run_id if evidence else None):
                raise ValueError("历史判定与当时采信的运行不符")
            if evidence is None:
                if row.value is not None or row.margin is not None:
                    raise ValueError("未采信的历史工况不能带正式值或余量")
            elif (
                row.value is None
                or row.value != evidence.value
                or row.margin != row.value - self.limit_hz
            ):
                raise ValueError("历史判定值与当时采信的运行或门限不符")
            ids = set(row.candidate_ids)
            if len(ids) != len(row.candidates) or ids != available.get(source, set()):
                raise ValueError("历史候选与当时可用的运行不一致")
            for candidate in row.candidates:
                run = candidates[candidate.run_id]
                if run.value is None or candidate.margin != run.value - self.limit_hz:
                    raise ValueError("历史候选与当时的运行、工况或门限不符")
            if (row.verdict, row.conflict_ids) != ItemResult.outcome(
                row.margin, row.candidates
            ):
                raise ValueError("历史工况结论或冲突运行与当时余量不符")
        verdict = self.aggregate(self.items)
        if self.verdict != verdict or self.satisfied != int(verdict == "passed"):
            raise ValueError("历史汇总或达标计数与当时必验工况不符")


class Decision(Record):
    revision: int
    at: AwareDatetime
    actor: Literal["human"]
    action: Action
    run_id: Key | None = None
    condition_id: Key | None = None
    reason: str = Field(default="", max_length=500)
    previous_source: InputRef | None = None
    new_source: InputRef | None = None
    summary: Summary

    def check_transition(self, previous: Summary) -> None:
        changed_limit = self.action == "set_limit"
        if (
            (self.summary.limit_hz != previous.limit_hz) != changed_limit
            or self.summary.target_version
            != previous.target_version + int(changed_limit)
        ):
            raise ValueError("历史门限或目标版本变化与操作不符")
        roles = {row.condition_id: row.role for row in previous.items}
        changes = {
            row.condition_id
            for row in self.summary.items
            if roles[row.condition_id] != row.role
        }
        if changes != ({self.condition_id} if self.action == "set_role" else set()):
            raise ValueError("历史必验范围变化与操作不符")

    @model_validator(mode="after")
    def check_input_change(self) -> Self:
        old, new = self.previous_source, self.new_source
        if self.action == "change_input":
            if (
                old is None
                or new is None
                or not self.reason
                or self.run_id is not None
                or old.condition_id != self.condition_id
                or not old.same_scope(new)
                or old.input_version == new.input_version
                or old.input_digest == new.input_digest
            ):
                raise ValueError("切换记录须包含同一工况和方案的前后输入以及变更原因")
        elif old is not None or new is not None:
            raise ValueError("仅切换输入时可以记录前后输入")
        return self


class Project(Record):
    schema_version: Literal[1] = 1
    requirement_id: Key
    title: Key
    target_version: int = Field(ge=1)
    limit_hz: Hz
    items: tuple[VerificationItem, ...]
    runs: tuple[Run, ...]
    history: tuple[Decision, ...] = ()

    @property
    def revision(self) -> int:
        return len(self.history)

    def input_versions(self, condition_id: str) -> dict[str, InputRef]:
        """仅当前引用和显式切换事件能证明该工况曾选用某一输入。"""
        sources = [item.source for item in self.items]
        sources.extend(
            event.previous_source
            for event in self.history
            if event.action == "change_input" and event.previous_source is not None
        )
        return {
            source.input_version: source
            for source in sources
            if source.condition_id == condition_id
        }

    def initial_inputs(self) -> dict[str, InputRef]:
        """从最终选用的输入沿切换记录倒推，校验每次切换首尾相接。"""
        sources = {i.source.condition_id: i.source for i in self.items}
        for event in reversed(self.history):
            old = event.previous_source
            if old is not None:
                if sources.get(old.condition_id) != event.new_source:
                    raise ValueError("工况输入与切换历史不一致")
                sources[old.condition_id] = old
        return sources

    @field_validator("history", mode="before")
    @classmethod
    def restore_history(cls, value: object, info: ValidationInfo) -> object:
        if not isinstance(value, list | tuple):
            return value
        # runs 已按 Run 校验。复制修改过的层级，不改调用方的记录或原库。
        runs = {r.run_id: r for r in info.data.get("runs", ())}
        events = list(value)
        for index, event in enumerate(events):
            if not isinstance(event, dict):
                continue
            summary = event.get("summary")
            if not isinstance(summary, dict) or not isinstance(
                summary.get("items"), list | tuple
            ):
                continue
            rows = [
                _restore_item(row, summary.get("limit_hz"), runs)
                for row in summary["items"]
            ]
            events[index] = {**event, "summary": {**summary, "items": rows}}
        return events

    @model_validator(mode="after")
    def unique_references(self) -> Self:
        conditions = {i.source.condition_id for i in self.items}
        if not self.items or len(conditions) != len(self.items):
            raise ValueError("必须提供工况且工况编号不得重复")
        runs = {r.run_id: r for r in self.runs}
        if len(runs) != len(self.runs):
            raise ValueError("运行编号重复")
        # 初始样本没有登记事件。后续重跑只从各自的登记版本开始可见。
        future = {e.run_id for e in self.history if e.action == "record_run"}
        active = self.initial_inputs()
        known = {(key, ref.input_version): ref for key, ref in active.items()}
        for run in self.runs:
            if (
                run.run_id not in future
                and active.get(run.source.condition_id) != run.source
            ):
                raise ValueError("初始运行与原输入不符")
        candidates = {
            key: run
            for key, run in runs.items()
            if key not in future and run.status == "completed"
        }
        accepted: dict[InputRef, Run] = {}
        previous: Summary | None = None
        for version, event in enumerate(self.history, 1):
            if event.revision != version or (
                event.run_id is not None and event.run_id not in runs
            ):
                raise ValueError("判定历史或运行引用不完整")
            if event.new_source is not None:
                new = event.new_source
                key = (new.condition_id, new.input_version)
                if known.setdefault(key, new) != new:
                    raise ValueError("同一输入版本不能对应不同修订或摘要")
                active[new.condition_id] = new
            elif event.action == "record_run":
                if event.run_id is None or event.run_id not in future:
                    raise ValueError("运行登记缺失或重复")
                future.remove(event.run_id)
                recorded = runs[event.run_id]
                ref = recorded.source
                if (
                    event.condition_id != ref.condition_id
                    or known.get((ref.condition_id, ref.input_version)) != ref
                ):
                    raise ValueError("运行登记时没有对应的输入版本")
                if recorded.status == "completed" and active[ref.condition_id] == ref:
                    candidates[event.run_id] = recorded
            elif event.action in ("accept", "return"):
                selected = candidates.pop(event.run_id or "", None)
                if (
                    selected is None
                    or event.condition_id is None
                    or active.get(event.condition_id) != selected.source
                ):
                    raise ValueError("历史采信或退回缺少对应工况的完成运行")
                if event.action == "accept":
                    accepted[selected.source] = selected
            event.summary.check_references(active, candidates, accepted)
            if previous is not None:
                event.check_transition(previous)
            previous = event.summary
        return self
