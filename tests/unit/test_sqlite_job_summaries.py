"""第 05、09 章，AC-037、040。仅使用合成 SQLite 票据和临时运行文件。"""

from hashlib import sha256
from pathlib import Path
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient
from vibe_engineering.api.app import create_app
from vibe_engineering.solver import jobs, model_jobs, r05

FIELDS = {
    "job_id",
    "ticket_id",
    "request_id",
    "input_sha256",
    "submitted_at",
    "run_id",
    "status",
}


@pytest.mark.parametrize("model", [False, True], ids=["R05", "INP"])
def test_summaries_do_not_read_outputs_but_details_always_recheck(
    tmp_path: Path, model: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    workspace = tmp_path / "隔离工作区"
    solver = tmp_path / "no-solver"
    source = tmp_path / "synthetic.inp"
    source.write_bytes(b"synthetic source")
    digest = r05.digest(source)
    monkeypatch.setattr(r05, "INPUTS", {digest})
    with patch.object(r05, "check_solver"):
        app = create_app(workspace, solver=solver, deck=source)
    prefix = "/api/personal/" + ("model-" if model else "")
    path = prefix + "job-summaries"
    job_id = "job-" + "b" * 32
    ticket_id = "ticket-" + "c" * 32
    run_id = "run-" + "d" * 32
    request = "synthetic"
    with TestClient(app, base_url="http://localhost") as http:
        assert http.get(path).json() == {"jobs": []}
        assert not (workspace / "jobs").exists()
        assert not (workspace / "model-jobs").exists()
        assert http.get(path + "?job=1").status_code == 422
        assert http.get(path, headers={"X-VE-Workspace": "other"}).status_code == 409
        ticket: jobs.Ticket | model_jobs.ModelTicket
        if model:
            queue = model_jobs.ModelQueue(workspace, solver)
            model_id = "model-" + "e" * 32
            ticket = model_jobs.ModelTicket(
                model_id=model_id,
                name="外部模型",
                input_sha256=digest,
                normalized_sha256=sha256(b"normalized").hexdigest(),
                nodes=4,
                elements=1,
                element_types=["C3D4"],
                analysis="static",
                modes=0,
                constrained_dofs=9,
                job_id=job_id,
                ticket_id=ticket_id,
                request_id=request,
                previous_job_id=None,
                solver_sha256=r05.SOLVER_SHA256,
                run_id=run_id,
                status="completed",
                pid=1,
                exit_code=0,
                max_displacement=42.0,
                reaction_force=[1.0, 0.0, 0.0],
            )
            folder = queue.root / job_id
            outputs = ("ccx.log", "mod.dat", "mod.frd")
            fields = FIELDS | {"model_id", "name", "analysis", "normalized_sha256"}
            storage = queue._db(create=True)
        else:
            deck = jobs.Queue(workspace, solver, source)
            ticket = jobs.Ticket(
                job_id=job_id,
                ticket_id=ticket_id,
                request_id=request,
                previous_job_id=None,
                input_sha256=digest,
                solver_sha256=r05.SOLVER_SHA256,
                run_id=run_id,
                status="completed",
                pid=1,
                exit_code=0,
                frequencies_hz=[1.0, 2.0, 3.0, 4.0, 5.0, 6.0],
            )
            folder = deck.folder(ticket)
            outputs = r05.OUTPUTS
            fields = FIELDS
            storage = deck._db(write=True)
        with storage as db:
            run = folder / "run"
            run.mkdir(parents=True)
            if model:
                (folder / "source.inp").write_bytes(source.read_bytes())
                (run / "mod.inp").write_bytes(b"normalized")
            else:
                for directory in (folder, run):
                    (directory / "R05.inp").write_bytes(source.read_bytes())
            for name in outputs:
                (run / name).write_bytes(b"synthetic output")
                ticket.outputs_sha256[name] = r05.digest(run / name)
            (run / "started.json").write_bytes(ticket.identity())
            raw = ticket.model_dump_json().encode()
            if model:
                db.execute(
                    "INSERT INTO tickets VALUES (?,?,?,?,?)",
                    (job_id, request, model_id, raw, sha256(raw).digest()),
                )
            else:
                db.execute(
                    "INSERT INTO tickets VALUES (?,?,?,?)",
                    (job_id, request, raw, sha256(raw).digest()),
                )
        with patch.object(r05, "digest", side_effect=AssertionError):
            [row] = http.get(path).json()["jobs"]
            assert set(row) == fields
            assert row["status"] == "completed" and row["run_id"] == run_id
        detail = prefix + "jobs/" + job_id
        assert http.get(detail).json()["status"] == "completed"
        (run / outputs[-1]).write_bytes(b"changed")
        assert http.get(path).json()["jobs"] == [row]
        [incomplete] = http.get(prefix + "jobs").json()["jobs"]
        assert http.get(detail).json() == incomplete
        assert incomplete["status"] == "incomplete"
        assert incomplete["frequencies_hz"] == []
        if model:
            assert incomplete["max_displacement"] is None
            assert incomplete["reaction_force"] == []
