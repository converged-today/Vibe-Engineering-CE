"""用独立工作区回放 R04 八孔合成样本，查证只按运行号和阶次读取。"""

import json
import sqlite3
import subprocess
import sys
from contextlib import closing
from decimal import Decimal
from hashlib import sha256
from pathlib import Path
from shutil import copytree

import pytest
from fastapi.testclient import TestClient
from vibe_engineering.api.app import create_app
from vibe_engineering.core.errors import Refused
from vibe_engineering.evidence import archive_run
from vibe_engineering.flow.models import Run
from vibe_engineering.workspace.store import FlowStore

SEED = Path(__file__).resolve().parents[2] / "scripts" / "seed_run_evidence.py"
URL = "/api/run-evidence"

# 独立列出期望值，避免从被测归档中反推答案。
TABLES = {
    "A": ("512.4", "640.5", "762.6", "881.7"),
    "B": ("498.6", "624.3", "751.2", "864.9"),
}
FIELDS = {"A": b"synthetic/A/mode-4\n", "B": b"synthetic/B/mode-4/rerun\n"}


def seed(cwd: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-B", "-X", "utf8", str(SEED), *args],
        cwd=cwd,
        check=False,
        capture_output=True,
        encoding="utf-8",
        timeout=20,
    )


@pytest.fixture(scope="module")
def original(tmp_path_factory: pytest.TempPathFactory) -> Path:
    parent = tmp_path_factory.mktemp("seed")
    root = parent / "合成 查证"
    result = seed(parent, "--workspace", str(root))
    assert result.returncode == 0, result.stderr
    assert not (parent / "workspace").exists()
    return root


@pytest.fixture
def sample(original: Path, tmp_path: Path) -> Path:
    return copytree(original, tmp_path / "查证 副本")


def client(root: Path) -> TestClient:
    return TestClient(create_app(root), base_url="http://127.0.0.1")


def files(root: Path) -> dict[Path, tuple[int, str]]:
    return {
        path.relative_to(root): (
            path.stat().st_mtime_ns,
            sha256(path.read_bytes()).hexdigest(),
        )
        for path in root.rglob("*")
        if path.is_file()
    }


def assert_fourth_mode(api: TestClient, run: Run, *, missing: bool = False) -> None:
    response = api.get(URL, params={"run_id": run.run_id, "mode": 4})
    assert response.status_code == 200, response.text
    assert response.json()["ok"] is True
    data = response.json()["data"]
    assert data["run"] == run.model_dump(mode="json")
    assert data["archived"] is True
    assert data["input_snapshot"]["input_digest"] == run.source.input_digest
    assert data["input_snapshot"]["geometry"] == "合成前端盖 R04 · 加强筋厚 4 mm"
    assert f"合成日志 · 运行 {run.run_id}" in data["log"]
    assert data["selected_mode"] == 4
    assert data["frequencies"] == [
        {"mode": i, "hz": hz} for i, hz in enumerate(TABLES[run.run_id], 1)
    ]
    field = data["field"]
    content = FIELDS[run.run_id]
    digest = sha256(content).hexdigest()
    if missing:
        assert field["status"] == "missing"
        assert field["sha256"] in (None, digest)
        assert field["size_bytes"] in (None, len(content))
    else:
        assert field == {
            "status": "available",
            "sha256": digest,
            "size_bytes": len(content),
        }


def test_explicit_run_survives_rerun_reopen_and_return(sample: Path) -> None:
    project = FlowStore(sample).read()
    runs = {run.run_id: run for run in project.runs}
    assert runs["A"].source == runs["B"].source
    assert runs["A"].source.design_revision == "R04"
    assert runs["A"].source.condition_id == "eight"
    assert (
        runs["A"].source.input_digest
        == sha256(b"synthetic/R04/eight/modal-01/I01").hexdigest()
    )
    assert [(event.action, event.run_id) for event in project.history] == [
        ("accept", "A"),
        ("record_run", "B"),
    ]
    assert project.history[0].summary.verdict == "passed"
    with client(sample) as api:
        before = api.get("/api/status").json()["data"]
        assert before["summary"]["verdict"] == "conflict"
        eight = before["summary"]["items"][0]
        assert eight["accepted_run_id"] == "A"
        assert eight["value"] == "512.4"
        assert eight["conflict_ids"] == ["B"]
        assert_fourth_mode(api, runs["B"])
        assert_fourth_mode(api, runs["A"])
        assert api.get("/api/status").json()["data"] == before

    with client(sample) as reopened:
        assert_fourth_mode(reopened, runs["A"])
        assert reopened.get("/api/status").json()["data"] == before
        returned = reopened.post(
            "/api/commands/return",
            json={
                "expected_revision": before["revision"],
                "run_id": "B",
                "reason": "合成复核",
            },
        )
        assert returned.status_code == 200
        after = returned.json()["data"]
        assert after["summary"] == project.history[0].summary.model_dump(mode="json")
        assert_fourth_mode(reopened, runs["B"])
        assert_fourth_mode(reopened, runs["A"])
        assert reopened.get("/api/status").json()["data"] == after


