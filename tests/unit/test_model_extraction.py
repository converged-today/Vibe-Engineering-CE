"""AC-043 / JOB-11。用合成进程、真实 INP 白名单和 DAT/FRD 读取器验证只重提取。"""

import json
import math
import sqlite3
import subprocess
import sys
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from hashlib import sha256
from pathlib import Path
from unittest.mock import Mock

import pytest
from pydantic import ValidationError
from test_models import TET
from vibe_engineering.solver import jobs, model_jobs, model_run, r05
from vibe_engineering.solver.model_input import Deck
from vibe_engineering.solver.model_jobs import ExtractRequest, ModelQueue, ModelTicket


def _sample(_: Path, folder: Path, deck: Deck, started: Callable[[int], None]) -> int:
    def vector(i: int, xyz: tuple[float, float, float]) -> str:
        return f" -1{i:10}" + "".join(f"{x:12.5E}" for x in xyz)

    run = folder / "run"
    run.mkdir()
    (run / "mod.inp").write_bytes(deck.normalized)
    started(42)
    (run / "ccx.log").write_bytes(
        b"CalculiX Version 2.24, Frequency analysis was selected. Job finished"
    )
    dat = ["E I G E N V A L U E   O U T P U T", "(CYCLES/TIME"]
    frd = ["1UVE personal solid Version 2.24", "    2C 4"]
    frd.extend(vector(i, xyz) for i, xyz in enumerate(deck.points, 1))
    frd += [" -3", "    3C 1", " -1 1 3", " -2 1 2 3 4", " -3"]
    for i, hz in enumerate([10, 20], 1):
        omega = math.tau * hz
        dat.append(f"{i} {omega**2} {omega} {hz} 0")
        frd += [
            f"    1PSTEP {i} 1 1",
            "0",
            "0",
            "0",
            "0",
            f"1PMODE {i}",
            f"100CL {100 + i}   {hz:12.5E}{4:12} 2 {i}MODAL 1",
            "-4 DISP 4 1",
            "0",
            "0",
            "0",
            "0",
        ]
        frd.extend(vector(n, (0.0, 0.0, 1.0 if n == 4 else 0.0)) for n in range(1, 5))
        frd.append(" -3")
    dat.append("P A R T I C I P A T I O N")
    frd.append(" 9999")
    (run / "mod.dat").write_bytes("\n".join(dat).encode())
    (run / "mod.frd").write_bytes("\n".join(frd).encode())
    return 0


def _request(ticket: ModelTicket) -> ExtractRequest:
    return ExtractRequest.model_validate(
        ticket.model_dump(include=set(ExtractRequest.model_fields))
    )


def _files(folder: Path) -> dict[Path, tuple[int, bytes]]:
    return {
        p: (p.stat().st_mtime_ns, p.read_bytes())
        for p in folder.rglob("*")
        if p.is_file()
    }


