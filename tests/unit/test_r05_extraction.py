"""第 05、09 章 AC-043。合成两节点六阶数据，真实 DAT/FRD 读取，不运行外部程序。"""

from __future__ import annotations

import json
import math
import sqlite3
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from hashlib import sha256
from pathlib import Path
from unittest.mock import Mock

import pytest
import test_tickets
from fastapi.testclient import TestClient
from test_model_extraction import _files
from test_tickets import POST, URL
from vibe_engineering.api.app import create_app
from vibe_engineering.solver import jobs, r05
from vibe_engineering.solver.model_extraction import DeckExtractRequest

HEADER = "X-VE-Workspace"
config = test_tickets.config
FIELDS = {"ticket_id", "request_id", "run_id", "input_sha256", "extraction_id"}
HZ = [float(i) for i in range(1, 7)]
type Setup = tuple[Path, Path, Path]


def _sample(
    _: Path, folder: Path, expected: str, started: Callable[[int], None]
) -> int:
    run = folder / "run"
    run.mkdir()
    (run / "R05.inp").write_bytes(r05.read_input(folder / "R05.inp", expected))
    started(42)
    (run / "ccx.log").write_bytes(
        b"CalculiX Version 2.24, Frequency analysis was selected. Job finished"
    )
    dat = ["E I G E N V A L U E   O U T P U T", "(CYCLES/TIME"]
    frd = ["1UM0 R05 public fixture", " -3"]
    for i, hz in enumerate(HZ, 1):
        omega = math.tau * hz
        dat.append(f"{i} {omega**2} {omega} {hz} 0")
        frd.extend(
            [
                f"    1PSTEP {i} 1 1",
                "0",
                "0",
                "0",
                "0",
                f"1PMODE {i}",
                f"100CL {100 + i} {hz} 2 2 {i}MODAL 1",
                "-4 DISP 4 1",
                "0",
                "0",
                "0",
                "0",
                f" -1{1:10}{0:12.5E}{0:12.5E}{0:12.5E}",
                f" -1{2:10}{0:12.5E}{0:12.5E}{1:12.5E}",
                " -3",
            ]
        )
    dat.append("P A R T I C I P A T I O N")
    frd.append(" 9999")
    (run / "R05.dat").write_bytes("\n".join(dat).encode())
    (run / "R05.frd").write_bytes("\n".join(frd).encode())
    return 0


class _Trial:
    def __init__(self, setup: Setup, monkeypatch: pytest.MonkeyPatch):
        self.root, self.solver, self.deck = setup
        self.queue = jobs.Queue(*setup)
        self.parse = r05.extract
        self.solve = Mock(side_effect=_sample)
        self.extract = Mock(side_effect=self._first)
        monkeypatch.setattr(
            "subprocess.Popen", Mock(side_effect=AssertionError("禁止外部程序"))
        )
        monkeypatch.setattr(r05, "NODES", 2)
        monkeypatch.setattr(r05, "solve", self.solve)
        monkeypatch.setattr(r05, "extract", self.extract)
        monkeypatch.setattr(jobs._worker, "submit", lambda work, ticket: work(ticket))

    def _first(self, folder: Path, expected: str) -> None:
        running = self.queue._records(job_id=folder.name)[0]
        assert running.status == "running" and running.exit_code == 0
        assert running.input_sha256 == expected
        assert running.outputs_sha256 == {
            k: r05.digest(folder / "run" / k) for k in r05.OUTPUTS
        }
        raise ValueError("synthetic private path")

    def run(self) -> jobs.Ticket:
        item = self.queue.submit(POST["request_id"])
        return self.queue.read(job_id=item.job_id)[0]

    def client(self, deck: Path | None = None) -> TestClient:
        return TestClient(
            create_app(self.root, solver=self.solver, deck=deck or self.deck),
            base_url="http://localhost",
        )


@pytest.fixture
def trial(config: Setup, monkeypatch: pytest.MonkeyPatch) -> _Trial:
    return _Trial(config, monkeypatch)


def _body(ticket: jobs.Ticket) -> dict[str, str]:
    return ticket.model_dump(include=FIELDS)


def _request(ticket: jobs.Ticket) -> DeckExtractRequest:
    return DeckExtractRequest.model_validate(_body(ticket))