def test_missing_field_keeps_a_table_and_never_borrows_b(
    original: Path, sample: Path, tmp_path: Path
) -> None:
    runs = {run.run_id: run for run in FlowStore(sample).read().runs}
    with client(sample) as api:
        before = api.get("/api/status").json()
        assert_fourth_mode(api, runs["A"])

    # 只移动临时样本中内容精确匹配的唯一文件，不依赖归档目录布局。
    (field,) = [
        path
        for path in sample.rglob("*")
        if path.is_file() and path.read_bytes() == FIELDS["A"]
    ]
    field.rename(tmp_path / "removed-A.bin")
    with client(sample) as reopened:
        assert_fourth_mode(reopened, runs["B"])
        assert_fourth_mode(reopened, runs["A"], missing=True)
        assert reopened.get("/api/status").json() == before
        assert not field.exists()
    with client(original) as intact:
        assert_fourth_mode(intact, runs["A"])


def test_rearchiving_cannot_replace_the_original_sample(sample: Path) -> None:
    a = next(run for run in FlowStore(sample).read().runs if run.run_id == "A")
    assert a.value is not None
    with pytest.raises(Refused) as refused:
        archive_run(sample, a, {1: a.value, 4: Decimal("900.0")}, {4: b"synthetic/new"})
    assert refused.value.code == "ALREADY_ARCHIVED"
    with client(sample) as api:
        assert_fourth_mode(api, a)


def test_unarchived_run_has_only_its_first_frequency(sample: Path) -> None:
    with client(sample) as api:
        before = api.get("/api/status").json()
        runs = {run["run_id"]: run for run in before["data"]["project"]["runs"]}
        response = api.get(URL, params={"run_id": "F"})
        assert response.status_code == 200
        assert response.json()["ok"] is True
        data = response.json()["data"]
        assert data["run"] == runs["F"]
        assert data["archived"] is False
        assert data["input_snapshot"] is None and data["log"] is None
        assert data["frequencies"] == [{"mode": 1, "hz": "486.2"}]
        assert data["selected_mode"] == 1
        assert data["field"] == {
            "status": "unattached",
            "sha256": None,
            "size_bytes": None,
        }
        assert api.get("/api/status").json() == before


def test_lookup_never_initializes_workspace(tmp_path: Path) -> None:
    root = tmp_path / "尚未建立"
    with client(root) as api:
        response = api.get(URL, params={"run_id": "A"})
        assert response.status_code == 409
        assert response.json()["error"]["code"] == "INVALID_PROJECT"
    assert not root.exists()


def test_failed_rerun_keeps_original_input_and_own_log(tmp_path: Path) -> None:
    root = tmp_path / "失败重跑 B"
    result = seed(tmp_path, "--workspace", str(root), "--failed-rerun")
    assert result.returncode == 0, result.stderr
    runs = {run.run_id: run for run in FlowStore(root).read().runs}
    assert runs["B"].source == runs["A"].source
    assert runs["B"].status == "failed" and runs["B"].failure_reason
    assert runs["B"].value is None and runs["B"].result_version is None
    before = files(root)
    with client(root) as api:
        initial = api.get("/api/status").json()["data"]
        assert initial["revision"] == 2 and initial["summary"]["verdict"] == "passed"
        eight = initial["summary"]["items"][0]
        assert eight["accepted_run_id"] == "A" and eight["value"] == "512.4"
        assert eight["candidates"] == eight["conflict_ids"] == []
        response = api.get(URL, params={"run_id": "B"})
        assert response.status_code == 200
        failed = response.json()["data"]
        assert failed["archived"] and failed["run"] == runs["B"].model_dump(mode="json")
        assert failed["frequencies"] == [] and failed["selected_mode"] is None
        assert failed["field"] == {
            "status": "unattached",
            "sha256": None,
            "size_bytes": None,
        }
        assert (
            "运行 B 失败" in failed["log"] and runs["B"].failure_reason in failed["log"]
        )
        assert_fourth_mode(api, runs["A"])
        source = api.get(URL, params={"run_id": "A", "mode": 4}).json()["data"][
            "input_snapshot"
        ]
        assert failed["input_snapshot"] == source
        assert source["dependencies"] == ["合成材料卡 AL-01", "合成支承集 H01–H08"]
        assert all(
            source[key].strip()
            for key in ("geometry", "materials", "mesh", "solver", "output_requests")
        )
    with client(root) as reopened:
        assert (
            reopened.get(URL, params={"run_id": "B", "mode": 4}).json()["data"]
            == failed
        )
        assert_fourth_mode(reopened, runs["A"])
        assert reopened.get("/api/status").json()["data"] == initial
    assert files(root) == before


