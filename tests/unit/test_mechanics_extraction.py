"""第 05、09 章 AC-043。八类力学队列只读原运行重提取，不启动外部程序。"""

from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
from hashlib import sha256
from pathlib import Path
from threading import Barrier, Event
from unittest.mock import Mock

import pytest
import test_mechanics_jobs
from test_mechanics_api import _client
from test_mechanics_jobs import _Frozen, _Lab, _Results, _Synthetic
from test_model_extraction import _files
from vibe_engineering.solver import (
    jobs,
    mechanics_jobs,
    mesh_archive,
    model_extraction,
    r05,
)
from vibe_engineering.solver.mechanics_jobs import Kind, Ticket
from vibe_engineering.solver.mesh_archive import receipt as _receipt
from vibe_engineering.solver.model_input import Deck

lab = test_mechanics_jobs.lab
manual = test_mechanics_jobs.manual
HEADER = "X-VE-Workspace"
FIELDS = {
    "ticket_id",
    "request_id",
    "run_id",
    "input_sha256",
    "model_id",
    "mesh_id",
    "candidate_sha256",
    "extraction_id",
}


def _body(ticket: Ticket) -> dict[str, str]:
    return ticket.model_dump(include=FIELDS)


def _request(ticket: Ticket) -> model_extraction.MeshExtractRequest:
    return model_extraction.MeshExtractRequest.model_validate(_body(ticket))


class _Trial:
    def __init__(self, lab: _Lab, monkeypatch: pytest.MonkeyPatch):
        self.lab = lab
        self.fail = True
        self.swap = False
        self.parses: list[Ticket] = []
        parse = _Synthetic.extract

        def extract(
            adapter: _Synthetic, run: Path, model: _Frozen, deck: Deck
        ) -> _Results:
            [current] = lab.queue(adapter.kind)._records(run.parent.name)
            self.parses.append(current)
            assert current.exit_code == 0
            assert current.outputs_sha256 == {
                name: r05.digest(run / name) for name in adapter.OUTPUTS
            }
            if self.fail:
                raise ValueError("private file contents")
            value = parse(adapter, run, model, deck)
            if self.swap:
                (run / "mod.frd").write_bytes(b"changed during extraction")
            return value

        monkeypatch.setattr(
            "subprocess.Popen", Mock(side_effect=AssertionError("禁止外部程序"))
        )
        monkeypatch.setattr(jobs._worker, "submit", lambda work, ticket: work(ticket))
        monkeypatch.setattr(_Synthetic, "extract", extract)

    def run(self, kind: Kind = "statics") -> Ticket:
        queue = self.lab.queue(kind)
        item = queue.submit(self.lab.freeze(kind), "original")
        return queue.read(item.job_id)[0]


@pytest.fixture
def trial(lab: _Lab, monkeypatch: pytest.MonkeyPatch) -> _Trial:
    return _Trial(lab, monkeypatch)


