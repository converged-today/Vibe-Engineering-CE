"""第 05、09 章。仅用已登记的票据字段重建时间线，不启动外部程序。"""

from hashlib import sha256
from pathlib import Path
from typing import Any

import pytest
from vibe_engineering.solver import contact_jobs, jobs, mechanics_jobs, model_jobs, r05
from vibe_engineering.solver.job_catalog import (
    Registration,
    Ticket,
    registrations,
    startup_hold,
)

SUBMIT = "2026-02-01T10:45:00+08:00"
START = "2026-02-01T02:45:01.012345Z"
STOP = "2026-02-01T02:45:02+00:00"
FINISH = "2026-02-01T02:45:03+00:00"
RUN = "run-" + "1" * 32
DIGEST = "a" * 64


def ticket(**changes: Any) -> jobs.Ticket:
    return jobs.Ticket(
        job_id="job-" + "2" * 32,
        ticket_id="ticket-" + "3" * 32,
        request_id="run.1",
        previous_job_id=None,
        input_sha256=DIGEST,
        solver_sha256="b" * 64,
        submitted_at=SUBMIT,
        started_at=START,
        run_id=RUN,
        stop_requested_at=STOP,
        finished_at=FINISH,
        status="completed",
        pid=222,
        message="/private/secret",
    ).model_copy(update=changes)


@pytest.mark.parametrize("source", ["r05", "inp", "contact", "statics"])
def test_original_timestamps_and_terminal_compatibility(source: str) -> None:
    row: Ticket = ticket()
    # 模型与原始场不参与投影，保留各适配器不同的票据摘要。
    data = row.model_dump()
    if source == "inp":
        row = model_jobs.ModelTicket.model_construct(
            **data,
            model_id="model-" + "4" * 32,
            normalized_sha256=DIGEST,
            name="original.inp",
            analysis="static",
        )
    elif source != "r05":
        cls = contact_jobs.Ticket if source == "contact" else mechanics_jobs.Ticket
        row = cls.model_construct(
            **data,
            model_id=source + "-" + DIGEST,
            mesh_id=DIGEST,
            candidate_sha256=DIGEST,
        )
    reg = Registration.from_ticket(source, row)
    assert reg.started_at == START and reg.finished_at == FINISH
    assert (
        not {
            "pid",
            "message",
            "solver_sha256",
            "started_at",
            "finished_at",
            "outputs_sha256",
        }
        & reg.ticket.keys()
    )
    expected = []
    for kind, at in [
        ("submitted", SUBMIT),
        ("started", START),
        ("stop_requested", STOP),
        ("completed", FINISH),
    ]:
        raw = "\0".join(
            [
                source,
                row.job_id,
                row.ticket_id,
                row.request_id,
                row.input_sha256,
                "" if kind == "submitted" else RUN,
                kind,
                at,
            ]
        )
        expected.append(
            {"id": sha256(raw.encode()).hexdigest(), "kind": "job." + kind, "at": at}
        )
    assert reg.event == expected[-1]
    result = reg.timeline()
    assert result == expected
    result[-1]["kind"] = "changed"
    assert reg.timeline() == expected
    assert reg.event == expected[-1]
    missing = row.model_dump(exclude={"submitted_at"})
    restored = type(row).model_construct(**missing)
    assert restored.submitted_at and "submitted_at" not in restored.model_fields_set
    with pytest.raises(ValueError, match="缺少提交时间"):
        Registration.from_ticket(source, restored)


def test_submit_is_stable_and_replay_does_not_create_attempts() -> None:
    queued = ticket(
        status="queued",
        started_at=None,
        run_id=None,
        stop_requested_at=None,
        finished_at=None,
    )
    running = ticket(status="running", stop_requested_at=None, finished_at=None)
    running_events = Registration.from_ticket("r05", running).timeline()
    done = Registration.from_ticket("r05", ticket())
    assert Registration.from_ticket("r05", queued).timeline() == done.timeline()[:1]
    assert running_events == done.timeline()[:2]
    changed = Registration.from_ticket(
        "r05", ticket(run_id="run-" + "5" * 32)
    ).timeline()
    assert changed[0] == running_events[0] and changed[1] != running_events[1]
    legacy = Registration("r05", done.ticket, done.event)
    assert legacy.timeline() == [done.timeline()[i] for i in (0, 2, 3)]