def test_legacy_database_and_manifest_are_read_without_migration(sample: Path) -> None:
    # 重建旧记录的实际格式，移除当时没有的字段，重新计算旧清单的校验和。
    with closing(sqlite3.connect(sample / "flow.sqlite3")) as db, db:
        project = json.loads(
            db.execute("SELECT body FROM project WHERE id=1").fetchone()[0]
        )
        for record in project["runs"]:
            del record["status"], record["failure_reason"]
        db.execute("UPDATE project SET body=? WHERE id=1", (json.dumps(project),))
    for manifest in sample.rglob("manifest.json"):
        old = json.loads(manifest.read_bytes())
        del old["run"]["status"], old["run"]["failure_reason"]
        del old["log"], old["input_snapshot"]
        payload = json.dumps(old).encode()
        manifest.write_bytes(payload)
        manifest.with_suffix(".sha256").write_bytes(
            sha256(payload).hexdigest().encode()
        )
    before = files(sample)
    with client(sample) as api:
        for run_id in ("B", "A"):
            data = api.get(URL, params={"run_id": run_id, "mode": 4}).json()["data"]
            assert data["run"]["status"] == "completed"
            assert data["run"]["failure_reason"] is None
            assert (
                data["archived"]
                and data["log"] is None
                and data["input_snapshot"] is None
            )
            assert data["frequencies"][-1] == {"mode": 4, "hz": TABLES[run_id][-1]}
            assert data["field"]["sha256"] == sha256(FIELDS[run_id]).hexdigest()
    assert files(sample) == before


def test_another_runs_intact_manifest_cannot_supply_a_log(sample: Path) -> None:
    manifests = {
        json.loads(path.read_bytes())["run"]["run_id"]: path
        for path in sample.rglob("manifest.json")
    }
    # 同一输入，并且清单和校验和一起替换，仍须核对登记运行。
    for suffix in (".json", ".sha256"):
        manifests["A"].with_suffix(suffix).write_bytes(
            manifests["B"].with_suffix(suffix).read_bytes()
        )
    before = files(sample)
    with client(sample) as api:
        response = api.get(URL, params={"run_id": "A"})
        assert response.status_code == 409
        assert response.json()["error"]["code"] == "EVIDENCE_CORRUPT"
        assert "data" not in response.json() or response.json()["data"] is None
        b = api.get(URL, params={"run_id": "B"}).json()["data"]
        assert "运行 B" in b["log"]
    assert files(sample) == before


@pytest.mark.parametrize(
    ("query", "status", "code"),
    [
        ("run_id=unknown&mode=4", 404, "RUN_NOT_FOUND"),
        ("run_id=F&mode=4", 404, "MODE_NOT_FOUND"),
        ("mode=4", 422, "INVALID_ARGUMENT"),
        ("run_id=A&mode=0", 422, "INVALID_ARGUMENT"),
        ("run_id=A&mode=1.5", 422, "INVALID_ARGUMENT"),
    ],
)
def test_invalid_lookup_is_read_only(
    tmp_path: Path, query: str, status: int, code: str
) -> None:
    FlowStore(tmp_path)
    with client(tmp_path) as api:
        before = api.get("/api/status").json()
        response = api.get(f"{URL}?{query}")
        assert response.status_code == status
        body = response.json()
        assert body["ok"] is False
        assert body["error"]["code"] == code
        assert body["error"]["reason"].strip()
        assert body["error"]["suggestion"].strip()
        assert api.get("/api/status").json() == before


def test_seed_refuses_default_and_existing_data(tmp_path: Path) -> None:
    assert seed(tmp_path).returncode == 2
    assert seed(tmp_path, "--workspace", "workspace").returncode == 2
    assert not (tmp_path / "workspace").exists()
    (tmp_path / "workspace").mkdir()
    assert seed(tmp_path, "--workspace", "workspace/subdir").returncode == 2
    assert not (tmp_path / "workspace/subdir").exists()
    existing = tmp_path / "existing"
    existing.mkdir()
    marker = existing / "keep.txt"
    marker.write_bytes(b"unchanged")
    assert seed(tmp_path, "--workspace", str(existing)).returncode == 2
    assert list(existing.iterdir()) == [marker]
    assert marker.read_bytes() == b"unchanged"