@pytest.mark.parametrize("kind", mechanics_jobs.KINDS)
def test_retry_once_on_immutable_run_for_each_adapter(
    trial: _Trial, kind: Kind
) -> None:
    prior = trial.run(kind)
    assert prior.status == "incomplete" and prior.can_reextract and prior.extraction_id
    assert prior.results is None and "private" not in prior.message
    assert len(prior.extractions) == 1 and trial.parses[0].status == "running"
    queue = trial.lab.queue(kind)
    folder = queue.root / prior.job_id
    run = folder / "run"
    original = _files(run)
    frozen = _files(queue.root / prior.model_id)
    receipt = _receipt(folder).read_bytes()
    # 当前工程的文件可继续修改。重提取只使用该模型冻结时的归档。
    (trial.lab.folder / "mesh.inp").write_bytes(b"new project mesh")
    trial.fail = False
    path = f"/api/personal/{kind}/jobs/{prior.job_id}"
    with _client(trial.lab.root) as http:
        http.headers[HEADER] = http.get(path).headers[HEADER]
        assert queue.submit(prior.model_id, prior.request_id) == prior
        assert len(trial.parses) == 1
        response = http.post(path + "/extract", json=_body(prior))
        assert response.status_code == 200, response.text
        done = Ticket.model_validate(response.json())
        assert done.status == "completed" and not done.can_reextract
        assert done.results and done.results["max_displacement_mm"] == 0.05
        assert (
            done.identity() == prior.identity()
            and done.finished_at == prior.finished_at
        )
        assert done.outputs_sha256 == prior.outputs_sha256
        assert done.extractions[:-1] == prior.extractions
        assert done.extractions[-1].previous_extraction_id == prior.extraction_id
        assert done.extraction_id != prior.extraction_id
        assert http.get(path).json() == response.json()
        assert http.post(path + "/extract", json=_body(done)).status_code == 409
    assert queue.reextract(prior.job_id, _request(prior)) == done
    assert queue.submit(prior.model_id, prior.request_id) == done
    assert len(trial.parses) == 2 and not trial.parses[-1].can_reextract
    assert len(trial.lab.calls) == 1
    after = _files(run)
    _, marker = after.pop(run / "finished.sha256")
    assert marker == (folder / "ticket.bin").read_bytes()[:32]
    assert after == original and _files(queue.root / prior.model_id) == frozen
    assert _receipt(folder).read_bytes() == receipt
    if kind == "statics":
        field = queue.field(done.job_id)["field"]
        assert isinstance(field, dict) and field["sample"] == 1


def test_concurrent_failures_consume_one_attempt_and_only_latest_can_retry(
    trial: _Trial,
) -> None:
    first = trial.run()

    def retry(ticket: Ticket) -> Ticket:
        return trial.lab.queue(ticket.kind).reextract(ticket.job_id, _request(ticket))

    with ThreadPoolExecutor(6) as pool:
        failures = list(pool.map(retry, [first] * 6))
        second = failures[0]
        assert all(t == second for t in failures)
        assert second.status == "incomplete" and second.can_reextract
        assert second.results is None and second.extraction_id != first.extraction_id
        assert "private" not in second.message
        trial.fail = False
        assert retry(first) == second and len(trial.parses) == 2
        successes = list(pool.map(retry, [second] * 6))
    done = successes[0]
    assert all(t == done for t in successes) and done.status == "completed"
    assert len({item.extraction_id for item in done.extractions}) == 3
    assert retry(first) == retry(second) == done
    assert len(trial.parses) == 3 and len(trial.lab.calls) == 1


def test_retry_older_run_does_not_read_or_change_newer_recalculation(
    trial: _Trial,
) -> None:
    prior = trial.run()
    queue = trial.lab.queue(prior.kind)
    trial.fail = False
    new = queue.submit(prior.model_id, "recalculate")
    [latest] = queue.read(new.job_id)
    assert latest.status == "completed" and latest.previous_job_id == prior.job_id
    assert latest.input_sha256 == prior.input_sha256 and latest.run_id != prior.run_id
    before = _files(queue.root / new.job_id)
    with pytest.raises(ValueError):
        queue.reextract(new.job_id, _request(prior))
    restored = queue.reextract(prior.job_id, _request(prior))
    assert restored.status == "completed" and restored.identity() == prior.identity()
    for job, sample in ((restored, 1), (latest, 2)):
        field = queue.field(job.job_id)["field"]
        assert isinstance(field, dict) and field["sample"] == sample
    assert _files(queue.root / new.job_id) == before
    assert len(trial.parses) == 3 and len(trial.lab.calls) == 2