def test_concurrent_retry_preserves_run_and_original_request(trial: _Trial) -> None:
    prior = trial.run()
    assert prior.status == "incomplete" and prior.can_reextract and prior.extraction_id
    assert prior.frequencies_hz == [] and "private" not in prior.message
    folder = trial.queue.folder(prior)
    before = _files(folder)
    trial.extract.side_effect = trial.parse
    path = f"{URL}/{prior.job_id}"
    with trial.client() as http:
        http.headers[HEADER] = http.get(URL).headers[HEADER]
        http.headers["X-VE-Deck"] = prior.input_sha256
        assert http.post(URL, json=POST).json() == prior.model_dump(mode="json")
        trial.extract.assert_called_once()

        def retry(_: int) -> jobs.Ticket:
            response = http.post(path + "/extract", json=_body(prior))
            assert response.status_code == 200, response.text
            return jobs.Ticket.model_validate(response.json())

        with ThreadPoolExecutor(6) as pool:
            results = list(pool.map(retry, range(6)))
        current = results[0]
        assert all(t == current for t in results)
        assert current.status == "completed" and current.frequencies_hz == HZ
        assert (
            current.identity() == prior.identity()
            and current.finished_at == prior.finished_at
        )
        assert (
            not current.can_reextract and current.extraction_id != prior.extraction_id
        )
        assert current.extractions[:-1] == prior.extractions
        assert current.extractions[-1].previous_extraction_id == prior.extraction_id
        assert current.outputs_sha256 == prior.outputs_sha256 and before == _files(
            folder
        )
        assert (
            http.get(path).json()
            == http.post(URL, json=POST).json()
            == current.model_dump(mode="json")
        )
        assert http.post(path + "/extract", json=_body(current)).status_code == 409
    assert trial.queue.reextract(prior.job_id, _request(prior)) == current
    trial.solve.assert_called_once()
    assert trial.extract.call_count == 2


def test_retry_request_rejects_wrong_workspace_identity_or_shape(trial: _Trial) -> None:
    prior = trial.run()
    route = f"{URL}/{prior.job_id}/extract"
    data = _body(prior)
    with trial.client() as http:
        assert http.post(route, json=data).status_code == 422
        assert http.post(route, headers={HEADER: "wrong"}, json=data).status_code == 409
        http.headers[HEADER] = http.get(URL).headers[HEADER]
        assert (
            http.post(route, headers={"X-VE-Deck": "0" * 64}, json=data).status_code
            == 409
        )
        assert (
            http.post(URL + "/job-" + "0" * 32 + "/extract", json=data).status_code
            == 404
        )
        for key, value in data.items():
            wrong = value[:-1] + ("0" if value[-1] != "0" else "1")
            assert http.post(route, json=data | {key: wrong}).status_code == 409
            assert (
                http.post(
                    route, json={k: v for k, v in data.items() if k != key}
                ).status_code
                == 422
            )
        for extra in ("model_id", "command", "path"):
            assert http.post(route, json=data | {extra: "invalid"}).status_code == 422
        assert http.post(route, json=list(data.items())).status_code == 422
        assert http.post(route + "?force=1", json=data).status_code == 422
        duplicate = json.dumps(data)[:-1] + ',"request_id":"duplicate"}'
        assert (
            http.post(
                route, content=duplicate, headers={"Content-Type": "application/json"}
            ).status_code
            == 422
        )
    trial.extract.assert_called_once()
    trial.solve.assert_called_once()


def test_replay_after_output_change_does_not_return_stale_frequencies(
    trial: _Trial,
) -> None:
    prior = trial.run()
    trial.extract.side_effect = trial.parse
    done = trial.queue.reextract(prior.job_id, _request(prior))
    path = f"{URL}/{prior.job_id}"
    with trial.client() as http:
        http.headers[HEADER] = http.get(URL).headers[HEADER]
        http.headers["X-VE-Deck"] = prior.input_sha256
        assert http.post(
            path + "/extract", json=_body(prior)
        ).json() == done.model_dump(mode="json")
        (trial.queue.folder(done) / "run" / "R05.dat").write_bytes(b"replaced")
        assert http.post(path + "/extract", json=_body(prior)).status_code == 409
        replay = http.post(URL, json=POST)
        assert replay.status_code == 200
        current = jobs.Ticket.model_validate(replay.json())
        assert current.identity() == prior.identity()
        assert current.extractions == done.extractions
        assert current.status == "incomplete" and not current.can_reextract
        assert current.frequencies_hz == []
        assert http.get(URL).json() == {"jobs": [replay.json()]}
    trial.solve.assert_called_once()
    assert trial.extract.call_count == 2


