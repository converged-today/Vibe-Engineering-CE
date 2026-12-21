"""第 05、09 章 AC-039。真实冻结、调度与文件核验，求解和结果提取使用合成桩。"""

import re
import sqlite3
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from threading import Event
from typing import Any
from unittest.mock import Mock, patch

import pytest
from fastapi.testclient import TestClient
from test_models import JOBS, MODELS, TET, _rod, poll
from vibe_engineering.api.app import create_app
from vibe_engineering.solver import model_jobs, model_run, r05
from vibe_engineering.solver.model_input import Deck

SCHEDULER = "/api/personal/scheduler"
HEADER = "X-VE-Workspace"
STATIC = ["displacement", "reaction"]
U = 0.0005
RF = [-10000.0, 0.0, 0.0]
HZ = [10.0, 20.0]
type Record = dict[str, Any]


def _post(http: TestClient, path: str, data: Record) -> Record:
    response = http.post(path, json=data)
    assert response.status_code == 200, response.text
    value: Record = response.json()
    return value


def _pause(http: TestClient, paused: bool) -> None:
    state = http.get(SCHEDULER).json()
    response = http.patch(
        SCHEDULER, json={"max_running": 1, "paused": paused, "token": state["token"]}
    )
    assert response.status_code == 200 and response.json()["paused"] == paused


def _extract(folder: Path, deck: Deck) -> model_run.Result:
    static = deck.analysis == "static"
    return model_run.Result(
        frequencies=[] if static else HZ,
        displacement=U if static else None,
        reaction=RF if static else [],
        digests={
            name: r05.digest(folder / "run" / name)
            for name in ("ccx.log", "mod.dat", "mod.frd")
        },
        message="合成数据，未采信。",
    )


class _Lab:
    def __init__(self, http: TestClient, workspace: Path):
        self.http = http
        self.workspace = workspace
        self.release = Event()
        self.release.set()
        self.solve = Mock(side_effect=self._solve)
        self.extract = Mock(side_effect=_extract)
        self.exit_code = 0

    def _solve(
        self, solver: Path, folder: Path, deck: Deck, started: Callable[[int], None]
    ) -> int:
        assert not solver.exists() and folder.parent == self.workspace / "model-jobs"
        run = folder / "run"
        run.mkdir()
        (run / "mod.inp").write_bytes(deck.normalized)
        started(123)
        assert self.release.wait(8)
        for name in ("mod.frd", "mod.dat", "ccx.log"):
            (run / name).write_bytes((folder.name + name).encode())
        return self.exit_code

    def freeze(self, modal: bool = False) -> Record:
        return _post(
            self.http,
            MODELS,
            {"name": "合成.inp", "content": TET if modal else _rod(2, 10000)},
        )


