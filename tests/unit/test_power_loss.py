"""AC-016 持久化模拟器及工作台恢复接口。没有服务监听或真实工程依赖。"""

import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from vibe_engineering.api.personal import personal_router
from vibe_engineering.workspace import project_files

type Cases = dict[tuple[str, str], dict[str, Any]]
SESSION = "/api/personal/session"
RECOVERY = "/api/personal/recovery"


@pytest.fixture(scope="module")
def cases(tmp_path_factory: pytest.TempPathFactory) -> Cases:
    work = tmp_path_factory.mktemp("pl")
    output = work / "report.json"
    script = Path(__file__).resolve().parents[2] / "scripts/power_loss.py"
    result = subprocess.run(
        [sys.executable, "-B", "-X", "utf8", str(script), "--output", str(output)],
        cwd=work,
        check=False,
        capture_output=True,
        timeout=120,
    )
    assert output.is_file(), result.stderr
    report = json.loads(output.read_bytes())
    items = report["cases"]
    assert result.returncode == 0, [item for item in items if not item["passed"]]
    assert report["acceptance"] == "AC-016"
    assert report["physical_power_loss_tested"] is False
    assert report["passed"] and report["total"] == report["passed_count"] == len(items)
    assert list(work.iterdir()) == [output]
    indexed = {(item["stage"], item["fault"]): item for item in items}
    assert len(indexed) == len(items)
    return indexed


def test_write_publish_register(cases: Cases) -> None:
    torn = cases["write", "before_fsync_torn"]
    assert 0 < torn["injection"]["surviving_bytes"] < torn["injection"]["flushed_bytes"]
    assert torn["reopened"]["pending"]["staged"] == 1
    assert cases["write", "before_fsync_lost"]["injection"]["surviving_bytes"] == 0
    assert (
        cases["write", "staging_directory_lost"]["injection"]["staging_exists"] is False
    )
    assert cases["publish", "orphan"]["reused_without_write"]
    assert cases["publish", "orphan_corrupt"]["bad_object_refusal"]
    assert cases["publish", "object_lost"]["injection"]["surviving_sha256"] is None
    assert not cases["publish", "bucket_lost"]["injection"]["bucket_exists"]
    assert cases["register", "before_commit"]["injection"]["database_changed"] is False
    dirty = cases["register", "dirty_pages"]
    assert (
        dirty["injection"]["database_changed"]
        and dirty["injection"]["journal_bytes"] > 0
    )
    assert dirty["reopened"]["revision"] == 1
    committed = cases["register", "commit_without_receipt"]
    assert committed["reopened"]["revision"] == 2
    for (stage, fault), item in cases.items():
        if stage in {"write", "publish", "register"}:
            assert item["receipts"] == [2, 2]
            final = item["resaved"]
            assert final["revision"] == 3 and len(final["registrations"]) == 3
            assert final["sqlite_integrity_check"] == ["ok"]
            assert final["pending"] == {
                "staged": 0,
                "unreferenced": int(fault == "orphan_corrupt"),
            }


@pytest.mark.parametrize(
    "fault", ["intact", "torn_transaction", "last_byte_lost", "last_byte_corrupt"]
)
def test_wal_recovers_complete_transactions(cases: Cases, fault: str) -> None:
    item = cases["wal", fault]
    evidence = item["injection"]
    assert evidence["revision_3_end"] > evidence["revision_2_end"] > 0
    surviving = evidence["surviving_bytes"]
    if fault == "torn_transaction":
        assert evidence["revision_2_end"] < surviving < evidence["revision_3_end"] - 1
    elif fault == "last_byte_lost":
        assert surviving == evidence["revision_3_end"] - 1
    else:
        assert surviving == evidence["revision_3_end"]
    assert (evidence["original_sha256"] == evidence["surviving_sha256"]) == (
        fault == "intact"
    )
    opened = item["reopened"]
    assert opened["journal_mode"] == "wal"
    assert opened["revision"] == (3 if fault == "intact" else 2)
    assert opened["pending"]["unreferenced"] == int(fault != "intact")
    assert item["receipts"] == [3, 3]
    assert item["resaved"]["registrations"] == [[i, f"save-{i}"] for i in range(1, 5)]


