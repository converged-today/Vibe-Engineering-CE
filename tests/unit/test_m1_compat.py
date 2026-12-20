"""独立合成工程验证失败重跑与早期 schema 1 判定历史。"""

import json
import sqlite3
from contextlib import closing
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError
from vibe_engineering.core.errors import Refused
from vibe_engineering.flow.demo import example_project
from vibe_engineering.flow.models import Project, Run
from vibe_engineering.flow.operations import (
    Accept,
    RecordRun,
    Return,
    SetLimit,
    apply,
)
from vibe_engineering.flow.verification import evaluate
from vibe_engineering.tools.registry import execute
from vibe_engineering.workspace.store import FlowStore


def _failure(a: Run) -> dict[str, Any]:
    return {
        **a.model_dump(mode="json"),
        "run_id": "B",
        "status": "failed",
        "failure_reason": "合成重跑失败",
        "value": None,
        "result_version": None,
    }


def test_failed_rerun_survives_restart_without_changing_accepted_a(
    tmp_path: Path,
) -> None:
    store = FlowStore(tmp_path)
    accepted = store.commit(Accept(run_id="A", expected_revision=0))
    before = evaluate(accepted)
    failure = _failure(accepted.runs[0])
    result = execute(store, "record_run", {"expected_revision": 1, "run": failure})
    assert result.ok and result.diff == {"from_revision": 1, "to_revision": 2}
    reopened = FlowStore(tmp_path)
    saved = reopened.read()
    assert saved.runs[:-1] == accepted.runs
    assert saved.runs[-1].model_dump(mode="json") == failure
    assert saved.history[0] == accepted.history[0]
    assert saved.history[1].action == "record_run"
    assert saved.history[1].run_id == "B"
    assert evaluate(saved) == saved.history[1].summary == before
    assert before.items[0].candidate_ids == before.items[0].conflict_ids == ()

    for name, extra in (("accept", {}), ("return", {"reason": "已核对"})):
        attempt = execute(
            reopened, name, {"expected_revision": 2, "run_id": "B", **extra}
        )
        assert attempt.error and attempt.error.code == "NOT_CANDIDATE"
        assert reopened.read() == saved
    raised = reopened.commit(SetLimit(expected_revision=2, limit_hz=Decimal(520)))
    assert raised.runs == saved.runs
    eight = evaluate(raised).items[0]
    assert eight.accepted_run_id == "A"
    assert (eight.value, eight.margin) == (Decimal("512.4"), Decimal("-7.6"))
    assert eight.verdict == "failed" and not eight.conflict_ids


def test_only_failed_run_leaves_formal_value_blank() -> None:
    example = example_project()
    failed = Run.model_validate(_failure(example.runs[0]))
    project = example.model_copy(update={"runs": (failed,)})
    summary = evaluate(project)
    eight = summary.items[0]
    assert summary.verdict == eight.verdict == "pending"
    assert eight.value is eight.margin is None and eight.accepted_run_id is None
    assert not eight.candidates and not eight.conflict_ids


@pytest.mark.parametrize(
    "changes",
    [
        {"failure_reason": None},
        {"failure_reason": " \t "},
        {"value": "0"},
        {"result_version": "P02"},
        {"status": "cancelled"},
        {"status": "completed", "failure_reason": None, "value": "512.4"},
        {"status": "completed", "failure_reason": None, "result_version": "P02"},
        {"status": "completed", "result_version": "P02", "value": "512.4"},
    ],
)
def test_refuse_inconsistent_outcomes_without_writing(
    tmp_path: Path, changes: dict[str, object]
) -> None:
    store = FlowStore(tmp_path)
    initial = store.read()
    invalid = _failure(initial.runs[0]) | changes
    response = execute(store, "record_run", {"expected_revision": 0, "run": invalid})
    assert response.error and response.error.code == "INVALID_ARGUMENT"
    assert store.read() == initial


def test_python_rerun_is_revalidated() -> None:
    a = example_project().runs[0]
    failed = Run.model_validate(_failure(a))
    with pytest.raises(ValidationError):
        RecordRun(
            run=failed.model_copy(update={"failure_reason": "  "}), expected_revision=0
        )


def _history() -> Project:
    p = apply(example_project(), SetLimit(expected_revision=0, limit_hz=Decimal(520)))
    p = apply(p, Accept(run_id="A", expected_revision=1))
    b = p.runs[0].model_copy(
        update={"run_id": "B", "result_version": "P02", "value": Decimal("498.6")}
    )
    p = apply(p, RecordRun(run=b, expected_revision=2))
    p = apply(p, SetLimit(expected_revision=3, limit_hz=Decimal(500)))
    return apply(p, Return(run_id="B", expected_revision=4, reason="保留 A"))


def _old_format(project: Project) -> dict[str, Any]:
    raw = project.model_dump(mode="json")
    for run in raw["runs"]:
        run.pop("status")
        run.pop("failure_reason")
    for event in raw["history"]:
        event.pop("previous_source")
        event.pop("new_source")
        for row in event["summary"]["items"]:
            row["candidate_ids"] = [c["run_id"] for c in row.pop("candidates")]
    return raw