@pytest.fixture
def lab(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[_Lab]:
    root = (tmp_path / "隔离工程").resolve()
    monkeypatch.setattr(r05, "check_solver", lambda _: None)
    with (
        patch("subprocess.Popen", side_effect=AssertionError("禁止外部进程")) as launch,
        TestClient(
            create_app(root, solver=tmp_path / "no-solver"), base_url="http://localhost"
        ) as http,
    ):
        http.headers[HEADER] = http.get(SCHEDULER).headers[HEADER]
        _pause(http, True)
        fixture = _Lab(http, root)
        monkeypatch.setattr(model_jobs, "solve", fixture.solve)
        monkeypatch.setattr(model_jobs, "extract", fixture.extract)
        try:
            yield fixture
        finally:
            fixture.release.set()
            launch.assert_not_called()


def _body(model: Record, targets: list[str]) -> Record:
    return {key: model[key] for key in ("input_sha256", "normalized_sha256")} | {
        "targets": targets
    }


def _plan(lab: _Lab, model: Record, targets: list[str]) -> Record:
    body = _body(model, targets)
    plan = _post(lab.http, f"{MODELS}/{model['model_id']}/report-plan", body)
    assert (
        all(plan[k] == v for k, v in body.items())
        and plan["model_id"] == model["model_id"]
    )
    assert re.fullmatch("[a-f0-9]{64}", plan["plan_sha256"])
    return body | {"plan_sha256": plan["plan_sha256"]}


def _submit(lab: _Lab, model: Record, plan: Record, request: str = "batch") -> Record:
    ticket = _post(
        lab.http,
        f"{MODELS}/{model['model_id']}/report-jobs",
        plan | {"request_id": request},
    )
    assert ticket["report_plan_sha256"] == plan["plan_sha256"]
    assert (
        ticket["report_targets"] == plan["targets"] and ticket["request_id"] == request
    )
    return ticket


def _identity(ticket: Record) -> Record:
    return {key: ticket[key] for key in ("ticket_id", "request_id", "input_sha256")}


def _cancel_body(ticket: Record, target: str) -> Record:
    return _identity(ticket) | {
        "target": target,
        "plan_sha256": ticket["report_plan_sha256"],
        "normalized_sha256": ticket["normalized_sha256"],
        "model_id": ticket["model_id"],
    }


def _report(lab: _Lab, ticket: Record, expected: dict[str, tuple[str, Any]]) -> None:
    response = lab.http.get(f"{JOBS}/{ticket['job_id']}/report")
    assert response.status_code == 200, response.text
    report = response.json()
    for key in (
        "job_id",
        "ticket_id",
        "request_id",
        "model_id",
        "run_id",
        "input_sha256",
        "normalized_sha256",
    ):
        assert report[key] == ticket[key]
    assert report["plan_sha256"] == ticket["report_plan_sha256"]
    assert report["extraction_id"] == ticket["extraction_id"]
    assert report["items"] == [
        {"target": t, "status": expected[t][0], "value": expected[t][1]}
        for t in ticket["report_targets"]
    ]


def test_preview_does_not_dispatch_and_rejects_mixed_or_unbound_targets(
    lab: _Lab,
) -> None:
    http = lab.http
    model = lab.freeze()
    modal = lab.freeze(modal=True)
    url = f"{MODELS}/{model['model_id']}/report-plan"
    valid = _body(model, STATIC)
    assert http.post(url, headers={HEADER: "wrong"}, json=valid).status_code == 409
    workspace = http.headers.pop(HEADER)
    assert http.post(url, json=valid).status_code == 422
    http.headers[HEADER] = workspace
    for targets in (
        [],
        ["displacement", "displacement"],
        ["frequencies"],
        ["load"],
        STATIC + ["reaction"],
    ):
        assert http.post(url, json=_body(model, targets)).status_code in (409, 422)
    for change in (
        {"cmd": "anything"},
        {"input_sha256": "0" * 64},
        {"normalized_sha256": "0" * 64},
    ):
        assert http.post(url, json=valid | change).status_code in (409, 422)
    assert http.post(
        f"{MODELS}/{modal['model_id']}/report-plan", json=_body(modal, STATIC)
    ).status_code in (409, 422)
    first = _plan(lab, model, STATIC)
    assert first == _plan(lab, model, STATIC)
    assert first["plan_sha256"] != _plan(lab, model, ["reaction"])["plan_sha256"]
    other = lab.freeze()
    assert first["plan_sha256"] != _plan(lab, other, STATIC)["plan_sha256"]
    for tampered in (
        {"targets": ["reaction"]},
        {"plan_sha256": "0" * 64},
        {"normalized_sha256": "1" * 64},
    ):
        assert http.post(
            f"{MODELS}/{model['model_id']}/report-jobs",
            json=first | {"request_id": "bad"} | tampered,
        ).status_code in (409, 422)
    assert http.post(
        f"{MODELS}/{other['model_id']}/report-jobs",
        json=first | {"request_id": "cross-model"},
    ).status_code in (409, 422)
    assert http.get(JOBS).json()["jobs"] == []
    assert http.get(SCHEDULER).json()["queued"] == 0
    lab.solve.assert_not_called()


def test_concurrent_replay_excludes_other_plans_and_plain_jobs(lab: _Lab) -> None:
    http = lab.http
    model = lab.freeze()
    base = f"{MODELS}/{model['model_id']}"
    plan = _plan(lab, model, STATIC)
    with ThreadPoolExecutor(6) as pool:
        replies = list(pool.map(lambda _: _submit(lab, model, plan), range(6)))
    first = replies[0]
    assert all(t == first for t in replies)
    assert first["status"] == "queued" and first["canceled_targets"] == []
    assert http.get(SCHEDULER).json()["queued"] == 1
    _report(lab, first, {t: ("waiting", None) for t in STATIC})
    single = _plan(lab, model, ["reaction"])
    assert (
        http.post(
            base + "/report-jobs", json=single | {"request_id": "batch"}
        ).status_code
        == 409
    )
    assert http.post(base + "/jobs", json={"request_id": "batch"}).status_code == 409
    ordinary = _post(http, base + "/jobs", {"request_id": "plain"})
    assert (
        http.post(
            base + "/report-jobs", json=plan | {"request_id": "plain"}
        ).status_code
        == 409
    )
    assert http.get(f"{JOBS}/{ordinary['job_id']}/report").status_code in (404, 409)
    rerun = _submit(lab, model, plan, "rerun")
    assert (
        rerun["job_id"] != first["job_id"] and rerun["ticket_id"] != first["ticket_id"]
    )
    assert http.get(SCHEDULER).json()["queued"] == 3
    lab.solve.assert_not_called()


def test_partial_then_last_cancellation_keeps_original_request(lab: _Lab) -> None:
    http = lab.http
    model = lab.freeze()
    plan = _plan(lab, model, STATIC)
    ticket = _submit(lab, model, plan)
    base = f"{JOBS}/{ticket['job_id']}"
    assert http.post(base + "/cancel", json=_identity(ticket)).status_code == 409
    url = base + "/cancel-target"
    body = _cancel_body(ticket, "reaction")
    for k, v in (
        ("ticket_id", "ticket-" + "0" * 32),
        ("input_sha256", "0" * 64),
        ("normalized_sha256", "0" * 64),
        ("model_id", "model-" + "0" * 32),
        ("request_id", "other"),
        ("plan_sha256", "0" * 64),
        ("target", "frequencies"),
    ):
        assert http.post(url, json=body | {k: v}).status_code in (409, 422)
    with ThreadPoolExecutor(4) as pool:
        results = list(pool.map(lambda _: _post(http, url, body), range(4)))
    assert all(
        t["canceled_targets"] == ["reaction"] and t["status"] == "queued"
        for t in results
    )
    assert http.get(SCHEDULER).json()["queued"] == 1
    _report(
        lab, ticket, {"reaction": ("canceled", None), "displacement": ("waiting", None)}
    )
    final = _post(http, url, _cancel_body(ticket, "displacement"))
    assert final["status"] == "canceled" and set(final["canceled_targets"]) == set(
        STATIC
    )
    assert _post(http, url, body) == _submit(lab, model, plan) == final
    _report(lab, final, {t: ("canceled", None) for t in STATIC})
    assert http.get(SCHEDULER).json()["queued"] == 0
    _pause(http, False)
    lab.solve.assert_not_called()


def test_report_reads_both_results_from_one_solve_and_rechecks_archive(
    lab: _Lab,
) -> None:
    model = lab.freeze()
    plan = _plan(lab, model, STATIC)
    first = _submit(lab, model, plan)
    _pause(lab.http, False)
    ticket = poll(lab.http, first["job_id"], "completed")
    assert ticket["run_id"] and ticket["ticket_id"] == first["ticket_id"]
    for _ in range(2):
        _report(lab, ticket, {"displacement": ("ready", U), "reaction": ("ready", RF)})
    assert _submit(lab, model, plan)["run_id"] == ticket["run_id"]
    archive = lab.workspace / "model-jobs" / ticket["job_id"] / "run"
    (archive / "mod.frd").write_bytes(b"output from a different run")
    _report(lab, ticket, {t: ("missing", None) for t in STATIC})
    assert lab.http.get(f"{JOBS}/{ticket['job_id']}").json()["status"] == "incomplete"
    lab.solve.assert_called_once()
    lab.extract.assert_called_once()


@pytest.mark.parametrize("during_run", [False, True])
def test_cancel_target_does_not_kill_the_remaining_consumer(
    lab: _Lab, during_run: bool
) -> None:
    model = lab.freeze()
    plan = _plan(lab, model, STATIC)
    initial = _submit(lab, model, plan)
    job_id = initial["job_id"]
    url = f"{JOBS}/{job_id}/cancel-target"
    if during_run:
        lab.release.clear()
        _pause(lab.http, False)
        poll(lab.http, job_id, "running")
    try:
        partial = _post(lab.http, url, _cancel_body(initial, "displacement"))
        assert partial["status"] == ("running" if during_run else "queued")
        assert partial["canceled_targets"] == ["displacement"]
        assert lab.http.get(f"{JOBS}/{job_id}").json()["canceled_targets"] == [
            "displacement"
        ]
        assert _submit(lab, model, plan)["canceled_targets"] == ["displacement"]
        if during_run:
            denied = lab.http.post(url, json=_cancel_body(initial, "reaction"))
            assert denied.status_code == 409
        else:
            _pause(lab.http, False)
    finally:
        lab.release.set()
    finished = poll(lab.http, job_id, "completed")
    assert finished["canceled_targets"] == ["displacement"]
    _report(
        lab, finished, {"displacement": ("canceled", None), "reaction": ("ready", RF)}
    )
    lab.solve.assert_called_once()


def test_solver_failure_marks_missing_without_reviving_canceled_targets(
    lab: _Lab,
) -> None:
    lab.exit_code = 17
    model = lab.freeze()
    ticket = _submit(lab, model, _plan(lab, model, STATIC))
    _post(
        lab.http,
        f"{JOBS}/{ticket['job_id']}/cancel-target",
        _cancel_body(ticket, "reaction"),
    )
    _pause(lab.http, False)
    failed = poll(lab.http, ticket["job_id"], "failed")
    assert failed["exit_code"] == 17
    _report(
        lab, failed, {"displacement": ("missing", None), "reaction": ("canceled", None)}
    )
    lab.solve.assert_called_once()
    lab.extract.assert_not_called()


def test_modal_plan_has_only_its_original_frequency_values(lab: _Lab) -> None:
    model = lab.freeze(modal=True)
    plan = _plan(lab, model, ["frequencies"])
    job = _submit(lab, model, plan)
    _pause(lab.http, False)
    ticket = poll(lab.http, job["job_id"], "completed")
    _report(lab, ticket, {"frequencies": ("ready", HZ)})
    lab.solve.assert_called_once()


def test_stale_remaining_targets_cannot_cancel_another_windows_last_consumer(
    lab: _Lab,
) -> None:
    model = lab.freeze()
    ticket = _submit(lab, model, _plan(lab, model, STATIC))
    path = f"{JOBS}/{ticket['job_id']}/cancel-target"
    bodies = [_cancel_body(ticket, t) | {"remaining": STATIC} for t in STATIC]
    # 两个窗口都只确认了撤销自己的分支，未确认撤销共享求解。
    with ThreadPoolExecutor(2) as pool:
        replies = list(pool.map(lambda body: lab.http.post(path, json=body), bodies))
    codes = [response.status_code for response in replies]
    assert sorted(codes) == [200, 409]
    first = codes.index(200)
    assert _post(lab.http, path, bodies[first])["canceled_targets"] == [STATIC[first]]
    assert lab.http.post(path, json=bodies[codes.index(409)]).status_code == 409
    assert lab.http.get(SCHEDULER).json()["queued"] == 1
    _pause(lab.http, False)
    done = poll(lab.http, ticket["job_id"], "completed")
    expected: dict[str, tuple[str, Any]] = {
        "reaction": ("ready", RF),
        "displacement": ("ready", U),
    }
    expected[STATIC[first]] = ("canceled", None)
    _report(lab, done, expected)
    lab.solve.assert_called_once()


def test_reextract_and_cancel_replay_recheck_the_same_run(lab: _Lab) -> None:
    model = lab.freeze()
    plan = _plan(lab, model, STATIC)
    ticket = _submit(lab, model, plan)
    job = ticket["job_id"]
    path = f"{JOBS}/{job}"
    cancel = _cancel_body(ticket, "reaction") | {"remaining": STATIC}
    _post(lab.http, path + "/cancel-target", cancel)
    lab.extract.side_effect = ValueError("合成提取失败")
    _pause(lab.http, False)
    failed = poll(lab.http, job, "incomplete")
    assert failed["can_reextract"] and failed["extraction_id"]
    missing: dict[str, tuple[str, Any]] = {
        "reaction": ("canceled", None),
        "displacement": ("missing", None),
    }
    _report(lab, failed, missing)
    assert _post(lab.http, path + "/cancel-target", cancel) == failed
    retry = _identity(failed) | {
        k: failed[k]
        for k in ("model_id", "run_id", "normalized_sha256", "extraction_id")
    }
    lab.extract.side_effect = _extract
    done = _post(lab.http, path + "/extract", retry)
    assert done["status"] == "completed" and done["run_id"] == failed["run_id"]
    assert done["extraction_id"] != failed["extraction_id"]
    assert done["extractions"][-1]["previous_extraction_id"] == failed["extraction_id"]
    assert done["canceled_targets"] == ["reaction"]
    assert _post(lab.http, path + "/extract", retry) == done
    assert _post(lab.http, path + "/cancel-target", cancel) == done
    _report(lab, done, {"reaction": ("canceled", None), "displacement": ("ready", U)})
    (lab.workspace / "model-jobs" / job / "run" / "mod.dat").write_bytes(b"changed")
    assert lab.http.post(path + "/extract", json=retry).status_code == 409
    _report(lab, done, missing)
    for response in (
        _post(lab.http, path + "/cancel-target", cancel),
        _submit(lab, model, plan),
    ):
        assert response["status"] == "incomplete"
        assert response["canceled_targets"] == ["reaction"]
        assert response["max_displacement"] is None and response["reaction_force"] == []
    lab.solve.assert_called_once()
    assert lab.extract.call_count == 2


@pytest.mark.parametrize("table", ["models", "report_consumers"])
def test_damaged_frozen_input_or_consumer_record_cannot_supply_values(
    lab: _Lab, table: str
) -> None:
    model = lab.freeze()
    job = _submit(lab, model, _plan(lab, model, STATIC))
    _pause(lab.http, False)
    done = poll(lab.http, job["job_id"], "completed")
    database = lab.workspace / "model-jobs" / "models.sqlite3"
    with closing(sqlite3.connect(database)) as db, db:
        if table == "models":
            db.execute("UPDATE models SET normalized=?", (b"other",))
        else:
            db.execute("UPDATE report_consumers SET record=?", (b"other",))
    if table == "models":
        _report(lab, done, {t: ("missing", None) for t in STATIC})
    else:
        assert lab.http.get(f"{JOBS}/{job['job_id']}/report").status_code == 503
    lab.solve.assert_called_once()
