"""逐工况核对证据，按需求汇总。读取或预览不写入工程。"""

from .models import (
    CandidateCheck,
    InputRef,
    ItemResult,
    Project,
    Run,
    Summary,
    VerificationItem,
)


def _evaluate_item(
    project: Project,
    item: VerificationItem,
    accepted: dict[InputRef, Run],
    excluded: set[str],
    changed: set[str],
) -> ItemResult:
    condition = item.source.condition_id
    applicable = [
        r for r in project.runs if r.status == "completed" and r.source == item.source
    ]
    evidence = accepted.get(item.source)
    candidates = tuple(
        CandidateCheck(run_id=r.run_id, margin=r.value - project.limit_hz)
        for r in applicable
        if r.run_id not in excluded and r.value is not None
    )
    value = evidence.value if evidence else None
    margin = value - project.limit_hz if value is not None else None
    verdict, conflicts = ItemResult.outcome(margin, candidates)
    if verdict == "conflict":
        reason = "候选与采信值结论相反，待复核"
    elif verdict == "passed":
        reason = "已达标"
    elif verdict == "failed":
        reason = "未达标"
    elif candidates:
        reason = "待采信"
    elif condition in changed:
        reason = "输入已变更，待复核后重算"
    elif item.legacy_verdict:
        reason = "缺少逐指标采信证据，待核验"
    else:
        reason = "待计算"
    return ItemResult(
        condition_id=condition,
        role=item.role,
        verdict=verdict,
        reason=reason,
        accepted_run_id=evidence.run_id if evidence else None,
        value=value,
        margin=margin,
        candidates=candidates,
        conflict_ids=conflicts,
    )


def evaluate(project: Project) -> Summary:
    runs = {run.run_id: run for run in project.runs}
    accepted: dict[InputRef, Run] = {}
    excluded: set[str] = set()
    active = project.initial_inputs()
    changed: set[str] = set()
    for event in project.history:
        if event.new_source is not None:
            active[event.new_source.condition_id] = event.new_source
            changed.add(event.new_source.condition_id)
        elif event.run_id:
            run = runs[event.run_id]
            if event.action in ("accept", "return"):
                excluded.add(run.run_id)
                if event.action == "accept" and run.status == "completed":
                    accepted[run.source] = run
            elif (
                event.action == "record_run"
                and active.get(run.source.condition_id) != run.source
            ):
                # 迟到结果只留在原输入历史，即使以后重新选中原输入也不自动成为候选。
                excluded.add(run.run_id)
    items = tuple(
        _evaluate_item(project, item, accepted, excluded, changed)
        for item in project.items
    )
    verdict = Summary.aggregate(items)
    return Summary(
        target_version=project.target_version,
        limit_hz=project.limit_hz,
        items=items,
        verdict=verdict,
        satisfied=int(verdict == "passed"),
    )
