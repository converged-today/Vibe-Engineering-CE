"""V1 第 04、05、08、09 章。AC-029/030/033/037/040/041 相关分段回归。"""

import json
import os
import sqlite3
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from hashlib import sha256
from pathlib import Path
from threading import Event
from typing import Any
from unittest.mock import patch

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from vibe_engineering.api.models import model_router
from vibe_engineering.solver import jobs, model_input, model_run, r05
from vibe_engineering.solver.model_input import InvalidModel, parse_model

MODELS = "/api/personal/models"
JOBS = "/api/personal/model-jobs"
JSON = {"Content-Type": "application/json"}
TET = """*HEADING
四面体
** This text must never reach CCX
*NODE
1,0,0,0
2,1,0,0
3,0,1,0
999999999,0,0,1
*ELEMENT, TYPE=C3D4
888888888,1,2,3,999999999
*ELSET,ELSET=Body
888888888
*NSET,NSET=Face,GENERATE
1,3,1
*Material,Name=Steel
*Elastic,Type=ISO
210000D+6,0.3
*Density
7850,
*Solid Section,ELSET=Body,Material=Steel
*Boundary
Face,1,3,0
*Step
*Frequency
2
*End Step
"""
POST = {"name": "四面体.inp", "content": TET}


def client_for(work: Path, solver: Path) -> TestClient:
    api = FastAPI()
    api.include_router(model_router(work, solver))
    return TestClient(api)


def endpoint(client: TestClient, content: str = TET) -> str:
    response = client.post(MODELS, json=POST | {"content": content})
    assert response.status_code == 200, response.text
    return f"{MODELS}/{response.json()['model_id']}/jobs"


def poll(client: TestClient, job: str, status: str) -> dict[str, Any]:
    deadline = time.monotonic() + 30
    while True:
        result: dict[str, Any] = client.get(f"{JOBS}/{job}").json()
        if result["status"] == status:
            return result
        assert (
            result["status"] in ("queued", "running") and time.monotonic() < deadline
        ), result
        time.sleep(0.02)


@pytest.mark.parametrize(
    ("target", "change"),
    [
        ("*NODE", "*INCLUDE,INPUT=secret.inp\n*NODE"),
        ("*NODE", "*NODE, INPUT=evil.inp"),
        ("*NODE", "*SYSTEM\n*NODE"),
        ("*NODE", "*NODE, NSET=../../path"),
        ("*NODE", "*NODE, NSET=X, NSET=Y"),
        ("*NODE", "*NODE, FILE=test"),
        ("*NODE", "*RESTART, READ\n*NODE"),
        ("*NODE", "*USER ELEMENT\n*NODE"),
        ("*NODE", "*NODE\x00"),
        ("*NODE", "*NODE\r*include"),
        ("*NODE", "*" + "N" * 256),
        ("*NODE", "*NODE\n1,0,0,0"),
        ("*NODE", "*NODE\n4,0,0,0"),
        ("2,1,0,0", "2,NaN,0,0"),
        ("2,1,0,0", "2,1e400,0,0"),
        ("2,1,0,0", "2,1e-400,0,0"),
        ("2,1,0,0", "2,1,0,0,3"),
        ("2,1,0,0", "2,0,0,0"),
        ("2,1,0,0", "2,-1,0,0"),
        ("999999999", "1000000000"),
        ("C3D4", "B31"),
        ("1,2,3,999999999", "1,2,3,9"),
        ("1,2,3,999999999", "1,2,3,3"),
        ("*ELSET", "5,1,2,3,999999999\n*ELSET"),
        ("*ELSET", "888888888,1,2,3,999999999\n*ELSET"),
        ("1,3,1\n", ""),
        ("1,3,1\n", "1,999999999,1\n"),
        ("1,3,1\n", "1,3,0\n"),
        ("1,3,1\n", "1,4,1\n"),
        ("210000D+6", "-10"),
        ("0.3", "0.5"),
        ("7850,", "0"),
        ("*Density\n7850,\n", ""),
        ("*Elastic,Type=ISO", "*Elastic,Type=USER"),
        ("Material=Steel", "Material=Missing"),
        ("ELSET=Body,Material", "ELSET=TYPO,Material"),
        ("*Solid Section,ELSET=Body,Material=Steel\n", ""),
        ("Face,1,3,0", "Face,1,3,1"),
        ("Face,1,3,0", "Face,1,4"),
        ("Face,1,3,0", "Face,1,3\n2,1"),
        ("*Step", "*Step,NLGEOM"),
        ("*Frequency", "*Frequency,STORAGE=YES"),
        ("*Frequency\n2", "*Frequency\n0"),
        ("*Frequency\n2", "*Frequency\n3"),
        ("*Frequency\n2", "*Frequency\n25"),
        ("*Frequency\n2", "*Frequency\n1,5,7"),
        ("*Frequency\n2", "*Static"),
        ("*Frequency\n2", "*Static\n*CLOAD\n1,1,3"),
        ("*End Step", "*NODE FILE,OUTPUT=3D\nU\n*End Step"),
        ("*End Step", "*CLOAD\n1,1,30\n*End Step"),
        ("*End Step", "*End Step\n*Step\n*Frequency\n1\n*End Step"),
        ("*End Step", ""),
    ],
)
def test_invalid_input(target: str, change: str) -> None:
    assert target in TET
    with pytest.raises(InvalidModel):
        parse_model(TET.replace(target, change))