def test_api_rejects_unknown_job_invalid_shape_and_mismatched_identity(
    trial: _Trial,
) -> None:
    prior = trial.run()
    body = _body(prior)
    path = f"/api/personal/{prior.kind}/jobs/{prior.job_id}"
    route = path + "/extract"
    with _client(trial.lab.root) as http:
        assert http.post(route, json=body).status_code == 422
        assert (
            http.post(route, json=body, headers={HEADER: "0" * 64}).status_code == 409
        )
        http.headers[HEADER] = http.get(path).headers[HEADER]
        missing = route.replace(prior.job_id, "job-" + "0" * 32)
        assert http.post(missing, json=body).status_code == 404
        for malformed in (body | {"path": "bad"}, list(body.items()), [body]):
            assert http.post(route, json=malformed).status_code == 422
        duplicate = json.dumps(body)[:-1] + ',"request_id":"original"}'
        assert (
            http.post(
                route, content=duplicate, headers={"Content-Type": "application/json"}
            ).status_code
            == 422
        )
        for key, value in body.items():
            assert (
                http.post(
                    route, json={k: v for k, v in body.items() if k != key}
                ).status_code
                == 422
            )
            wrong = value[:-1] + ("1" if value[-1] == "0" else "0")
            assert http.post(route, json=body | {key: wrong}).status_code == 409, key
        assert http.get(path).json() == prior.model_dump(mode="json")
    assert len(trial.parses) == len(trial.lab.calls) == 1


@pytest.mark.parametrize(
    "name",
    [
        "input.step",
        "mesh.inp",
        "topology.json",
        "summary.json",
        "summary.sha256",
        "input.inp",
        "model.json",
        "run/started.json",
        "run/mod.inp",
        "run/finished.sha256",
        *[f"run/{name}" for name in _Synthetic.OUTPUTS],
    ],
)
def test_refuse_modified_archive_or_prior_completion_marker(
    trial: _Trial, name: str
) -> None:
    prior = trial.run()
    queue = trial.lab.queue(prior.kind)
    folder = queue.root / prior.job_id
    path = (folder if name.startswith("run/") else queue.root / prior.model_id) / name
    if path.name == "finished.sha256":
        assert not path.exists()
        path.write_bytes(b"x" * 32)
    else:
        path.write_bytes(b"!" + path.read_bytes()[1:])
    before = _files(queue.root)
    trial.fail = False
    [current] = queue.read(prior.job_id)
    assert not current.can_reextract and current.results is None
    with pytest.raises(ValueError):
        queue.reextract(prior.job_id, _request(prior))
    assert _files(queue.root) == before
    assert len(trial.parses) == len(trial.lab.calls) == 1


@pytest.mark.parametrize("fault", ["exit", "timeout", "mod.dat"])
def test_failed_run_or_missing_archive_never_becomes_retryable(
    trial: _Trial, fault: str
) -> None:
    trial.lab.fault = fault
    prior = trial.run()
    queue = trial.lab.queue(prior.kind)
    assert prior.status in {"failed", "incomplete"} and not prior.can_reextract
    if fault == "mod.dat":
        (queue.root / prior.job_id / "run" / "mod.dat").write_bytes(b"mod.dat")
    body = _body(prior)
    body["extraction_id"] = prior.extraction_id or "extract-" + "0" * 32
    request = model_extraction.MeshExtractRequest.model_validate(body)
    with pytest.raises(ValueError):
        queue.reextract(prior.job_id, request)
    assert not trial.parses and len(trial.lab.calls) == 1


def test_file_claim_serializes_independent_queues(
    trial: _Trial, monkeypatch: pytest.MonkeyPatch
) -> None:
    prior = trial.run()
    trial.fail = False
    barrier = Barrier(2, timeout=5)
    write = mesh_archive.write

    def simultaneous_claim(path: Path, data: bytes) -> None:
        if path.suffix == ".claim":
            barrier.wait()
        write(path, data)

    def attempt() -> Ticket | None:
        queue = trial.lab.queue(prior.kind)
        try:
            return queue.reextract(prior.job_id, _request(prior))
        except (model_extraction.TicketChanged, ValueError):
            return None

    # 模拟两个服务没有共享进程锁，同时尝试领取同一失败号。
    monkeypatch.setattr(model_extraction, "_retry_lock", nullcontext())
    monkeypatch.setattr(mesh_archive, "write", simultaneous_claim)
    with ThreadPoolExecutor(2) as pool:
        futures = [pool.submit(attempt) for _ in range(2)]
        results = [item.result() for item in futures]
    done = attempt()
    assert done is not None and done.status == "completed"
    assert done in results and all(item is None or item == done for item in results)
    assert len(trial.parses) == 2 and len(trial.lab.calls) == 1


