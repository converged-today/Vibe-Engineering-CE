"""临时工程中的合成证据，覆盖归属、不可覆盖、回读和损坏检测。"""

import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from decimal import Decimal
from hashlib import sha256
from pathlib import Path
from threading import Barrier
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from vibe_engineering.api.app import create_app
from vibe_engineering.core.errors import Refused
from vibe_engineering.evidence import InputSnapshot, archive_run, read_run_evidence
from vibe_engineering.flow.demo import example_project
from vibe_engineering.flow.models import Run
from vibe_engineering.flow.operations import Accept, RecordRun
from vibe_engineering.workspace.store import FlowStore

FIRST = Decimal("512.4")
MODES = {4: Decimal("881.700"), 1: FIRST}
CONTENT = b"synthetic\x00\xff\n"


def snapshot(run: Run) -> InputSnapshot:
    return InputSnapshot(
        geometry="合成 R04",
        materials="示例铝 · 端盖",
        mesh="合成网格 M01",
        solver="合成安装模态",
        output_requests="四阶频率",
        dependencies=["材料卡", "固定区"],
        input_digest=run.source.input_digest,
    )


@pytest.fixture
def store(tmp_path: Path) -> FlowStore:
    return FlowStore(tmp_path / "合成工程")


def test_archive_requires_existing_project(tmp_path: Path) -> None:
    root = tmp_path / "未建立"
    with pytest.raises(Refused) as exc:
        archive_run(root, example_project().runs[0], MODES, {})
    assert exc.value.code == "INVALID_PROJECT"
    assert not root.exists()


def test_uninitialized_database_does_not_register_example_runs(tmp_path: Path) -> None:
    path = tmp_path / "flow.sqlite3"
    with closing(sqlite3.connect(path)) as db:
        db.execute("PRAGMA user_version=5")
    before = path.read_bytes()
    assert before
    with pytest.raises(Refused) as exc:
        archive_run(tmp_path, example_project().runs[0], MODES, {})
    assert exc.value.code == "INVALID_PROJECT"
    assert path.read_bytes() == before
    assert list(tmp_path.iterdir()) == [path]


def test_lookup_does_not_recreate_removed_database(store: FlowStore) -> None:
    store.path.unlink()
    with pytest.raises(Refused) as exc:
        read_run_evidence(store, "A")
    assert exc.value.code == "INVALID_PROJECT"
    assert not store.path.exists()


def test_check_whole_registered_run_before_writing(store: FlowStore) -> None:
    project = store.commit(Accept(run_id="A", expected_revision=0))
    run = project.runs[0]
    for changed, code in [
        (run.model_copy(update={"run_id": "unknown"}), "RUN_NOT_FOUND"),
        (run.model_copy(update={"result_version": "P02"}), "RUN_MISMATCH"),
        (run.model_copy(update={"value": Decimal("512.5")}), "RUN_MISMATCH"),
        (run.model_copy(update={"source": project.runs[1].source}), "RUN_MISMATCH"),
    ]:
        assert changed.value is not None
        with pytest.raises(Refused) as exc:
            archive_run(store.root, changed, {1: changed.value}, {1: CONTENT})
        assert exc.value.code == code
    assert list(store.root.iterdir()) == [store.path]
    assert store.read() == project


@pytest.mark.parametrize(
    "invalid",
    [
        {"input_digest": "a" * 64},
        {"geometry": " "},
        {"materials": None},
        {"mesh": 1},
        {"solver": ""},
        {"output_requests": []},
        {"dependencies": [""]},
        {"dependencies": "file"},
        {"path": "other/input.json"},
    ],
)
def test_reject_bad_or_mismatched_input_snapshot(
    store: FlowStore, invalid: dict[str, object]
) -> None:
    run = store.read().runs[0]
    data = snapshot(run).model_dump() | invalid
    with pytest.raises(Refused) as refused:
        archive_run(store.root, run, MODES, {}, input_snapshot=data)
    assert refused.value.code == "INVALID_ARGUMENT"
    assert not (store.root / "evidence").exists()