@pytest.mark.parametrize(
    "name",
    ["R05.inp", "run/R05.inp", "run/started.json", *[f"run/{n}" for n in r05.OUTPUTS]],
)
def test_frozen_input_marker_and_outputs_rechecked_before_retry(
    trial: _Trial, name: str
) -> None:
    prior = trial.run()
    path = trial.queue.folder(prior) / name
    path.write_bytes(b"!" + path.read_bytes()[1:])
    with trial.client() as http:
        route = f"{URL}/{prior.job_id}"
        result = http.get(route)
        assert (
            not result.json()["can_reextract"] and result.json()["frequencies_hz"] == []
        )
        response = http.post(
            route + "/extract",
            json=_body(prior),
            headers={HEADER: result.headers[HEADER]},
        )
        assert response.status_code == 409
    assert trial.queue._records(job_id=prior.job_id)[0] == prior
    trial.solve.assert_called_once()
    trial.extract.assert_called_once()


def test_retry_requires_current_configured_deck_to_match(
    trial: _Trial, monkeypatch: pytest.MonkeyPatch
) -> None:
    prior = trial.run()
    changed = trial.deck.with_name("other.inp")
    changed.write_bytes(b"other supported synthetic deck")
    monkeypatch.setattr(r05, "INPUTS", r05.INPUTS | {r05.digest(changed)})
    with trial.client(changed) as http:
        http.headers[HEADER] = http.get(URL).headers[HEADER]
        assert (
            http.post(f"{URL}/{prior.job_id}/extract", json=_body(prior)).status_code
            == 409
        )
    other = jobs.Queue(trial.root, trial.solver, changed)
    with pytest.raises(ValueError):
        other.reextract(prior.job_id, _request(prior))
    trial.extract.assert_called_once()
    trial.solve.assert_called_once()


def test_repeated_failure_consumes_only_the_requested_attempt(trial: _Trial) -> None:
    first = trial.run()
    prior = _request(first)
    trial.extract.side_effect = ValueError("private values")
    second = trial.queue.reextract(first.job_id, prior)
    assert second.status == "incomplete" and second.can_reextract
    assert "private" not in second.message
    assert second.extraction_id != first.extraction_id
    assert trial.queue.reextract(first.job_id, prior) == second
    trial.extract.side_effect = trial.parse
    finished = trial.queue.reextract(first.job_id, _request(second))
    assert finished.status == "completed"
    assert len({item.extraction_id for item in finished.extractions}) == 3
    assert trial.queue.reextract(first.job_id, prior) == finished
    trial.solve.assert_called_once()
    assert trial.extract.call_count == 3


@pytest.mark.parametrize("complete", [True, False])
def test_legacy_receipt_does_not_gain_retry_permission(
    trial: _Trial, complete: bool
) -> None:
    if complete:
        trial.extract.side_effect = trial.parse
    prior = trial.run()
    legacy = prior.model_dump(exclude={"extraction_id", "extractions", "can_reextract"})
    if not complete:
        legacy["outputs_sha256"] = {}
    raw = json.dumps(legacy, ensure_ascii=False).encode()
    path = trial.queue.root / "tickets.sqlite3"
    with closing(sqlite3.connect(path)) as db, db:
        db.execute(
            "UPDATE tickets SET record=?,checksum=? WHERE job_id=?",
            (raw, sha256(raw).digest(), prior.job_id),
        )
    old = trial.queue.read(job_id=prior.job_id)[0]
    assert old.status == prior.status and old.frequencies_hz == prior.frequencies_hz
    assert old.extraction_id is None and not old.extractions and not old.can_reextract
    with pytest.raises(ValueError):
        trial.queue.reextract(prior.job_id, _request(prior))
    with closing(sqlite3.connect(path)) as db:
        assert db.execute(
            "SELECT record FROM tickets WHERE job_id=?", (prior.job_id,)
        ).fetchone() == (raw,)
    trial.solve.assert_called_once()
    trial.extract.assert_called_once()


