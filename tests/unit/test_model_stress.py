"""AC-052、055～058 的静力应力来源。仅用合成文件，不运行 ccx。"""

import math
from collections.abc import Callable
from hashlib import sha256
from pathlib import Path
from unittest.mock import Mock

import pytest
from test_models import JOBS, TET, client_for, endpoint
from vibe_engineering.solver import jobs, model_jobs, model_run, r05
from vibe_engineering.solver.model_input import Deck, InvalidModel, parse_model

LEGACY = (
    TET.replace("*ELEMENT", "5,-1,0,0\n*ELEMENT")
    .replace("*ELSET", "42,1,3,5,999999999\n*ELSET")
    .replace("\n888888888\n", "\n888888888,42\n")
    .replace("*Frequency\n2", "*Static\n*CLOAD\n999999999,3,10")
)
STATIC = LEGACY.replace("*End Step", "*NODE FILE\nU\n*EL FILE\nS\n*End Step")


def test_stress_is_opt_in_and_keeps_legacy_normalization() -> None:
    legacy = parse_model(LEGACY)
    assert legacy.stress_labels is None
    assert sha256(legacy.normalized).hexdigest() == (
        "e114b4291c8ad56e5352131255e17fae03cf4ff6c12da963e8edb5617448a147"
    )
    new = parse_model(STATIC)
    assert new.normalized == legacy.normalized.replace(
        b"*END STEP", b"*EL FILE\nS\n*END STEP"
    )
    assert new == parse_model(STATIC.replace("*EL FILE\nS", "*el file\ns,"))


@pytest.mark.parametrize(
    "source",
    [
        TET.replace("*End Step", "*EL FILE\nS\n*End Step"),
        STATIC.replace("*EL FILE", "*EL FILE,ELSET=Body"),
        STATIC.replace("*EL FILE", "*EL FILE,FILE=abc"),
        STATIC.replace("*EL FILE", "*EL FILE\nS\n*EL FILE"),
        STATIC.replace("*EL FILE\nS", "*EL FILE\nS,E"),
        STATIC.replace("*EL FILE\nS", "*EL FILE\nS\nE"),
        STATIC.replace("*EL FILE\nS", "*EL FILE\nE"),
        STATIC.replace("*Step", "*EL FILE\nS\n*Step"),
    ],
)
def test_no_other_output_cards(source: str) -> None:
    with pytest.raises(InvalidModel):
        parse_model(source)


def _row(node: int, *values: float) -> str:
    return f" -1{node:10}" + "".join(f"{x:12.5E}" for x in values)


def _sample(_: Path, folder: Path, deck: Deck, started: Callable[[int], None]) -> int:
    run = folder / "run"
    run.mkdir()
    (run / "mod.inp").write_bytes(deck.normalized)
    started(42)
    (run / "ccx.log").write_bytes(
        b"CalculiX Version 2.24, Static analysis was selected. Job finished"
    )
    dat = ["displacements (vx,vy,vz) for set ALL and time 1"]
    dat.extend(f"{i} 0 0 {0.1 if i == 4 else 0}" for i in range(1, 6))
    dat.append("forces (fx,fy,fz) for set ALL and time 1")
    dat.extend(f"{i} 0 0 {force}" for i, force in enumerate((-10, 0, 0, 10, 0), 1))
    frd = ["1UVE personal solid Version 2.24", "    2C 5"]
    frd.extend(_row(i, *point) for i, point in enumerate(deck.points, 1))
    frd.extend(
        [" -3", "    3C 2", " -1 1 3", " -2 1 2 3 4", " -1 2 3", " -2 1 3 5 4", " -3"]
    )

    def frame(index: int, name: str, components: str) -> None:
        frd.extend(
            [
                f"    1PSTEP {index} 1 1",
                "100CL 101    1.000000000           5 0 1 1",
                f" -4 {name} {len(components.split())} 1",
            ]
        )
        frd.extend(" -5 " + c for c in components.split())

    frame(1, "DISP", "D1 D2 D3 ALL")
    frd.extend(_row(i, 0, 0, 0.1 if i == 4 else 0) for i in range(1, 6))
    frd.append(" -3")
    if deck.stress_labels:
        frame(2, "STRESS", "SXX SYY SZZ SXY SYZ SZX")
        frd.extend(
            [
                _row(1, 1000, 1000, 1000, 0, 0, 0),
                _row(2, 1, 0, 0, 0, 0, 0),
                _row(3, 0, 0, 0, 1, 0, 0),
                _row(4, 8, 2, 2, 3, -4, 1),
                _row(5, 10, 0, 0, 0, 0, 0),
                " -3",
            ]
        )
        frame(3, "ERROR", "STR(%)")
        frd.extend(_row(i, 0.2) for i in range(1, 6))
        frd.append(" -3")
    frd.append(" 9999")
    (run / "mod.dat").write_bytes("\n".join(dat).encode())
    (run / "mod.frd").write_bytes("\n".join(frd).encode())
    return 0


@pytest.fixture
def synthetic(monkeypatch: pytest.MonkeyPatch) -> Mock:
    solve = Mock(side_effect=_sample)
    monkeypatch.setattr(
        "subprocess.Popen", Mock(side_effect=AssertionError("禁止启动外部程序"))
    )
    monkeypatch.setattr(r05, "check_solver", lambda _: None)
    monkeypatch.setattr(model_jobs, "solve", solve)
    monkeypatch.setattr(jobs._worker, "submit", lambda work, ticket: work(ticket))
    return solve


