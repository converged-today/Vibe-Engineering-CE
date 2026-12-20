"""PRD §2、§4 的纯函数演练。使用合成来源，不接触工作区或工程证据。"""

import json
from copy import deepcopy
from typing import Any

import pytest
from vibe_engineering.flow.decision import decide, evaluate

type Record = dict[str, Any]


def _sources() -> Record:
    return {
        "proposal_id": "P0001",
        "release_id": "r-test",
        "base_id": "R04",
        "base_mass_kg": 1.36,
        "mass_kg": 1.418,
        "material_revision": "sample-aluminum-v1",
        "native_sha256": "a" * 64,
        "step_sha256": "b" * 64,
        "eight": {
            "run_id": "R8",
            "review_sha256": "c" * 64,
            "inp_sha256": "d" * 64,
            "hz": 534.4,
            "simulated": True,
        },
        "four": {
            "run_id": "R4",
            "review_sha256": "e" * 64,
            "inp_sha256": "f" * 64,
            "hz": 486.2,
            "simulated": True,
        },
    }


def _args(case: str = "eight", reason: str = "") -> Record:
    return {
        "condition": case,
        "run_id": "R8" if case == "eight" else "R4",
        "reason": reason,
    }


def _event(events: list[Record], source: Record, action: str, **args: Any) -> Record:
    entry = decide(events, source, "R04", action, args)
    events.append({**entry, "seq": len(events) + 1, "time": "2026-12-19T10:00:00Z"})
    decision: Record = entry["decision"]
    return decision


def _approved(source: Record) -> list[Record]:
    events: list[Record] = []
    _event(events, source, "accept", **_args())
    _event(events, source, "approve", reason="演练评审")
    return events


def test_prd_sample_keeps_candidates_separate_and_snapshots_immutable() -> None:
    sources = _sources()
    events: list[Record] = []
    pending = evaluate(events, sources, "R04")
    assert pending["stage"] == "open" and pending["simulated"]
    assert pending["metrics"]["eight"] == {
        "required": True,
        "status": "candidate",
        "value_hz": None,
        "margin_hz": None,
        "run_id": "R8",
    }
    assert not pending["can_approve"] and not pending["can_merge"]
    assert pending["mass"] == {
        "part_kg": 1.418,
        "part_limit_kg": 1.50,
        "part_margin_kg": 0.082,
        "others_kg": 21.54,
        "total_kg": 22.958,
        "total_limit_kg": 23.10,
        "total_margin_kg": 0.142,
        "passed": True,
    }
    original = deepcopy(sources)
    args = _args()
    accepted = decide(events, sources, "R04", "accept", args)
    assert events == [] and sources == original
    args["reason"] = "later"
    sources["eight"]["hz"] = 0
    assert accepted["args"] == _args() and accepted["sources"] == original
    current = evaluate([accepted], original, "R04")
    assert current == accepted["decision"] and current["can_approve"]
    assert current["metrics"]["eight"]["margin_hz"] == 34.4
    assert current["metrics"]["four"]["value_hz"] is None
    assert current["worst"] == "eight" and not current["blockers"]
    assert "events" not in accepted


def test_limit_reassessment_uses_accepted_run_without_rewriting_history() -> None:
    source = _sources()
    source["eight"]["hz"] = 512.4
    events: list[Record] = []
    _event(events, source, "accept", **_args())
    _event(events, source, "policy", limit_hz=520, four_required=False)
    _event(events, source, "policy", limit_hz=500, four_required=False)
    metrics = [e["decision"]["metrics"]["eight"] for e in events]
    assert [m["margin_hz"] for m in metrics] == [12.4, -7.6, 12.4]
    assert [m["status"] for m in metrics] == ["passed", "failed", "passed"]
    assert {m["run_id"] for m in metrics} == {"R8"}
    assert (
        evaluate(json.loads(json.dumps(events)), source, "R04")
        == events[-1]["decision"]
    )


def test_four_required_and_worst_only_count_required_evidence() -> None:
    source = _sources()
    events: list[Record] = []
    _event(events, source, "accept", **_args())
    ref = _event(events, source, "accept", **_args("four"))
    assert ref["metrics"]["four"]["status"] == "failed"
    assert ref["worst"] == "eight" and ref["can_approve"]
    required = _event(events, source, "policy", limit_hz=500, four_required=True)
    assert required["worst"] == "four" and not required["can_approve"]
    assert required["metrics"]["four"]["margin_hz"] == -13.8
    assert any("四孔" in reason for reason in required["blockers"])
    _event(events, source, "policy", limit_hz=480, four_required=True)
    assert events[-1]["decision"]["metrics"]["four"]["margin_hz"] == 6.2
    again = _event(events, source, "policy", limit_hz=500, four_required=False)
    assert again == ref


