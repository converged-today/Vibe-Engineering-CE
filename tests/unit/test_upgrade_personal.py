"""AC-073。按原版 session 建临时库，测试升级副本和离线回退。"""

import json
import sqlite3
import subprocess
import sys
from contextlib import closing
from hashlib import sha256
from pathlib import Path
from typing import Any

import pytest
from test_personal_api import _legacy, _state
from test_session_patch import RECOVERY, _client
from vibe_engineering.workspace.project import MissingCheckpoint, ProjectStore
from vibe_engineering.workspace.project_state import encode_state

type Data = dict[str, Any]
_SCRIPT = Path(__file__).resolve().parents[2] / "scripts/upgrade_personal.py"
_ARGS = ("--source", "legacy", "--backup", "backup", "--workspace", "new")
_DB = "personal.sqlite3"
_FAILURE = """
import sys
from pathlib import Path
from unittest.mock import patch
script,stage=sys.argv[1:3]
sys.path[:0]=[str(Path(script).parent),str(Path(script).parents[1]/"backend")]
import upgrade_personal as tool
from vibe_engineering.workspace.project_files import ProjectFiles
sys.argv=[script,*sys.argv[3:]]
def interrupt(*args,**kwargs):
    raise OSError("private-marker")
if stage=="migrate":
    callback=patch.object(ProjectFiles,"publish",interrupt)
elif stage=="verify":
    callback=patch.object(tool,"_verify",interrupt)
else:
    publish=tool._publish
    def limited(source,target):
        if target.name=="new":
            interrupt()
        publish(source,target)
    callback=patch.object(tool,"_publish",limited)
with callback:
    sys.exit(tool.main())
"""


def _run(root: Path, *, fail: str = "", args: tuple[str, ...] = _ARGS) -> Data:
    prefix = (
        ["-c", _FAILURE, str(_SCRIPT), fail]
        if fail in ("migrate", "verify", "publish")
        else [str(_SCRIPT)]
    )
    proc = subprocess.run(
        [sys.executable, "-I", "-B", "-X", "utf8", *prefix, *args],
        cwd=root,
        capture_output=True,
        check=False,
        timeout=15,
    )
    assert not proc.stderr, proc.stderr.decode()
    assert proc.returncode == (2 if fail else 0), proc.stdout
    result = dict(json.loads(proc.stdout))
    assert result["ok"] is (not fail) and result["step"] == (fail or "complete")
    assert (
        str(root) not in proc.stdout.decode() and b"private-marker" not in proc.stdout
    )
    return result


def _old(root: Path) -> Path:
    source = root / "legacy"
    source.mkdir()
    return _legacy(source, 19)


def _read(root: Path) -> None:
    with _client(root) as client:
        assert client.get(RECOVERY + "/19").json() == {
            "revision": 19,
            "state": _state(),
        }


def test_single_record_migrates_identical_and_can_rollback(tmp_path: Path) -> None:
    path = _old(tmp_path)
    before = path.read_bytes(), path.stat().st_mtime_ns
    data = ProjectStore(path.parent).read()[1]
    assert data
    result = _run(tmp_path)
    backup = tmp_path / "backup"
    assert result["backup_verified"] and result["revision"] == 19
    assert (
        result["source_sha256"]
        == result["backup_sha256"]
        == sha256(before[0]).hexdigest()
    )
    assert result["before_sha256"] == result["after_sha256"] == sha256(data).hexdigest()
    assert (backup / _DB).read_bytes() == before[0]
    new = ProjectStore(tmp_path / "new")
    assert new.snapshot() == (19, data, result["project_id"], 0)
    assert (
        json.loads(new.manifest.read_bytes())["formatVersion"]
        == result["target_format"]
        == "1.0"
    )
    with pytest.raises(MissingCheckpoint):
        new.read(18)
    assert new.save(19, encode_state(_state("new")), "edit") == 20
    assert new.read(19) == (19, data)
    for root in (path.parent, backup, new.root):
        _read(root)
    assert before == (path.read_bytes(), path.stat().st_mtime_ns)
    assert (backup / _DB).read_bytes() == before[0]


