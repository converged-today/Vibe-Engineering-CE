"""AC-016。全程替换机器与启动观测，调用真实存储。无物理试验、设备访问或停机。"""

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"
_prior = sys.path.copy()
sys.path.insert(0, str(SCRIPTS))
import physical_power as tool
import physical_power_windows as windows
from physical_power_store import STAGES, Trial, digest
from physical_power_windows import Record, check_restart, local_path, parse_events
from vibe_engineering.workspace.project import ProjectStore

sys.path[:] = _prior

AT = "2026-01-01T02:00:00+00:00"
LOSS = "2026-01-01T02:03:00+00:00"
FLAGS = {"PowerButtonTimestamp": "0", "BugcheckCode": "0", "SleepInProgress": "0"}


def event(record: int, number: int, provider: str, hour: int) -> str:
    fields = "".join(f'<Data Name="{k}">{v}</Data>' for k, v in FLAGS.items())
    return f"""
    <Event xmlns="http://schemas.microsoft.com/win/2004/08/events/event"><System>
    <Provider Name="{provider}"/><EventID>{number}</EventID>
    <TimeCreated SystemTime="2026-01-01T0{hour}:00:00.1234567Z"/>
    <EventRecordID>{record}</EventRecordID><Channel>System</Channel>
    <Computer>SYNTHETIC</Computer></System><EventData>{fields}</EventData></Event>"""


def snapshot(new: bool) -> Record:
    xml = event(10, 12, "Microsoft-Windows-Kernel-General", 1)
    if new:
        xml += event(20, 12, "Microsoft-Windows-Kernel-General", 3)
        xml += event(22, 41, "Microsoft-Windows-Kernel-Power", 3)
        xml += event(29, 6008, "EventLog", 3)
    rows = parse_events("<Events>" + xml + "</Events>")
    return {
        "machine": "synthetic",
        "boot": rows[int(new)],
        "anchor": rows[-1],
        "events": rows,
    }


# 子进程只退出自身，以保留未提交的 SQLite 事务现场。运行时工具没有模拟入口。
_CHILD = """
import json, os, sys
sys.path.insert(0,sys.argv[1])
import physical_power as p
p.windows.fixed_drive = lambda path: None
p.windows.observe = lambda: json.loads(sys.argv[2])
p.utc = lambda: sys.argv[3]
class SyntheticClock(p.datetime):
    @classmethod
    def now(cls, tz=None):
        return cls.fromisoformat(sys.argv[3])
p.project.datetime = SyntheticClock
def capture(message):
    print(json.dumps(message),flush=True)
    os._exit(73)
p.hold = capture
sys.exit(p.main(sys.argv[4:]))
"""


