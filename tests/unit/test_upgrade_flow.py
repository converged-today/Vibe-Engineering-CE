"""AC-070–073。隔离副本验证 schema 1 判定、合成证据和原会话并存迁移。"""

import json
import sqlite3
from contextlib import closing
from decimal import Decimal
from hashlib import sha256
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from test_evidence import snapshot
from test_m1_compat import _failure, _history, _old_format, _write_fixture
from test_personal_api import _legacy, _state
from test_upgrade_personal import _run
from vibe_engineering.api.app import create_app
from vibe_engineering.core.errors import Refused
from vibe_engineering.evidence import archive_run, read_run_evidence
from vibe_engineering.flow.models import Run
from vibe_engineering.flow.operations import Accept, RecordRun
from vibe_engineering.workspace.project import ProjectStore
from vibe_engineering.workspace.project_state import encode_state
from vibe_engineering.workspace.store import FlowStore


def _setup(root: Path, *, mixed: bool = False, failed: bool = False) -> FlowStore:
    source = root / "legacy"
    store = FlowStore(source)
    if failed:
        accepted = store.commit(Accept(run_id="A", expected_revision=0))
        store.commit(
            RecordRun(
                expected_revision=1, run=Run.model_validate(_failure(accepted.runs[0]))
            )
        )
    else:
        _write_fixture(store, _old_format(_history()))
    if mixed:
        _legacy(source, 19)
    for run in store.read().runs:
        if run.run_id == "F":
            continue
        modes = {1: run.value, 4: Decimal("614.3")} if run.value is not None else {}
        fields = {4: b"synthetic-field"} if modes else {}
        archive_run(
            source,
            run,
            modes,
            fields,
            input_snapshot=snapshot(run),
            log="synthetic " + run.run_id,
        )
    return store


def _snapshot(root: Path) -> dict[str, str]:
    return {
        p.relative_to(root).as_posix(): sha256(p.read_bytes()).hexdigest()
        for p in root.rglob("*")
        if p.is_file()
    }


@pytest.mark.parametrize("mixed,failed", [(True, False), (False, False), (False, True)])
def test_migrate_historical_thresholds_and_archives(
    tmp_path: Path, mixed: bool, failed: bool
) -> None:
    original = _setup(tmp_path, mixed=mixed, failed=failed)
    before = _snapshot(original.root)
    report = _run(tmp_path)
    assert (
        report["backup_verified"] and report["source_sha256"] == report["backup_sha256"]
    )
    assert report["flow_before_sha256"] == report["flow"]["flow_sha256"]
    assert report["files"] == len(before)
    stats = report["flow"]
    assert (stats["archived"], stats["unattached"], stats["fields"]) == (
        2,
        1,
        1 if failed else 2,
    )
    backup = tmp_path / "backup"
    new = tmp_path / "new"
    assert before == _snapshot(original.root) == _snapshot(backup)
    assert not (new / "flow.sqlite3").exists() and not (new / "evidence").exists()
    assert not (new / "personal.sqlite3").exists()
    # 两个运行的同字节场按摘要复用。旧授权、任务队列或浏览器索引不参与迁入。
    assert len(list((new / "data/flow-history").iterdir())) == 4
    current = ProjectStore(new)
    if mixed:
        assert current.read() == ProjectStore(original.root).read()
    else:
        assert current.read() == (0, None)
    prior = original.read()
    if not failed:
        assert prior.revision == 5 and prior.history[-1].action == "return"
    evidence = read_run_evidence(original, "A", 4)
    migrated = _snapshot(new)
    for root in (backup, new):
        assert FlowStore(root).read() == prior
        for key, mode in (("A", 4), ("B", 1 if failed else 4), ("F", 1)):
            assert read_run_evidence(root, key, mode) == read_run_evidence(
                original, key, mode
            )
    with pytest.raises(Refused, match="只读"):
        FlowStore(new).commit(Accept(run_id="F", expected_revision=prior.revision))
    with pytest.raises(Refused, match="只读"):
        archive_run(new, prior.runs[1], {}, {})
    with TestClient(
        create_app(new, agent_home=tmp_path / "assistant"), base_url="http://localhost"
    ) as client:
        assert client.get("/api/status").json()["data"]["revision"] == prior.revision
        params = {"expected_revision": prior.revision, "limit_hz": "515"}
        assert client.post("/api/commands/preview_limit", json=params).json()["ok"]
        blocked = client.post("/api/commands/set_limit", json=params)
        assert blocked.json()["error"]["code"] == "READ_ONLY_HISTORY"
        assert (
            client.get("/api/run-evidence?run_id=A&mode=4").json()["data"] == evidence
        )
        assert client.get("/api/personal/session").json()["revision"] == (
            19 if mixed else 0
        )
    assert _run(tmp_path, args=("--inspect", "--workspace", "new"))["flow"] == stats
    assert _snapshot(new) == migrated
    current.save(19 if mixed else 0, encode_state(_state("changed")), "edit")
    assert FlowStore(new).read() == prior and read_run_evidence(new, "A", 4) == evidence


