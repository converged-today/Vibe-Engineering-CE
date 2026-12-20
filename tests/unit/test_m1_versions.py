"""合成换版、迟到结果和输入历史，全部使用独立临时工程。"""

import json
import sqlite3
from contextlib import closing
from decimal import Decimal
from hashlib import sha256
from pathlib import Path

import pytest
from pydantic import ValidationError
from vibe_engineering.core.errors import Refused
from vibe_engineering.flow.models import InputRef, Project, Run
from vibe_engineering.flow.operations import (
    Accept,
    ChangeInput,
    RecordRun,
    SetLimit,
    SetRole,
)
from vibe_engineering.flow.verification import evaluate
from vibe_engineering.tools.registry import execute
from vibe_engineering.workspace.store import FlowStore


def _source(old: InputRef, version: str = "I02", revision: str = "R04") -> InputRef:
    return old.model_copy(
        update={
            "design_revision": revision,
            "input_version": version,
            "input_digest": sha256(
                f"synthetic/{revision}/{version}".encode()
            ).hexdigest(),
        }
    )


def _change(source: InputRef, revision: int) -> ChangeInput:
    return ChangeInput(
        expected_revision=revision,
        condition_id="eight",
        source=source,
        reason="合成换版",
    )


def _rerun(a: Run, run_id: str, source: InputRef) -> Run:
    return a.model_copy(
        update={
            "run_id": run_id,
            "source": source,
            "value": Decimal("480.1"),
            "result_version": f"P-{run_id}",
        }
    )


@pytest.mark.parametrize("design", ["R04", "R05"])
def test_switch_only_eight_and_keep_late_result_in_history(
    tmp_path: Path, design: str
) -> None:
    store = FlowStore(tmp_path / "合成 输入换版")
    store.commit(Accept(run_id="F", expected_revision=0))
    before = store.commit(Accept(run_id="A", expected_revision=1))
    a = before.runs[0]
    new = _source(a.source, revision=design)
    command = _change(new, 2)
    result = execute(store, "change_input", command.model_dump(mode="json"))
    assert result.ok and result.diff == {"from_revision": 2, "to_revision": 3}
    switched = store.read()
    assert switched.history[:-1] == before.history
    assert switched.target_version == before.target_version
    assert switched.items[0].source == new
    assert switched.items[1] == before.items[1]
    event = switched.history[-1]
    assert event.action == "change_input" and event.condition_id == "eight"
    assert event.previous_source == a.source and event.new_source == new
    assert event.run_id is None and event.reason == command.reason
    eight, four = event.summary.items
    assert eight.verdict == "pending" and "待复核" in eight.reason
    assert eight.accepted_run_id is None and eight.value is eight.margin is None
    assert not eight.candidates and not eight.conflict_ids
    assert four == evaluate(before).items[1]
    assert four.accepted_run_id == "F" and four.margin == Decimal("-13.8")

    late = _rerun(a, "C", a.source)
    saved = store.commit(RecordRun(expected_revision=3, run=late))
    reopened = FlowStore(store.root)
    assert reopened.read() == saved
    assert saved.runs == (*before.runs, late)
    assert saved.history[-1].action == "record_run"
    assert saved.history[-1].run_id == "C"
    assert saved.history[-1].summary == event.summary == evaluate(saved)
    assert saved.history[1].summary.items[0].accepted_run_id == "A"
    assert saved.history[1].summary.items[0].margin == Decimal("12.4")
    for action in ("accept", "return"):
        refused = execute(
            reopened, action, {"expected_revision": 4, "run_id": "C", "reason": "复核"}
        )
        assert refused.error and refused.error.code == "NOT_CANDIDATE"
    assert reopened.read() == saved

    # 新输入的结果需单独采信，不能与 A 或 C 形成冲突。
    current = _rerun(a, "D", new)
    rerun = reopened.commit(RecordRun(expected_revision=4, run=current))
    item = evaluate(rerun).items[0]
    assert item.candidate_ids == ("D",) and item.conflict_ids == ()
    accepted = reopened.commit(Accept(expected_revision=5, run_id="D"))
    assert evaluate(accepted).items[0].accepted_run_id == "D"
    raised = reopened.commit(SetLimit(expected_revision=6, limit_hz=Decimal(520)))
    assert raised.runs == accepted.runs and raised.items == accepted.items
    assert evaluate(raised).items[0].margin == Decimal("-39.9")
    assert evaluate(raised).items[1].accepted_run_id == "F"


