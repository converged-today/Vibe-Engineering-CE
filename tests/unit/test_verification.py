"""前端盖合成数据仅用于核验采信与判定规则。"""

from decimal import Decimal

import pytest
from vibe_engineering.flow.demo import example_project
from vibe_engineering.flow.models import Project
from vibe_engineering.flow.operations import (
    Accept,
    RecordRun,
    Return,
    SetLimit,
    SetRole,
    apply,
)
from vibe_engineering.flow.verification import evaluate


@pytest.fixture
def accepted() -> Project:
    return apply(example_project(), Accept(run_id="A", expected_revision=0))


def test_limit_changes_append_judgments_without_new_runs(accepted: Project) -> None:
    initial = example_project()
    before = evaluate(initial)
    eight = before.items[0]
    assert (before.verdict, before.satisfied, before.total) == ("pending", 0, 1)
    assert eight.candidate_ids == ("A",)
    assert eight.value is eight.margin is None
    assert eight.candidates[0].margin == Decimal("12.4")

    raised = apply(accepted, SetLimit(limit_hz=Decimal(520), expected_revision=1))
    restored = apply(raised, SetLimit(limit_hz=Decimal(500), expected_revision=2))
    assert restored.runs == initial.runs
    assert [event.summary for event in restored.history] == [
        evaluate(accepted),
        evaluate(raised),
        evaluate(restored),
    ]
    for event, (version, limit, margin, passed) in zip(
        restored.history,
        [(1, 500, "12.4", 1), (2, 520, "-7.6", 0), (3, 500, "12.4", 1)],
        strict=True,
    ):
        summary = event.summary
        eight = summary.items[0]
        assert (summary.target_version, summary.limit_hz) == (version, Decimal(limit))
        assert (summary.satisfied, summary.total) == (passed, 1)
        assert summary.verdict == ("passed" if passed else "failed")
        assert (eight.accepted_run_id, eight.value) == ("A", Decimal("512.4"))
        assert eight.margin == Decimal(margin)


def test_rerun_preserves_original_until_explicit_review(accepted: Project) -> None:
    run = accepted.runs[0].model_copy(update={"run_id": "B", "value": Decimal("498.6")})
    rerun = apply(accepted, RecordRun(run=run, expected_revision=1))
    summary = evaluate(rerun)
    eight = summary.items[0]
    assert (summary.verdict, summary.satisfied) == ("conflict", 0)
    assert eight.candidate_ids == eight.conflict_ids == ("B",)
    assert (eight.accepted_run_id, eight.margin) == ("A", Decimal("12.4"))
    with pytest.raises(ValueError):
        apply(rerun, Accept(run_id="B", expected_revision=2))
    with pytest.raises(ValueError):
        apply(rerun, Return(run_id="B", reason="  ", expected_revision=2))

    keep = apply(rerun, Return(run_id="B", reason="支承待复查", expected_revision=2))
    assert keep.history[-1].reason == "支承待复查"
    assert keep.runs == rerun.runs
    assert evaluate(keep) == evaluate(accepted)
    replace = apply(rerun, Accept(run_id="B", reason="复核后改采", expected_revision=2))
    assert evaluate(replace).verdict == "failed"
    assert evaluate(replace).items[0].accepted_run_id == "B"
    assert replace.history[0].summary == evaluate(accepted)


def test_rejudge_same_side_candidate_at_new_limit(accepted: Project) -> None:
    run = accepted.runs[0].model_copy(update={"run_id": "B", "value": Decimal(525)})
    rerun = apply(accepted, RecordRun(run=run, expected_revision=1))
    assert evaluate(rerun).verdict == "passed"
    assert evaluate(rerun).items[0].accepted_run_id == "A"
    raised = apply(rerun, SetLimit(limit_hz=Decimal(520), expected_revision=2))
    assert evaluate(raised).verdict == "conflict"
    assert evaluate(raised).items[0].conflict_ids == ("B",)


def test_four_holes_only_block_when_required(accepted: Project) -> None:
    both = apply(
        accepted, SetRole(condition_id="four", role="required", expected_revision=1)
    )
    assert evaluate(both).verdict == "pending"
    measured = apply(both, Accept(run_id="F", expected_revision=2))
    summary = evaluate(measured)
    assert (summary.verdict, summary.satisfied, summary.total) == ("failed", 0, 1)
    assert summary.items[0] == evaluate(accepted).items[0]
    assert summary.items[1].margin == Decimal("-13.8")
    reference = apply(
        measured, SetRole(condition_id="four", role="reference", expected_revision=3)
    )
    assert evaluate(reference).verdict == "passed"
    assert evaluate(reference).items[1].verdict == "failed"


@pytest.mark.parametrize(
    "field",
    [
        "project_id",
        "branch",
        "position",
        "design_revision",
        "analysis_id",
        "condition_id",
        "scheme_id",
        "input_version",
        "input_digest",
    ],
)
def test_accepted_evidence_cannot_follow_a_changed_input(
    accepted: Project, field: str
) -> None:
    item, other = accepted.items
    new_value = "0" * 64 if field == "input_digest" else "changed"
    source = item.source.model_copy(update={field: new_value})
    changed = accepted.model_copy(
        update={"items": (item.model_copy(update={"source": source}), other)}
    )
    current = evaluate(changed)
    assert (current.verdict, current.satisfied) == ("pending", 0)
    assert current.items[0].value is None
    assert current.items[0].accepted_run_id is None
    assert current.items[0].candidate_ids == ()
    assert changed.history[0].summary.items[0].accepted_run_id == "A"
    late = accepted.runs[0].model_copy(update={"run_id": "late"})
    with pytest.raises(ValueError):
        apply(changed, RecordRun(run=late, expected_revision=1))


def test_legacy_pass_without_metric_is_pending() -> None:
    project = example_project()
    legacy = project.items[0].model_copy(update={"legacy_verdict": "passed"})
    summary = evaluate(project.model_copy(update={"items": (legacy,), "runs": ()}))
    assert (summary.verdict, summary.satisfied) == ("pending", 0)
    assert "待核验" in summary.items[0].reason
    assert summary.items[0].value is summary.items[0].margin is None


@pytest.mark.parametrize(
    ("hz", "margin", "verdict"),
    [
        ("0", "-500", "failed"),
        ("499.999999999", "-0.000000001", "failed"),
        ("500", "0", "passed"),
        ("500.000000001", "0.000000001", "passed"),
    ],
)
def test_compare_unrounded_values(hz: str, margin: str, verdict: str) -> None:
    project = example_project()
    run = project.runs[0].model_copy(update={"value": Decimal(hz)})
    sample = project.model_copy(update={"runs": (run,)})
    summary = evaluate(apply(sample, Accept(run_id="A", expected_revision=0)))
    assert summary.verdict == verdict
    assert (summary.items[0].value, summary.items[0].margin) == (
        Decimal(hz),
        Decimal(margin),
    )
