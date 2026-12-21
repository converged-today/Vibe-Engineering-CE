"""第 05、09 章 AC-043。双块合成输出经真实读取器核对，不运行外部程序。"""

import json
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from pathlib import Path
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient
from test_contact import API, MID, _boxes, _params
from test_model_extraction import _files
from vibe_engineering.api import step_mesh
from vibe_engineering.api.app import create_app
from vibe_engineering.solver import (
    contact_geometry,
    contact_jobs,
    contact_results,
    jobs,
    model_run,
    r05,
)
from vibe_engineering.solver.contact import Conditions, Frozen
from vibe_engineering.solver.contact_geometry import Stack
from vibe_engineering.solver.contact_jobs import ContactQueue, Ticket
from vibe_engineering.solver.contact_results import OUTPUTS, Results
from vibe_engineering.solver.model_extraction import MeshExtractRequest
from vibe_engineering.solver.model_input import Deck

HEADER = "X-VE-Workspace"
URL = API + "/jobs"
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


def _request(ticket: Ticket) -> MeshExtractRequest:
    return MeshExtractRequest.model_validate(ticket.model_dump(include=FIELDS))


def _sample(run: Path, deck: Deck, stack: Stack, model: Frozen) -> None:
    def vector(i: int, xyz: tuple[float, float, float]) -> str:
        return f" -1{i:10}" + "".join(f"{x:12.5E}" for x in xyz)

    # 每个从面三角形给出一个积分点。底面四个节点合计承担 1000 N。
    sides = stack.regions[model.slave_face].triangles
    n = len(deck.points)
    dz = {i: -z * 0.00005 for i, (_, _, z) in enumerate(deck.points, 1)}
    frd = ["1UVE personal solid Version 2.24", f"    2C {n}"]
    frd.extend(vector(i, p) for i, p in enumerate(deck.points, 1))
    frd.extend([" -3", f"    3C {len(deck.cells)}"])
    for i, (_, cell) in enumerate(deck.cells, 1):
        frd.extend([f" -1 {i} 3", " -2 " + " ".join(map(str, cell))])
    frd.extend(
        [
            " -3",
            "    1PSTEP 1 1 1",
            f"100CL 101   {1:12.5E}{n:12} 0 1 1",
            "-4 DISP 4 1",
            "0",
            "0",
            "0",
            "0",
        ]
    )
    frd.extend(vector(i, (0.0, 0.0, z)) for i, z in dz.items())
    frd.extend([" -3", " 9999"])
    dat = ["displacements (vx,vy,vz) for set ALL and time 1"]
    dat.extend(f"{i} 0 0 {z}" for i, z in dz.items())
    dat.append("forces (fx,fy,fz) for set ALL and time 1")
    dat.extend(f"{i} 0 0 {250 if (i, 3) in deck.fixed else 0}" for i in dz)
    dat.append(
        "contact stress (slave element+face,press,tang1,tang2) for all contact elements and time 1"
    )
    dat.extend(f"{e} {s} 10 0 0" for e, s in sides)
    dat.append(
        "relative contact displacement (slave element+face,normal,tang1,tang2) for all contact elements and time 1"
    )
    dat.extend(f"{e} {s} {-10 / model.penalty_n_mm3} 0 0" for e, s in sides)
    dat.extend(
        [
            "statistics for slave set SLAB, master set BASE and time 1",
            "0 0 1000 0 0 0",
            "5 5 10 0 0 -1",
            "0 0 0",
            "normal force (+ = tension)",
            "100 -1000 0",
        ]
    )
    (run / "mod.dat").write_bytes("\n".join(dat).encode())
    (run / "mod.frd").write_bytes("\n".join(frd).encode())
    (run / "mod.sta").write_bytes(b"\n\n1 1 1 1 1 1 1")
    (run / "mod.cvg").write_bytes(f"\n\n\n\n1 1 1 1 {len(sides)} 0 0 0 0".encode())
    (run / "ccx.log").write_bytes(
        b"CalculiX Version 2.24, Static analysis was selected\n"
        b"Newton-Raphson iterative procedure is active\nconvergence\nJob finished"
    )


