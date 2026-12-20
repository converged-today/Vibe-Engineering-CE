"""合成提案隔离 CAD 与求解器，保留真实写锁、事件重放和原子文件替换。"""

import getpass
import json
from copy import deepcopy
from hashlib import sha256
from pathlib import Path
from unittest.mock import Mock

import pytest
from vibe_engineering.cad import four_trace
from vibe_engineering.cad.iteration import Iterations
from vibe_engineering.core.errors import Refused
from vibe_engineering.flow import validation
from vibe_engineering.flow.validation import Record, Validation

P, OTHER = "P0001", "P0002"
ACCEPT = {"condition": "eight", "run_id": "R8", "reason": "核对原始频率"}
POLICY = {"limit_hz": 500, "four_required": True}
HOLES = ["H01", "H03", "H05", "H07"]
CHECKS = ["units", "materials", "loads", "constraints", "mesh_quality", "conversion"]
SHA4 = "4" * 64


def proposal(key: str) -> Record:
    return {
        "id": key,
        "version": 10,
        "phase": "completed",
        "attempt": "a" * 16,
        "base": {"design_mass_kg": 1.36},
        "release": {
            "id": "release-" + key,
            "draft_id": "draft-" + key,
            "design_mass_kg": 1.418,
            "material_revision": "al-1",
            "native_sha256": "a" * 64,
            "step_sha256": "b" * 64,
            "geometry_sha256": "c" * 64,
        },
        "review": {
            "sha256": sha256(key.encode()).hexdigest(),
            "inp_sha256": "d" * 64,
            "step_sha256": "b" * 64,
            "geometry_sha256": "c" * 64,
            "mesh_sha256": "e" * 64,
            "design_mass_kg": 1.418,
            "material": {"name": "示例铝"},
            "nodes": 160,
            "elements": 50,
            "units": "mm-N-MPa",
            "request": "U",
            "loads": "none",
        },
        "trace": {"run_id": "R8", "simulated": True},
        "result": {"run_id": "R8", "frequencies_hz": [512.4, 620, 630, 900, 910, 1000]},
    }


class SyntheticIterations(Iterations):
    def __init__(self, root: Path) -> None:
        self.tools = root.resolve()
        self.root = self.tools / "proposals"
        self.states = {k: proposal(k) for k in (P, OTHER)}
        self.fetch = Mock()
        self.four = Mock()
        for key, state in self.states.items():
            folder = self.root / key / "jobs" / state["attempt"] / "review"
            folder.mkdir(parents=True)
            (folder / "review.json").write_bytes(key.encode())

    def _baseline(self) -> None:
        pass

    def _read(self, folder: Path) -> Record:
        return deepcopy(self.states[folder.name])

    def _view(self, state: Record) -> Record:
        return state

    def model(self, kind: str, key: str, version: int) -> Record:
        self.fetch(kind, key, version)
        return {"run": self.states[key]["result"]["run_id"]}

    @property
    def book(self) -> Path:
        return self.tools / "validation.json"


