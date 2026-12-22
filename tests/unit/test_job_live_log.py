"""第 05、09 章 AC-042。实时日志只来自该服务持有的运行，进程由事件桩代替。"""

from datetime import UTC, datetime, timedelta
from hashlib import sha256
from pathlib import Path
from unittest.mock import Mock

import pytest
import test_job_stop as stops
import test_tickets
from test_job_stop import Data, _Run
from test_model_paths import _pause
from test_models import MODELS
from vibe_engineering.solver import job_live_log

running = stops.running
config = stops.config
lab = stops.lab
INITIAL = b"synthetic solver log\n"
WARNING = b"*WARNING: synthetic warning\r\n"
ERROR = b"*ERROR: repeated failure\r\n"


def _url(r: _Run, page: str = "latest") -> str:
    return f"{r.path}/log/live/{r.body['run_id']}/{page}"


def _append(path: Path, raw: bytes) -> None:
    with path.open("ab") as stream:
        stream.write(raw)


def _page(r: _Run, prefix: bytes, page: str = "latest") -> Data:
    response = r.http.get(_url(r, page))
    assert response.status_code == 200, response.text
    value: Data = response.json()
    assert value["live"] is True and value["stage"] == "solve"
    assert datetime.fromisoformat(value.pop("observed_at"))
    assert value["source"] == "ccx.log" and value["parser_version"] == 1
    assert value["log_sha256"] == sha256(prefix).hexdigest()
    assert value["job_id"] == r.folder.name
    assert all(value[k] == v for k, v in r.body.items())
    assert value["total_lines"] == prefix.count(b"\n")
    return value


def test_follow_complete_lines_through_pause_stop_and_archive(running: _Run) -> None:
    r = running
    prior = r.read()
    assert prior["can_read_live_log"] and prior["can_stop"]
    features = r.http.get("/api/personal/capabilities").json()["features"]
    assert features["job-live-logs"]["available"] is True
    log = r.process.input.parent / "ccx.log"
    assert log.read_bytes() == INITIAL
    _append(log, WARNING + ERROR + ERROR[:-1])
    prefix = INITIAL + WARNING + ERROR
    first = _page(r, prefix)
    assert first["page"] == first["pages"] == first["segment"] == 1
    assert first["warning_count"] == first["error_count"] == 1
    assert first["lines"][-1] == {
        "line": 3,
        "offset": len(INITIAL + WARNING),
        "level": "error",
        "text": ERROR.decode().strip(),
    }
    assert first == _page(r, prefix, "1")
    assert r.http.get(r.path + "/log/pages/latest").status_code == 409

    # 暂停派发且停止轮询一段日志，恢复后按原文件计数，不重复累计。
    _pause(r.http, True)
    _append(log, b"\n" + "迭代完成\n".encode())
    _pause(r.http, False)
    prefix += ERROR + "迭代完成\n".encode()
    resumed = _page(r, prefix)
    assert resumed["first_error"]["line"] == 3
    assert resumed["first_error"]["count"] == resumed["error_count"] == 2
    assert resumed["error_notices"][0]["last_line"] == 4
    assert resumed["warning_count"] == 1 and resumed["unlisted_errors"] == 0
    assert _page(r, prefix) == resumed and r.read() == prior
    with r.client() as other:
        assert not other.get(r.path).json().get("can_read_live_log")
        assert other.get(_url(r)).status_code == 409

    response = r.http.post(r.path + "/stop", json=r.body)
    assert response.status_code == 200, response.text
    waiting = r.read()
    assert waiting["stop_requested_at"] and waiting["can_read_live_log"]
    assert not waiting.get("can_stop")
    _append(log, ERROR)
    prefix += ERROR
    last = _page(r, prefix)
    assert last["first_error"]["count"] == 3
    assert last["lines"][-1]["offset"] == len(prefix) - len(ERROR)
    final = r.finish(stops.TERMINATED)
    assert final["status"] == "canceled" and not final.get("can_read_live_log")
    assert r.http.get(_url(r)).status_code == 409
    archived = r.http.get(r.path + "/log/pages/latest").json()
    assert archived["log_sha256"] == last["log_sha256"]
    assert archived["lines"] == last["lines"] and not archived.get("live")


@pytest.mark.parametrize("running", ["hidden", "report"], indirect=True)
def test_live_read_does_not_grant_stop_authority(running: _Run) -> None:
    r = running
    current = r.read()
    assert current["can_read_live_log"] and not current.get("can_stop")
    assert r.http.post(r.path + "/stop", json=r.body).status_code == 409
    assert _page(r, INITIAL)["lines"][0]["line"] == 1
    assert r.read() == current
    r.process.child.send_signal.assert_not_called()
    r.process.console.GenerateConsoleCtrlEvent.assert_not_called()


