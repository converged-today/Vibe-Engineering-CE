"""第 05、09 章，验证摘要与输出核验分离。合成回执和票据，工作区中没有可运行的求解器。"""

import json
from pathlib import Path
from typing import Literal
from unittest.mock import patch

import pytest
from test_contact import MID, _boxes, _params
from test_mechanics_api import _client
from vibe_engineering.solver import contact_geometry, contact_jobs, mechanics_jobs
from vibe_engineering.solver.contact import Conditions, build

FIELDS = {
    "job_id",
    "ticket_id",
    "request_id",
    "model_id",
    "mesh_id",
    "candidate_sha256",
    "input_sha256",
    "submitted_at",
    "run_id",
    "status",
}


@pytest.mark.parametrize("kind", ["contact", "statics"])
def test_summary_read_isolated_from_output_checks(
    tmp_path: Path, kind: Literal["contact", "statics"]
) -> None:
    workspace = tmp_path / "隔离工作区"
    solver = tmp_path / "absent-solver"
    url = f"/api/personal/{kind}"
    request = "synthetic"
    ticket_id = "ticket-" + "1" * 32
    run_id = "run-" + "2" * 32
    if kind == "contact":
        root = contact_jobs.ContactQueue(workspace, solver).root
        mesh, topology = _boxes()
        stack = contact_geometry.inspect(MID, mesh, json.dumps(topology).encode())
        frozen, _ = build(
            stack, Conditions.model_validate(_params(stack.candidate.model_dump()))
        )
        ticket = contact_jobs.Ticket(
            **frozen.model_dump(),
            job_id=contact_jobs._job_id(request),
            request_id=request,
            ticket_id=ticket_id,
            previous_job_id=None,
        )
        job_id = ticket.job_id
        receipt = contact_jobs._record(ticket)
        ticket.run_id = run_id
        ticket.status = "completed"
        ticket.contact_force_n = 1000
        record = contact_jobs._record(ticket)
        output = "contact_force_n"
    else:
        root = mechanics_jobs.MechanicsQueue(workspace, solver, kind).root
        job_id = mechanics_jobs._job_id(kind, request)
        model = {
            "model_id": "statics-" + MID,
            "mesh_id": MID,
            "candidate_sha256": MID,
            "input_sha256": MID,
        }
        static = mechanics_jobs.Ticket(
            version=1,
            kind=kind,
            job_id=job_id,
            ticket_id=ticket_id,
            request_id=request,
            previous_job_id=None,
            model={**model, "settings": {"confirmed": True}},
            model_id=model["model_id"],
            mesh_id=MID,
            candidate_sha256=MID,
            input_sha256=MID,
        )
        receipt = static.record()
        static.run_id = run_id
        static.status = "completed"
        static.results = {"max_displacement_mm": 42}
        record = static.record()
        output = "results"
    with _client(workspace) as http:
        path = url + "/job-summaries"
        assert http.get(path).json() == {"jobs": []}
        assert not root.exists()
        assert http.get(path + "?run=1").status_code == 422
        assert http.get(path, headers={"X-VE-Workspace": "other"}).status_code == 409
        folder = root / job_id
        folder.mkdir(parents=True)
        receipt_path = contact_jobs._receipt(folder)
        receipt_path.write_bytes(receipt)
        (folder / "ticket.bin").write_bytes(record)
        with (
            patch.object(
                contact_jobs.ContactQueue, "_checked", side_effect=AssertionError
            ),
            patch.object(
                mechanics_jobs.MechanicsQueue, "_checked", side_effect=AssertionError
            ),
        ):
            for _ in range(2):
                [item] = http.get(path).json()["jobs"]
                assert set(item) == FIELDS
                assert item["status"] == "completed"
                assert (item["ticket_id"], item["run_id"]) == (ticket_id, run_id)

        # 缺失原始运行时，旧列表与详情必须继续拒显结果。
        [row] = http.get(url + "/jobs").json()["jobs"]
        assert row == http.get(url + "/jobs/" + job_id).json()
        assert row["status"] == "incomplete"
        assert row[output] is None
        (folder / "ticket.bin").write_bytes(b"broken")
        [unknown] = http.get(path).json()["jobs"]
        assert unknown["status"] == "unknown" and unknown["run_id"] is None
        receipt_path.write_bytes(b"broken")
        assert http.get(path).json() == {"jobs": []}