@pytest.fixture
def lab(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> SyntheticIterations:
    lab = SyntheticIterations(tmp_path)
    monkeypatch.setattr(validation, "FourSolver", lambda _: lab.four)
    return lab


def submit(flow: Validation, view: Record, action: str, **args: object) -> Record:
    return flow.apply(
        view["id"], view["version"], view["sources"]["release_id"], action, args
    )


def approve(flow: Validation, key: str = P) -> Record:
    accepted = submit(flow, flow.read(key), "accept", **ACCEPT)
    return submit(flow, accepted, "approve", reason="演练")


def test_activity_is_bound_to_server_session(
    lab: SyntheticIterations, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("VE_CE_UI_REPLAY", raising=False)
    monkeypatch.setattr(getpass, "getuser", lambda: "local-fixture")
    flow = Validation(lab)
    initial = flow.read(P)
    with pytest.raises(ValueError):
        submit(flow, initial, "accept", **ACCEPT, actor="untrusted")
    accepted = submit(flow, initial, "accept", **ACCEPT)
    assert accepted["events"][0]["activity"] == {
        "before": initial["version"],
        "after": accepted["version"],
        "actor": "local-fixture",
        "source": "local_account",
        "unit": "Hz",
        "metric": "first_frequency",
    }
    monkeypatch.setenv("VE_CE_UI_REPLAY", "1")
    reviewed = submit(flow, accepted, "approve", reason="演练")
    second = reviewed["events"][1]["activity"]
    assert second["actor"] == "Playwright" and second["source"] == "automation"
    assert "metric" not in second and "unit" not in second
    assert Validation(lab).read(P) == reviewed


@pytest.mark.parametrize(
    "field", ["actor", "after", "unit", "time", "receipt", "missing"]
)
def test_inconsistent_review_record_rejected(
    lab: SyntheticIterations, field: str
) -> None:
    approve(Validation(lab))
    book = json.loads(lab.book.read_bytes())
    events = book["entries"][P]["events"]
    if field == "missing":
        del events[1]["activity"], events[1]["receipt"]
    elif field in {"receipt", "time"}:
        events[0][field] = "2020-01-01T12:00:00+00:00"
    else:
        events[0]["activity"][field] = {"actor": "other", "after": 900, "unit": "kHz"}[
            field
        ]
    lab.book.write_text(json.dumps(book), encoding="utf-8")
    with pytest.raises(ValueError):
        Validation(lab).read(P)


def test_stale_window_and_busy_writer_cannot_append_events(
    lab: SyntheticIterations,
) -> None:
    first, second = Validation(lab), Validation(lab)
    stale = second.read(P)
    with lab._writer(), pytest.raises(Refused) as error:
        submit(second, stale, "accept", **ACCEPT)
    assert error.value.code == "BUSY" and not lab.book.exists()
    accepted = submit(first, stale, "accept", **ACCEPT)
    assert accepted["version"] == stale["version"] + 1
    saved = lab.book.read_bytes()
    with pytest.raises(ValueError, match="已更新"):
        submit(second, stale, "policy", **POLICY)
    with pytest.raises(ValueError, match="已更新"):
        second.asset(P, stale["version"], "eight")
    assert lab.book.read_bytes() == saved and second.read(P) == accepted
    lab.fetch.assert_called_once_with("cae", P, 10)


def test_changed_limit_invalidates_approval_without_recomputing(
    lab: SyntheticIterations,
) -> None:
    flow = Validation(lab)
    approved = approve(flow)
    assert approved["decision"]["can_merge"]
    before = lab.fetch.call_count
    raised = submit(flow, approved, "policy", limit_hz=520, four_required=False)
    metric = raised["decision"]["metrics"]["eight"]
    assert metric["status"] == "failed" and metric["margin_hz"] == -7.6
    assert raised["decision"]["stage"] == "open" and not raised["decision"]["can_merge"]
    with pytest.raises(ValueError):
        submit(flow, raised, "merge", reason="不得沿用原批准")
    reset = submit(flow, raised, "policy", limit_hz=500, four_required=False)
    assert reset["decision"]["can_approve"] and not reset["decision"]["can_merge"]
    assert reset["sources"] == approved["sources"] and lab.fetch.call_count == before
    assert not lab.four.mock_calls
    restored = Validation(lab).read(P)
    assert restored["events"][:2] == approved["events"]
    assert [e["seq"] for e in restored["events"]] == [1, 2, 3, 4]


def test_four_required_does_not_borrow_eight_evidence(lab: SyntheticIterations) -> None:
    flow = Validation(lab)
    required = submit(flow, approve(flow), "policy", **POLICY)
    decision = required["decision"]
    assert decision["metrics"]["eight"]["status"] == "passed"
    assert decision["metrics"]["four"]["status"] == "missing"
    assert not decision["can_merge"] and not decision["can_approve"]
    for action, args in (
        ("approve", {"reason": "缺证据"}),
        ("accept", {**ACCEPT, "condition": "four"}),
    ):
        with pytest.raises(ValueError):
            submit(flow, required, action, **args)
    assert Validation(lab).read(P) == required


def test_merge_and_head_share_one_atomic_commit(
    lab: SyntheticIterations, monkeypatch: pytest.MonkeyPatch
) -> None:
    flow = Validation(lab)
    approve(flow, OTHER)
    approved = approve(flow)
    original = lab.book.read_bytes()
    with monkeypatch.context() as patch:
        patch.setattr(
            Path, "replace", Mock(side_effect=PermissionError("模拟目标文件被占用"))
        )
        with pytest.raises(PermissionError):
            submit(flow, approved, "merge", reason="演练合入")
    assert lab.book.read_bytes() == original and Validation(lab).read(P) == approved
    merged = submit(flow, approved, "merge", reason="演练合入")
    restarted = Validation(lab)
    assert restarted.read(P) == merged
    main = merged["mainline"]
    assert merged["head"] == approved["sources"]["release_id"]
    assert main["sources"] == approved["sources"]
    assert main["decision"]["stage"] == "merged" and main["decision"]["simulated"]
    assert main["decision"]["mass"]["total_kg"] == 22.958
    other = restarted.read(OTHER)
    assert other["mainline"] == main and not other["decision"]["can_merge"]
    before = lab.book.read_bytes()
    for view, action, args in (
        (other, "merge", {"reason": "旧基线"}),
        (merged, "policy", POLICY),
        (merged, "prepare", {"supports": HOLES}),
        (merged, "merge", {"reason": "重复"}),
    ):
        with pytest.raises(ValueError):
            submit(restarted, view, action, **args)
    assert lab.book.read_bytes() == before


def test_restart_keeps_original_evidence_and_does_not_accept_a_new_run(
    lab: SyntheticIterations,
) -> None:
    flow = Validation(lab)
    old = approve(flow)
    before = lab.book.read_bytes()
    eight = lab.states[P]
    eight["version"] += 1
    eight["trace"]["run_id"] = eight["result"]["run_id"] = "R8-later"
    eight["result"]["frequencies_hz"][0] = 540.0
    current = Validation(lab).read(P)
    assert current["events"] == old["events"]
    assert current["events"][0]["sources"]["eight"]["hz"] == 512.4
    assert current["decision"]["metrics"]["eight"]["status"] == "candidate"
    assert not current["decision"]["can_merge"]
    with pytest.raises(ValueError):
        submit(flow, current, "accept", **ACCEPT)
    assert lab.book.read_bytes() == before


def test_changed_evidence_while_reading_aborts_before_save(
    lab: SyntheticIterations,
) -> None:
    flow = Validation(lab)
    original = flow.read(P)
    lab.fetch.side_effect = lambda *_: lab.states[P]["review"].update(
        inp_sha256="f" * 64
    )
    with pytest.raises(ValueError, match="证据已变化"):
        submit(flow, original, "accept", **ACCEPT)
    assert not lab.book.exists()
    lab.states[P]["unverified"] = True
    with pytest.raises(ValueError):
        flow.read(P)


def test_merged_snapshot_keeps_its_original_source_when_current_run_changes(
    lab: SyntheticIterations,
) -> None:
    flow = Validation(lab)
    merged = submit(flow, approve(flow), "merge", reason="演练")
    original = lab.book.read_bytes()
    state = lab.states[P]
    state["result"]["run_id"] = state["trace"]["run_id"] = "R8-new"
    state["review"]["inp_sha256"] = "0" * 64
    reopened = Validation(lab).read(P)
    assert reopened["mainline"] == merged["mainline"]
    assert reopened["mainline"]["sources"]["eight"]["run_id"] == "R8"
    assert reopened["decision"]["blockers"] and not reopened["decision"]["can_merge"]
    assert lab.book.read_bytes() == original


@pytest.mark.parametrize(
    "fault", ["release", "version", "reason", "extra", "action", "holes", "run"]
)
def test_invalid_commands_are_not_committed(
    lab: SyntheticIterations, fault: str
) -> None:
    flow = Validation(lab)
    view = flow.read(P)
    version = view["version"]
    release_id = view["sources"]["release_id"]
    action = "accept"
    args: Record = dict(ACCEPT)
    if fault == "release":
        release_id = "release-other"
    elif fault == "version":
        version = True
    elif fault == "reason":
        args["reason"] = "x" * 2001
    elif fault == "extra":
        args["hz"] = "999"
    elif fault == "action":
        action = "unexpected"
    elif fault == "holes":
        action, args = "prepare", {"supports": ["H01", "H03", "H05", "H08"]}
    elif fault == "run":
        action, args = "run", {"sha256": SHA4}
    with pytest.raises(ValueError):
        flow.apply(P, version, release_id, action, args)
    assert not lab.book.exists() and not lab.four.mock_calls


@pytest.mark.parametrize(
    "fault", ["lost_head", "second_merge", "snapshot", "after_merge", "history"]
)
def test_restart_rejects_inconsistent_mainline_even_when_opening_another_proposal(
    lab: SyntheticIterations, fault: str
) -> None:
    flow = Validation(lab)
    submit(flow, approve(flow), "merge", reason="演练合入")
    data = json.loads(lab.book.read_bytes())
    history = data["entries"][P]["events"]
    if fault == "lost_head":
        data.update(head="R04", mainline=None)
    elif fault == "second_merge":
        history.insert(-1, deepcopy(history[-1]))
    elif fault == "after_merge":
        history.append(deepcopy(history[0]))
    elif fault == "history":
        history[0]["sources"]["eight"]["hz"] = 480
    else:
        data["mainline"]["sources"]["eight"]["run_id"] = "R-later"
    lab.book.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(ValueError):
        Validation(lab).read(OTHER)


@pytest.fixture
def four(lab: SyntheticIterations, monkeypatch: pytest.MonkeyPatch) -> Validation:
    # 只模拟四孔适配器和文件级核验，保留验证空间对两工况来源的交叉核对。
    def proof(path: Path, state: Record) -> Record:
        assert path == lab.tools / "validation" / P / state["attempt"] / "review"
        return {"run_id": (state["result"] or {}).get("run_id"), "simulated": True}

    monkeypatch.setattr(four_trace, "verify_four", proof)
    review = deepcopy(lab.states[P]["review"])
    review.update(sha256=SHA4, inp_sha256="f" * 64, checklist=CHECKS)
    lab.four.reuse.return_value = review
    hz = [486.2, 510, 520, 600, 610, 730]
    lab.four.run.return_value = {"run_id": "R4", "frequencies_hz": hz}
    preview = {
        "supports": {h: [] for h in HOLES},
        "hashes": {"review.json": SHA4, "R05.inp": "f" * 64, "R05.step": "b" * 64},
    }
    lab.four.preview.return_value = preview
    lab.four.result.return_value = {
        **deepcopy(preview),
        "run": "R4",
        "fields": [{"dat_hz": str(n)} for n in hz],
    }
    return Validation(lab)


def confirm_four(flow: Validation) -> Record:
    prepared = submit(flow, flow.read(P), "prepare", supports=HOLES)
    return submit(
        flow, prepared, "confirm", sha256=SHA4, reviewer="演练者", checklist=CHECKS
    )


def test_four_preparation_confirmation_run_and_per_condition_acceptance(
    lab: SyntheticIterations, four: Validation
) -> None:
    required = submit(four, approve(four), "policy", **POLICY)
    prepared = submit(four, required, "prepare", supports=HOLES)
    assert prepared["four"]["phase"] == "prepared"
    assert four.asset(P, prepared["version"], "four") == lab.four.preview.return_value
    assert (
        prepared["sources"]["four"] is None and not prepared["decision"]["can_approve"]
    )
    for digest, items in (
        (required["eight"]["review"]["sha256"], CHECKS),
        (SHA4, CHECKS[:-1]),
    ):
        with pytest.raises(ValueError):
            submit(
                four,
                prepared,
                "confirm",
                sha256=digest,
                reviewer="演练者",
                checklist=items,
            )
    lab.four.confirm.assert_not_called()
    signed = submit(
        four, prepared, "confirm", sha256=SHA4, reviewer=" 演练者 ", checklist=CHECKS
    )
    assert signed["four"]["reviewer"] == "演练者"
    lab.four.confirm.assert_called_once()
    lab.four.run.assert_not_called()
    solved = submit(four, signed, "run", sha256=SHA4)
    with pytest.raises(ValueError):
        submit(four, signed, "run", sha256=SHA4)
    lab.four.run.assert_called_once()
    assert solved["sources"]["eight"] == required["sources"]["eight"]
    assert solved["decision"]["metrics"]["four"]["status"] == "candidate"
    accepted = submit(
        four, solved, "accept", condition="four", run_id="R4", reason="核对四孔"
    )
    decision = accepted["decision"]
    assert decision["worst"] == "four" and not decision["can_approve"]
    assert decision["metrics"]["four"]["margin_hz"] == -13.8
    assert decision["metrics"]["eight"]["status"] == "passed"
    assert Validation(lab).read(P) == accepted
    lab.four.result.assert_called_once_with(
        lab.tools / "validation" / P / solved["four"]["attempt"] / "review", SHA4, "R4"
    )


@pytest.mark.parametrize("fault", ["run", "field", "hash", "supports"])
def test_four_asset_and_acceptance_both_reject_a_mismatched_model(
    lab: SyntheticIterations, four: Validation, fault: str
) -> None:
    current = submit(four, confirm_four(four), "run", sha256=SHA4)
    model = lab.four.result.return_value
    if fault == "run":
        model["run"] = "R8"
    elif fault == "field":
        model["fields"].pop(3)
    elif fault == "hash":
        model["hashes"]["R05.inp"] = "d" * 64
    else:
        model["supports"]["H02"] = []
    before = lab.book.read_bytes()
    with pytest.raises(ValueError):
        four.asset(P, current["version"], "four")
    with pytest.raises(ValueError):
        submit(four, current, "accept", condition="four", run_id="R4", reason="")
    assert lab.book.read_bytes() == before


def test_interrupted_submission_does_not_resubmit_on_restart(
    lab: SyntheticIterations, four: Validation
) -> None:
    class WorkerStopped(BaseException):
        pass

    signed = confirm_four(four)
    lab.four.run.side_effect = WorkerStopped()
    with pytest.raises(WorkerStopped):
        submit(four, signed, "run", sha256=SHA4)
    restarted = Validation(lab)
    with lab._writer():
        assert restarted.read(P)["four"]["phase"] == "running"
    interrupted = restarted.read(P)
    assert interrupted["four"]["phase"] == "failed"
    assert interrupted["sources"]["four"] is None
    assert restarted.read(P) == interrupted
    with pytest.raises(ValueError):
        submit(restarted, interrupted, "run", sha256=SHA4)
    retried = submit(restarted, interrupted, "retry")
    assert retried["four"]["phase"] == "idle" and retried["four"]["attempt"] is None
    assert retried["sources"]["eight"] == signed["sources"]["eight"]
    lab.four.run.assert_called_once()


@pytest.mark.parametrize("changed", ["step_sha256", "mesh_sha256", "geometry_sha256"])
def test_four_prepare_does_not_bind_an_unrelated_source(
    lab: SyntheticIterations, four: Validation, changed: str
) -> None:
    initial = four.read(P)
    lab.four.reuse.return_value[changed] = "0" * 64
    failed = submit(four, initial, "prepare", supports=HOLES)
    assert failed["four"]["phase"] == "failed" and failed["sources"]["four"] is None
    assert failed["sources"]["eight"] == initial["sources"]["eight"]
    with pytest.raises(ValueError):
        four.asset(P, failed["version"], "four")
    lab.four.preview.assert_not_called()
    lab.four.confirm.assert_not_called()
    lab.four.run.assert_not_called()
