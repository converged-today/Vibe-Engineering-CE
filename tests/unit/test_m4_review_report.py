"""只读评审导出。公开双工况包可选，反例只改临时文件或内存中的读取结果。"""

import hashlib
import importlib
import json
from copy import deepcopy
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from vibe_engineering.cad import trace
from vibe_engineering.flow.decision import decide

type Record = dict[str, Any]
_CE = Path(__file__).resolve().parents[2]
_BUNDLE = _CE.parent / "outputs" / "Vibe-Engineering-CE" / "Fixed-Conditions"
_WORK = _BUNDLE / "candidate"
_MERGED = _BUNDLE / "merged"
_PROPOSAL = "P0001"


@pytest.fixture
def cli(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    monkeypatch.syspath_prepend(str(_CE / "scripts"))
    return importlib.import_module("m4_review_report")


def _snapshot(root: Path) -> dict[Path, tuple[int, str]]:
    return {
        path.relative_to(root): (
            path.stat().st_mtime_ns,
            hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else "",
        )
        for path in root.rglob("*")
    }


@pytest.fixture(scope="module")
def sample() -> tuple[Record, Record, int]:
    state = _WORK / "proposals" / _PROPOSAL / "state.json"
    book = _WORK / "validation.json"
    if not state.is_file() or not book.is_file():
        pytest.skip("本机未提供双工况公开样本")
    eight = json.loads(state.read_bytes())
    validation = json.loads(book.read_bytes())
    return eight, validation, eight["version"] + validation["serial"]


@pytest.fixture
def merged_book() -> Record:
    # 每个反例都从已有演练重新读到内存，不在工作区执行任何评审动作。
    path = _MERGED / "validation.json"
    if not path.is_file():
        pytest.skip("本机未提供版本 25 的双工况合入演练")
    book: Record = json.loads(path.read_bytes())
    return book


@pytest.mark.parametrize(
    "key, version",
    [
        ("../P0001", 1),
        ("P0001/x", 1),
        ("P１２３４", 1),
        (_PROPOSAL, True),
        (_PROPOSAL, 0),
    ],
)
def test_invalid_identity(
    cli: ModuleType, tmp_path: Path, key: str, version: int
) -> None:
    with pytest.raises(ValueError, match="无效"):
        cli.report(tmp_path, key, version)
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize(
    "phase8, phase4, name",
    [
        ("running", "completed", "八孔"),
        ("completed", "preparing", "四孔"),
        ("completed", "failed", "四孔"),
    ],
)
def test_no_recovery(
    cli: ModuleType, tmp_path: Path, phase8: str, phase4: str, name: str
) -> None:
    folder = tmp_path / "proposals" / _PROPOSAL
    folder.mkdir(parents=True)
    common = {"attempt": "a" * 16, "error": None}
    eight: Record = dict(common, id=_PROPOSAL, version=1, phase=phase8, events=[{}])
    four = dict(common, phase=phase4)
    book = {"schema": 1, "serial": 2, "entries": {_PROPOSAL: {"four": four}}}
    (folder / "state.json").write_bytes(json.dumps(eight).encode())
    (tmp_path / "validation.json").write_bytes(json.dumps(book).encode())
    before = _snapshot(tmp_path)
    with pytest.raises(ValueError, match=name + "工况尚未完成"):
        cli.report(tmp_path, _PROPOSAL, 3)
    assert _snapshot(tmp_path) == before


def test_bad_records_and_missing_workspace(cli: ModuleType, tmp_path: Path) -> None:
    empty = tmp_path / "missing"
    with pytest.raises(OSError):
        cli.report(empty, _PROPOSAL, 1)
    assert not empty.exists()
    root = tmp_path / "proposals" / _PROPOSAL
    root.mkdir(parents=True)
    (root / "state.json").write_bytes(b'{"version":1,"version":2}')
    (tmp_path / "validation.json").write_bytes(b"{}")
    with pytest.raises(ValueError, match="重复字段"):
        cli.report(tmp_path, _PROPOSAL, 1)


def test_original_policy_sources_and_head(cli: ModuleType) -> None:
    run = {
        "run_id": "run8",
        "hz": 520,
        "simulated": True,
        "review_sha256": "c" * 64,
        "inp_sha256": "d" * 64,
    }
    original = {
        "proposal_id": _PROPOSAL,
        "release_id": "release",
        "base_id": "R04",
        "base_mass_kg": 1.0,
        "mass_kg": 1.2,
        "material_revision": "示例铝",
        "step_sha256": "a" * 64,
        "native_sha256": "b" * 64,
        "eight": run,
        "four": None,
    }
    event = decide(
        [], original, "R04", "policy", {"four_required": True, "limit_hz": 530}
    )
    event.update(seq=1, time="2026-12-19T12:00:00Z")
    book: Record = {
        "serial": 2,
        "entries": {_PROPOSAL: {"events": [event]}},
        "head": "R04",
        "mainline": None,
    }
    current = dict(
        original,
        four=dict(
            run, run_id="run4", hz=501, review_sha256="e" * 64, inp_sha256="f" * 64
        ),
    )
    decision = cli._history(book, _PROPOSAL, current)
    assert decision["four_required"] and decision["limit_hz"] == 530
    assert decision["worst"] is None and event["sources"]["four"] is None
    with pytest.raises(ValueError, match="主线"):
        cli._history(dict(book, head="release"), _PROPOSAL, current)
    orphan = {**book["entries"], "P0002": {"events": [{"action": "merge"}]}}
    with pytest.raises(ValueError, match="主线"):
        cli._history(dict(book, entries=orphan), _PROPOSAL, current)
    with pytest.raises(ValueError, match="指定运行"):
        cli._history(book, _PROPOSAL, dict(current, eight=dict(run, run_id="other")))
    event["seq"] = 2
    with pytest.raises(ValueError, match="序号"):
        cli._history(book, _PROPOSAL, current)
    event["seq"] = 1
    event["decision"]["limit_hz"] = 500
    with pytest.raises(ValueError, match="历史判定"):
        cli._history(book, _PROPOSAL, current)


def test_same_runs_before_and_after_merge(
    cli: ModuleType, sample: tuple[Record, Record, int], merged_book: Record
) -> None:
    before = _snapshot(_MERGED), _snapshot(_WORK)
    initial = cli.report(_WORK, _PROPOSAL, 16)
    merged = cli.report(_MERGED, _PROPOSAL, 25)
    assert before == (_snapshot(_MERGED), _snapshot(_WORK))
    assert initial["simulated"] and merged["simulated"]
    assert initial["head"] == "R04" and initial["mainline"] is initial["worst"] is None
    assert not initial["events"] and initial["decision"]["stage"] == "open"
    assert merged["events"] == merged_book["entries"][_PROPOSAL]["events"]
    approval, merge = merged["events"][-2:]
    assert approval["action"] == "approve" and approval["decision"]["can_merge"]
    assert merge["action"] == "merge" and merge["head"] == approval["head"] == "R04"
    assert merged["head"] == merged["release"]["id"]
    assert merged["mainline"]["merged_at"] == merge["time"]
    assert merged["mainline"]["decision"] == merge["decision"] == merged["decision"]
    assert merged["decision"]["stage"] == "merged" and merged["worst"] == "four"
    assert merged["policy"]["four_required"] and not initial["policy"]["four_required"]
    for source in (initial, merged["mainline"], approval, merge):
        assert source["sources"] == merged["sources"]
    for case in ("eight", "four"):
        candidate = initial["conditions"][case]
        current = merged["conditions"][case]
        assert current["hashes"] == candidate["hashes"]
        assert current["current_hz"] == candidate["candidate_hz"] == current["raw_hz"]
        assert current["candidate_hz"] is candidate["current_hz"] is None
        assert current["required"] and current["status"] == "passed"


def test_policy_reset_needs_new_approval(cli: ModuleType, merged_book: Record) -> None:
    events = merged_book["entries"][_PROPOSAL]["events"]
    sources = merged_book["mainline"]["sources"]
    assert [e["action"] for e in events[4:]] == [
        "approve",
        "policy",
        "policy",
        "approve",
        "merge",
    ]
    # 截取原事件前缀，确认判据恢复后首次批准没有恢复效力。
    for n, can_merge in ((5, True), (6, False), (7, False), (8, True)):
        prefix = dict(
            merged_book,
            head="R04",
            mainline=None,
            entries={_PROPOSAL: {"events": events[:n]}},
        )
        assert cli._history(prefix, _PROPOSAL, sources)["can_merge"] is can_merge
    del events[-2]
    events[-1]["seq"] = len(events)
    with pytest.raises(ValueError, match="有效批准"):
        cli._history(merged_book, _PROPOSAL, sources)


@pytest.mark.parametrize(
    "issue",
    [
        "reset",
        "duplicate",
        "other_merge",
        "after_merge",
        "no_merge",
        "head",
        "owner",
        "timestamp",
        "decision",
        "flag_type",
        "borrowed_release",
    ],
)
def test_single_matching_mainline(
    cli: ModuleType, merged_book: Record, issue: str
) -> None:
    main = merged_book["mainline"]
    sources = deepcopy(main["sources"])
    events = merged_book["entries"][_PROPOSAL]["events"]
    if issue == "reset":
        merged_book.update(head="R04", mainline=None)
    elif issue == "duplicate":
        events.append(dict(events[-1], seq=len(events) + 1))
    elif issue == "other_merge":
        merged_book["entries"]["P0002"] = {"events": [deepcopy(events[-1])]}
    elif issue == "after_merge":
        events.append(dict(events[1], seq=len(events) + 1))
    elif issue == "no_merge":
        events.pop()
    elif issue == "head":
        merged_book["head"] = "R04"
    elif issue == "owner":
        main["proposal_id"] = "P0002"
    elif issue == "timestamp":
        main["merged_at"] = events[-2]["time"]
    elif issue == "decision":
        main["decision"]["worst"] = "eight"
    elif issue == "flag_type":
        main["sources"]["four"]["simulated"] = 1
    elif issue == "borrowed_release":
        # 另一提案即使复制了完整合入历史，也不能占用当前提案的发布件。
        merged_book["entries"]["P0002"] = {"events": events}
        merged_book["entries"][_PROPOSAL] = {"events": []}
        main["proposal_id"] = main["sources"]["proposal_id"] = "P0002"
        for event in events:
            event["sources"]["proposal_id"] = "P0002"
    with pytest.raises(ValueError, match="主线"):
        cli._history(merged_book, _PROPOSAL, sources)


@pytest.mark.parametrize("index", [-2, -1], ids=["approval", "merge"])
@pytest.mark.parametrize("issue", ["head", "release", "run", "input", "missing"])
def test_approval_and_merge_bound_to_runs(
    cli: ModuleType, merged_book: Record, index: int, issue: str
) -> None:
    sources = deepcopy(merged_book["mainline"]["sources"])
    event = merged_book["entries"][_PROPOSAL]["events"][index]
    original = event["sources"]
    if issue == "head":
        event["head"] = "R03"
    elif issue == "release":
        original["release_id"] = "different-release"
    elif issue == "run":
        original["four"]["run_id"] = sources["eight"]["run_id"]
    elif issue == "input":
        original["eight"]["inp_sha256"] = sources["four"]["inp_sha256"]
    elif issue == "missing":
        original["four"] = None
    if index == -1:
        # 指针和末条事件同步篡改仍须通过原发布件、原运行和批准的核验。
        merged_book["mainline"]["sources"] = deepcopy(original)
        merged_book["head"] = original["release_id"]
    with pytest.raises(ValueError, match="主线|指定运行"):
        cli._history(merged_book, _PROPOSAL, sources)


@pytest.mark.parametrize("reset", [True, False], ids=["orphan-merge", "replaced-input"])
def test_cli_rechecks_original_after_consistent_history_edit(
    cli: ModuleType,
    merged_book: Record,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    reset: bool,
) -> None:
    if reset:
        merged_book.update(head="R04", mainline=None)
        reason = "主线"
    else:
        # 把所有历史记录和主线同时改成同一错误摘要，数值、审批和运行号均不变。
        events = merged_book["entries"][_PROPOSAL]["events"]
        for row in [*events, merged_book["mainline"]]:
            row["sources"]["four"]["inp_sha256"] = row["sources"]["eight"]["inp_sha256"]
        reason = "指定运行"
    original = trace._read
    payload = json.dumps(merged_book).encode()

    def read(path: Path) -> bytes:
        return payload if path == _MERGED / "validation.json" else original(path)

    monkeypatch.setattr(trace, "_read", read)
    with pytest.raises(SystemExit) as failure:
        cli.main(
            ["--workspace", str(_MERGED), "--proposal", _PROPOSAL, "--version", "25"]
        )
    streams = capsys.readouterr()
    assert failure.value.code == 1 and not streams.out and reason in streams.err


def test_cli_read_only(
    cli: ModuleType,
    sample: tuple[Record, Record, int],
    capsys: pytest.CaptureFixture[str],
) -> None:
    eight, book, version = sample
    entry = book["entries"][_PROPOSAL]
    before = _snapshot(_WORK)
    args = ["--workspace", str(_WORK), "--proposal", _PROPOSAL, "--version"]
    with pytest.raises(SystemExit) as error:
        cli.main([*args, str(version - 1)])
    failure = capsys.readouterr()
    assert error.value.code == 1 and not failure.out and "版本" in failure.err
    cli.main([*args, str(version)])
    success = capsys.readouterr()
    assert not success.err
    data = json.loads(success.out)
    assert _snapshot(_WORK) == before
    assert data["proposal_id"] == _PROPOSAL and data["version"] == version
    assert data["head"] == book["head"] and data["mainline"] == book["mainline"]
    assert data["release"] == eight["release"] and data["base"]["revision"] == "R04"
    assert (
        data["events"] == entry["events"] and data["proposal_events"] == eight["events"]
    )
    assert data["state_sha256"] == before[Path("proposals/P0001/state.json")][1]
    assert data["validation_sha256"] == before[Path("validation.json")][1]
    assert (
        data["budget"]["others_kg"] == 21.54
        and "样例合计" in data["budget"]["others_source"]
    )
    assert data["budget"]["part_kg"] == eight["release"]["design_mass_kg"]
    assert data["policy"]["eight_required"] and data["policy"]["unit"] == "Hz"
    assert data["simulated"] and "演练" in data["scope"]
    a, b = (data["conditions"][case] for case in ("eight", "four"))
    assert a["run_id"] != b["run_id"] and a["inp_sha256"] != b["inp_sha256"]
    assert a["input"]["mesh_sha256"] == b["input"]["mesh_sha256"]
    assert data["worst"] == data["decision"]["worst"]
    if not data["events"]:
        assert data["worst"] is None and not data["policy"]["four_required"]
        assert data["policy"]["limit_hz"] == 500
    for case, state, n in (("eight", eight, 8), ("four", entry["four"], 4)):
        row = data["conditions"][case]
        assert row["simulated"] and len(row["input"]["supports"]) == n
        assert row["input"]["step_sha256"] == data["release"]["step_sha256"]
        assert row["review_sha256"] == state["review"]["sha256"]
        assert (
            row["inp_sha256"]
            == row["hashes"]["model.inp"]
            == state["review"]["inp_sha256"]
        )
        assert row["ticket"]["fingerprint"] == row["input"]["fingerprint"]
        assert row["ticket"]["ticket_id"] == row["ticket_id"]
        assert row["ticket"]["run_id"] == row["run_id"] == state["result"]["run_id"]
        assert row["frequencies_hz"] == state["result"]["frequencies_hz"]
        assert row["raw_hz"] == row["frequencies_hz"][0]
        assert [f["field"] for f in row["fields"]] == [f"MODE_{i}" for i in range(1, 7)]
        for ext in ("dat", "frd", "vtu"):
            assert row[f"{ext}_sha256"] == row["hashes"][f"model.{ext}"]
        if row["status"] == "candidate":
            assert row["candidate_hz"] == row["frequencies_hz"][0]
            assert row["current_hz"] is row["margin_hz"] is None
        else:
            assert row["current_hz"] == data["decision"]["metrics"][case]["value_hz"]


@pytest.mark.parametrize(
    "issue", ["vtu", "ticket", "provenance", "stale", "publish", "field", "volume"]
)
def test_reject_inconsistent_evidence(
    cli: ModuleType,
    sample: tuple[Record, Record, int],
    monkeypatch: pytest.MonkeyPatch,
    issue: str,
) -> None:
    eight, _, version = sample
    original = trace._read
    reads = 0
    injected = False

    def read(path: Path) -> bytes:
        nonlocal reads, injected
        raw = original(path)
        if issue == "stale" and path.name == "validation.json":
            reads += 1
            if reads == 2:
                injected = True
                return raw + b" "
        if issue == "publish" and path.name == "state.json":
            injected = True
            state = json.loads(raw)
            for event in state["events"]:
                if event["action"] == "published":
                    event["action"] = "draft"
            return json.dumps(state).encode()
        if issue == "provenance" and path.name == "provenance.json":
            injected = True
            raise FileNotFoundError(path)
        if "validation" in path.parts:
            if path.name == "result.json" and issue in {"field", "volume"}:
                injected = True
                result = json.loads(raw)
                if issue == "field":
                    result["fields"][0]["frd_hz"] += 1
                else:
                    result["input"]["volume_mm3"] += 1
                return json.dumps(result).encode()
            if issue == "vtu" and path.suffix == ".vtu":
                injected = True
                return raw[:-1]
            if issue == "ticket" and path.name == "ticket.json":
                injected = True
                return original(
                    _WORK
                    / "proposals"
                    / _PROPOSAL
                    / "jobs"
                    / eight["attempt"]
                    / "review"
                    / "ticket.json"
                )
        return raw

    monkeypatch.setattr(trace, "_read", read)
    with pytest.raises((ValueError, OSError)):
        cli.report(_WORK, _PROPOSAL, version)
    assert injected