def test_corruption_is_not_a_successful_save(cases: Cases) -> None:
    for fault in ("head_lost", "head_corrupt", "bucket_lost", "request_index_stale"):
        item = cases["damage", fault]
        assert item["reopened"]["damaged"] == [2]
        assert item["saved_copy"]["revision"] == 2
        assert item["source_unchanged"]
    index = cases["damage", "request_index_stale"]
    assert index["reopened"]["sqlite_integrity_check"] != ["ok"]
    objects = cases["damage", "objects_directory_lost"]
    assert objects["reopened"]["damaged"] == [2, 1]
    assert objects["reopened"]["checkpoints"] == []
    for fault in ("database_header_corrupt", "data_directory_lost"):
        item = cases["damage", fault]
        assert item["blocked"].keys() == {
            "current",
            "retry",
            "next",
            "reset",
            "recovery",
        }
        assert item["source_unchanged"] and "saved_copy" not in item


def _client(root: Path) -> TestClient:
    app = FastAPI()
    app.include_router(personal_router(root))
    return TestClient(app)


def _save(value: int) -> dict[str, Any]:
    return {
        "expected_revision": value - 1,
        "state": {
            "index": "s",
            "catalog": [["p", "合成工程"]],
            "systems": [["s", "p", "系统", "S", "model"]],
            "states": {"s": {"nodes": [{"id": "n", "value": value}]}},
        },
    }


def test_missing_staging_only_recreated_on_valid_write(tmp_path: Path) -> None:
    with _client(tmp_path) as client:
        assert client.put(SESSION, json=_save(1)).status_code == 200
    staging = tmp_path / "data/staging"
    staging.rmdir()
    with _client(tmp_path) as client:
        assert client.get(SESSION).json()["state"] == _save(1)["state"]
        assert client.get(RECOVERY).json()["damaged"] == []
        assert client.put(SESSION, json=_save(1)).status_code == 409
        assert not staging.exists()
        assert client.put(SESSION, json=_save(2)).json() == {"revision": 2}
        assert staging.is_dir()
    with _client(tmp_path) as client:
        assert client.get(SESSION).json()["state"] == _save(2)["state"]
        assert client.get(RECOVERY + "/1").json()["state"] == _save(1)["state"]


def test_lost_objects_reported_without_creating_empty_project(tmp_path: Path) -> None:
    with _client(tmp_path) as client:
        assert client.put(SESSION, json=_save(1)).status_code == 200
        assert client.put(SESSION, json=_save(2)).status_code == 200
    objects = tmp_path / "data/objects"
    objects.rename(tmp_path / "offline")
    with _client(tmp_path) as client:
        assert client.get(SESSION).status_code == 503
        assert client.get(RECOVERY).json()["damaged"] == [2, 1]
        assert client.put(SESSION, json=_save(3)).status_code == 503
        assert not objects.exists()


@pytest.mark.parametrize("directory", ["staging", "objects", "objects/sha256"])
def test_wrong_directory_type_is_not_treated_as_missing(
    tmp_path: Path, directory: str
) -> None:
    with _client(tmp_path) as client:
        assert client.put(SESSION, json=_save(1)).status_code == 200
    target = tmp_path / "data" / directory
    target.rename(tmp_path / "offline")
    target.write_bytes(b"wrong type")
    with _client(tmp_path) as client:
        assert client.get(SESSION).status_code == 503
        assert client.get(RECOVERY).status_code == 503
        assert client.put(SESSION, json=_save(2)).status_code == 503
    assert target.read_bytes() == b"wrong type"


def test_publish_error_before_registration(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fail(source: Path, target: Path) -> None:
        assert source.is_file() and not target.exists()
        raise OSError("模拟文件发布失败")

    with _client(tmp_path) as client:
        assert client.put(SESSION, json=_save(1)).status_code == 200
        with monkeypatch.context() as patch:
            patch.setattr(project_files, "publish_path", fail)
            assert client.put(SESSION, json=_save(2)).status_code == 503
    with _client(tmp_path) as client:
        report = client.get(RECOVERY).json()
        assert report["revision"] == 1 and report["pending"]["staged"] == 1
        assert client.put(SESSION, json=_save(2)).json() == {"revision": 2}
        assert client.get(RECOVERY).json()["pending"]["staged"] == 0