@pytest.mark.parametrize("kind", ["gap", "clamp"])
def test_precision_reads_original_run_after_retry(
    manual: _Lab, monkeypatch: pytest.MonkeyPatch, kind: Kind
) -> None:
    trial = _Trial(manual, monkeypatch)
    prior = trial.run(kind)
    trial.fail = False
    queue = manual.queue(kind)
    done = queue.reextract(prior.job_id, _request(prior))
    report = queue.precision(done.job_id)
    assert report["job"] == done.model_dump(mode="json")
    assert done.run_id == prior.run_id and report["mesh_size_mm"] == 1.0
    assert len(manual.calls) == 1


def test_receipt_damage_during_parse_blocks_publication(
    trial: _Trial, monkeypatch: pytest.MonkeyPatch
) -> None:
    prior = trial.run()
    trial.fail = False
    queue = trial.lab.queue(prior.kind)
    folder = queue.root / prior.job_id
    parse = _Synthetic.extract

    def damage(adapter: _Synthetic, run: Path, model: _Frozen, deck: Deck) -> _Results:
        result = parse(adapter, run, model, deck)
        _receipt(folder).write_bytes(b"damaged")
        return result

    monkeypatch.setattr(_Synthetic, "extract", damage)
    with pytest.raises(mechanics_jobs.Conflict):
        queue.reextract(prior.job_id, _request(prior))
    assert not (folder / "run" / "finished.sha256").exists()
    assert (folder / "ticket.bin").read_bytes() == trial.parses[-1].record()
    assert len(trial.parses) == 2 and len(trial.lab.calls) == 1


def test_change_during_retry_cannot_publish_unverified_values(trial: _Trial) -> None:
    prior = trial.run()
    queue = trial.lab.queue(prior.kind)
    trial.fail = False
    trial.swap = True
    result = queue.reextract(prior.job_id, _request(prior))
    assert result.status == "incomplete" and result.results is None
    assert not result.can_reextract and result.outputs_sha256 == prior.outputs_sha256
    with pytest.raises(ValueError):
        queue.field(prior.job_id)
    assert len(trial.parses) == 2 and len(trial.lab.calls) == 1


def _interrupt(
    trial: _Trial, monkeypatch: pytest.MonkeyPatch, *, before_parse: bool = False
) -> Ticket:
    prior = trial.run()
    trial.fail = False
    queue = trial.lab.queue(prior.kind)
    advance = mechanics_jobs._advance

    def interrupt(folder: Path, previous: bytes, ticket: Ticket) -> bytes:
        if before_parse or ticket.extraction_id != prior.extraction_id:
            raise OSError("synthetic write failure")
        return advance(folder, previous, ticket)

    with monkeypatch.context() as patch:
        patch.setattr(mechanics_jobs, "_advance", interrupt)
        with pytest.raises(OSError):
            queue.reextract(prior.job_id, _request(prior))
    reopened = trial.lab.queue(prior.kind)
    [current] = reopened.read(prior.job_id)
    assert not current.can_reextract and current.results is None
    assert current.extractions == prior.extractions
    assert current.extraction_id == prior.extraction_id
    assert (current.pending_extraction is None) == before_parse
    with pytest.raises((OSError, ValueError)):
        reopened.reextract(prior.job_id, _request(prior))
    assert len(trial.parses) == (1 if before_parse else 2)
    assert len(trial.lab.calls) == 1
    return current


def test_claim_without_persisted_attempt_cannot_be_recovered(
    trial: _Trial, monkeypatch: pytest.MonkeyPatch
) -> None:
    current = _interrupt(trial, monkeypatch, before_parse=True)
    request = model_extraction.MeshExtractRequest.model_validate(
        _body(current) | {"interrupted_extraction_id": "extract-" + "0" * 32}
    )
    queue = trial.lab.queue(current.kind)
    with pytest.raises(ValueError):
        queue.reextract(current.job_id, request)
    assert queue.read(current.job_id) == [current]
    assert len(trial.parses) == len(trial.lab.calls) == 1