def test_http_source_identity_replay_and_rejection(
    tmp_path: Path, synthetic: Mock
) -> None:
    with client_for(tmp_path, tmp_path / "unused") as client:
        path = endpoint(client, STATIC)
        data = {"request_id": "static-with-stress"}
        job = client.post(path, json=data).json()["job_id"]
        ticket = client.get(f"{JOBS}/{job}").json()
        assert ticket["status"] == "completed", ticket
        assert ticket["max_displacement"] == 0.1
        assert ticket["reaction_force"] == [0, 0, -10]
        archive = tmp_path / "model-jobs" / job / "run"
        frd = archive / "mod.frd"
        digest = sha256(frd.read_bytes()).hexdigest()
        assert ticket["outputs_sha256"]["mod.frd"] == digest
        assert ticket["stress"] == {
            "max_mises": math.sqrt(114),
            "node_id": 999999999,
            "element_ids": [888888888, 42],
            "normalized_node_id": 4,
            "normalized_element_ids": [1, 2],
            "components": [8, 2, 2, 3, -4, 1],
            "averaging": "ccx_nodal_components",
            "region": "all_nodes",
            "source": "mod.frd",
            "frd_sha256": digest,
        }
        with pytest.MonkeyPatch.context() as mp:
            mp.setattr(
                model_jobs,
                "extract",
                Mock(side_effect=AssertionError("摘要禁止读取场")),
            )
            summary = client.get("/api/personal/model-job-summaries").json()["jobs"][0]
            assert "stress" not in summary
    with client_for(tmp_path, tmp_path / "unused") as client:
        assert client.post(path, json=data).json() == ticket
        for filename in (
            "mod.frd",
            "mod.dat",
            "started.json",
            "mod.inp",
            "../source.inp",
        ):
            file = archive / filename
            original = file.read_bytes()
            file.write_bytes(original + b" ")
            for result in (client.get(f"{JOBS}/{job}"), client.post(path, json=data)):
                invalid = result.json()
                assert invalid["status"] == "incomplete"
                assert "stress" not in invalid and invalid["max_displacement"] is None
            file.write_bytes(original)
        assert client.get(f"{JOBS}/{job}").json() == ticket
    synthetic.assert_called_once()


def test_legacy_no_unrequested_stress(tmp_path: Path, synthetic: Mock) -> None:
    with client_for(tmp_path, tmp_path / "unused") as client:
        path = endpoint(client, LEGACY)
        job = client.post(path, json={"request_id": "legacy"}).json()["job_id"]
        ticket = client.get(f"{JOBS}/{job}").json()
        assert ticket["status"] == "completed" and "stress" not in ticket
        assert ticket["max_displacement"] == 0.1
    synthetic.assert_called_once()


@pytest.mark.parametrize(
    ("before", "after"),
    [
        (" -2 1 3 5 4", " -2 1 3 4 5"),
        ("1PSTEP 2 1 1", "1PSTEP 2 2 1"),
        ("STRESS 6", "OTHER 6"),
        ("-5 SXY", "-5 SYZ"),
        (_row(1, 1000, 1000, 1000, 0, 0, 0), _row(1, 0, 0, 0, math.nan, 0, 0)),
        (_row(2, 1, 0, 0, 0, 0, 0), _row(3, 1, 0, 0, 0, 0, 0)),
        (_row(4, 8, 2, 2, 3, -4, 1) + "\n", ""),
        ("ERROR 1", "ERROR 2"),
        (" 9999", ""),
    ],
)
def test_corrupt_field_cannot_create_peak(
    tmp_path: Path, before: str, after: str
) -> None:
    deck = parse_model(STATIC)
    _sample(tmp_path, tmp_path, deck, lambda _: None)
    path = tmp_path / "run/mod.frd"
    raw = path.read_text()
    assert before in raw
    path.write_bytes(raw.replace(before, after, 1).encode())
    with pytest.raises(model_run.ExtractionError, match="FRD"):
        model_run.extract(tmp_path, deck)


def test_free_nodal_force_must_match_frozen_load(tmp_path: Path) -> None:
    deck = parse_model(STATIC)
    _sample(tmp_path, tmp_path, deck, lambda _: None)
    dat = tmp_path / "run/mod.dat"
    dat.write_bytes(dat.read_bytes().replace(b"4 0 0 10", b"4 0 0 20"))
    with pytest.raises(model_run.ExtractionError, match="DAT"):
        model_run.extract(tmp_path, deck)


def test_retry_then_reject_inconsistent_ticket(
    tmp_path: Path, synthetic: Mock, monkeypatch: pytest.MonkeyPatch
) -> None:
    queue = model_jobs.ModelQueue(tmp_path, tmp_path / "unused")
    model = queue.freeze("合成.inp", STATIC)
    with monkeypatch.context() as mp:
        mp.setattr(
            model_jobs,
            "extract",
            Mock(side_effect=model_run.ExtractionError("合成故障")),
        )
        job = queue.submit(model.model_id, "retry").job_id
    initial = queue.read(job)[0]
    assert initial.can_reextract and initial.stress is None
    request = model_jobs.ExtractRequest.model_validate(
        initial.model_dump(include=set(model_jobs.ExtractRequest.model_fields))
    )
    completed = queue.reextract(job, request)
    assert completed.stress and completed.stress.node_id == 999999999
    assert completed.run_id == initial.run_id and len(completed.extractions) == 2
    assert queue.reextract(job, request) == completed
    previous = completed.model_dump_json().encode()
    completed.stress.node_id = 1
    # 即使票据自身的校验和一致，也要重新核对冻结输入的节点号。
    queue._save(completed, previous)
    for invalid in (queue.read(job)[0], queue.submit(model.model_id, "retry")):
        assert invalid.status == "incomplete" and invalid.stress is None
        assert invalid.max_displacement is None and not invalid.reaction_force
    synthetic.assert_called_once()
