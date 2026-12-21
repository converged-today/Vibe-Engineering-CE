"""第 05、09 章 AC-042。四类真实队列与 HTTP 日志分页，合成进程和独立工作区。"""

from collections.abc import Callable
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from unittest.mock import Mock

import pytest
import test_contact_extraction as contact
import test_mechanics_extraction as mechanics
import test_model_extraction as model
import test_r05_extraction as deck
from fastapi.testclient import TestClient
from test_mechanics_api import _client
from test_model_extraction import _files
from test_tickets import URL as R05_URL
from vibe_engineering.api.app import create_app
from vibe_engineering.solver import (
    contact_jobs,
    contact_results,
    jobs,
    mechanics_jobs,
    model_jobs,
    model_run,
)

config = deck.config
lab = mechanics.lab
type Ticket = (
    jobs.Ticket | model_jobs.ModelTicket | contact_jobs.Ticket | mechanics_jobs.Ticket
)


@dataclass
class _Case:
    url: str
    root: Path
    submit: Callable[[], Ticket]
    client: Callable[[], TestClient]
    solve: Mock


@pytest.fixture(params=["r05", "model", "contact", "statics"])
def case(
    request: pytest.FixtureRequest, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> _Case:
    if request.param == "r05":
        r = deck._Trial(request.getfixturevalue("config"), monkeypatch)
        r.extract.side_effect = r.parse
        return _Case(R05_URL, r.queue.root, r.run, r.client, r.solve)
    if request.param == "model":
        m = model._Trial(tmp_path, monkeypatch)
        m.extract.side_effect = model_run.extract

        def client() -> TestClient:
            return TestClient(
                create_app(tmp_path, solver=m.queue.solver), base_url="http://localhost"
            )

        return _Case("/api/personal/model-jobs", m.queue.root, m.run, client, m.solve)
    if request.param == "contact":
        c = contact._Trial(tmp_path, monkeypatch)
        c.extract.side_effect = contact_results.extract
        return _Case(contact.URL, c.queue.root, c.run, c.client, c.solve)
    s = mechanics._Trial(request.getfixturevalue("lab"), monkeypatch)
    s.fail = False
    solve = Mock(side_effect=s.lab.solve)
    monkeypatch.setattr(model_run, "solve", solve)
    return _Case(
        "/api/personal/statics/jobs",
        s.lab.queue("statics").root,
        s.run,
        lambda: _client(s.lab.root),
        solve,
    )


ERROR = "*ERROR: synthetic failure"
WARNING = "*WARNING: synthetic warning"
FAILED_LOG = "\r\n".join(
    [f"step {i}" for i in range(1, 50)] + [WARNING, ERROR] + ["step"] * 50 + [ERROR]
).encode()


def _check_pages(http: TestClient, url: str) -> None:
    page = http.get(url + "latest").json()
    assert page == http.get(url + "3").json()
    assert page["page"] == page["pages"] == 3 and page["total_lines"] == 102
    assert page["warning_count"] == 1 and page["error_count"] == 2
    assert page["first_error"] == {
        "line": 51,
        "offset": FAILED_LOG.index(ERROR.encode()),
        "text": ERROR,
        "count": 2,
        "page": 2,
    }
    first, second = (http.get(url + str(n)).json() for n in (1, 2))
    assert first["lines"][0] == {
        "line": 1,
        "offset": 0,
        "level": "info",
        "text": "step 1",
    }
    assert first["lines"][-1]["level"] == "warning"
    assert second["lines"][0]["level"] == page["lines"][-1]["level"] == "error"
    assert [
        row["line"] for part in (first, second, page) for row in part["lines"]
    ] == list(range(1, 103))
    assert http.get(url + "4").status_code == 404
    for invalid in ("0", "-1", "bad", "1?offset=9"):
        assert http.get(url + invalid).status_code == 422


@pytest.mark.parametrize("status", ["completed", "failed", "incomplete"])
def test_only_verified_terminal_run_has_read_only_log_pages(
    case: _Case, status: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    sample = case.solve.side_effect
    stem = "R05" if case.url == R05_URL else "mod"

    def solve(solver: Path, folder: Path, *args: object) -> int:
        assert sample(solver, folder, *args) == 0
        assert http.get(detail).json()["status"] == "running"
        assert http.get(latest).status_code == 409
        run = folder / "run"
        if status == "failed":
            (run / "ccx.log").write_bytes(FAILED_LOG)
            return 17
        if status == "incomplete":
            (run / f"{stem}.frd").unlink()
        return 0

    case.solve.side_effect = solve
    worker = Mock()
    monkeypatch.setattr(jobs._worker, "submit", worker)
    queued = case.submit()
    detail = f"{case.url}/{queued.job_id}"
    pages = detail + "/log/pages/"
    latest = pages + "latest"
    execute, ticket = worker.call_args.args
    with case.client() as http:
        try:
            assert queued.status == "queued" and http.get(latest).status_code == 409
        finally:
            execute(ticket)
        current = http.get(detail).json()
        assert current["status"] == status
        assert current["exit_code"] == (17 if status == "failed" else 0)
        folder = case.root / queued.job_id
        run = folder / "run"
        log = run / "ccx.log"
        digest = sha256(log.read_bytes()).hexdigest()
        assert digest == (
            current["outputs_sha256"].get("ccx.log") or current["log_sha256"]
        )
        before = _files(folder)
        response = http.get(latest)
        assert response.status_code == 200, response.text
        data = response.json()
        for key in ("job_id", "ticket_id", "request_id", "run_id", "input_sha256"):
            assert data[key] == current[key]
        assert data["log_sha256"] == digest and data["source"] == "ccx.log"
        assert data["parser_version"] == 1
        if status == "failed":
            _check_pages(http, pages)
        else:
            assert data["first_error"] is None and data["error_count"] == 0
            assert data == http.get(pages + "1").json()
        missing = latest.replace(queued.job_id, "job-" + "0" * 32)
        assert http.get(missing).status_code == 404
        assert _files(folder) == before
    # 重建服务后，即使原场文件丢失，仍可以独立查阅当次日志。
    (run / f"{stem}.frd").unlink(missing_ok=True)
    with case.client() as reopened:
        assert reopened.get(latest).json() == data
        if case.url == R05_URL:
            frozen = folder / "R05.inp"
        elif case.url.endswith("model-jobs"):
            frozen = folder / "source.inp"
        else:
            frozen = case.root / current["model_id"] / "input.inp"
        for path in (run / "started.json", run / f"{stem}.inp", frozen, log):
            original = path.read_bytes()
            path.write_bytes(b"!" + original[1:])
            assert reopened.get(latest).status_code == 409, path.name
            path.write_bytes(original)
            assert reopened.get(latest).json() == data
        log.unlink()
        assert reopened.get(latest).status_code == 409
    worker.assert_called_once()
    case.solve.assert_called_once()


def test_late_log_cannot_supply_missing_exit_digest(case: _Case) -> None:
    sample = case.solve.side_effect

    def no_log(solver: Path, folder: Path, *args: object) -> int:
        assert sample(solver, folder, *args) == 0
        (folder / "run" / "ccx.log").unlink()
        return 17

    case.solve.side_effect = no_log
    ticket = case.submit()
    assert ticket.status == "failed" and "ccx.log" not in ticket.outputs_sha256
    assert not ticket.model_dump().get("log_sha256")
    (case.root / ticket.job_id / "run" / "ccx.log").write_bytes(FAILED_LOG)
    with case.client() as http:
        response = http.get(f"{case.url}/{ticket.job_id}/log/pages/latest")
        assert response.status_code == 409 and ERROR not in response.text
    case.solve.assert_called_once()