def test_limits(monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(InvalidModel):
        parse_model("\n" * 50001 + TET)
    with pytest.raises(InvalidModel):
        parse_model("*NSET,NSET=X,GENERATE\n" + "1,12000\n" * 9 + TET)
    monkeypatch.setattr(model_input, "MAX_NODES", 3)
    with pytest.raises(InvalidModel):
        parse_model(TET)


def test_static_support_and_time_step() -> None:
    content = _rod(2, 10000)
    explicit = content.replace("*STATIC", "*STATIC\n1., 1.")
    assert parse_model(explicit).normalized == parse_model(content).normalized
    with pytest.raises(InvalidModel):
        parse_model(content.replace("ROOT,1,3", "1,1,3\n2,1,3"))
    with pytest.raises(InvalidModel):
        parse_model(content.replace("*STATIC", "*STATIC\n0.1, 1."))


def test_normalized_without_launch(tmp_path: Path) -> None:
    content = "\ufeff" + TET.replace("\n", "\r\n")
    deck = parse_model(content)
    assert deck.normalized == parse_model(TET).normalized
    assert b"999999999" not in deck.normalized and b"888888888" not in deck.normalized
    assert b"\n1,1,2,3,4\n" in deck.normalized
    assert b"Steel" not in deck.normalized and b"never" not in deck.normalized
    assert len(deck.fixed) == 9
    with (
        patch.object(subprocess, "Popen") as launch,
        client_for(tmp_path, tmp_path / "ccx.exe") as client,
    ):
        model = client.post(MODELS, json=POST | {"content": content}).json()
        assert model["input_sha256"] == sha256(content.encode()).hexdigest()
        assert model["normalized_sha256"] == sha256(deck.normalized).hexdigest()
        assert (model["nodes"], model["elements"], model["element_types"]) == (
            4,
            1,
            ["C3D4"],
        )
        assert (model["analysis"], model["modes"]) == ("frequency", 2)
        assert client.get(JOBS).json() == {"jobs": []}
        path = f"{MODELS}/{model['model_id']}/jobs"
        assert client.post(path, json={"request_id": "new"}).status_code == 409
        assert client.get(JOBS).json() == {"jobs": []}
        launch.assert_not_called()
    with closing(sqlite3.connect(tmp_path / "model-jobs" / "models.sqlite3")) as db:
        assert db.execute("SELECT source,normalized FROM models").fetchone() == (
            content.encode(),
            deck.normalized,
        )
    assert not (tmp_path / "jobs").exists()


def test_only_json_and_valid_fields(tmp_path: Path) -> None:
    work = tmp_path / "work"
    with client_for(work, tmp_path / "ccx.exe") as client:
        for invalid in [
            {},
            [],
            POST | {"cmd": "anything"},
            POST | {"solver": "x"},
            POST | {"name": "..\\x"},
            POST | {"name": "c:abc"},
            POST | {"name": "a/b"},
            POST | {"name": 0},
            POST | {"name": " "},
            POST | {"content": 1},
            POST | {"content": "*INCLUDE,INPUT=x.inp"},
            POST | {"content": ""},
        ]:
            assert client.post(MODELS, json=invalid).status_code == 422
        for raw in (
            b"\xff",
            b"{" * 1500,
            b'{"name":"a","name":"b","content":"x"}',
            b'{"name":"a","content":"\\ud800"}',
        ):
            assert client.post(MODELS, content=raw, headers=JSON).status_code == 422
        assert client.post(MODELS, content=json.dumps(POST)).status_code == 422
        assert client.post(MODELS + "?path=x", json=POST).status_code == 422
        assert (
            client.post(
                MODELS, json=POST | {"content": "a" * (model_input.MAX_INPUT + 1)}
            ).status_code
            == 413
        )
        assert (
            client.post(
                MODELS, content=b"a" * (2 * model_input.MAX_INPUT + 1), headers=JSON
            ).status_code
            == 413
        )
        path = MODELS + "/missing/jobs"
        for invalid in (
            POST,
            {},
            {"request_id": "a", "content": TET},
            {"request_id": "../job"},
        ):
            assert client.post(path, json=invalid).status_code == 422
        assert client.post(path, json={"request_id": "r"}).status_code == 404
        assert client.get(JOBS + "/missing").status_code == 404
        assert client.get(JOBS).json() == {"jobs": []}
    assert not work.exists()


@pytest.fixture
def fake(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    solver = tmp_path / "ccx.exe"
    solver.write_bytes(b"test double")
    monkeypatch.setattr(r05, "SOLVER_SHA256", r05.digest(solver))
    return solver


def test_shared_worker_recheck_and_idempotence(tmp_path: Path, fake: Path) -> None:
    work = tmp_path / "isolated"
    request = {"request_id": "AC-037"}
    block = Event()
    prior = jobs._worker.submit(block.wait, 30)
    with patch.object(subprocess, "Popen") as launch, client_for(work, fake) as client:
        process = launch.return_value.__enter__.return_value
        process.pid = 123
        process.wait.return_value = 7
        try:
            path = endpoint(client)
            with ThreadPoolExecutor(8) as pool:
                results = list(
                    pool.map(lambda _: client.post(path, json=request).json(), range(8))
                )
            assert all(job == results[0] for job in results)
            first = results[0]
            assert first["status"] == "queued" and first["run_id"] is None
            assert client.post(endpoint(client), json=request).status_code == 409
            retry = client.post(path, json={"request_id": "new"}).json()
            assert retry["previous_job_id"] == first["job_id"]
            assert retry["ticket_id"] != first["ticket_id"]
            # 即使已有残留目录或文件，也不得在其中启动或覆盖。
            leftover = work / "model-jobs" / retry["job_id"] / "run"
            leftover.mkdir()
            (leftover / "mod.inp").write_bytes(b"leftover")
            launch.assert_not_called()
        finally:
            block.set()
            prior.result(5)
        failed = poll(client, first["job_id"], "failed")
        assert failed["exit_code"] == 7 and failed["run_id"]
        assert failed["frequencies_hz"] == [] and failed["max_displacement"] is None
        assert poll(client, retry["job_id"], "failed")["run_id"] is None
        assert (leftover / "mod.inp").read_bytes() == b"leftover"
        assert launch.call_args.args == ([str(fake), "-i", "mod"],)
        assert not launch.call_args.kwargs.get("shell")
        assert client.post(path, json=request).json() == failed
        with client_for(work, fake) as reopened:
            assert reopened.post(path, json=request).json() == failed
        with client_for(tmp_path / "other", fake) as other:
            assert other.get(JOBS).json() == {"jobs": []}
            assert other.post(path, json=request).status_code == 404
        launch.assert_called_once()


@pytest.mark.parametrize("target", ["source", "normalized", "solver"])
def test_changed_input_never_starts(tmp_path: Path, fake: Path, target: str) -> None:
    block = Event()
    prior = jobs._worker.submit(block.wait, 30)
    with (
        patch.object(subprocess, "Popen") as launch,
        client_for(tmp_path, fake) as client,
    ):
        try:
            path = endpoint(client)
            job = client.post(path, json={"request_id": "held"}).json()
            if target == "solver":
                fake.write_bytes(b"changed")
            else:
                with (
                    closing(
                        sqlite3.connect(tmp_path / "model-jobs" / "models.sqlite3")
                    ) as db,
                    db,
                ):
                    db.execute(
                        f"UPDATE models SET {target}=?", (b"*INCLUDE, INPUT=evil",)
                    )
        finally:
            block.set()
            prior.result(5)
        assert poll(client, job["job_id"], "failed")["run_id"] is None
        launch.assert_not_called()


def test_timeout_and_partial_output(tmp_path: Path, fake: Path) -> None:
    with (
        patch.object(subprocess, "Popen") as launch,
        client_for(tmp_path, fake) as client,
    ):
        process = launch.return_value.__enter__.return_value
        process.pid = 123
        process.wait.side_effect = [
            subprocess.TimeoutExpired("mod", model_run.TIMEOUT),
            1,
            0,
        ]
        path = endpoint(client)
        for request, status in (("timeout", "failed"), ("partial", "incomplete")):
            job = client.post(path, json={"request_id": request}).json()
            receipt = poll(client, job["job_id"], status)
            assert receipt["frequencies_hz"] == [] and receipt["run_id"]
        process.kill.assert_called_once()


def test_lost_dispatch_after_process_restart(tmp_path: Path, fake: Path) -> None:
    # 用独立解释器模拟持久化完成后、调度前服务退出。
    script = """
import sys
from pathlib import Path
from unittest.mock import patch
from vibe_engineering.solver import jobs,r05
from vibe_engineering.solver.model_jobs import ModelQueue
root,solver=map(Path,sys.argv[1:])
r05.SOLVER_SHA256=r05.digest(solver)
queue=ModelQueue(root,solver)
model=queue.freeze('tet.inp',sys.stdin.read())
with patch.object(jobs._worker,'submit'):
    print(queue.submit(model.model_id,'lost').model_dump_json())
"""
    completed = subprocess.run(
        [sys.executable, "-B", "-X", "utf8", "-c", script, str(tmp_path), str(fake)],
        input=TET,
        capture_output=True,
        encoding="utf-8",
        check=True,
        timeout=30,
    )
    job = json.loads(completed.stdout)
    with (
        patch.object(subprocess, "Popen") as launch,
        client_for(tmp_path, fake) as client,
    ):
        path = f"{MODELS}/{job['model_id']}/jobs"
        resumed = client.post(path, json={"request_id": "lost"}).json()
        assert resumed["status"] == "unknown"
        assert resumed["ticket_id"] == job["ticket_id"] and resumed["run_id"] is None
        assert client.get(JOBS).json() == {"jobs": [resumed]}
        launch.assert_not_called()


def _rod(count: int, load: float | None = None) -> str:
    """第 12 章 S01/S02。1 m，10 mm 方截面，泊松比为零。"""
    lines = ["*NODE,NSET=ALL"]
    for i in range(count + 1):
        for j, yz in enumerate(("0,0", ".01,0", ".01,.01", "0,.01"), 1):
            lines.append(f"{4 * i + j},{i / count},{yz}")
    lines.append("*ELEMENT, TYPE=C3D8, ELSET=ROD")
    for i in range(count):
        conn = [4 * i + j for j in (1, 5, 6, 2, 4, 8, 7, 3)]
        lines.append(",".join(map(str, [i + 1, *conn])))
    lines.extend(
        [
            "*NSET,NSET=ROOT",
            "1,2,3,4",
            "*MATERIAL, NAME=MAT",
            "*ELASTIC",
            "2e11,0",
            "*SOLID SECTION,ELSET=ROD,MATERIAL=MAT",
        ]
    )
    if load is None:
        lines[-1:-1] = ["*DENSITY", "8000"]
        lines.extend(["*BOUNDARY", "ALL,2,3", "ROOT,1", "*STEP", "*FREQUENCY", "3"])
    else:
        lines.extend(["*BOUNDARY", "ROOT,1,3", "*STEP", "*STATIC", "*CLOAD"])
        lines.extend(f"{4 * count + j},1,{load / 4}" for j in range(1, 5))
    return "\n".join([*lines, "*NODE FILE", "U", "*END STEP", ""])


@pytest.fixture
def ccx() -> Path:
    if not os.getenv("VE_MODELS_CCX"):
        pytest.skip("设置 VE_MODELS_CCX 以启用 CalculiX 2.24 实机验证")
    return Path(os.environ["VE_MODELS_CCX"])


def _real_job(client: TestClient, name: str, content: str) -> dict[str, Any]:
    response = client.post(MODELS, json={"name": name + ".inp", "content": content})
    assert response.status_code == 200, response.text
    model = response.json()
    path = f"{MODELS}/{model['model_id']}/jobs"
    submitted = client.post(path, json={"request_id": name})
    assert submitted.status_code == 200, submitted.text
    queued = submitted.json()
    assert queued["status"] == "queued" and queued["run_id"] is None
    job = poll(client, queued["job_id"], "completed")
    assert job["input_sha256"] == sha256(content.encode()).hexdigest()
    assert (
        job["normalized_sha256"] == sha256(parse_model(content).normalized).hexdigest()
    )
    assert (
        job["solver_sha256"] == r05.SOLVER_SHA256
        and job["input_sha256"] not in r05.INPUTS
    )
    assert job["pid"] and job["run_id"] and job["exit_code"] == 0
    assert client.post(path, json={"request_id": name}).json() == job
    print(
        job["name"],
        job["ticket_id"],
        job["run_id"],
        job["frequencies_hz"],
        job["max_displacement"],
        job["reaction_force"],
    )
    return job


def test_ccx_rod_and_tetra_restart(tmp_path: Path, ccx: Path) -> None:
    work = tmp_path / "实算 工作区"
    with client_for(work, ccx) as client:
        tetra = _real_job(client, "tetra", TET)
        denser = _real_job(client, "tetra-heavy", TET.replace("7850", "31400"))
        assert len(tetra["frequencies_hz"]) == 2
        assert denser["frequencies_hz"] == pytest.approx(
            [f / 2 for f in tetra["frequencies_hz"]], rel=2e-6
        )
        # 固定自由杆轴向解析频率 (2n-1)*sqrt(E/rho)/(4L)，细网格相对误差小于 1%。
        reference = [1250, 3750, 6250]
        errors = []
        for n in (20, 40, 80):
            job = _real_job(client, f"S02-{n}", _rod(n))
            values = job["frequencies_hz"]
            errors.append(
                max(abs(x / y - 1) for x, y in zip(values, reference, strict=True))
            )
        assert errors[0] > errors[1] > errors[2] and errors[2] < 0.01
        for load in (10000, 5000):
            axial = _real_job(client, f"S01-{load}", _rod(2, load))
            assert axial["frequencies_hz"] == []
            assert axial["max_displacement"] == pytest.approx(
                load / (2e11 * 0.0001), rel=0.005
            )
            assert axial["reaction_force"] == pytest.approx(
                [-load, 0, 0], abs=load * 0.001
            )
        path = f"{MODELS}/{tetra['model_id']}/jobs"
        new = client.post(path, json={"request_id": "recalculate"}).json()
        rerun = poll(client, new["job_id"], "completed")
        assert rerun["previous_job_id"] == tetra["job_id"]
        assert (
            rerun["run_id"] != tetra["run_id"]
            and rerun["ticket_id"] != tetra["ticket_id"]
        )
        assert rerun["frequencies_hz"] == tetra["frequencies_hz"]
        records = client.get(JOBS).json()
        assert len(records["jobs"]) == 8
    assert not (work / "jobs").exists()
    # 跨解释器查询和重送，不启动任何求解进程。
    script = """
import sys,json
from pathlib import Path
from fastapi import FastAPI
from fastapi.testclient import TestClient
from unittest.mock import patch
from vibe_engineering.api.models import model_router
app=FastAPI()
app.include_router(model_router(Path(sys.argv[1]),Path(sys.argv[2])))
with patch("subprocess.Popen") as launch, TestClient(app) as client:
    history=client.get("/api/personal/model-jobs").json()
    replay=client.post(sys.argv[3],json={"request_id":"tetra"}).json()
    launch.assert_not_called()
    print(json.dumps([history,replay]))
"""
    out = subprocess.run(
        [sys.executable, "-B", "-X", "utf8", "-c", script, str(work), str(ccx), path],
        capture_output=True,
        check=True,
        timeout=30,
    )
    assert json.loads(out.stdout) == [records, tetra]
    (tmp_path / "receipts.json").write_text(
        json.dumps(records, ensure_ascii=False, indent=2), encoding="utf-8"
    )


def test_ccx_evidence_integrity(tmp_path: Path, ccx: Path) -> None:
    with client_for(tmp_path, ccx) as client:
        first = _real_job(client, "first", TET)
        second = _real_job(client, "second", _rod(2, 10000))
        for job in (first, second):
            folder = tmp_path / "model-jobs" / job["job_id"]
            run = folder / "run"
            url = f"{JOBS}/{job['job_id']}"
            for evidence in [
                folder / "source.inp",
                run / "mod.inp",
                run / "started.json",
                run / "mod.dat",
                run / "ccx.log",
                run / "mod.frd",
            ]:
                original = evidence.read_bytes()
                evidence.write_bytes(original[:-1])
                try:
                    bad = client.get(url).json()
                    assert bad["status"] == "incomplete" and bad["frequencies_hz"] == []
                    assert (
                        bad["max_displacement"] is None and bad["reaction_force"] == []
                    )
                finally:
                    evidence.write_bytes(original)
                assert client.get(url).json() == job
        root = tmp_path / "model-jobs"
        frd = (root / first["job_id"] / "run" / "mod.frd").read_bytes()
        for damaged in (
            frd.replace(b"1PMODE", b"1PXXXX", 1),
            frd.replace(b"1.00000E+00", b"2.00000E+00", 1),
            frd.partition(b"    1PSTEP")[0] + b" 9999",
        ):
            with pytest.raises(ValueError):
                model_run._fields(damaged, parse_model(TET), first["frequencies_hz"])
        dat = (root / second["job_id"] / "run" / "mod.dat").read_bytes()
        static = parse_model(_rod(2, 10000))
        vectors = model_run._fields(
            (root / second["job_id"] / "run" / "mod.frd").read_bytes(), static, []
        )
        with pytest.raises(ValueError):
            model_run._static(
                dat.replace(b"-2.500000E+03", b"-1.000000E+03"), static, vectors
            )


def test_ccx_quadratic_tetra_and_free_modes(tmp_path: Path, ccx: Path) -> None:
    quadratic = TET.replace(
        "*ELEMENT, TYPE=C3D4",
        """5,0.5,0,0
6,0.5,0.5,0
7,0,0.5,0
8,0,0,0.5
9,0.5,0,0.5
10,0,0.5,0.5
*ELEMENT, TYPE=C3D10""",
    ).replace("1,2,3,999999999", "1,2,3,999999999,5,6,7,8,9,10")
    free = quadratic.replace("*Boundary\nFace,1,3,0\n", "").replace(
        "*Frequency\n2", "*Frequency\n10"
    )
    with client_for(tmp_path, ccx) as client:
        job = _real_job(client, "tetra10", quadratic)
        assert job["element_types"] == ["C3D10"] and job["constrained_dofs"] == 9
        result = _real_job(client, "free", free)
        modes = result["frequencies_hz"]
        assert len(modes) == 10 and 0 <= max(modes[:6]) < 1e-4 * modes[6]
        assert "刚体" in result["message"] and result["constrained_dofs"] == 0