@pytest.mark.parametrize("step", ["migrate", "verify", "publish"])
def test_failure_keeps_independent_readable_backup(tmp_path: Path, step: str) -> None:
    path = _old(tmp_path)
    before = path.read_bytes()
    report = _run(tmp_path, fail=step)
    assert (
        report["backup_verified"] and report["source_sha256"] == report["backup_sha256"]
    )
    assert {p.name for p in tmp_path.iterdir()} == {"legacy", "backup"}
    for root in (path.parent, tmp_path / "backup"):
        assert (root / _DB).read_bytes() == before
        _read(root)
    # 将独立备份作为唯一输入，验证失败后从该副本也能重新迁移。
    path.parent.rename(tmp_path / "offline")
    _run(
        tmp_path,
        args=("--source", "backup", "--backup", "second", "--workspace", "new"),
    )
    _read(tmp_path / "new")


@pytest.mark.parametrize(
    "fault",
    [
        "higher",
        "shape",
        "extra",
        "corrupt",
        "blob",
        "idb",
        "link",
        "grant",
        "broken-edge",
    ],
)
def test_refuse_unknown_schema_and_missing_dependencies(
    tmp_path: Path, fault: str
) -> None:
    path = _old(tmp_path)
    with closing(sqlite3.connect(path)) as db, db:
        if fault == "higher":
            db.execute("PRAGMA user_version=7")
        elif fault == "shape":
            db.execute("ALTER TABLE session ADD COLUMN extra TEXT")
        elif fault == "extra":
            db.execute("CREATE TABLE unrecognized(id INTEGER)")
        elif fault == "corrupt":
            db.execute("UPDATE session SET digest=zeroblob(32)")
        else:
            state = _state()
            ice = state["states"]["ice"]
            ice.update(
                {
                    "blob": {
                        "snaps": [
                            {
                                "data": {
                                    "nodes": [
                                        {
                                            "id": "part",
                                            "scDraft": {"blob_sha256": "a" * 64},
                                        }
                                    ]
                                }
                            }
                        ]
                    },
                    "idb": {"scDraft": {"key": "sc1234"}},
                    "link": {
                        "lib": {
                            "docs": {
                                "d": {"kind": "external", "filename": "private-marker"}
                            }
                        }
                    },
                    "grant": {"authorization": "private-marker"},
                    "broken-edge": {"edges": [{"a": "engine", "b": "missing"}]},
                }[fault]
            )
            body = encode_state(state)
            db.execute(
                "UPDATE session SET body=?,digest=?",
                (body, sha256(b"19:" + body).digest()),
            )
    before = path.read_bytes()
    _run(tmp_path, fail="inspect")
    assert list(tmp_path.iterdir()) == [path.parent] and path.read_bytes() == before


def test_no_alias_existing_target_or_journal(tmp_path: Path) -> None:
    path = _old(tmp_path)
    before = path.read_bytes()
    protected = tmp_path / "new"
    protected.mkdir()
    (protected / "keep").write_bytes(b"keep")
    _run(tmp_path, fail="paths")
    assert (protected / "keep").read_bytes() == b"keep"
    protected.rename(tmp_path / "old")
    _run(
        tmp_path,
        fail="paths",
        args=("--source", "legacy", "--backup", "legacy/nested", "--workspace", "new"),
    )
    (path.parent / (_DB + "-wal")).write_bytes(b"busy")
    _run(tmp_path, fail="source")
    assert path.read_bytes() == before and not (tmp_path / "backup").exists()


def test_prohibit_other_projects_and_linked_original(tmp_path: Path) -> None:
    path = _old(tmp_path)
    before = path.read_bytes()
    live = ProjectStore(tmp_path / "live")
    body = encode_state(_state())
    live.save(0, body, "keep")
    _run(
        tmp_path,
        fail="paths",
        args=(
            "--source",
            "legacy",
            "--backup",
            "backup",
            "--workspace",
            "live/data/new",
        ),
    )
    assert live.read() == (1, body) and not (live.root / "data/new").exists()
    outside = tmp_path / "original"
    outside.hardlink_to(path)
    _run(tmp_path, fail="source")
    assert path.read_bytes() == outside.read_bytes() == before
    assert not (tmp_path / "backup").exists() and not (tmp_path / "new").exists()