class _Trial:
    def __init__(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        self.queue = ModelQueue(tmp_path, tmp_path / "unused")
        self.model = self.queue.freeze("合成四面体.inp", TET)
        self.solve = Mock(side_effect=_sample)
        self.extract = Mock(side_effect=self._first)
        monkeypatch.setattr(
            "subprocess.Popen", Mock(side_effect=AssertionError("禁止外部进程"))
        )
        monkeypatch.setattr(r05, "check_solver", lambda _: None)
        monkeypatch.setattr(model_jobs, "solve", self.solve)
        monkeypatch.setattr(model_jobs, "extract", self.extract)
        monkeypatch.setattr(jobs._worker, "submit", lambda work, ticket: work(ticket))

    def _first(self, folder: Path, deck: Deck) -> model_run.Result:
        running = self.queue._records(folder.name)[0]
        assert running.status == "running" and running.exit_code == 0
        assert running.outputs_sha256 == model_run.output_digests(folder)
        raise model_run.ExtractionError("合成解析故障")

    def run(self, key: str = "request") -> ModelTicket:
        job = self.queue.submit(self.model.model_id, key)
        return self.queue.read(job.job_id)[0]


@pytest.fixture
def trial(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> _Trial:
    return _Trial(tmp_path, monkeypatch)


def test_concurrent_retry_reopens_original_without_solving(
    trial: _Trial, tmp_path: Path
) -> None:
    prior = trial.run()
    assert prior.status == "incomplete" and prior.can_reextract and prior.extraction_id
    assert prior.extractions[0].message == "合成解析故障"
    request = _request(prior)
    folder = trial.queue.root / prior.job_id
    original = _files(folder)
    trial.extract.side_effect = model_run.extract
    queue = ModelQueue(tmp_path, tmp_path / "unavailable")
    with ThreadPoolExecutor(max_workers=6) as pool:
        responses = list(
            pool.map(lambda _: queue.reextract(prior.job_id, request), range(6))
        )
    current = responses[0]
    assert all(x == current for x in responses)
    assert (
        current
        == queue.read(prior.job_id)[0]
        == trial.queue.submit(prior.model_id, prior.request_id)
    )
    assert current.status == "completed" and current.frequencies_hz == [10.0, 20.0]
    assert not current.can_reextract and len(current.extractions) == 2
    assert current.extractions[0] == prior.extractions[0]
    assert (
        current.extractions[1].previous_extraction_id
        == prior.extraction_id
        != current.extraction_id
    )
    assert (
        current.identity() == prior.identity()
        and current.finished_at == prior.finished_at
    )
    assert current.outputs_sha256 == prior.outputs_sha256 and original == _files(folder)
    with pytest.raises(ValueError):
        queue.reextract(current.job_id, _request(current))
    trial.solve.assert_called_once()
    assert trial.extract.call_count == 2


def test_attempt_ids_are_consumed_even_if_parser_fails(trial: _Trial) -> None:
    prior = trial.run()
    trial.extract.side_effect = ValueError("do not expose private values")
    again = trial.queue.reextract(prior.job_id, _request(prior))
    assert again.can_reextract and again.status == "incomplete"
    assert again.extraction_id != prior.extraction_id
    assert "private" not in again.message
    assert trial.queue.reextract(prior.job_id, _request(prior)) == again
    trial.extract.side_effect = model_run.extract
    done = trial.queue.reextract(prior.job_id, _request(again))
    assert (
        done.status == "completed"
        and len({x.extraction_id for x in done.extractions}) == 3
    )
    assert trial.queue.reextract(prior.job_id, _request(prior)) == done
    assert trial.extract.call_count == 3
    trial.solve.assert_called_once()


@pytest.mark.parametrize(
    "target",
    [
        "source.inp",
        "run/mod.inp",
        "run/started.json",
        "run/mod.dat",
        "run/mod.frd",
        "run/ccx.log",
        "source",
        "normalized",
    ],
)
def test_changed_input_run_output_or_frozen_model_blocks_extraction(
    trial: _Trial, target: str
) -> None:
    prior = trial.run()
    root = trial.queue.root
    if target in {"source", "normalized"}:
        with closing(sqlite3.connect(root / "models.sqlite3")) as db, db:
            db.execute(f"UPDATE models SET {target}=?", (b"damaged",))
    else:
        path = root / prior.job_id / target
        path.write_bytes(b"!" + path.read_bytes()[1:])
    assert not trial.queue.read(prior.job_id)[0].can_reextract
    with pytest.raises(ValueError):
        trial.queue.reextract(prior.job_id, _request(prior))
    assert trial.queue._records(prior.job_id)[0] == prior
    trial.extract.assert_called_once()
    trial.solve.assert_called_once()


def test_request_schema_ticket_and_attempt_mismatch(trial: _Trial) -> None:
    ticket = trial.run()
    request = _request(ticket)
    data = request.model_dump()
    for invalid in [
        dict(data, command="ignored"),
        dict(data, request_id="a b"),
        dict(data, extraction_id="wrong"),
    ]:
        with pytest.raises(ValidationError):
            ExtractRequest.model_validate(invalid)
    for field, value in data.items():
        with pytest.raises(ValidationError):
            ExtractRequest.model_validate({k: v for k, v in data.items() if k != field})
        wrong = value[:-1] + ("1" if value[-1] != "1" else "0")
        with pytest.raises(ValueError):
            trial.queue.reextract(
                ticket.job_id, ExtractRequest.model_validate({**data, field: wrong})
            )
    with pytest.raises(LookupError):
        trial.queue.reextract("job-" + "9" * 32, request)
    trial.extract.assert_called_once()
    trial.solve.assert_called_once()


@pytest.mark.parametrize("successful", [False, True])
def test_legacy_ticket_stays_readable_without_claiming_missing_evidence(
    trial: _Trial, successful: bool
) -> None:
    if successful:
        trial.extract.side_effect = model_run.extract
    ticket = trial.run()
    payload = json.loads(ticket.model_dump_json())
    for key in (
        "extraction_id",
        "can_reextract",
        "extractions",
        "report_plan_sha256",
        "report_targets",
        "canceled_targets",
    ):
        payload.pop(key, None)
    if not successful:
        payload["outputs_sha256"] = {}
    raw = json.dumps(payload, ensure_ascii=False, indent=2).encode()
    database = trial.queue.root / "models.sqlite3"
    with closing(sqlite3.connect(database)) as db, db:
        db.execute(
            "UPDATE tickets SET record=?,checksum=?", (raw, sha256(raw).digest())
        )
    old = trial.queue.read(ticket.job_id)[0]
    assert old.status == ticket.status and old.frequencies_hz == ticket.frequencies_hz
    assert not old.extractions and not old.can_reextract and old.extraction_id is None
    with pytest.raises(ValueError):
        trial.queue.reextract(ticket.job_id, _request(ticket))
    with closing(sqlite3.connect(database)) as db:
        assert db.execute("SELECT record FROM tickets").fetchone() == (raw,)
    trial.extract.assert_called_once()


def test_output_changed_during_retry_is_not_registered_as_a_result(
    trial: _Trial,
) -> None:
    prior = trial.run()

    def replace(folder: Path, deck: Deck) -> model_run.Result:
        result = model_run.extract(folder, deck)
        (folder / "run/mod.dat").write_bytes(b"changed")
        return result

    trial.extract.side_effect = replace
    current = trial.queue.reextract(prior.job_id, _request(prior))
    assert current.status == "incomplete" and not current.can_reextract
    assert (
        current.frequencies_hz == [] and current.outputs_sha256 == prior.outputs_sha256
    )
    trial.solve.assert_called_once()


@pytest.mark.parametrize("code", [0, 7])
def test_exit_without_all_outputs_does_not_authorize_retry(
    trial: _Trial, code: int
) -> None:
    def missing(
        solver: Path, folder: Path, deck: Deck, started: Callable[[int], None]
    ) -> int:
        _sample(solver, folder, deck, started)
        (folder / "run/mod.frd").write_bytes(b"")
        return code

    trial.solve.side_effect = missing
    ticket = trial.run()
    assert ticket.status == ("incomplete" if code == 0 else "failed")
    assert not ticket.can_reextract and not ticket.outputs_sha256
    assert bool(ticket.extraction_id) == (code == 0)
    if code == 0:
        with pytest.raises(ValueError):
            trial.queue.reextract(ticket.job_id, _request(ticket))
    trial.extract.assert_not_called()
    trial.solve.assert_called_once()


def test_real_reader_failure_records_stage_and_retains_evidence(trial: _Trial) -> None:
    def partial(
        solver: Path, folder: Path, deck: Deck, started: Callable[[int], None]
    ) -> int:
        _sample(solver, folder, deck, started)
        (folder / "run/mod.frd").write_bytes(b"incomplete synthetic field")
        return 0

    trial.solve.side_effect = partial
    trial.extract.side_effect = model_run.extract
    ticket = trial.run()
    assert ticket.can_reextract and "FRD" in ticket.extractions[0].message
    failed = trial.queue.reextract(ticket.job_id, _request(ticket))
    assert failed.extractions[0] == ticket.extractions[0]
    assert failed.can_reextract and failed.extraction_id != ticket.extraction_id
    assert failed.outputs_sha256 == ticket.outputs_sha256
    assert not failed.frequencies_hz and failed.max_displacement is None
    trial.solve.assert_called_once()


def test_durable_claim_detects_competing_writer(
    trial: _Trial, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    prior = trial.run()
    request = _request(prior)
    trial.extract.side_effect = model_run.extract
    other = ModelQueue(tmp_path, tmp_path / "unused")
    save = trial.queue._save

    def race(ticket: ModelTicket, previous: bytes) -> bytes:
        # 模拟第二个服务进程在首次完整性复核与 SQLite 条件更新之间完成登记。
        winner = other.reextract(prior.job_id, request)
        assert winner.status == "completed"
        return save(ticket, previous)

    monkeypatch.setattr(trial.queue, "_save", race)
    assert trial.queue.reextract(prior.job_id, request) == other.read(prior.job_id)[0]
    trial.solve.assert_called_once()
    assert trial.extract.call_count == 2


# 只在隔离子进程中中止结果读取器，跳过 Python 的清理逻辑。
_CRASH_READER = """
import os, sys
from pathlib import Path
from unittest.mock import patch
from vibe_engineering.solver import model_jobs

root = Path(sys.argv[1])
queue = model_jobs.ModelQueue(root, root / "unavailable")
request = model_jobs.ExtractRequest.model_validate_json(sys.stdin.buffer.read())
with patch.object(model_jobs, "solve", side_effect=AssertionError), \
     patch.object(model_jobs, "extract", side_effect=lambda *_: os._exit(73)):
    queue.reextract(sys.argv[2], request)
"""


def test_reader_process_exit_needs_separate_confirmation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with monkeypatch.context() as patch:
        trial = _Trial(tmp_path, patch)
        failed = trial.run()
    request = _request(failed)
    before = _files(trial.queue.root / failed.job_id)
    stopped = subprocess.run(
        [sys.executable, "-B", "-c", _CRASH_READER, str(tmp_path), failed.job_id],
        input=request.model_dump_json().encode(),
        capture_output=True,
        timeout=20,
        check=False,
    )
    assert stopped.returncode == 73, stopped.stderr
    queue = ModelQueue(tmp_path, tmp_path / "unavailable")
    monkeypatch.setattr(model_jobs, "solve", trial.solve)
    trial.extract.side_effect = model_run.extract
    monkeypatch.setattr(model_jobs, "extract", trial.extract)
    [waiting] = queue.read(failed.job_id)
    pending = waiting.pending_extraction
    assert pending and not waiting.can_reextract
    assert waiting.extractions == failed.extractions
    with pytest.raises(ValueError):
        queue.reextract(failed.job_id, request)
    recovery = ExtractRequest.model_validate(
        {**request.model_dump(), "interrupted_extraction_id": pending.extraction_id}
    )
    current = queue.reextract(failed.job_id, recovery)
    assert current == queue.reextract(failed.job_id, recovery)
    assert current.can_reextract and not current.pending_extraction
    assert current.extractions[-1].interrupted and not current.frequencies_hz
    assert current.extraction_id == pending.extraction_id
    assert current.extractions[-1].started_at == pending.started_at
    assert not list(queue.root.glob("extract-*.lock"))
    trial.extract.assert_called_once()
    done = queue.reextract(failed.job_id, _request(current))
    assert done.frequencies_hz == [10.0, 20.0] and done.run_id == failed.run_id
    assert done.extractions[:-1] == current.extractions
    assert len(done.extractions) == 3 and trial.extract.call_count == 2
    assert before == _files(queue.root / failed.job_id)
    trial.solve.assert_called_once()


@pytest.mark.parametrize("fault", ["missing", "empty", "altered", "source"])
def test_corrupt_evidence_cannot_release_pending_claim(
    trial: _Trial, fault: str
) -> None:
    prior = trial.run()
    trial.extract.side_effect = KeyboardInterrupt()
    with pytest.raises(KeyboardInterrupt):
        trial.queue.reextract(prior.job_id, _request(prior))
    [ticket] = trial.queue.read(prior.job_id)
    pending = ticket.pending_extraction
    assert pending
    root = trial.queue.root
    lock = root / (pending.extraction_id + ".lock")
    if fault == "missing":
        lock.unlink()
    elif fault == "empty":
        lock.write_bytes(b"")
    elif fault == "altered":
        contents = lock.read_bytes()
        lock.write_bytes(bytes([contents[0] ^ 1]) + contents[1:])
    else:
        (root / prior.job_id / "source.inp").write_bytes(b"changed")
    data = _request(prior).model_dump()
    with pytest.raises(ValidationError):
        ExtractRequest.model_validate(dict(data, interrupted_extraction_id=None))
    request = ExtractRequest.model_validate(
        dict(data, interrupted_extraction_id=pending.extraction_id)
    )
    with pytest.raises(ValueError):
        trial.queue.reextract(prior.job_id, request)
    assert trial.queue._records(prior.job_id)[0] == ticket
    assert trial.extract.call_count == 2
    trial.solve.assert_called_once()