def test_adding_missing_four_never_reuses_eight_or_invalidates_its_acceptance() -> None:
    source = _sources()
    four = source["four"]
    source["four"] = None
    events = _approved(source)
    pending = _event(events, source, "policy", limit_hz=500, four_required=True)
    assert pending["metrics"]["four"]["status"] == "missing"
    assert not pending["can_merge"] and not pending["can_approve"]
    source["four"] = four
    changed = evaluate(events, source, "R04")
    assert changed["metrics"]["eight"] == pending["metrics"]["eight"]
    assert changed["metrics"]["four"]["status"] == "candidate"
    assert not changed["can_approve"]


@pytest.mark.parametrize(
    ("hz", "status"), [(500, "passed"), (499.999999999, "failed"), (0, "failed")]
)
def test_frequency_does_not_round_or_hide_zero(hz: float, status: str) -> None:
    source = _sources()
    source["eight"]["hz"] = hz
    summary = _event([], source, "accept", **_args())
    assert summary["metrics"]["eight"]["status"] == status
    assert summary["metrics"]["eight"]["value_hz"] == hz
    assert summary["can_approve"] == (hz >= 500)


@pytest.mark.parametrize(
    ("kg", "passed", "margin"),
    [(1.50, True, 0.06), (1.52, False, 0.04), (1.56, False, 0), (1.57, False, -0.01)],
)
def test_both_mass_limits_are_independent(
    kg: float, passed: bool, margin: float
) -> None:
    source = _sources()
    source["mass_kg"] = kg
    result = _event([], source, "accept", **_args())
    assert result["mass"]["total_margin_kg"] == margin
    assert result["mass"]["passed"] is passed and result["can_approve"] is passed


def test_return_metric_and_return_review_require_reason() -> None:
    source = _sources()
    events: list[Record] = []
    for action, args in (
        ("return_metric", _args(reason=" ")),
        ("return_review", {"reason": ""}),
    ):
        with pytest.raises(ValueError, match="理由"):
            decide(events, source, "R04", action, args)
    summary = _event(events, source, "return_metric", **_args(reason="支承需复核"))
    assert summary["metrics"]["eight"]["status"] == "returned"
    assert summary["metrics"]["eight"]["margin_hz"] is None
    assert not summary["can_approve"]
    events = _approved(source)
    returned = _event(events, source, "return_review", reason="补算四孔")
    assert returned["stage"] == "returned" and not returned["can_merge"]
    with pytest.raises(ValueError):
        decide(events, source, "R04", "merge", {"reason": ""})


def test_merge_requires_separate_approval_and_becomes_read_only() -> None:
    source = _sources()
    events = _approved(source)
    with pytest.raises(ValueError):
        decide(events[:-1], source, "R04", "merge", {"reason": ""})
    assert events[-1]["decision"]["can_merge"]
    merged = _event(events, source, "merge", reason="")
    assert merged == evaluate(events, source, source["release_id"])
    assert merged["stage"] == "merged" and merged["simulated"]
    assert not merged["can_merge"] and not merged["can_approve"]
    with pytest.raises(ValueError, match="只读"):
        decide(events, source, source["release_id"], "merge", {"reason": ""})


def test_mainline_advanced_and_policy_round_trip_revoke_approval() -> None:
    source = _sources()
    events = _approved(source)
    for head in ("another", source["release_id"]):
        assert not evaluate(events, source, head)["can_merge"]
        with pytest.raises(ValueError):
            decide(events, source, head, "merge", {"reason": ""})
    _event(events, source, "policy", limit_hz=480, four_required=False)
    before = _event(events, source, "policy", limit_hz=500, four_required=False)
    assert before["can_approve"] and not before["can_merge"]
    assert events[1]["decision"]["stage"] == "approved"


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("release_id", "other"),
        ("material_revision", "new"),
        ("step_sha256", "0" * 64),
        ("native_sha256", "0" * 64),
        ("mass_kg", 1.49),
        ("eight", None),
        ("eight.run_id", "new"),
        ("eight.review_sha256", "9" * 64),
        ("eight.inp_sha256", "0" * 64),
        ("eight.hz", 535),
        ("eight.simulated", False),
        ("four.hz", 480),
    ],
)
def test_changed_sources_never_inherit_approval(key: str, value: object) -> None:
    source = _sources()
    events = _approved(source)
    expected = deepcopy(events)
    if "." in key:
        group, field = key.split(".")
        source[group][field] = value
    else:
        source[key] = value
    current = evaluate(events, source, "R04")
    assert current["stage"] == "open" and not current["can_merge"]
    assert current["metrics"]["eight"]["value_hz"] == (
        534.4 if key == "four.hz" else None
    )
    with pytest.raises(ValueError):
        decide(events, source, "R04", "merge", {"reason": ""})
    assert events == expected