def test_missing_output_does_not_gain_permission_when_file_returns(
    trial: _Trial,
) -> None:
    def missing(
        solver: Path, folder: Path, expected: str, started: Callable[[int], None]
    ) -> int:
        _sample(solver, folder, expected, started)
        (folder / "run/R05.frd").rename(folder / "missing.frd")
        return 0

    trial.solve.side_effect = missing
    ticket = trial.run()
    assert ticket.status == "incomplete" and not ticket.can_reextract
    folder = trial.queue.folder(ticket)
    (folder / "missing.frd").rename(folder / "run/R05.frd")
    command = _body(ticket)
    command["extraction_id"] = ticket.extraction_id or "extract-" + "0" * 32
    with trial.client() as http:
        http.headers[HEADER] = http.get(URL).headers[HEADER]
        assert (
            http.post(f"{URL}/{ticket.job_id}/extract", json=command).status_code == 409
        )
    trial.solve.assert_called_once()
    trial.extract.assert_not_called()


def test_change_during_retry_does_not_publish_unverified_values(trial: _Trial) -> None:
    failed = trial.run()

    def swap(folder: Path, expected: str) -> tuple[list[float], dict[str, str]]:
        result = trial.parse(folder, expected)
        (folder / "run/R05.frd").write_bytes(b"changed during extraction")
        return result

    trial.extract.side_effect = swap
    current = trial.queue.reextract(failed.job_id, _request(failed))
    assert current.status == "incomplete" and current.frequencies_hz == []
    assert not current.can_reextract and current.outputs_sha256 == failed.outputs_sha256
    trial.solve.assert_called_once()


@pytest.mark.parametrize("name", r05.OUTPUTS)
def test_stage_failure_uses_fixed_digests_and_does_not_expose_file_contents(
    trial: _Trial, name: str
) -> None:
    def malformed(
        solver: Path, folder: Path, expected: str, started: Callable[[int], None]
    ) -> int:
        _sample(solver, folder, expected, started)
        (folder / "run" / name).write_bytes(b"synthetic private data")
        return 0

    trial.solve.side_effect = malformed
    trial.extract.side_effect = trial.parse
    prior = trial.run()
    assert prior.can_reextract and prior.status == "incomplete"
    stage = {"ccx.log": "日志", "R05.dat": "DAT", "R05.frd": "FRD"}[name]
    assert stage in prior.message and "private" not in prior.message
    retried = trial.queue.reextract(prior.job_id, _request(prior))
    assert retried.outputs_sha256 == prior.outputs_sha256
    assert retried.extraction_id != prior.extraction_id
    assert retried.can_reextract and retried.frequencies_hz == []
    assert retried.message == prior.message
    trial.solve.assert_called_once()


def test_interrupted_attempt_is_not_dispatched_again(
    trial: _Trial, monkeypatch: pytest.MonkeyPatch
) -> None:
    prior = trial.run()
    trial.extract.side_effect = trial.parse
    save = trial.queue._save

    def interrupt(ticket: jobs.Ticket, previous: bytes) -> bytes:
        if ticket.extraction_id != prior.extraction_id:
            raise OSError("synthetic failure before registering results")
        return save(ticket, previous)

    monkeypatch.setattr(trial.queue, "_save", interrupt)
    with pytest.raises(OSError):
        trial.queue.reextract(prior.job_id, _request(prior))
    reopened = jobs.Queue(trial.root, trial.solver, trial.deck)
    [receipt] = reopened.read(job_id=prior.job_id)
    assert receipt.status == "incomplete" and not receipt.can_reextract
    assert receipt.extractions == prior.extractions and receipt.frequencies_hz == []
    with pytest.raises(ValueError):
        reopened.reextract(prior.job_id, _request(prior))
    assert trial.extract.call_count == 2
    trial.solve.assert_called_once()
    pending = receipt.pending_extraction
    assert pending
    body = {**_body(prior), "interrupted_extraction_id": pending.extraction_id}
    path = f"{URL}/{prior.job_id}/extract"
    with trial.client() as http:
        http.headers[HEADER] = http.get(URL).headers[HEADER]
        assert (
            http.post(path, json=body | {"run_id": "run-" + "0" * 32}).status_code
            == 409
        )
        response = http.post(path, json=body)
        assert response.status_code == 200, response.text
        current = jobs.Ticket.model_validate(response.json())
        assert current.pending_extraction is None and current.can_reextract
        assert (
            current.extraction_id == pending.extraction_id
            and current.extractions[-1].interrupted
        )
        assert http.post(path, json=body).json() == response.json()
        assert trial.extract.call_count == 2
        result = http.post(path, json=_body(current))
        assert result.status_code == 200 and result.json()["frequencies_hz"] == HZ
        assert result.json()["run_id"] == prior.run_id
        assert trial.extract.call_count == 3
        trial.solve.assert_called_once()