@pytest.mark.parametrize("running", ["model"], indirect=True)
def test_empty_and_partial_lines_are_not_published(running: _Run) -> None:
    r = running
    log = r.process.input.parent / "ccx.log"
    log.write_bytes(b"")
    empty = _page(r, b"")
    assert empty["page"] == empty["pages"] == empty["total_lines"] == 0
    assert empty["lines"] == [] and empty["first_error"] is None
    assert empty["error_count"] == empty["warning_count"] == 0
    _append(log, b"*ERROR: password=synthetic-private")
    assert _page(r, b"") == empty
    _append(log, b"\n")
    redacted = _page(r, log.read_bytes())
    assert redacted["error_count"] == 1 and "synthetic-private" not in str(redacted)


@pytest.mark.parametrize("running", ["contact"], indirect=True)
def test_recent_error_window_uses_first_observation_and_does_not_reset_history(
    running: _Run, monkeypatch: pytest.MonkeyPatch
) -> None:
    r = running
    log = r.process.input.parent / "ccx.log"
    start = datetime(2026, 1, 1, tzinfo=UTC)
    clock = Mock()
    clock.now.return_value = start
    monkeypatch.setattr(job_live_log, "datetime", clock)
    _append(log, ERROR)
    first = _page(r, INITIAL + ERROR)
    assert first["window_seconds"] == 60
    clock.now.return_value = start + timedelta(seconds=59)
    assert _page(r, INITIAL + ERROR) == first
    _append(log, ERROR)
    second = _page(r, INITIAL + ERROR * 2)
    [recent] = second["recent_errors"]
    assert recent["count"] == 2
    assert datetime.fromisoformat(recent["first_seen_at"]) == start
    assert datetime.fromisoformat(recent["last_seen_at"]) == clock.now.return_value
    clock.now.return_value = start + timedelta(seconds=60)
    expired = _page(r, INITIAL + ERROR * 2)
    assert not expired["recent_errors"] and expired["first_error"]["count"] == 2
    _append(log, ERROR)
    current = _page(r, INITIAL + ERROR * 3)
    [recent] = current["recent_errors"]
    assert recent["line"] == 4 and recent["count"] == 1
    assert current["first_error"]["line"] == 2 and current["error_count"] == 3


@pytest.mark.parametrize("running", ["r05"], indirect=True)
def test_paging_segment_boundaries_and_run_identity(running: _Run) -> None:
    r = running
    step = "增量\r\n".encode()
    prefix = INITIAL + step * 498 + ERROR
    log = r.process.input.parent / "ccx.log"
    _append(log, prefix[len(INITIAL) :])
    first = _page(r, prefix)
    assert first["page"] == 10 and first["segment"] == 1
    assert first["lines"][-1]["line"] == 500
    _append(log, ERROR + WARNING)
    full = prefix + ERROR + WARNING
    latest = _page(r, full)
    assert latest["page"] == latest["pages"] == 11 and latest["segment"] == 2
    assert [row["line"] for row in latest["lines"]] == [501, 502]
    assert latest["lines"][0]["offset"] == len(prefix)
    assert latest["first_error"]["page"] == 10 and latest["first_error"]["count"] == 2
    assert latest["error_notices"][0]["last_offset"] == len(prefix)
    previous = _page(r, full, "10")
    assert previous["segment"] == 1 and previous["lines"] == first["lines"]
    assert previous["first_error"] == latest["first_error"]
    assert r.http.get(_url(r, "12")).status_code == 404
    for bad in ("0", "-1", "none", "latest?offset=1"):
        assert r.http.get(_url(r, bad)).status_code == 422
    wrong = _url(r).replace(r.body["run_id"], "run-" + "0" * 32)
    assert r.http.get(wrong).status_code == 409


def test_live_reads_recheck_run_and_both_input_copies(running: _Run) -> None:
    r = running
    if r.submit == test_tickets.URL:
        frozen = r.folder / "R05.inp"
    elif r.submit.startswith(MODELS + "/"):
        frozen = r.folder / "source.inp"
    else:
        frozen = r.folder.parent / r.read()["model_id"] / "input.inp"
    initial = _page(r, INITIAL)
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(r.process.child, "pid", 123)
        assert not r.read().get("can_read_live_log")
        assert r.http.get(_url(r)).status_code == 409
    for path in (r.folder / "run/started.json", r.process.input, frozen):
        original = path.read_bytes()
        try:
            path.write_bytes(b"!" + original[1:])
            assert r.http.get(_url(r)).status_code == 409, path.name
        finally:
            path.write_bytes(original)
        assert _page(r, INITIAL) == initial
    r.process.child.send_signal.assert_not_called()