@pytest.mark.parametrize(
    ("action", "args"),
    [
        ("policy", {"four_required": 1, "limit_hz": 501}),
        ("policy", {"four_required": True, "limit_hz": float("nan")}),
        ("policy", {"four_required": True, "limit_hz": -1}),
        ("accept", {**_args(), "run_id": "R4"}),
        ("accept", {**_args(), "condition": "other"}),
        ("accept", {**_args(), "hz": 600}),
        ("approve", {"reason": ""}),
        ("unknown", {}),
    ],
)
def test_invalid_commands(action: str, args: Record) -> None:
    with pytest.raises(ValueError):
        decide([], _sources(), "R04", action, args)


def test_missing_or_corrupt_evidence_and_forged_history_do_not_pass() -> None:
    source = _sources()
    events = _approved(source)
    events[0]["decision"]["metrics"]["eight"]["margin_hz"] = 0
    with pytest.raises(ValueError):
        evaluate(events, source, "R04")
    for invalid in (None, False, -1, float("inf")):
        with pytest.raises(ValueError):
            evaluate([], {**source, "mass_kg": invalid}, "R04")
    source["four"] = source["eight"]
    with pytest.raises(ValueError):
        evaluate([], source, "R04")


def test_published_design_without_runs_has_budget_but_no_accepted_value() -> None:
    source = {**_sources(), "eight": None, "four": None}
    result = evaluate([], source, "R04")
    assert result["mass"]["passed"] and result["worst"] is None
    assert not result["can_approve"] and not result["can_merge"]
    assert len(result["blockers"]) == 1 and "八孔" in result["blockers"][0]
    for metric in result["metrics"].values():
        assert metric["status"] == "missing"
        assert metric["run_id"] is metric["value_hz"] is metric["margin_hz"] is None
    with pytest.raises(ValueError):
        decide([], source, "R04", "accept", _args())


def test_return_only_excludes_the_specified_run() -> None:
    source = _sources()
    events: list[Record] = []
    _event(events, source, "return_metric", **_args(reason="复核支承"))
    with pytest.raises(ValueError):
        decide(events, source, "R04", "accept", _args())
    source["eight"]["run_id"] = "R8-new"
    assert evaluate(events, source, "R04")["metrics"]["eight"]["status"] == "candidate"
    next_choice = {**_args(), "run_id": "R8-new"}
    result = _event(events, source, "accept", **next_choice)
    assert result["can_approve"] and result["metrics"]["eight"]["run_id"] == "R8-new"
    assert events[0]["sources"]["eight"]["run_id"] == "R8"


@pytest.mark.parametrize("simulated", [True, False])
def test_rehearsal_marking_includes_reference_evidence_and_survives_merge(
    simulated: bool,
) -> None:
    source = _sources()
    source["eight"]["simulated"] = False
    source["four"]["simulated"] = simulated
    events = _approved(source)
    merged = _event(events, source, "merge", reason="仅测试标记")
    assert merged["simulated"] is simulated
    changed = evaluate(events, {**source, "four": None}, source["release_id"])
    assert changed["stage"] == "merged" and changed["blockers"]
    assert changed["simulated"] is simulated
    assert not changed["can_merge"] and not changed["can_approve"]


def test_change_of_proposal_or_forged_merge_history_is_rejected() -> None:
    source = _sources()
    events = _approved(source)
    with pytest.raises(ValueError, match="提案历史"):
        evaluate(events, {**source, "proposal_id": "P0002"}, "R04")
    _event(events, source, "merge", reason="")
    with pytest.raises(ValueError):
        evaluate([events[0], events[2]], source, source["release_id"])