def test_returning_to_frozen_input_never_promotes_late_result(tmp_path: Path) -> None:
    store = FlowStore(tmp_path)
    a = store.commit(Accept(run_id="A", expected_revision=0)).runs[0]
    i02 = _source(a.source)
    store.commit(_change(i02, 1))
    store.commit(_change(_source(a.source, "I03", "R05"), 2))
    store.commit(RecordRun(expected_revision=3, run=_rerun(a, "C", a.source)))
    # I02 没有对应的初始运行，切换记录本身即为它的历史引用。
    store.commit(RecordRun(expected_revision=4, run=_rerun(a, "D", i02)))
    back = store.commit(_change(a.source, 5))
    item = evaluate(back).items[0]
    assert item.accepted_run_id == "A" and item.margin == Decimal("12.4")
    assert not item.candidates and not item.conflict_ids
    assert FlowStore(tmp_path).read() == back


def test_no_implicit_switch_for_four_required_or_limit_changes(tmp_path: Path) -> None:
    store = FlowStore(tmp_path)
    accepted = store.commit(Accept(run_id="A", expected_revision=0))
    both = store.commit(
        SetRole(condition_id="four", role="required", expected_revision=1)
    )
    assert both.items[0] == accepted.items[0]
    assert evaluate(both).items[0] == evaluate(accepted).items[0]
    raised = store.commit(SetLimit(expected_revision=2, limit_hz=Decimal(520)))
    assert raised.items == both.items and raised.runs == accepted.runs
    assert all(
        e.previous_source is None and e.new_source is None for e in raised.history
    )
    assert evaluate(raised).items[0].accepted_run_id == "A"


@pytest.mark.parametrize(
    "key",
    ["project_id", "branch", "position", "analysis_id", "condition_id", "scheme_id"],
)
def test_no_cross_scope_switch(tmp_path: Path, key: str) -> None:
    store = FlowStore(tmp_path)
    original = store.read()
    proposed = _source(original.runs[0].source).model_copy(update={key: "other"})
    with pytest.raises(Refused) as exc:
        store.commit(_change(proposed, 0))
    assert exc.value.code == "INPUT_MISMATCH"
    assert store.read() == original


def test_reject_stale_unknown_and_redefined_versions_without_writes(
    tmp_path: Path,
) -> None:
    store = FlowStore(tmp_path)
    a = store.read().runs[0]
    i02 = _source(a.source)
    switched = store.commit(_change(i02, 0))
    original = store.path.read_bytes()
    altered = a.source.model_copy(update={"input_digest": "0" * 64})
    for source, revision, code in (
        (i02, 1, "UNCHANGED"),
        (i02.model_copy(update={"input_version": "I03"}), 1, "UNCHANGED"),
        (altered, 1, "INPUT_VERSION_CONFLICT"),
        (_source(a.source, "I02", "R05"), 1, "INPUT_VERSION_CONFLICT"),
        (_source(a.source, "I03"), 0, "STALE"),
    ):
        with pytest.raises(Refused) as exc:
            store.commit(_change(source, revision))
        assert exc.value.code == code
    for source in (
        altered,
        _source(a.source, "I03"),
        a.source.model_copy(update={"branch": "other"}),
    ):
        with pytest.raises(Refused) as exc:
            store.commit(RecordRun(run=_rerun(a, "C", source), expected_revision=1))
        assert exc.value.code == "INPUT_MISMATCH"
    with pytest.raises(ValidationError):
        ChangeInput(
            expected_revision=1, condition_id="eight", source=a.source, reason=" "
        )
    assert store.read() == switched
    assert store.path.read_bytes() == original


@pytest.mark.parametrize(
    "damage",
    ["previous", "new", "missing", "identity", "run", "wrong_action", "late_candidate"],
)
def test_inconsistent_input_history_is_rejected(tmp_path: Path, damage: str) -> None:
    store = FlowStore(tmp_path)
    a = store.commit(Accept(run_id="A", expected_revision=0)).runs[0]
    store.commit(_change(_source(a.source), 1))
    store.commit(RecordRun(run=_rerun(a, "C", a.source), expected_revision=2))
    saved = store.commit(_change(_source(a.source, "I03"), 3))
    body = saved.model_dump(mode="json")
    event = body["history"][1]
    if damage == "previous":
        event["previous_source"]["input_digest"] = "1" * 64
    elif damage == "new":
        event["new_source"]["input_version"] = "I09"
    elif damage == "missing":
        event.pop("previous_source")
    elif damage == "identity":
        body["items"][0]["source"]["branch"] = "other"
    elif damage == "run":
        body["runs"][-1]["source"] = body["items"][0]["source"]
    elif damage == "wrong_action":
        event["action"] = "set_limit"
    else:
        row = body["history"][2]["summary"]["items"][0]
        row["candidates"] = [{"run_id": "C", "margin": "-19.9"}]
    with closing(sqlite3.connect(store.path)) as db, db:
        db.execute("UPDATE project SET body=? WHERE id=1", (json.dumps(body),))
    original = store.path.read_bytes()
    with pytest.raises(Refused) as exc:
        store.read()
    assert exc.value.code == "INVALID_PROJECT"
    assert store.path.read_bytes() == original


