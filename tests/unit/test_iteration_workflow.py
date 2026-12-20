"""M3–M5 提案状态机。只模拟 CAD、发布及求解，保留实际快照、摘要和 SQLite 写锁。"""

import json
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from threading import Event
from unittest.mock import Mock

import pytest
from vibe_engineering.cad import iteration, release, trace
from vibe_engineering.cad.iteration import Iterations, Record
from vibe_engineering.core.errors import Refused

NATIVE = b'{"revision":"R04"}'
STEP = b"fixture R04 STEP"
STEP05 = sha256(b"fixture R05 STEP").hexdigest()
REVIEW = b'{"revision":"R05","fixture":true}'
SHA = sha256(REVIEW).hexdigest()
HOLES = [f"H{i:02}" for i in range(1, 9)]
CHECKS = ["units", "materials", "loads", "constraints", "mesh_quality", "conversion"]
CONFIRM = {"sha256": SHA, "reviewer": "  复核人甲  ", "checklist": CHECKS}
FREQUENCIES = [401.5, 502.0, 601.0, 705.5, 812.0, 909.0]
MESH = {"revision": "R05", "nodes": 601, "elements": 312}
STEPS: dict[str, tuple[str, Record, str]] = {
    "base": ("edit", {"rib_mm": 5}, "draft"),
    "draft": ("publish", {"draft_id": "draft-1"}, "published"),
    "published": ("adopt", {"release_id": "release-1"}, "adopted"),
    "adopted": ("prepare", {"release_id": "release-1", "supports": HOLES}, "prepared"),
    "prepared": ("confirm", CONFIRM, "confirmed"),
    "confirmed": ("run", {"sha256": SHA}, "completed"),
}


@dataclass
class Lab:
    root: Path
    baseline: Record
    tools: Mock

    def open(self) -> Iterations:
        return Iterations(self.root / "提案工作区", self.root, self.baseline)


def edit(source: Path, out: Path, rib_mm: int) -> None:
    assert source.read_bytes() == NATIVE and rib_mm == 5
    out.mkdir()
    (out / "R04.step").write_bytes(STEP)


def surface(step: Path, sha: str, revision: str, out: Path) -> None:
    assert step.name == revision + ".step"
    assert sha == (STEP05 if revision == "R05" else sha256(STEP).hexdigest())
    out.write_text(json.dumps({"revision": revision}), encoding="utf-8")


def prepare(native: Path, out: Path) -> Record:
    assert native == out.parents[1] / "release-1"
    review = out / "review"
    review.mkdir()
    (review / "review.json").write_bytes(REVIEW)
    return {**MESH, "step_sha256": STEP05, "sha256": SHA}