def _write_fixture(store: FlowStore, raw: dict[str, Any]) -> None:
    with closing(sqlite3.connect(store.path)) as db, db:
        db.execute("UPDATE project SET body=? WHERE id=1", (json.dumps(raw),))


def test_schema_one_uses_each_historical_limit_and_exact_run(tmp_path: Path) -> None:
    store = FlowStore(tmp_path / "合成 旧工程")
    expected = _history()
    raw = _old_format(expected)
    _write_fixture(store, raw)
    original = store.path.read_bytes()
    assert Project.model_validate(raw) == expected
    assert raw == _old_format(expected)
    reopened = FlowStore(store.root)
    project = reopened.read()
    assert project == expected
    assert all(
        r.status == "completed" and r.failure_reason is None for r in project.runs
    )
    rows = [event.summary.items[0] for event in project.history]
    assert [r.candidate_ids for r in rows] == [("A",), (), ("B",), ("B",), ()]
    assert [r.candidates[0].margin for r in rows if r.candidates] == [
        Decimal("-7.6"),
        Decimal("-21.4"),
        Decimal("-1.4"),
    ]
    assert rows[2].conflict_ids == ()
    assert rows[3].conflict_ids == ("B",)
    assert rows[4].accepted_run_id == "A"
    assert rows[4].margin == Decimal("12.4")
    args = {"expected_revision": 5, "limit_hz": "515"}
    assert execute(reopened, "status", {}).ok
    assert execute(reopened, "preview_limit", args).ok
    assert store.path.read_bytes() == original
    assert execute(reopened, "set_limit", args).ok
    updated = FlowStore(store.root).read()
    assert updated.revision == 6 and updated.history[:-1] == expected.history
    assert updated.runs == expected.runs
    assert updated.history[-1].summary.items[0].margin == Decimal("-2.6")
    with closing(sqlite3.connect(store.path)) as db:
        stored = json.loads(
            db.execute("SELECT body FROM project WHERE id=1").fetchone()[0]
        )
    assert stored == updated.model_dump(mode="json")


@pytest.mark.parametrize(
    ("index", "ids"),
    [(0, ["missing"]), (0, ["F"]), (0, ["B"]), (0, ["A", "A"]), (1, ["A"])],
)
def test_untraceable_older_candidate_is_not_replaced_with_latest(
    tmp_path: Path, index: int, ids: list[str]
) -> None:
    store = FlowStore(tmp_path)
    raw = _old_format(_history())
    raw["history"][index]["summary"]["items"][0]["candidate_ids"] = ids
    _write_fixture(store, raw)
    original = store.path.read_bytes()
    with pytest.raises(Refused) as exc:
        store.read()
    assert exc.value.code == "INVALID_PROJECT"
    assert store.path.read_bytes() == original


@pytest.mark.parametrize("damage", ["candidate", "accepted", "action", "mixed"])
def test_old_history_cannot_promote_failed_b(tmp_path: Path, damage: str) -> None:
    store = FlowStore(tmp_path)
    p = store.commit(Accept(run_id="A", expected_revision=0))
    failed = Run.model_validate(_failure(p.runs[0]))
    store.commit(RecordRun(run=failed, expected_revision=1))
    p = store.commit(SetLimit(limit_hz=Decimal(520), expected_revision=2))
    raw = p.model_dump(mode="json")
    event = raw["history"][1]
    row = event["summary"]["items"][0]
    if damage == "candidate":
        row.pop("candidates")
        row["candidate_ids"] = ["B"]
    elif damage == "accepted":
        row["accepted_run_id"] = "B"
    elif damage == "action":
        event["action"] = "accept"
    else:
        row["candidate_ids"] = []
    _write_fixture(store, raw)
    response = execute(store, "status", {})
    assert response.error and response.error.code == "INVALID_PROJECT"


def test_returned_candidate_still_has_to_match_the_original_input(
    tmp_path: Path,
) -> None:
    store = FlowStore(tmp_path)
    raw = _old_format(_history())
    # 最后一条已退回 B。历史中的 A、B 仍然必须来自同一份输入。
    raw["runs"][-1]["source"]["input_digest"] = "0" * 64
    _write_fixture(store, raw)
    with pytest.raises(Refused) as exc:
        store.read()
    assert exc.value.code == "INVALID_PROJECT"


def test_legacy_whole_verdict_cannot_supply_missing_metric(tmp_path: Path) -> None:
    store = FlowStore(tmp_path)
    raw = _old_format(example_project())
    raw["items"][0]["legacy_verdict"] = "passed"
    raw["runs"] = [raw["runs"][1]]
    _write_fixture(store, raw)
    summary = evaluate(store.read())
    assert summary.satisfied == 0 and summary.verdict == "pending"
    eight, four = summary.items
    assert eight.accepted_run_id is None and eight.value is None
    assert eight.candidates == () and "待核验" in eight.reason
    assert four.candidate_ids == ("F",)