@pytest.mark.parametrize(
    "damage",
    [
        "unaccepted_pass",
        "unaccepted_verdict",
        "stray_zero",
        "stray_margin",
        "missing_row",
        "duplicate_row",
        "missing_candidate",
        "wrong_candidate_margin",
        "unaccepted_conflict",
        "changed_limit",
        "changed_target_version",
        "changed_role",
        "wrong_margin",
        "wrong_row_verdict",
        "wrong_summary_verdict",
        "wrong_satisfied",
    ],
)
def test_validate_intermediate_snapshots_even_after_reselecting_i01(
    tmp_path: Path, damage: str
) -> None:
    store = FlowStore(tmp_path)
    a = store.commit(Accept(run_id="A", expected_revision=0)).runs[0]
    store.commit(_change(_source(a.source), 1))
    saved = store.commit(_change(a.source, 2))
    assert store.read() == saved
    body = saved.model_dump(mode="json")
    first, middle, last = [event["summary"] for event in body["history"]]
    assert first == last
    eight, four = middle["items"]
    assert eight["accepted_run_id"] is None and eight["verdict"] == "pending"
    if damage == "unaccepted_pass":
        eight.update(value="541.9", margin="41.9", verdict="passed")
        middle.update(verdict="passed", satisfied=1)
    elif damage == "unaccepted_verdict":
        eight["verdict"] = "passed"
        middle.update(verdict="passed", satisfied=1)
    elif damage == "stray_zero":
        eight["value"] = "0"
    elif damage == "stray_margin":
        eight["margin"] = "0"
    elif damage == "missing_row":
        middle["items"].pop()
    elif damage == "duplicate_row":
        middle["items"][1] = eight.copy()
    elif damage == "missing_candidate":
        four["candidates"] = []
    elif damage == "wrong_candidate_margin":
        four["candidates"][0]["margin"] = "13.8"
    elif damage == "unaccepted_conflict":
        four.update(conflict_ids=["F"], verdict="conflict")
    elif damage == "changed_limit":
        # 伪造的行内余量自洽，但切换输入并非修改门限。
        middle["limit_hz"] = "520"
        four["candidates"][0]["margin"] = "-33.8"
    elif damage == "changed_target_version":
        middle["target_version"] += 1
    elif damage == "changed_role":
        four["role"] = "required"
    elif damage == "wrong_margin":
        first["items"][0]["margin"] = "-12.4"
    elif damage == "wrong_row_verdict":
        first["items"][0]["verdict"] = "failed"
        first.update(verdict="failed", satisfied=0)
    elif damage == "wrong_summary_verdict":
        middle.update(verdict="passed", satisfied=1)
    else:
        middle["satisfied"] = 1
    with closing(sqlite3.connect(store.path)) as db, db:
        db.execute("UPDATE project SET body=? WHERE id=1", (json.dumps(body),))
    original = store.path.read_bytes()
    for action, args in (
        ("status", {}),
        ("set_limit", {"expected_revision": 3, "limit_hz": "520"}),
    ):
        response = execute(store, action, args)
        assert response.error and response.error.code == "INVALID_PROJECT"
    assert store.path.read_bytes() == original


@pytest.mark.parametrize(
    "damage", ["hide_conflict", "duplicate_conflict", "ignore_conflict"]
)
def test_old_candidate_ids_recover_conflict_at_exact_limit(
    tmp_path: Path, damage: str
) -> None:
    store = FlowStore(tmp_path)
    a = store.commit(Accept(run_id="A", expected_revision=0)).runs[0]
    store.commit(SetLimit(expected_revision=1, limit_hz=Decimal("512.4")))
    store.commit(RecordRun(run=_rerun(a, "B", a.source), expected_revision=2))
    store.commit(SetRole(condition_id="four", role="required", expected_revision=3))
    store.commit(Accept(run_id="F", expected_revision=4))
    saved = store.commit(SetLimit(expected_revision=5, limit_hz=Decimal(520)))
    body = saved.model_dump(mode="json")
    for event in body["history"]:
        for row in event["summary"]["items"]:
            row["candidate_ids"] = [c["run_id"] for c in row.pop("candidates")]
    restored = Project.model_validate(body)
    assert restored == saved
    at_limit = restored.history[1].summary
    assert at_limit.items[0].margin == 0 and at_limit.verdict == "passed"
    both = restored.history[4].summary
    assert both.items[0].conflict_ids == ("B",)
    assert both.items[1].verdict == "failed" and both.verdict == "conflict"
    assert restored.history[5].summary.verdict == "failed"

    summary = body["history"][4]["summary"]
    eight = summary["items"][0]
    if damage == "hide_conflict":
        eight.update(conflict_ids=[], verdict="passed")
        summary["verdict"] = "failed"
    elif damage == "duplicate_conflict":
        eight["conflict_ids"].append("B")
    else:
        summary["verdict"] = "failed"
    with pytest.raises(ValidationError):
        Project.model_validate(body)