class _Trial:
    def __init__(self, root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        self.root = root
        self.queue = ContactQueue(root, root / "unused")
        mesh, topology = _boxes()
        raw = json.dumps(topology).encode()
        self.stack = contact_geometry.inspect(MID, mesh, raw)
        self.solve = Mock(side_effect=self._solve)
        self.extract = Mock(side_effect=self._first)
        monkeypatch.setattr(
            "subprocess.Popen", Mock(side_effect=AssertionError("禁止外部程序"))
        )
        monkeypatch.setattr(r05, "check_solver", lambda _: None)
        monkeypatch.setattr(step_mesh, "check_gmsh", lambda _: None)
        monkeypatch.setattr(
            contact_jobs, "read_stack", lambda *_: (self.stack, mesh, raw)
        )
        monkeypatch.setattr(model_run, "solve", self.solve)
        monkeypatch.setattr(contact_jobs, "extract", self.extract)
        monkeypatch.setattr(jobs._worker, "submit", lambda work, ticket: work(ticket))
        self.model = self.queue.freeze(
            Conditions.model_validate(_params(self.stack.candidate.model_dump()))
        )

    def _solve(
        self, _: Path, folder: Path, deck: Deck, started: Callable[[int], None]
    ) -> int:
        run = folder / "run"
        run.mkdir()
        (run / "mod.inp").write_bytes(deck.normalized)
        started(42)
        _sample(run, deck, self.stack, self.model)
        return 0

    def _first(self, run: Path, model: Frozen, stack: Stack, deck: Deck) -> None:
        running = self.queue._records(run.parent.name)[0]
        assert running.status == "running" and running.exit_code == 0
        assert running.outputs_sha256 == {n: r05.digest(run / n) for n in OUTPUTS}
        assert running.identity() == (run / "started.json").read_bytes()
        raise ValueError("synthetic private path")

    def run(self) -> Ticket:
        ticket = self.queue.submit(self.model.model_id, "contact-1")
        return self.queue.read(ticket.job_id)[0]

    def client(self) -> TestClient:
        app = create_app(self.root, solver=self.queue.solver, gmsh=self.root / "gmsh")
        return TestClient(app, base_url="http://localhost")


@pytest.fixture
def trial(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> _Trial:
    return _Trial(tmp_path, monkeypatch)


def test_concurrent_retry_reads_original_contact_run_once(trial: _Trial) -> None:
    prior = trial.run()
    assert prior.status == "incomplete" and prior.can_reextract and prior.extraction_id
    assert (
        prior.extractions[0].message == prior.message and "private" not in prior.message
    )
    request = _request(prior)
    root = trial.queue.root
    run, frozen = root / prior.job_id / "run", root / prior.model_id
    before = _files(run) | _files(frozen)
    trial.extract.side_effect = contact_results.extract
    path = f"{URL}/{prior.job_id}"
    with trial.client() as http:
        http.headers[HEADER] = http.get(URL).headers[HEADER]

        def retry(_: int) -> Ticket:
            response = http.post(path + "/extract", json=request.model_dump())
            assert response.status_code == 200, response.text
            return Ticket.model_validate(response.json())

        with ThreadPoolExecutor(max_workers=6) as pool:
            results = list(pool.map(retry, range(6)))
        current = results[0]
        assert all(t == current for t in results)
        assert http.get(path).json() == current.model_dump(mode="json")
        assert (
            http.post(
                path + "/extract", json=_request(current).model_dump()
            ).status_code
            == 409
        )
    assert current.status == "completed" and not current.can_reextract
    assert current.contact_force_n == current.reaction_z_n == 1000
    assert current.contact_area_mm2 == 100 and current.max_displacement_mm == 0.001
    assert current.extractions[:-1] == prior.extractions
    assert (
        current.extractions[-1].previous_extraction_id
        == prior.extraction_id
        != current.extraction_id
    )
    assert (
        current.identity() == prior.identity()
        and current.finished_at == prior.finished_at
    )
    assert current.outputs_sha256 == prior.outputs_sha256
    assert before == _files(run) | _files(frozen)
    assert trial.queue.reextract(prior.job_id, request) == current
    assert trial.queue.submit(prior.model_id, prior.request_id) == current
    trial.solve.assert_called_once()
    assert trial.extract.call_count == 2


def test_retry_rejects_wrong_workspace_identity_and_untrusted_fields(
    trial: _Trial,
) -> None:
    prior = trial.run()
    path = f"{URL}/{prior.job_id}/extract"
    data = prior.model_dump(include=FIELDS)
    with trial.client() as http:
        assert http.post(path, json=data).status_code == 422
        assert http.post(path, headers={HEADER: "wrong"}, json=data).status_code == 409
        http.headers[HEADER] = http.get(URL).headers[HEADER]
        assert (
            http.post(URL + "/job-" + "0" * 32 + "/extract", json=data).status_code
            == 404
        )
        for key, value in data.items():
            wrong = value[:-1] + ("0" if value[-1] != "0" else "1")
            assert http.post(path, json=data | {key: wrong}).status_code == 409
            assert (
                http.post(
                    path, json={k: v for k, v in data.items() if k != key}
                ).status_code
                == 422
            )
        for extra in ("path", "command", "confirmed", "mesh_sha256"):
            assert http.post(path, json=data | {extra: "invalid"}).status_code == 422
        assert http.post(path + "?force=1", json=data).status_code == 422
        duplicate = json.dumps(data)[:-1] + ',"mesh_id":"duplicate"}'
        assert (
            http.post(
                path, content=duplicate, headers={"Content-Type": "application/json"}
            ).status_code
            == 422
        )
    assert trial.queue.read(prior.job_id) == [prior]
    trial.extract.assert_called_once()
    trial.solve.assert_called_once()


def test_failed_retry_consumes_only_that_attempt_id(trial: _Trial) -> None:
    prior = trial.run()
    trial.extract.side_effect = ValueError("synthetic private path")
    again = trial.queue.reextract(prior.job_id, _request(prior))
    assert again.can_reextract and again.status == "incomplete"
    assert again.extraction_id != prior.extraction_id
    assert (
        again.extractions[:-1] == prior.extractions and "private" not in again.message
    )
    assert trial.queue.reextract(prior.job_id, _request(prior)) == again
    trial.extract.side_effect = contact_results.extract
    done = trial.queue.reextract(prior.job_id, _request(again))
    assert done.status == "completed"
    assert len({item.extraction_id for item in done.extractions}) == 3
    assert trial.queue.reextract(prior.job_id, _request(prior)) == done
    assert trial.extract.call_count == 3
    trial.solve.assert_called_once()


def test_interrupted_claim_blocks_a_second_reader(
    trial: _Trial, monkeypatch: pytest.MonkeyPatch
) -> None:
    prior = trial.run()
    request = _request(prior)
    # 已独占失败号，但新的领取状态还未写入票据。
    with monkeypatch.context() as patch:
        patch.setattr(contact_jobs, "_advance", Mock(side_effect=OSError("disk full")))
        with pytest.raises(OSError):
            trial.queue.reextract(prior.job_id, request)
    reopened = ContactQueue(trial.root, trial.root / "unavailable")
    [current] = reopened.read(prior.job_id)
    assert not current.can_reextract and current.pending_extraction is None
    with trial.client() as http:
        http.headers[HEADER] = http.get(URL).headers[HEADER]
        response = http.post(f"{URL}/{prior.job_id}/extract", json=request.model_dump())
        assert response.status_code == 409
        forged = request.model_dump() | {
            "interrupted_extraction_id": "extract-" + "0" * 32
        }
        assert (
            http.post(f"{URL}/{prior.job_id}/extract", json=forged).status_code == 409
        )
    trial.extract.assert_called_once()
    trial.solve.assert_called_once()


@pytest.fixture
def interrupted(trial: _Trial, monkeypatch: pytest.MonkeyPatch) -> Ticket:
    prior = trial.run()
    trial.extract.side_effect = contact_results.extract
    advance = contact_jobs._advance

    def fail_final_write(folder: Path, previous: bytes, ticket: Ticket) -> bytes:
        if ticket.extraction_id != prior.extraction_id:
            assert ticket.contact_force_n == 1000
            raise OSError("synthetic write failure")
        return advance(folder, previous, ticket)

    with monkeypatch.context() as patch:
        patch.setattr(contact_jobs, "_advance", fail_final_write)
        with pytest.raises(OSError):
            trial.queue.reextract(prior.job_id, _request(prior))
    reopened = ContactQueue(trial.root, trial.root / "unavailable")
    [current] = reopened.read(prior.job_id)
    assert current.pending_extraction and current.pending_extraction.started_at
    assert current.pending_extraction.extraction_id != prior.extraction_id
    assert current.extraction_id == prior.extraction_id and not current.can_reextract
    assert current.extractions == prior.extractions
    assert all(getattr(current, field) is None for field in Results.model_fields)
    assert trial.extract.call_count == 2
    trial.solve.assert_called_once()
    return current


def test_reconcile_interrupted_contact_requires_new_confirmation_for_results(
    trial: _Trial, interrupted: Ticket
) -> None:
    pending = interrupted.pending_extraction
    assert pending
    path = f"{URL}/{interrupted.job_id}"
    data = interrupted.model_dump(include=FIELDS)
    body = data | {"interrupted_extraction_id": pending.extraction_id}
    run = trial.queue.root / interrupted.job_id / "run"
    before = _files(run)
    with trial.client() as http:
        detail = http.get(path)
        assert Ticket.model_validate(detail.json()) == interrupted
        http.headers[HEADER] = detail.headers[HEADER]
        route = path + "/extract"
        assert http.post(route, json=data).status_code == 409
        assert http.post(route, json=body | {"mesh_id": "0" * 64}).status_code == 409
        assert (
            http.post(
                route, json=body | {"interrupted_extraction_id": "wrong"}
            ).status_code
            == 422
        )
        result = http.post(route, json=body)
        assert result.status_code == 200, result.text
        current = Ticket.model_validate(result.json())
        assert current.pending_extraction is None and current.can_reextract
        assert current.extractions[:-1] == interrupted.extractions
        attempt = current.extractions[-1]
        assert attempt.status == current.status == "incomplete" and attempt.interrupted
        assert attempt.started_at == pending.started_at
        assert attempt.previous_extraction_id == interrupted.extraction_id
        assert current.extraction_id == attempt.extraction_id == pending.extraction_id
        assert current.identity() == interrupted.identity()
        assert current.finished_at == interrupted.finished_at
        assert all(getattr(current, field) is None for field in Results.model_fields)
        assert (
            http.get(path).json() == http.post(route, json=body).json() == result.json()
        )
        assert trial.extract.call_count == 2 and _files(run) == before
        done = trial.queue.reextract(current.job_id, _request(current))
        assert done.status == "completed" and done.contact_force_n == 1000
        assert done.extractions[:-1] == current.extractions
        assert done.extractions[-1].previous_extraction_id == current.extraction_id
        assert not done.extractions[-1].interrupted
        assert http.post(route, json=body).json() == done.model_dump(mode="json")
    assert trial.extract.call_count == 3 and _files(run) == before
    trial.solve.assert_called_once()


@pytest.mark.parametrize(
    "target", ["claim", "missing_claim", "run/mod.dat", "mesh.inp"]
)
def test_contact_reconciliation_requires_intact_claim_and_archive(
    trial: _Trial, interrupted: Ticket, target: str
) -> None:
    pending = interrupted.pending_extraction
    assert pending
    folder = trial.queue.root / interrupted.job_id
    claim = folder / f"{interrupted.extraction_id}.claim"
    assert claim.is_file()
    if target == "missing_claim":
        claim.unlink()
    elif target == "claim":
        claim.write_bytes(b"!" * 32)
    else:
        base = (
            folder
            if target.startswith("run/")
            else trial.queue.root / interrupted.model_id
        )
        path = base / target
        path.write_bytes(b"!" + path.read_bytes()[1:])
    before = _files(trial.queue.root)
    body = interrupted.model_dump(include=FIELDS) | {
        "interrupted_extraction_id": pending.extraction_id
    }
    with trial.client() as http:
        http.headers[HEADER] = http.get(URL).headers[HEADER]
        assert (
            http.post(f"{URL}/{interrupted.job_id}/extract", json=body).status_code
            == 409
        )
    assert _files(trial.queue.root) == before
    assert trial.extract.call_count == 2
    trial.solve.assert_called_once()


def test_replay_after_archive_change_cannot_return_stale_results(trial: _Trial) -> None:
    prior = trial.run()
    request = _request(prior)
    trial.extract.side_effect = contact_results.extract
    done = trial.queue.reextract(prior.job_id, request)
    assert done.status == "completed"
    (trial.queue.root / prior.job_id / "run/mod.frd").write_bytes(b"replaced")
    with pytest.raises(ValueError):
        trial.queue.reextract(prior.job_id, request)
    current = trial.queue.submit(prior.model_id, prior.request_id)
    assert current == trial.queue.read(prior.job_id)[0]
    assert current.status == "incomplete" and not current.can_reextract
    assert current.extractions == done.extractions
    assert all(getattr(current, field) is None for field in Results.model_fields)
    trial.solve.assert_called_once()
    assert trial.extract.call_count == 2


@pytest.mark.parametrize(
    "target",
    [
        "model.json",
        "mesh.inp",
        "topology.json",
        "input.inp",
        "run/mod.inp",
        "run/started.json",
        *("run/" + n for n in OUTPUTS),
    ],
)
def test_changed_run_or_frozen_pair_blocks_retry(trial: _Trial, target: str) -> None:
    prior = trial.run()
    folder = prior.job_id if target.startswith("run/") else prior.model_id
    path = trial.queue.root / folder / target
    path.write_bytes(b"!" + path.read_bytes()[1:])
    assert not trial.queue.read(prior.job_id)[0].can_reextract
    with pytest.raises(ValueError):
        trial.queue.reextract(prior.job_id, _request(prior))
    assert trial.queue._records(prior.job_id) == [prior]
    trial.extract.assert_called_once()
    trial.solve.assert_called_once()


@pytest.mark.parametrize("code", [0, 7])
def test_missing_convergence_file_cannot_be_retried(trial: _Trial, code: int) -> None:
    def missing(
        solver: Path, folder: Path, deck: Deck, started: Callable[[int], None]
    ) -> int:
        trial._solve(solver, folder, deck, started)
        (folder / "run/mod.cvg").write_bytes(b"")
        return code

    trial.solve.side_effect = missing
    ticket = trial.run()
    assert ticket.status == ("incomplete" if code == 0 else "failed")
    assert not ticket.can_reextract and "mod.cvg" not in ticket.outputs_sha256
    if code == 0:
        # 事后补放同名文件，也不能补造进程退出时的证据。
        (trial.queue.root / ticket.job_id / "run/mod.cvg").write_bytes(b"late")
        with pytest.raises(ValueError):
            trial.queue.reextract(ticket.job_id, _request(ticket))
    trial.extract.assert_not_called()
    trial.solve.assert_called_once()


def test_changed_output_during_retry_discards_all_contact_results(
    trial: _Trial,
) -> None:
    prior = trial.run()

    def replace(run: Path, model: Frozen, stack: Stack, deck: Deck) -> Results:
        result = contact_results.extract(run, model, stack, deck)
        (run / "mod.dat").write_bytes(b"changed")
        return result

    trial.extract.side_effect = replace
    ticket = trial.queue.reextract(prior.job_id, _request(prior))
    assert ticket.status == "incomplete" and not ticket.can_reextract
    assert ticket.outputs_sha256 == prior.outputs_sha256
    assert all(getattr(ticket, field) is None for field in Results.model_fields)
    assert ticket.extractions[-1].status == "incomplete"
    with pytest.raises(ValueError):
        trial.queue.reextract(prior.job_id, _request(prior))
    trial.solve.assert_called_once()
    assert trial.extract.call_count == 2


@pytest.mark.parametrize("successful", [False, True])
def test_legacy_ticket_has_no_retry_authority(trial: _Trial, successful: bool) -> None:
    if successful:
        trial.extract.side_effect = contact_results.extract
    ticket = trial.run()
    path = trial.queue.root / ticket.job_id / "ticket.bin"
    payload = ticket.model_dump(
        exclude={"extraction_id", "extractions", "can_reextract", "pending_extraction"}
    )
    raw = json.dumps(payload, ensure_ascii=False, indent=2).encode()
    record = sha256(raw).digest() + raw
    path.write_bytes(record)
    old = trial.queue.read(ticket.job_id)[0]
    assert old.status == ticket.status and old.contact_force_n == ticket.contact_force_n
    assert not old.can_reextract and not old.extractions and old.extraction_id is None
    with pytest.raises(ValueError):
        trial.queue.reextract(ticket.job_id, _request(ticket))
    assert path.read_bytes() == record
    trial.extract.assert_called_once()
    trial.solve.assert_called_once()