def test_flow_only_without_evidence_and_interrupted_inspection(tmp_path: Path) -> None:
    store = FlowStore(tmp_path / "legacy")
    prior = store.commit(Accept(run_id="A", expected_revision=0))
    _run(
        tmp_path,
        fail="paths",
        args=("--source", "legacy", "--backup", "legacy/nested", "--workspace", "new"),
    )
    report = _run(tmp_path)
    assert report["flow"]["archived"] == 0 and report["flow"]["unattached"] == 2
    target = tmp_path / "new"
    assert FlowStore(target).read() == prior
    assert not read_run_evidence(target, "A")["archived"]
    (target / "data/project.sqlite-journal").write_bytes(b"busy")
    before = _snapshot(target)
    _run(tmp_path, fail="inspect-flow", args=("--inspect", "--workspace", "new"))
    assert before == _snapshot(target)


@pytest.mark.parametrize(
    "fault",
    [
        "extra",
        "busy",
        "linked",
        "field",
        "missing",
        "manifest",
        "fake-mode",
        "orphan",
        "unknown-schema",
        "grant",
        "wrong-run",
        "mixed-input",
    ],
)
def test_refuse_broken_records_and_unsafe_files(tmp_path: Path, fault: str) -> None:
    store = _setup(tmp_path)
    folder = store.root / "evidence" / sha256(b"A").hexdigest()[:32]
    field = folder / "mode-4.bin"
    step = "inspect-flow"
    if fault == "extra":
        (store.root / "commands.json").write_bytes(b"{}")
        step = "source"
    elif fault == "busy":
        (store.root / "flow.sqlite3-journal").write_bytes(b"journal")
        step = "source"
    elif fault == "linked":
        (tmp_path / "other").hardlink_to(field)
        step = "source"
    elif fault == "field":
        field.write_bytes(b"x" * field.stat().st_size)
    elif fault == "missing":
        field.unlink()
    elif fault == "manifest":
        (folder / "manifest.sha256").write_bytes(b"0" * 64)
    elif fault == "fake-mode":
        (folder / "mode-5.bin").write_bytes(b"extra")
    elif fault == "orphan":
        folder.rename(folder.with_name("a" * 32))
    elif fault == "wrong-run":
        payload = json.loads((folder / "manifest.json").read_bytes())
        payload["run"]["run_id"] = "F"
        body = json.dumps(payload).encode()
        (folder / "manifest.json").write_bytes(body)
        (folder / "manifest.sha256").write_bytes(sha256(body).hexdigest().encode())
    else:
        raw = _old_format(_history())
        if fault == "unknown-schema":
            raw["schema_version"] = 2
        elif fault == "grant":
            raw["grant"] = "no"
        else:
            raw["history"][0]["summary"]["items"][0]["candidate_ids"] = ["F"]
        _write_fixture(store, raw)
    before = _snapshot(store.root)
    _run(tmp_path, fail=step)
    assert _snapshot(store.root) == before
    assert not (tmp_path / "backup").exists() and not (tmp_path / "new").exists()


@pytest.mark.parametrize("stage", ["verify", "publish"])
def test_rollback_after_copy_reopens_old_history(tmp_path: Path, stage: str) -> None:
    source = _setup(tmp_path, mixed=True)
    prior = source.read()
    before = _snapshot(source.root)
    result = _run(tmp_path, fail=stage)
    assert result["backup_verified"] and _snapshot(
        tmp_path / "backup"
    ) == before == _snapshot(source.root)
    assert not (tmp_path / "new").exists()
    source.root.rename(tmp_path / "offline")
    backup = FlowStore(tmp_path / "backup", initialize=False)
    assert backup.read() == prior
    assert read_run_evidence(backup, "A", 4)["archived"]
    _run(
        tmp_path,
        args=("--source", "backup", "--backup", "second", "--workspace", "new"),
    )
    assert FlowStore(tmp_path / "new").read() == prior


@pytest.mark.parametrize("damage", ["entry", "index", "field", "missing", "table"])
def test_damaged_migration_is_not_replaced_with_demo(
    tmp_path: Path, damage: str
) -> None:
    _setup(tmp_path)
    _run(tmp_path)
    new = tmp_path / "new"
    history = new / "data/flow-history"
    field = history / sha256(b"synthetic-field").hexdigest()
    if damage == "entry":
        (history / "index.sha256").write_bytes(b"x" * 64)
    elif damage == "field":
        field.write_bytes(b"wrong")
    elif damage == "missing":
        field.unlink()
    else:
        with closing(sqlite3.connect(new / "data/project.sqlite")) as db, db:
            db.execute(
                "DROP TABLE flow_history"
                if damage == "table"
                else "UPDATE flow_history SET body=x'01'"
            )
    before = _snapshot(new)
    _run(tmp_path, fail="inspect-flow", args=("--inspect", "--workspace", "new"))
    if damage == "missing":
        assert read_run_evidence(new, "A", 4)["field"] == {
            "status": "missing",
            "sha256": field.name,
            "size_bytes": len(b"synthetic-field"),
        }
    elif damage == "field":
        with pytest.raises(Refused):
            read_run_evidence(new, "A", 4)
    else:
        with pytest.raises(OSError):
            FlowStore(new, initialize=False).read()
    assert _snapshot(new) == before