@pytest.fixture(autouse=True)
def isolated(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(windows, "fixed_drive", lambda path: None)
    monkeypatch.setattr(windows, "observe", lambda: snapshot(True))


def prepare(lab: Path, stage: str, *, cwd: Path | None = None) -> Path:
    child = subprocess.run(
        [
            sys.executable,
            "-I",
            "-S",
            "-B",
            "-X",
            "utf8",
            "-c",
            _CHILD,
            str(SCRIPTS),
            json.dumps(snapshot(False)),
            AT,
            "prepare",
            "--lab",
            str(lab),
            "--stage",
            stage,
            "--operator",
            "syntheticA",
            "--asset",
            "synthetic01",
            "--dedicated-physical-host",
        ],
        timeout=30,
        check=False,
        cwd=cwd or lab,
        capture_output=True,
    )
    assert child.returncode == 73, (child.stdout.decode(), child.stderr.decode())
    message = json.loads(child.stdout)
    assert message["state"] == "READY" and not message["physical_power_loss_confirmed"]
    root = Path(message["case"])
    assert root.parent == lab
    ready, fingerprint = tool.read_record(local_path(root) / "ready.json")
    assert message["ready_sha256"] == fingerprint and ready["stage"] == stage
    assert ready["boundary"]["synchronous"] >= 2
    assert ready["machine"] == "synthetic"
    return root


def attach(root: Path) -> Record:
    root = local_path(root)
    ready, fingerprint = tool.read_record(root / "ready.json")
    original = b"SYNTHETIC ONLY, NOT AN ACTUAL WITNESS"
    claim = {
        "kind": "independent_physical_supply_loss",
        "observer": "syntheticB",
        "case_id": ready["case_id"],
        "asset": ready["asset"],
        "stage": ready["stage"],
        "ready_sha256": fingerprint,
        "event_utc": LOSS,
        "source": "external_recorder",
        "continuous_observation": True,
        "original_sha256": digest(original),
    }
    (root / "witness.bin").write_bytes(original)
    tool.record(root / "witness.json", claim)
    return claim


def tree(root: Path) -> dict[str, str]:
    root = local_path(root)
    return {
        str(p.relative_to(root)): digest(p.read_bytes()) if p.is_file() else "dir"
        for p in root.rglob("*")
    }


@pytest.mark.parametrize("stage", STAGES)
def test_storage_only(tmp_path: Path, stage: str) -> None:
    root = prepare(tmp_path, stage)
    attach(root)
    before = tree(root / "project")
    report = tool.verify(root)
    assert report["status"] == "pending_independent_review", report
    assert report["physical_power_loss_confirmed"] is False and "passed" not in report
    assert report["reopened"]["revision"] == (2 if stage == "committed" else 1)
    assert report["reopened"]["pending"] == {
        "staged": int(stage == "write"),
        "unreferenced": int(stage in {"publish", "register"}),
    }
    assert report["receipts"] == [2, 2] and report["late_receipt"] == 2
    assert report["different_body_rejected"] and report["new_receipt"] == 3
    assert report["resaved"]["revision"] == 3
    assert len(report["resaved"]["registrations"]) == 3
    assert report["resaved"]["sqlite_integrity_check"] == ["ok"]
    assert report["resaved"]["pending"] == {"staged": 0, "unreferenced": 0}
    assert tree(root / "project") == before
    assert report["report_sha256"] == digest(
        (local_path(root) / "result.json").read_bytes()
    )
    observed = tree(root)
    with pytest.raises(ValueError, match="覆盖"):
        tool.verify(root)
    assert tree(root) == observed
    print(json.dumps({"synthetic": True, "physical_tested": False, "report": report}))


def test_no_reboot_no_witness_and_invalid_claims(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    root = prepare(tmp_path, "register")
    before = tree(root)
    with monkeypatch.context() as local:
        local.setattr(windows, "observe", lambda: snapshot(False))
        assert tool.main(["verify", "--case", str(root)]) == 1
        refused = json.loads(capsys.readouterr().out)
        assert "同一次开机" in refused["error"]
        assert refused["physical_power_loss_confirmed"] is False
        print(json.dumps({"synthetic_same_boot": refused}, ensure_ascii=False))
    with pytest.raises(ValueError, match="witness.json"):
        tool.verify(root)
    assert tree(root) == before
    good = attach(root)
    folder = local_path(root)
    for key, value in (
        ("case_id", "replay"),
        ("stage", "committed"),
        ("asset", "other"),
        ("event_utc", AT),
        ("event_utc", "2026-01-01T04:00:00Z"),
        ("observer", "SYNTHETICA"),
        ("original_sha256", "0" * 64),
        ("source", "system_log"),
        ("continuous_observation", 1),
        ("ready_sha256", "0" * 64),
        ("kind", "simulation"),
    ):
        (folder / "witness.json").write_text(
            json.dumps({**good, key: value}), encoding="utf-8"
        )
        before = tree(root)
        with pytest.raises(ValueError):
            tool.verify(root)
        assert tree(root) == before
    (folder / "witness.json").write_text(json.dumps(good), encoding="utf-8")
    (folder / "witness.bin").write_bytes(b"")
    with pytest.raises(ValueError, match="原件"):
        tool.verify(root)
    assert not (folder / "replay").exists()


@pytest.mark.parametrize(
    "cause",
    [
        "other_pc",
        "normal",
        "missing_6008",
        "no_41",
        "bugcheck",
        "shutdown",
        "old",
        "two_boots",
        "log_gap",
        "long_press",
        "missing_fields",
    ],
)
def test_unexpected_restart_ambiguous(cause: str) -> None:
    old, new = snapshot(False), snapshot(True)
    rows = new["events"]
    if cause == "other_pc":
        new["machine"] = "other"
    elif cause == "normal":
        del rows[2:]
    elif cause == "missing_6008":
        rows.pop()
    elif cause == "no_41":
        rows.pop(2)
    elif cause == "bugcheck":
        rows[2]["flags"]["BugcheckCode"] = "1"
    elif cause == "long_press":
        rows[2]["flags"]["PowerButtonTimestamp"] = "1"
    elif cause == "missing_fields":
        rows[2]["flags"].pop("SleepInProgress")
    elif cause == "old":
        rows[2]["utc"] = AT
    elif cause == "shutdown":
        rows.append({**rows[1], "kind": "shutdown", "record": 18})
    elif cause == "two_boots":
        rows.append({**rows[1], "record": 18})
    else:
        rows.pop(0)
    with pytest.raises(ValueError):
        check_restart(old, AT, new)


def test_only_empty_directory_and_explicit_declaration(tmp_path: Path) -> None:
    with pytest.raises(SystemExit) as exc:
        tool.main(
            [
                "prepare",
                "--lab",
                str(tmp_path),
                "--operator",
                "A",
                "--stage",
                "write",
                "--asset",
                "machine",
            ]
        )
    assert exc.value.code == 2
    (tmp_path / "mine").write_bytes(b"synthetic")
    before = tree(tmp_path)
    with pytest.raises(ValueError, match="空目录"):
        tool.prepare(tmp_path, "write", "A", "B")
    with pytest.raises(ValueError, match="本工具"):
        tool.verify(tmp_path)
    assert tree(tmp_path) == before
    lab = tmp_path / "lab"
    lab.mkdir()
    (tmp_path / "project.vibe").write_bytes(b"test")
    with pytest.raises(ValueError, match="已有工程"):
        tool.prepare(lab, "write", "A", "B")
    assert not list(lab.iterdir())


def test_cancelled_case(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def cancel(_: Record) -> None:
        raise KeyboardInterrupt

    monkeypatch.setattr(tool, "hold", cancel)
    with pytest.raises(KeyboardInterrupt):
        tool.prepare(tmp_path, "register", "A", "B")
    (root,) = tmp_path.iterdir()
    with pytest.raises(ValueError, match="取消"):
        tool.verify(root)


@pytest.mark.parametrize(
    "damage", ["head", "database", "extra_file", "link", "wrong_stage"]
)
def test_refuse_bad_image(
    tmp_path: Path, damage: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = prepare(tmp_path, "committed")
    attach(root)
    folder = local_path(root)
    ready, _ = tool.read_record(folder / "ready.json")
    store = ProjectStore(folder / "project")
    trial = Trial(ready["case_id"], ready["stage"])
    obj = store.files.location(digest(trial.body(2)))
    if damage == "head":
        obj.write_bytes(b"damaged")
    elif damage == "database":
        store.files.database.write_bytes(b"invalid")
    elif damage == "extra_file":
        (store.root / "personal.sqlite3").write_bytes(b"unexpected")
    elif damage == "link":
        # 受限测试环境不创建链接。只替换目标文件的链接数，实际执行 entry 的检查。
        lstat = Path.lstat

        def multiple_links(path: Path) -> os.stat_result:
            info = lstat(path)
            if path.name == obj.name:
                return os.stat_result((*info[:3], 2, *info[4:]))
            return info

        monkeypatch.setattr(Path, "lstat", multiple_links)
    else:
        data = {**ready, "stage": "write"}
        (folder / "ready.json").write_text(json.dumps(data), encoding="utf-8")
        with pytest.raises(ValueError):
            tool.verify(root)
        assert not (folder / "replay").exists()
        return
    before = tree(store.root)
    report = tool.verify(root)
    assert (
        report["status"] == "storage_failed"
        and not report["physical_power_loss_confirmed"]
    )
    assert tree(store.root) == before
    if damage in ("extra_file", "link"):
        assert not (folder / "replay").exists()


def test_copied_trial_cannot_be_verified(tmp_path: Path) -> None:
    root = prepare(tmp_path, "publish")
    attach(root)
    replica = tmp_path / "copy" / root.name
    shutil.copytree(local_path(root), local_path(replica))
    before = tree(tmp_path)
    with pytest.raises(ValueError, match="目录身份"):
        tool.verify(replica)
    assert tree(tmp_path) == before


@pytest.mark.parametrize("stage", ["write", "publish", "register"])
def test_missing_uncommitted_content(tmp_path: Path, stage: str) -> None:
    root = prepare(tmp_path, stage)
    attach(root)
    ready, _ = tool.read_record(local_path(root) / "ready.json")
    store = ProjectStore(local_path(root) / "project")
    key = ready["boundary"]["sha256"]
    path = (
        store.files.staging / f"session-{key}.part"
        if stage == "write"
        else store.files.location(key)
    )
    # 仅在临时合成工程中隔离本次未提交字节，不删除数据。
    path.rename(tmp_path / "isolated-bytes")
    observed = tree(store.root)
    report = tool.verify(root)
    assert report["status"] == "pending_independent_review", report
    assert report["physical_power_loss_confirmed"] is False
    assert report["reopened"]["pending"] == {"staged": 0, "unreferenced": 0}
    assert report["receipts"] == [2, 2] and report["resaved"]["revision"] == 3
    assert tree(store.root) == observed


def test_long_lab_directory(tmp_path: Path) -> None:
    lab = tmp_path
    while len(str(lab)) < 265:
        lab /= "试验 #100% 独立目录"
    local_path(lab).mkdir(parents=True)
    root = prepare(lab, "register", cwd=tmp_path)
    assert root.parent == lab and len(str(root)) > 260
    attach(root)
    before = tree(root / "project")
    report = tool.verify(root)
    assert report["status"] == "pending_independent_review", report
    assert report["reopened"]["revision"] == 1 and report["receipts"] == [2, 2]
    assert (
        report["resaved"]["revision"] == 3
        and not report["physical_power_loss_confirmed"]
    )
    assert tree(root / "project") == before