def test_reconcile_only_records_the_interrupted_attempt_until_next_confirmation(
    trial: _Trial, monkeypatch: pytest.MonkeyPatch
) -> None:
    prior = _interrupt(trial, monkeypatch)
    pending = prior.pending_extraction
    assert (
        pending and pending.extraction_id != prior.extraction_id and pending.started_at
    )
    queue = trial.lab.queue(prior.kind)
    run = queue.root / prior.job_id / "run"
    before = _files(run)
    path = f"/api/personal/{prior.kind}/jobs/{prior.job_id}"
    route = path + "/extract"
    body = _body(prior) | {"interrupted_extraction_id": pending.extraction_id}
    with _client(trial.lab.root) as http:
        response = http.get(path)
        assert Ticket.model_validate(response.json()) == prior
        http.headers[HEADER] = response.headers[HEADER]
        wrong = body | {"interrupted_extraction_id": "extract-" + "0" * 32}
        assert http.post(route, json=wrong).status_code == 409
        assert http.post(route, json=body | {"request_id": "other"}).status_code == 409

        def reconcile(_: int) -> Ticket | None:
            result = http.post(route, json=body)
            if result.status_code == 409:
                return None
            assert result.status_code == 200, result.text
            return Ticket.model_validate(result.json())

        with ThreadPoolExecutor(4) as pool:
            replies = list(pool.map(reconcile, range(4)))
        current = reconcile(0)
        assert current is not None and current in replies
        assert all(reply is None or reply == current for reply in replies)
        assert current.pending_extraction is None and current.can_reextract
        assert current.status == "incomplete" and current.results is None
        assert current.extractions[:-1] == prior.extractions
        attempt = current.extractions[-1]
        assert attempt.interrupted and attempt.status == "incomplete"
        assert attempt.started_at == pending.started_at
        assert attempt.previous_extraction_id == prior.extraction_id
        assert current.extraction_id == attempt.extraction_id == pending.extraction_id
        assert (
            current.identity() == prior.identity()
            and current.finished_at == prior.finished_at
        )
        assert queue.read(current.job_id) == [current]
        assert queue.submit(prior.model_id, prior.request_id) == current
        assert http.post(route, json=wrong).status_code == 409
        assert _files(run) == before and len(trial.parses) == 2
        done = queue.reextract(current.job_id, _request(current))
        assert done.status == "completed" and not done.extractions[-1].interrupted
        assert done.extractions[:-1] == current.extractions
        assert done.extractions[-1].previous_extraction_id == pending.extraction_id
        assert reconcile(0) == done
    assert len(trial.parses) == 3 and len(trial.lab.calls) == 1


@pytest.mark.parametrize(
    "target",
    [
        "claim",
        "lock",
        "missing_lock",
        "run/mod.frd",
        "run/started.json",
        "run/finished.sha256",
    ],
)
def test_reconciliation_checks_original_run_and_claim(
    trial: _Trial, monkeypatch: pytest.MonkeyPatch, target: str
) -> None:
    prior = _interrupt(trial, monkeypatch)
    assert prior.pending_extraction
    queue = trial.lab.queue(prior.kind)
    folder = queue.root / prior.job_id
    if target == "claim":
        target = f"{prior.extraction_id}.claim"
        assert (folder / target).is_file()
    if target in {"lock", "missing_lock"}:
        lock = queue.root / f"{prior.pending_extraction.extraction_id}.lock"
        if target == "lock":
            lock.write_bytes(b"x" * lock.stat().st_size)
        else:
            lock.unlink()
    else:
        (folder / target).write_bytes(b"x" * 32)
    before = _files(queue.root)
    body = _body(prior) | {
        "interrupted_extraction_id": prior.pending_extraction.extraction_id
    }
    with pytest.raises(ValueError):
        queue.reextract(
            prior.job_id, model_extraction.MeshExtractRequest.model_validate(body)
        )
    assert _files(queue.root) == before
    assert len(trial.parses) == 2 and len(trial.lab.calls) == 1