def test_same_input_does_not_supply_another_runs_log_or_snapshot(
    store: FlowStore,
) -> None:
    a = store.read().runs[0]
    b = a.model_copy(update={"run_id": "B"})
    store.commit(RecordRun(run=b, expected_revision=0))
    archive_run(store.root, a, MODES, {}, input_snapshot=snapshot(a))
    with pytest.raises(Refused) as invalid:
        archive_run(store.root, b, MODES, {}, log=" \t\n")
    assert invalid.value.code == "INVALID_ARGUMENT"
    log = "  合成 B\n  第二行\n"
    archive_run(store.root, b, MODES, {}, log=log)
    assert read_run_evidence(store, "B", 4)["input_snapshot"] is None
    assert read_run_evidence(store, "B", 4)["log"] == log
    assert (
        read_run_evidence(store, "A", 4)["input_snapshot"] == snapshot(a).model_dump()
    )
    assert read_run_evidence(store, "A", 4)["log"] is None


def test_failed_run_never_has_modes_or_fields(store: FlowStore) -> None:
    a = store.read().runs[0]
    b = Run(
        run_id="B",
        source=a.source,
        origin="synthetic",
        status="failed",
        metric="first_frequency",
        unit="Hz",
        failure_reason="合成失败",
        value=None,
        result_version=None,
    )
    store.commit(RecordRun(run=b, expected_revision=0))
    for modes, fields in [(MODES, {}), ({4: FIRST}, {}), ({}, {4: CONTENT})]:
        with pytest.raises(Refused) as exc:
            archive_run(store.root, b, modes, fields)
        assert exc.value.code == "INVALID_ARGUMENT"
    data = read_run_evidence(store, "B", 4)
    assert not data["archived"] and not (store.root / "evidence").exists()
    assert data["log"] is None and data["input_snapshot"] is None
    assert data["selected_mode"] is None and data["frequencies"] == []
    assert data["field"] == {"status": "unattached", "sha256": None, "size_bytes": None}
    archive_run(store.root, b, {}, {}, log="合成 B 未发布")
    assert read_run_evidence(store, "B") == {
        **data,
        "archived": True,
        "log": "合成 B 未发布",
    }
    with pytest.raises(Refused) as duplicate:
        archive_run(store.root, b, {}, {}, log="覆盖 B")
    assert duplicate.value.code == "ALREADY_ARCHIVED"


@pytest.mark.parametrize(
    ("modes", "fields"),
    [
        ({}, {}),
        ({2: FIRST}, {}),
        ({1: Decimal("512.400000001")}, {}),
        ({True: FIRST}, {}),
        ({"1": FIRST}, {}),
        ({1: FIRST, 0: FIRST}, {}),
        ({1: FIRST, 4: Decimal(-1)}, {}),
        ({1: FIRST, 4: Decimal("NaN")}, {}),
        ({1: FIRST, 4: Decimal("Infinity")}, {}),
        ({1: FIRST, 4: Decimal("1.0000000001")}, {}),
        ({1: FIRST, 4: 881.7}, {}),
        (MODES, {2: CONTENT}),
        (MODES, {True: CONTENT}),
        (MODES, {4: b""}),
        (MODES, {4: "../external.bin"}),
    ],
)
def test_reject_malformed_sample_without_publication(
    store: FlowStore, modes: dict[int, Decimal], fields: dict[int, bytes]
) -> None:
    run = store.read().runs[0]
    with pytest.raises(Refused) as exc:
        archive_run(store.root, run, modes, fields)
    assert exc.value.code == "INVALID_ARGUMENT"
    assert list(store.root.iterdir()) == [store.path]