@pytest.mark.parametrize("status", ["completed", "incomplete", "failed", "canceled"])
def test_terminal_requires_original_finish(status: str) -> None:
    reg = Registration.from_ticket("r05", ticket(status=status, finished_at=STOP))
    assert [e["kind"] for e in reg.timeline()][-2:] == [
        "job.stop_requested",
        "job." + status,
    ]
    assert reg.timeline()[-1] == reg.event
    old = Registration.from_ticket(
        "r05", ticket(status=status, finished_at=None, started_at=None)
    )
    assert old.event is None and old.finished_at is old.started_at is None
    assert [e["kind"] for e in old.timeline()] == [
        "job.submitted",
        "job.stop_requested",
    ]


@pytest.mark.parametrize("status", ["failed", "canceled"])
def test_failure_before_launch_or_queue_cancellation(status: str) -> None:
    reg = Registration.from_ticket(
        "r05",
        ticket(status=status, run_id=None, started_at=None, stop_requested_at=None),
    )
    assert [e["kind"] for e in reg.timeline()] == ["job.submitted", "job." + status]


def test_unknown_is_not_a_terminal_even_with_a_host_timestamp() -> None:
    reg = Registration.from_ticket("r05", ticket(status="unknown"))
    assert reg.event is None and reg.finished_at is None
    assert [e["kind"] for e in reg.timeline()] == [
        "job.submitted",
        "job.started",
        "job.stop_requested",
    ]
    unverified = Registration.from_ticket(
        "r05", ticket(status="unknown", run_id=None, stop_requested_at=None)
    )
    assert unverified.started_at is None
    assert unverified.timeline() == reg.timeline()[:1]


def test_missing_submitted_time_survives_sqlite_load_as_unproven(
    tmp_path: Path,
) -> None:
    deck, solver = tmp_path / "input.inp", tmp_path / "absent"
    deck.write_bytes(b"sample")
    queue = jobs.Queue(tmp_path, solver, deck)
    job = ticket(input_sha256=next(iter(r05.INPUTS)), solver_sha256=r05.SOLVER_SHA256)
    raw = job.model_dump_json(exclude={"submitted_at"}).encode()
    with queue._db(write=True) as db:
        db.execute(
            "INSERT INTO tickets VALUES (?,?,?,?)",
            (job.job_id, job.request_id, raw, sha256(raw).digest()),
        )
    (loaded,) = queue._records()
    assert loaded.submitted_at and "submitted_at" not in loaded.model_fields_set
    read = registrations(tmp_path, solver, deck=deck, mesh=False)
    with pytest.raises(ValueError, match="缺少提交时间"):
        list(read())
    assert startup_hold(tmp_path, solver, deck=deck, mesh=False) == "unreadable"


@pytest.mark.parametrize(
    "wrong",
    [
        {"status": "queued"},
        {"status": "running", "run_id": None, "stop_requested_at": None},
        {"status": "unknown", "run_id": None},
        {"status": "canceled", "stop_requested_at": None},
    ],
)
def test_conflicting_execution_evidence_is_not_a_timeline(
    wrong: dict[str, str | None],
) -> None:
    reg = Registration.from_ticket("r05", ticket(**wrong))
    with pytest.raises(ValueError, match="运行证据"):
        reg.timeline()


@pytest.mark.parametrize(
    "wrong",
    [
        {"started_at": "2026-02-01T02:44:59Z"},
        {"stop_requested_at": SUBMIT},
        {"finished_at": START},
        {"started_at": None, "stop_requested_at": FINISH, "finished_at": STOP},
        {"started_at": "2026-02-01T02:45:01"},
        {"stop_requested_at": "bad"},
        {"finished_at": "bad"},
    ],
)
def test_invalid_or_reversed_dates_are_rejected(wrong: dict[str, str | None]) -> None:
    with pytest.raises(ValueError):
        Registration.from_ticket("r05", ticket(**wrong))