def test_active_parser_cannot_be_reported_as_interrupted(
    trial: _Trial, monkeypatch: pytest.MonkeyPatch
) -> None:
    prior = trial.run()
    queue = trial.lab.queue(prior.kind)
    trial.fail = False
    started = Event()
    resume = Event()
    parse = _Synthetic.extract

    def wait(adapter: _Synthetic, run: Path, model: _Frozen, deck: Deck) -> _Results:
        started.set()
        assert resume.wait(8)
        return parse(adapter, run, model, deck)

    monkeypatch.setattr(_Synthetic, "extract", wait)
    path = f"/api/personal/{prior.kind}/jobs/{prior.job_id}"
    with _client(trial.lab.root) as http, ThreadPoolExecutor(2) as pool:
        http.headers[HEADER] = http.get(path).headers[HEADER]
        run = pool.submit(queue.reextract, prior.job_id, _request(prior))
        try:
            assert started.wait(4)
            [current] = trial.lab.queue(prior.kind).read(prior.job_id)
            assert current.pending_extraction
            body = _body(prior) | {
                "interrupted_extraction_id": current.pending_extraction.extraction_id
            }
            response = pool.submit(http.post, path + "/extract", json=body)
            assert response.result(timeout=4).status_code == 409
        finally:
            resume.set()
        done = run.result(timeout=4)
    assert done.status == "completed" and done.pending_extraction is None
    assert done.extractions[:-1] == prior.extractions
    assert done.extraction_id == current.pending_extraction.extraction_id
    assert not done.extractions[-1].interrupted
    assert len(trial.parses) == 2 and len(trial.lab.calls) == 1


def test_completed_replay_after_damage_cannot_expose_results(trial: _Trial) -> None:
    prior = trial.run()
    queue = trial.lab.queue(prior.kind)
    trial.fail = False
    done = queue.reextract(prior.job_id, _request(prior))
    assert done.results and done.status == "completed"
    (queue.root / prior.job_id / "run" / "mod.frd").unlink()
    with _client(trial.lab.root) as http:
        path = f"/api/personal/{prior.kind}/jobs/{prior.job_id}"
        current = http.get(path)
        assert current.json()["results"] is None
        assert not current.json()["can_reextract"]
        http.headers[HEADER] = current.headers[HEADER]
        assert http.post(path + "/extract", json=_body(prior)).status_code == 409
    assert queue.submit(prior.model_id, prior.request_id).results is None
    with pytest.raises(ValueError):
        queue.field(prior.job_id)
    assert len(trial.parses) == 2 and len(trial.lab.calls) == 1


@pytest.mark.parametrize("complete", [True, False])
def test_legacy_marker_binds_exact_old_record_without_granting_retry(
    trial: _Trial, complete: bool
) -> None:
    trial.fail = not complete
    prior = trial.run()
    queue = trial.lab.queue(prior.kind)
    folder = queue.root / prior.job_id
    record = folder / "ticket.bin"
    marker = folder / "run" / "finished.sha256"
    for path in (record, _receipt(folder)):
        ticket = Ticket.model_validate_json(path.read_bytes()[32:])
        raw = ticket.model_dump_json(
            exclude={
                "can_reextract",
                "extractions",
                "extraction_id",
                "pending_extraction",
            }
        ).encode()
        path.write_bytes(sha256(raw).digest() + raw)
    if complete:
        marker.write_bytes(record.read_bytes()[:32])
    before = _files(queue.root)
    [old] = queue.read(prior.job_id)
    assert old.status == prior.status and old.results == prior.results
    assert old.extraction_id is None and not old.extractions and not old.can_reextract
    assert queue.submit(prior.model_id, prior.request_id) == old
    with pytest.raises(ValueError):
        queue.reextract(prior.job_id, _request(prior))
    assert _files(queue.root) == before
    if complete:
        assert old.status == "completed" and old.results
        marker.write_bytes(b"x" * 32)
        [damaged] = queue.read(prior.job_id)
        assert damaged.status == "incomplete" and damaged.results is None
    assert len(trial.parses) == len(trial.lab.calls) == 1