def test_exact_run_key_and_sparse_decimal_table(store: FlowStore) -> None:
    a = store.read().runs[0]
    other = a.model_copy(update={"run_id": "../合成/另一轮"})
    before = store.commit(RecordRun(run=other, expected_revision=0))
    archive_run(store.root, a, MODES, {4: CONTENT})
    archive_run(store.root, other, {1: FIRST, 4: Decimal("1E-9")}, {})
    assert not (store.root.parent / "合成").exists()
    assert read_run_evidence(store, a.run_id, 4)["frequencies"] == [
        {"mode": 1, "hz": "512.4"},
        {"mode": 4, "hz": "881.700"},
    ]
    data = read_run_evidence(store, other.run_id, 4)
    assert data["archived"] is True
    assert data["run"] == other.model_dump(mode="json")
    assert data["frequencies"] == [
        {"mode": 1, "hz": "512.4"},
        {"mode": 4, "hz": "0.000000001"},
    ]
    assert data["field"] == {"status": "unattached", "sha256": None, "size_bytes": None}
    assert store.read() == before


def test_concurrent_archive_publishes_one_complete_copy(store: FlowStore) -> None:
    run = store.read().runs[0]
    start = Barrier(2)

    def publish(number: int) -> int | None:
        start.wait(timeout=10)
        try:
            archive_run(
                store.root, run, {1: FIRST, 4: Decimal(number)}, {4: bytes([number])}
            )
        except Refused as exc:
            assert exc.code == "ALREADY_ARCHIVED"
            return None
        return number

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(publish, [1, 2]))
    (winner,) = [result for result in results if result is not None]
    assert len(list((store.root / "evidence").iterdir())) == 1
    data = read_run_evidence(store, "A", 4)
    assert data["frequencies"] == [
        {"mode": 1, "hz": "512.4"},
        {"mode": 4, "hz": str(winner)},
    ]
    assert data["field"] == {
        "status": "available",
        "sha256": sha256(bytes([winner])).hexdigest(),
        "size_bytes": 1,
    }


@pytest.mark.parametrize("failure", ["interrupted", "corrupt"])
def test_failed_rerun_archive_leaves_original_and_judgments_intact(
    store: FlowStore, monkeypatch: pytest.MonkeyPatch, failure: str
) -> None:
    a = store.read().runs[0]
    archive_run(store.root, a, MODES, {4: CONTENT})
    store.commit(Accept(run_id="A", expected_revision=0))
    original = read_run_evidence(store, "A", 4)
    b = a.model_copy(update={"run_id": "B", "result_version": "P02"})
    before = store.commit(RecordRun(run=b, expected_revision=1))
    write = Path.write_bytes

    def damaged(path: Path, data: bytes) -> int:
        if path.name == "mode-4.bin":
            if failure == "interrupted":
                raise OSError("模拟写入中断")
            data = b"x" * len(data)
        return write(path, data)

    with monkeypatch.context() as patch:
        patch.setattr(Path, "write_bytes", damaged)
        with pytest.raises(OSError if failure == "interrupted" else Refused):
            archive_run(store.root, b, MODES, {1: b"first", 4: b"rerun"})
    assert len(list((store.root / "evidence").iterdir())) == 1
    assert read_run_evidence(store, "B")["archived"] is False
    assert read_run_evidence(store, "A", 4) == original
    assert store.read() == before
    archive_run(store.root, b, MODES, {4: b"rerun"})
    assert read_run_evidence(store, "A", 4) == original