@pytest.fixture
def lab(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Lab:
    root = tmp_path.resolve()
    source = root / "outputs/Vibe-Engineering-CE/M0-20261219-Rztnykz9i/native"
    source.mkdir(parents=True)
    (source / "R04.native.json").write_bytes(NATIVE)
    (source / "R04.step").write_bytes(STEP)
    original = sha256(NATIVE).hexdigest()
    step = sha256(STEP).hexdigest()
    baseline = {
        "revision": "R04",
        "run_id": "Rztnykz9i",
        "review_sha256": "4" * 64,
        "design_mass_kg": 0.25,
        "volume_mm3": 92000,
        "frequencies_hz": [400, 500, 600, 700, 800, 900],
        "native_pair": {"R04": {"native_sha256": original, "step_sha256": step}},
        "source_sha256": {"R04.step": step},
    }
    tools = Mock()
    # 固定的两字段复核替身不含实际求解文件。完整证据的正反例见 test_iteration_trace.py。
    monkeypatch.setattr(trace, "verify", lambda *_: {"job_id": "J-test"})
    monkeypatch.setattr(iteration, "Bridge", Mock(return_value=tools.bridge))
    monkeypatch.setattr(iteration, "Solver", Mock(return_value=tools.solver))
    for name in ("stage", "publish", "native_dir"):
        monkeypatch.setattr(release, name, getattr(tools, name))
    tools.bridge.edit.side_effect = edit
    tools.bridge.surface.side_effect = surface
    design = {
        "revision": "R05",
        "base_sha256": original,
        "step_sha256": STEP05,
        "native_sha256": "c" * 64,
        "material_revision": "sample-aluminum-v1",
    }
    tools.stage.return_value = {**design, "id": "draft-1", "status": "draft"}
    tools.publish.return_value = {
        **design,
        "id": "release-1",
        "status": "published",
        "draft_id": "draft-1",
    }
    tools.native_dir.side_effect = lambda folder, record: folder / record["id"]
    tools.solver.prepare.side_effect = prepare
    tools.solver.run.return_value = {
        **MESH,
        "run_id": "R-new",
        "frequencies_hz": FREQUENCIES,
    }
    view = {"revision": "R05", "hashes": {"review.json": SHA, "R05.step": STEP05}}
    tools.solver.preview.return_value = view
    tools.solver.result.return_value = {
        **view,
        "run": "R-new",
        "fields": [{"dat_hz": str(n)} for n in FREQUENCIES],
    }
    return Lab(root, baseline, tools)


def reach(flow: Iterations, target: str) -> Record:
    state = flow.read()
    while state["phase"] != target:
        action, args, phase = STEPS[state["phase"]]
        state = flow.apply(action, state["id"], state["version"], args)
        assert state["phase"] == phase, state["error"]
    return state


def test_publish_adopt_confirm_and_run_are_separate_across_restarts(lab: Lab) -> None:
    flow = lab.open()
    base = flow.read()
    key = base["id"]
    folder = flow.root / key
    assert base["phase"] == "base" and base["version"] == 1
    assert not lab.tools.mock_calls
    draft = reach(flow, "draft")
    raw = lab.tools.bridge.edit.call_args.args[1]
    lab.tools.stage.assert_called_once_with(folder, raw, base["base"]["native_sha256"])
    assert flow.model("cad", key, draft["version"])["revision"] == "R05"
    assert flow.model("cae", key, draft["version"])["revision"] == "R04"
    published = reach(lab.open(), "published")
    assert not published["adopted"] and published["draft"] is None
    assert flow.model("cae", key, published["version"])["revision"] == "R04"
    lab.tools.publish.assert_called_once_with(
        folder, "draft-1", base["base"]["native_sha256"]
    )
    adopted = reach(flow, "adopted")
    assert adopted["adopted"] and adopted["base"] == base["base"]
    assert flow.model("cae", key, adopted["version"])["revision"] == "R05"
    lab.tools.solver.prepare.assert_not_called()

    prepared = reach(flow, "prepared")
    review = folder / "jobs" / prepared["attempt"] / "review"
    assert (
        flow.model("cae", key, prepared["version"])
        == lab.tools.solver.preview.return_value
    )
    lab.tools.solver.preview.assert_called_once_with(review, SHA)
    lab.tools.solver.confirm.assert_not_called()
    confirmed = reach(flow, "confirmed")
    lab.tools.solver.confirm.assert_called_once_with(review, SHA, "复核人甲", CHECKS)
    assert confirmed["reviewer"] == "复核人甲"
    assert lab.open().read(key) == confirmed and confirmed["result"] is None
    lab.tools.solver.run.assert_not_called()

    done = reach(lab.open(), "completed")
    assert (
        done["base"] == base["base"] and done["result"]["frequencies_hz"] == FREQUENCIES
    )
    assert [e["action"] for e in done["events"]] == [
        "base",
        "editing",
        "draft",
        "published",
        "adopted",
        "preparing",
        "prepared",
        "confirmed",
        "running",
        "completed",
    ]
    assert done["version"] == len(done["events"])
    assert lab.open().model("cae", key, done["version"])["run"] == "R-new"
    lab.tools.solver.result.assert_called_once_with(review, SHA, "R-new")
    lab.tools.solver.run.assert_called_once_with(review, SHA)
    assert flow.read(key) == done
    assert (flow.source / "R04.native.json").read_bytes() == NATIVE
    assert (flow.source / "R04.step").read_bytes() == STEP


def test_discard_and_new_preserve_original_proposal(lab: Lab) -> None:
    flow = lab.open()
    draft = reach(flow, "draft")
    key = draft["id"]
    discarded = flow.apply("discard", key, draft["version"], {"draft_id": "draft-1"})
    assert discarded["phase"] == "base" and discarded["draft"] is None
    assert discarded["base"] == draft["base"] and not discarded["adopted"]
    lab.tools.publish.assert_not_called()
    first = reach(flow, "completed")
    second = flow.apply("new", key, first["version"], {})
    assert second["proposals"] == [second["id"], key]
    assert second["phase"] == "base" and second["result"] is None
    assert lab.open().read() == second
    assert flow.read(key) == {**first, "proposals": second["proposals"]}
    assert flow.model("cae", key, first["version"])["run"] == "R-new"
    assert flow.model("cae", second["id"], second["version"])["revision"] == "R04"


@pytest.mark.parametrize(
    ("phase", "action", "args"),
    [
        ("base", "edit", {"rib_mm": 5.0}),
        ("base", "edit", {"rib_mm": 5, "run": True}),
        ("draft", "publish", {"draft_id": "other"}),
        ("draft", "adopt", {"release_id": "release-1"}),
        ("published", "adopt", {"release_id": "other"}),
        (
            "adopted",
            "prepare",
            {"release_id": "release-1", "supports": HOLES[:3] + HOLES[4:]},
        ),
        ("prepared", "confirm", {**CONFIRM, "reviewer": "  "}),
        ("prepared", "confirm", {**CONFIRM, "checklist": CHECKS[:-1] + ["units"]}),
        ("prepared", "confirm", {**CONFIRM, "sha256": "wrong"}),
        ("prepared", "run", {"sha256": SHA}),
        ("confirmed", "run", {"sha256": "wrong"}),
        ("confirmed", "retry", {}),
    ],
)
def test_invalid_requests_never_write_or_call_tools(
    lab: Lab,
    phase: str,
    action: str,
    args: Record,
) -> None:
    flow = lab.open()
    state = reach(flow, phase)
    picture = flow.root / state["id"] / "state.json"
    before = picture.read_bytes()
    lab.tools.reset_mock()
    with pytest.raises(ValueError):
        flow.apply(action, state["id"], state["version"], args)
    assert not lab.tools.mock_calls
    assert picture.read_bytes() == before and flow.read() == state


def test_changed_baseline_rejected_before_edit(lab: Lab) -> None:
    flow = lab.open()
    original = flow.read()
    (flow.source / "R04.step").write_bytes(b"changed")
    with pytest.raises(ValueError, match="R04"):
        flow.apply("edit", original["id"], original["version"], {"rib_mm": 5})
    assert flow.read() == original
    assert not lab.tools.mock_calls


@pytest.mark.parametrize("phase", ["prepared", "confirmed"])
def test_changed_review_never_signs_or_submits(lab: Lab, phase: str) -> None:
    flow = lab.open()
    state = reach(flow, phase)
    review = flow.root / state["id"] / "jobs" / state["attempt"] / "review"
    (review / "review.json").write_bytes(b"changed")
    action, args, _ = STEPS[phase]
    lab.tools.reset_mock()
    failed = flow.apply(action, state["id"], state["version"], args)
    assert failed["phase"] == "failed" and failed["result"] is None
    assert lab.open().read() == failed
    lab.tools.solver.confirm.assert_not_called()
    lab.tools.solver.run.assert_not_called()
    reset = flow.apply("retry", state["id"], failed["version"], {})
    assert reset["phase"] == "adopted" and reset["release"] == state["release"]
    assert all(
        reset[k] is None for k in ("attempt", "review", "reviewer", "result", "error")
    )
    new_review = reach(flow, "prepared")
    assert new_review["attempt"] != state["attempt"]
    assert (review / "review.json").read_bytes() == b"changed"
    lab.tools.solver.run.assert_not_called()


def test_publication_failure_keeps_draft_and_original_revision(lab: Lab) -> None:
    flow = lab.open()
    draft = reach(flow, "draft")
    lab.tools.publish.side_effect = OSError("private working directory")
    with pytest.raises(ValueError, match="设计记录"):
        flow.apply("publish", draft["id"], draft["version"], {"draft_id": "draft-1"})
    assert lab.open().read() == draft
    assert flow.model("cae", draft["id"], draft["version"])["revision"] == "R04"
    lab.tools.solver.prepare.assert_not_called()


def test_wrong_step_prevents_confirmation(lab: Lab) -> None:
    flow = lab.open()
    adopted = reach(flow, "adopted")
    lab.tools.solver.prepare.side_effect = None
    lab.tools.solver.prepare.return_value = {**MESH, "step_sha256": "wrong"}
    action, args, _ = STEPS["adopted"]
    failed = flow.apply(action, adopted["id"], adopted["version"], args)
    assert failed["phase"] == "failed" and failed["review"] is None
    with pytest.raises(ValueError):
        flow.apply("confirm", failed["id"], failed["version"], CONFIRM)
    lab.tools.solver.confirm.assert_not_called()
    lab.tools.solver.run.assert_not_called()


@pytest.mark.parametrize(
    "wrong",
    [{"revision": "R04"}, {"nodes": 480}, {"elements": 201}, {"run_id": "Rztnykz9i"}],
)
def test_wrong_result_never_completes(lab: Lab, wrong: Record) -> None:
    flow = lab.open()
    signed = reach(flow, "confirmed")
    lab.tools.solver.run.return_value.update(wrong)
    failed = flow.apply("run", signed["id"], signed["version"], {"sha256": SHA})
    assert failed["phase"] == "failed" and failed["result"] is None
    assert lab.open().read() == failed
    lab.tools.solver.run.assert_called_once()
    lab.tools.solver.result.assert_not_called()


@pytest.mark.parametrize(
    "wrong",
    [
        {"run": "other"},
        {"fields": [{"dat_hz": "100"}] * 6},
        {"hashes": {"review.json": "wrong", "R05.step": STEP05}},
        {"hashes": {"review.json": SHA, "R05.step": "wrong"}},
    ],
)
def test_mismatched_view_cannot_replace_run_or_fall_back_to_preview(
    lab: Lab,
    wrong: Record,
) -> None:
    flow = lab.open()
    done = reach(flow, "completed")
    lab.tools.solver.result.return_value.update(wrong)
    lab.tools.reset_mock()
    with pytest.raises(ValueError):
        flow.model("cae", done["id"], done["version"] - 1)
    assert not lab.tools.mock_calls
    with pytest.raises(ValueError, match="不符"):
        flow.model("cae", done["id"], done["version"])
    assert flow.read() == done
    lab.tools.solver.result.assert_called_once()
    lab.tools.solver.preview.assert_not_called()
    lab.tools.bridge.surface.assert_not_called()
    lab.tools.solver.run.assert_not_called()


class Interrupted(BaseException):
    """模拟写入进行中快照后进程退出，跳过常规业务异常处理。"""


@pytest.mark.parametrize(
    ("phase", "active", "recovered"),
    [
        ("base", "editing", "base"),
        ("adopted", "preparing", "adopted"),
        ("confirmed", "running", "adopted"),
    ],
)
def test_restart_records_interruption_once_without_resubmitting(
    lab: Lab,
    phase: str,
    active: str,
    recovered: str,
) -> None:
    flow = lab.open()
    before = reach(flow, phase)
    key = before["id"]
    action, args, _ = STEPS[phase]
    tool = lab.tools.bridge if action == "edit" else lab.tools.solver
    getattr(tool, action).side_effect = Interrupted
    with pytest.raises(Interrupted):
        flow.apply(action, key, before["version"], args)
    snapshot = flow.root / key / "state.json"
    assert json.loads(snapshot.read_bytes())["phase"] == active
    lab.tools.reset_mock()
    restarted = lab.open()
    failure = restarted.read()
    assert failure["phase"] == "failed" and "中断" in failure["error"]
    assert failure["version"] == before["version"] + 2
    assert lab.open().read(key) == failure
    reset = restarted.apply("retry", key, failure["version"], {})
    assert reset["phase"] == recovered
    assert reset["events"][:-1] == failure["events"]
    assert reset["result"] is None and reset["reviewer"] is None
    # 恢复时复验已有设计，只读核查不会重建、发布、签署或运行。
    assert all(call[0] == "native_dir" for call in lab.tools.mock_calls)


def test_provenance_cannot_be_moved_to_another_proposal(lab: Lab) -> None:
    flow = lab.open()
    done = reach(flow, "completed")
    path = flow.root / done["id"] / "jobs" / done["attempt"] / "provenance.json"
    proof = json.loads(path.read_bytes())
    assert proof == done["trace"] and proof["proposal_id"] == done["id"]
    assert proof["review_sha256"] == SHA and proof["release_id"] == "release-1"
    path.write_text(json.dumps({**proof, "proposal_id": "P9999"}), encoding="utf-8")
    failed = flow.read()
    assert failed["unverified"] and failed["result"] is None
    with pytest.raises(ValueError, match="待核验"):
        flow.model("cae", done["id"], done["version"])
    lab.tools.solver.result.assert_not_called()


def test_busy_reader_and_duplicate_submissions_share_one_solver_call(lab: Lab) -> None:
    owner = lab.open()
    signed = reach(owner, "confirmed")
    key, version = signed["id"], signed["version"]
    started, finish = Event(), Event()

    def wait_for_reader(review: Path, sha: str) -> Record:
        assert sha == SHA and review.parent.name == signed["attempt"]
        started.set()
        assert finish.wait(timeout=10), "等待并发读取超时"
        return {**MESH, "run_id": "R-once", "frequencies_hz": FREQUENCIES}

    lab.tools.solver.run.side_effect = wait_for_reader
    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(owner.apply, "run", key, version, {"sha256": SHA})
        try:
            assert started.wait(timeout=5)
            reader = lab.open()
            pending = reader.read(key)
            assert pending["phase"] == "running" and pending["result"] is None
            with pytest.raises(Refused) as busy:
                reader.apply("run", key, version, {"sha256": SHA})
            assert busy.value.code == "BUSY"
            assert reader.read(key) == pending
        finally:
            finish.set()
        done = future.result(timeout=5)
    assert done["phase"] == "completed" and done["result"]["run_id"] == "R-once"
    with pytest.raises(ValueError, match="过期"):
        reader.apply("run", key, version, {"sha256": SHA})
    with pytest.raises(ValueError, match="当前阶段"):
        reader.apply("run", key, done["version"], {"sha256": SHA})
    assert lab.open().read(key) == done
    lab.tools.solver.run.assert_called_once()