@pytest.mark.parametrize("running", ["model", "r05"], indirect=True)
def test_reconnect_across_sealed_segments_preserves_bytes_and_archive(
    running: _Run,
) -> None:
    r = running
    log = r.process.input.parent / "ccx.log"
    first = INITIAL + "工况\r\n".encode() * 498 + ERROR
    second = ERROR * 19 + b"\n" * 481
    secret = b"Token=hidden\n"
    _append(log, first[len(INITIAL) :] + second[:4])
    seal = _page(r, first)["segment_info"]
    assert seal == {
        "number": 1,
        "first_line": 1,
        "last_line": 500,
        "offset": 0,
        "end_offset": len(first),
        "sha256": sha256(first).hexdigest(),
        "previous_sha256": None,
    }
    # 两次读取之间跨过完整中间段和未写完的敏感行。
    _append(log, second[4:] + secret[:-1])
    middle = _page(r, first + second)
    assert middle["segment_info"]["previous_sha256"] == seal["sha256"]
    assert middle["segment_info"]["sha256"] == sha256(second).hexdigest()
    assert middle["error_count"] == 20 and len(middle["error_notices"]) == 1
    _append(log, b"\n")
    raw = first + second + secret
    latest = _page(r, raw)
    assert latest["lines"][0]["line"] == 1001
    assert "hidden" not in str(latest)
    assert latest["segment_info"]["offset"] == len(first) + len(second)
    assert latest["segment_info"]["previous_sha256"] == sha256(second).hexdigest()
    assert _page(r, raw, "10")["segment_info"] == seal
    assert _page(r, raw, "11")["segment_info"] == middle["segment_info"]
    assert _page(r, raw) == latest
    assert r.finish(17)["status"] == "failed"
    assert (
        r.http.get(r.path + "/log/pages/latest").json()["segment_info"]
        == latest["segment_info"]
    )
    assert r.http.get(r.path + "/log/pages/1").json()["segment_info"] == seal
    assert log.read_bytes() == raw


@pytest.mark.parametrize("running", ["model"], indirect=True)
def test_truncation_then_recreating_identical_prefix_is_not_managed_rotation(
    running: _Run,
) -> None:
    r = running
    log = r.process.input.parent / "ccx.log"
    _page(r, INITIAL)
    log.write_bytes(b"")
    assert r.http.get(_url(r)).status_code == 409
    log.write_bytes(INITIAL + ERROR)
    assert r.http.get(_url(r)).status_code == 409
    assert not r.finish(17).get("log_sha256")
    assert r.http.get(r.path + "/log/pages/latest").status_code == 409


@pytest.mark.parametrize("damage", ["replace", "rewrite", "truncate"])
def test_untrusted_log_replacement_or_collected_prefix_is_rejected(
    running: _Run, damage: str
) -> None:
    r = running
    log = r.process.input.parent / "ccx.log"
    _page(r, INITIAL)
    if damage == "replace":
        try:
            log.rename(log.with_name("original.log"))
        except PermissionError:
            pytest.skip("本机禁止替换仍在写入的日志")
        log.write_bytes(INITIAL + ERROR)
    elif damage == "rewrite":
        log.write_bytes(b"!" + INITIAL[1:] + ERROR)
    else:
        log.write_bytes(b"short\n")
    response = r.http.get(_url(r))
    assert response.status_code == 409 and "repeated failure" not in response.text
    final = r.finish(17)
    assert final["status"] == "failed"
    assert not final.get("log_sha256") and "ccx.log" not in final["outputs_sha256"]
    assert r.http.get(r.path + "/log/pages/latest").status_code == 409
    r.process.child.send_signal.assert_not_called()


@pytest.mark.parametrize("running", ["model"], indirect=True)
def test_exit_during_snapshot_switches_to_archived_log_only(
    running: _Run, monkeypatch: pytest.MonkeyPatch
) -> None:
    r = running
    snapshot = job_live_log.LiveLog._snapshot

    def exiting(log: job_live_log.LiveLog) -> bytes:
        raw = snapshot(log)
        r.process.release.set()
        return raw

    monkeypatch.setattr(job_live_log.LiveLog, "_snapshot", exiting)
    response = r.http.get(_url(r))
    assert response.status_code == 409 and "synthetic solver log" not in response.text
    assert r.finish(17)["status"] == "failed"
    archived = r.http.get(r.path + "/log/pages/latest")
    assert (
        archived.status_code == 200
        and archived.json()["log_sha256"] == sha256(INITIAL).hexdigest()
    )