@pytest.mark.parametrize(
    "damage", ["removed", "checksum", "source", "version", "first", "snapshot", "log"]
)
def test_damaged_manifest_cannot_fall_back_or_be_overwritten(
    store: FlowStore, damage: str
) -> None:
    run = store.read().runs[0]
    archive_run(
        store.root, run, MODES, {4: CONTENT}, input_snapshot=snapshot(run), log="合成 A"
    )
    (manifest,) = store.root.rglob("manifest.json")
    if damage == "removed":
        manifest.unlink()
    else:
        body = json.loads(manifest.read_bytes())
        if damage == "source":
            body["run"]["source"]["input_version"] = "I02"
        elif damage == "version":
            body["run"]["result_version"] = "P02"
        elif damage == "first":
            body["modes"]["1"] = "512.5"
        elif damage == "snapshot":
            body["input_snapshot"]["input_digest"] = "0" * 64
        elif damage == "log":
            body["log"] = "合成 B"
        else:
            body["modes"]["4"] = "888"
        payload = json.dumps(body).encode()
        manifest.write_bytes(payload)
        if damage not in ("checksum", "log"):
            manifest.with_suffix(".sha256").write_bytes(
                sha256(payload).hexdigest().encode()
            )
    with pytest.raises(Refused) as exc:
        read_run_evidence(store, "A")
    assert exc.value.code == "EVIDENCE_CORRUPT"
    with pytest.raises(Refused) as exc:
        archive_run(store.root, run, MODES, {})
    assert exc.value.code == "ALREADY_ARCHIVED"


@pytest.mark.parametrize("changed", [b"x", b"x" * len(CONTENT)])
def test_check_only_selected_field_and_distinguish_absence_from_damage(
    store: FlowStore, changed: bytes
) -> None:
    before = store.commit(Accept(run_id="A", expected_revision=0))
    archive_run(store.root, before.runs[0], MODES, {1: b"first", 4: CONTENT})
    (field,) = store.root.rglob("mode-4.bin")
    with TestClient(create_app(store.root), base_url="http://localhost") as api:
        path = "/api/run-evidence?run_id=A&mode=4"
        original = api.get(path).json()["data"]
        field.write_bytes(changed)
        response = api.get(path)
        assert response.status_code == 409
        assert response.json()["error"]["code"] == "FIELD_CORRUPT"
        first = api.get("/api/run-evidence?run_id=A").json()["data"]
        assert first["field"]["sha256"] == sha256(b"first").hexdigest()
        field.unlink()
        missing = api.get(path).json()["data"]
        assert missing["field"]["status"] == "missing"
        assert missing["frequencies"] == original["frequencies"]
        assert not field.exists()
    assert store.read() == before


def test_link_to_an_external_file_is_not_evidence(
    store: FlowStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    archive_run(store.root, store.read().runs[0], MODES, {4: CONTENT})
    (field,) = store.root.rglob("mode-4.bin")
    outside = field.rename(store.root.parent / "outside.bin")
    try:
        field.hardlink_to(outside)
    except PermissionError:
        # 部分 Windows 沙箱不允许建立硬链接，模拟同一文件有两个目录项的元数据。
        lstat = Path.lstat

        def linked_stat(path: Path) -> object:
            if path == field:
                return SimpleNamespace(st_mode=outside.stat().st_mode, st_nlink=2)
            return lstat(path)

        monkeypatch.setattr(Path, "lstat", linked_stat)
    with pytest.raises(Refused) as exc:
        read_run_evidence(store, "A", 4)
    assert exc.value.code == "INVALID_EVIDENCE_PATH"
    assert outside.read_bytes() == CONTENT


def test_query_rejects_ambiguous_parameters_and_unknown_modes(store: FlowStore) -> None:
    with TestClient(create_app(store.root), base_url="http://localhost") as api:
        for query in (
            "run_id=%20",
            "run_id=A&run_id=F",
            "run_id=A&mode=1&mode=4",
            "run_id=A&mode=1.0",
            "run_id=A&mode=-1",
            "run_id=A&mode=true",
            "run_id=A&path=../outside",
        ):
            response = api.get("/api/run-evidence?" + query)
            assert response.status_code == 422
            assert response.json()["error"]["code"] == "INVALID_ARGUMENT"
        absent = api.get("/api/run-evidence?run_id=A&mode=4")
        assert absent.status_code == 404
        assert absent.json()["error"]["code"] == "MODE_NOT_FOUND"
    assert list(store.root.iterdir()) == [store.path]
