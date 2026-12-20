"""AC-029/031/037/043 分段。合成适配器与进程，仅验证票据及归档边界。"""

import json
import subprocess
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from pathlib import Path
from threading import Event
from typing import ClassVar

import pytest
from pydantic import BaseModel, ConfigDict, ValidationError
from vibe_engineering.solver import jobs, mechanics_jobs, model_run, r05, step_mesh
from vibe_engineering.solver.mechanics_jobs import (
    Conflict,
    Kind,
    MechanicsQueue,
    Ticket,
)
from vibe_engineering.solver.model_input import Deck, InvalidModel
from vibe_engineering.solver.step_mesh import MeshSummary


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)


class _Candidate(_Strict):
    mesh_id: str
    mesh_sha256: str
    topology_sha256: str
    candidate_sha256: str


class _Conditions(_Strict):
    mesh_id: str
    candidate_sha256: str
    confirmed: bool
    force_n: float = 1.0


class _Frozen(_Candidate):
    model_id: str
    nodes: int
    elements: int
    constrained_dofs: int
    input_sha256: str
    settings: _Conditions


class _Results(_Strict):
    max_displacement_mm: float
    balance_error: float
    history: list[dict[str, float]]


class _Synthetic:
    Candidate = _Candidate
    Conditions = _Conditions
    Frozen = _Frozen
    Results = _Results
    OUTPUTS: ClassVar[dict[str, int]] = {
        name: 1 for name in ("ccx.log", "mod.dat", "mod.frd", "mod.sta", "mod.cvg")
    }

    def __init__(self, kind: Kind):
        self.kind = kind

    def detect(self, summary: MeshSummary, mesh: bytes, topology: bytes) -> _Candidate:
        return _Candidate(
            mesh_id=summary.mesh_id,
            mesh_sha256=sha256(mesh).hexdigest(),
            topology_sha256=sha256(topology).hexdigest(),
            candidate_sha256=sha256(self.kind.encode() + mesh + topology).hexdigest(),
        )

    def validate_settings(
        self, mesh_id: str, mesh: bytes, topology: bytes, settings: _Conditions
    ) -> None:
        assert mesh_id == settings.mesh_id and mesh == b"synthetic mesh"
        assert json.loads(topology)["mesh_sha256"] == sha256(mesh).hexdigest()
        if settings.force_n <= 0:
            raise InvalidModel("不支持的加载范围。")

    def build(
        self, summary: MeshSummary, mesh: bytes, topology: bytes, settings: _Conditions
    ) -> tuple[_Frozen, Deck]:
        candidate = self.detect(summary, mesh, topology)
        deck = Deck(
            b"controlled:" + settings.model_dump_json().encode(),
            "static",
            0,
            [(0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0)],
            [("C3D4", [1, 2, 3, 4])],
            {(1, 1)},
            {},
        )
        digest = sha256(deck.normalized).hexdigest()
        return _Frozen(
            **candidate.model_dump(),
            model_id=self.kind + "-" + digest,
            input_sha256=digest,
            settings=settings,
            nodes=4,
            elements=1,
            constrained_dofs=1,
        ), deck

    def extract(self, run: Path, model: _Frozen, deck: Deck) -> _Results:
        assert (run / "mod.inp").read_bytes() == deck.normalized
        assert sha256(deck.normalized).hexdigest() == model.input_sha256
        if (run / "mod.dat").read_bytes() != b"mod.dat":
            raise ValueError
        return _Results(
            max_displacement_mm=0.05, balance_error=0, history=[{"pressure": 0.03}]
        )


class _Lab:
    def __init__(self, root: Path):
        self.root = root
        self.solver = root / "ccx.exe"
        self.calls: list[bytes] = []
        self.fault = ""
        step = b"synthetic source"
        mesh = b"synthetic mesh"
        topo = json.dumps(
            {"schema": 1, "mesh_sha256": sha256(mesh).hexdigest(), "faces": [{}]}
        ).encode()
        source = sha256(step).hexdigest()
        self.mesh_id = step_mesh._identity(source, 0.0, 1, 5)
        self.folder = step_mesh.mesh_root(root) / self.mesh_id
        self.folder.mkdir(parents=True)
        self.summary = MeshSummary(
            nodes=4,
            elements=1,
            solids=1,
            size_mm=1.0,
            bounds_mm=[0.0, 0.0, 0.0, 1.0, 1.0, 1.0],
            min_quality=0.8,
            min_det_jac=0.2,
            worst_element=1,
            volume_mm3=0.1667,
            mesh_volume_mm3=0.1667,
            mesh_id=self.mesh_id,
            input_sha256=source,
            mesh_sha256=sha256(mesh).hexdigest(),
            topology_sha256=sha256(topo).hexdigest(),
            source_unit="mm",
            order=1,
            fineness=5,
            requested_size_mm=0.0,
            element_type="C3D4",
        )
        for name, raw in {
            "input.step": step,
            "mesh.inp": mesh,
            "topology.json": topo,
        }.items():
            (self.folder / name).write_bytes(raw)
        self.save_summary()

    def save_summary(self) -> None:
        raw = self.summary.model_dump_json().encode()
        (self.folder / "summary.json").write_bytes(raw)
        (self.folder / "summary.sha256").write_bytes(sha256(raw).digest())

    def queue(self, kind: Kind = "assembly") -> MechanicsQueue:
        return MechanicsQueue(self.root, self.solver, kind)

    def params(self, kind: Kind = "assembly") -> dict[str, object]:
        data = self.queue(kind).detect(self.mesh_id).model_dump()
        return {
            "mesh_id": self.mesh_id,
            "candidate_sha256": data["candidate_sha256"],
            "confirmed": True,
        }

    def freeze(self, kind: Kind = "assembly") -> str:
        return str(self.queue(kind).freeze(self.params(kind)).model_dump()["model_id"])

    def solve(
        self, solver: Path, folder: Path, deck: Deck, started: Callable[[int], None]
    ) -> int:
        assert self.solver == solver and not folder.is_relative_to(self.root)
        self.calls.append(deck.normalized)
        run = folder / "run"
        run.mkdir()
        (run / "mod.inp").write_bytes(deck.normalized)
        started(123)
        for name in _Synthetic.OUTPUTS:
            if name != self.fault:
                (run / name).write_bytes(name.encode())
        if self.fault == "timeout":
            raise subprocess.TimeoutExpired("synthetic", 1)
        if self.fault == "extract":
            (run / "mod.dat").write_bytes(b"incomplete")
        return 17 if self.fault == "exit" else 0


@pytest.fixture
def lab(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> _Lab:
    lab = _Lab(tmp_path / ("中文 与空格" * 14) / ("长路径" * 26))
    monkeypatch.setattr(mechanics_jobs, "_adapter", _Synthetic)
    monkeypatch.setattr(r05, "check_solver", lambda solver: None)
    monkeypatch.setattr(model_run, "solve", lab.solve)
    return lab


def _drain() -> None:
    jobs._worker.submit(lambda: None).result(timeout=12)


def _result(queue: MechanicsQueue, first: Ticket) -> Ticket:
    _drain()
    return queue.read(first.job_id)[0]


def test_independent_modes_replay_and_rerun(lab: _Lab) -> None:
    ids = set()
    legacy = {
        "assembly": "job-613c518826bb2cd89f7f8cc1bda2686c",
        "friction": "job-ca0faca819dfe5b76950064de45ab3fa",
    }
    for kind in mechanics_jobs.KINDS:
        q = lab.queue(kind)
        assert q.read() == []
        params = lab.params(kind)
        frozen = q.freeze(params)
        key = str(frozen.model_dump()["model_id"])
        assert frozen == q.model(key) == q.freeze(params)
        assert q.read() == []
        with ThreadPoolExecutor(4) as pool:
            tickets = list(pool.map(q.submit, [key] * 6, ["repeat"] * 6))
        first = tickets[0]
        assert len({t.ticket_id for t in tickets}) == 1
        t = _result(q, first)
        assert (t.kind, t.version) == (kind, 1)
        if kind in legacy:
            assert t.job_id == legacy[kind]
        for other in mechanics_jobs.KINDS:
            if other != kind:
                assert not lab.queue(other).read(t.job_id)
                with pytest.raises(LookupError):
                    lab.queue(other).model(key)
        ids.add(t.job_id)
        assert t.status == "completed" and t.results and t.run_id
        assert t.results["history"] == [{"pressure": 0.03}]
        assert t.model == frozen.model_dump(mode="json") and t.pid == 123
        assert (
            t.previous_job_id is None
            and t.outputs_sha256.keys() == _Synthetic.OUTPUTS.keys()
        )
        assert q.log(t.job_id) == {
            "job_id": t.job_id,
            "run_id": t.run_id,
            "text": "ccx.log",
        }
        restarted = lab.queue(kind)
        assert restarted.submit(key, "repeat") == t
        assert restarted.read() == [t]
        with pytest.raises(Conflict):
            q.submit("other", "repeat")
        second = _result(q, restarted.submit(key, "recompute"))
        assert second.previous_job_id == t.job_id and second.run_id != t.run_id
        assert second.status == "completed"
        assert sha256(lab.calls[-1]).hexdigest() == t.input_sha256
    assert len(ids) == 5 and len(lab.calls) == 10


@pytest.mark.parametrize("kind", ("spatial", "multifriction", "joint"))
def test_validate_reads_current_mesh_without_freezing(
    lab: _Lab, monkeypatch: pytest.MonkeyPatch, kind: Kind
) -> None:
    q = lab.queue(kind)
    params = lab.params(kind)
    untouched = {p.name: p.read_bytes() for p in lab.folder.iterdir()}

    def blocked(*args: object) -> None:
        pytest.fail("应用前复核不应进入冻结流程或访问求解程序")

    monkeypatch.setattr(_Synthetic, "build", blocked)
    monkeypatch.setattr(r05, "check_solver", blocked)
    assert q.validate(params) == params | {"force_n": 1.0}
    with pytest.raises(InvalidModel, match="加载范围"):
        q.validate(params | {"force_n": -1})
    with pytest.raises(InvalidModel, match="确认"):
        q.validate(params | {"confirmed": False})
    with pytest.raises(InvalidModel, match="候选"):
        q.validate(lab.params("friction"))
    assert untouched == {p.name: p.read_bytes() for p in lab.folder.iterdir()}
    (lab.folder / "topology.json").write_bytes(b"changed")
    with pytest.raises(Conflict):
        q.validate(params)
    assert not q.root.exists() and not lab.calls


def test_late_resend_is_bound_to_original_snapshot(lab: _Lab) -> None:
    q = lab.queue("multifriction")
    params = lab.params("multifriction")
    key = lab.freeze("multifriction")
    hold = Event()
    jobs._worker.submit(hold.wait, 15)
    try:
        queued = q.submit(key, "old")
        latest = q.freeze(params | {"force_n": 3.0})
        new_id = latest.model_dump()["model_id"]
        assert new_id != key
        with pytest.raises(Conflict):
            q.submit(new_id, "old")
        pending = q.submit(new_id, "new")
        assert q.submit(key, "old") == queued
        assert not lab.calls
    finally:
        hold.set()
        _drain()
    old = q.submit(key, "old")
    new = q.submit(new_id, "new")
    assert old.status == new.status == "completed"
    assert old.run_id != new.run_id and new.ticket_id == pending.ticket_id
    assert old.model == queued.model and new.model == latest.model_dump(mode="json")
    assert [sha256(data).hexdigest() for data in lab.calls] == [
        old.input_sha256,
        new.input_sha256,
    ]


def test_independent_receipt_cannot_move_between_kinds(lab: _Lab) -> None:
    source = lab.queue("assembly")
    t = _result(source, source.submit(lab.freeze(), "move"))
    other = lab.queue("joint")
    other.root.mkdir()
    receipt = next(source.root.glob("request-*.bin"))
    (other.root / receipt.name).write_bytes(receipt.read_bytes())
    with pytest.raises(Conflict):
        other.read(t.job_id)
    assert source.read(t.job_id) == [t]
    assert len(lab.calls) == 1


def test_changed_solver_before_dispatch_never_runs(
    lab: _Lab, monkeypatch: pytest.MonkeyPatch
) -> None:
    q = lab.queue("spatial")
    key = lab.freeze("spatial")
    hold = Event()
    jobs._worker.submit(hold.wait, 15)

    def replaced(_solver: Path) -> None:
        raise ValueError("changed")

    try:
        ticket = q.submit(key, "once")
        monkeypatch.setattr(r05, "check_solver", replaced)
    finally:
        hold.set()
        _drain()
    failed = q.submit(key, "once")
    assert failed.status == "failed" and failed.ticket_id == ticket.ticket_id
    assert not failed.run_id and not lab.calls
    with pytest.raises(Conflict, match="CalculiX"):
        q.submit(key, "new")


def test_joint_rejects_auxiliary_counts_in_the_solid_mesh(
    lab: _Lab, monkeypatch: pytest.MonkeyPatch
) -> None:
    q = lab.queue("joint")
    build = _Synthetic.build

    def incorrect(
        self: _Synthetic,
        summary: MeshSummary,
        mesh: bytes,
        topology: bytes,
        settings: _Conditions,
    ) -> tuple[_Frozen, Deck]:
        model, deck = build(self, summary, mesh, topology, settings)
        deck.points.append((0.0, 0.0, 5.0))
        model.nodes += 1
        return model, deck

    monkeypatch.setattr(_Synthetic, "build", incorrect)
    with pytest.raises(Conflict):
        q.freeze(lab.params("joint"))
    assert not q.root.exists() and not lab.calls


def test_confirmation_solver_and_generator_checks(
    lab: _Lab, monkeypatch: pytest.MonkeyPatch
) -> None:
    q = lab.queue()
    args = lab.params()
    with pytest.raises(InvalidModel):
        q.freeze(args | {"confirmed": False})
    with pytest.raises(InvalidModel):
        q.freeze(lab.params("friction"))
    with pytest.raises(InvalidModel):
        q.freeze(args | {"candidate_sha256": "4" * 64})
    with pytest.raises(ValidationError):
        q.freeze(args | {"input": "user file"})
    with pytest.raises(LookupError):
        q.detect("../outside")
    with pytest.raises(LookupError):
        q.model("../outside")
    with pytest.raises(LookupError):
        q.log("../outside")

    def missing(solver: Path) -> None:
        raise OSError

    monkeypatch.setattr(r05, "check_solver", missing)
    with pytest.raises(Conflict, match="CalculiX"):
        q.freeze(args)
    lab.summary.gmsh_version = "unsupported"
    lab.save_summary()
    with pytest.raises(Conflict, match="版本"):
        q.detect(lab.mesh_id)
    assert not lab.calls and not q.root.exists()


def test_archive_owns_source_and_regenerates_after_submit(lab: _Lab) -> None:
    q = lab.queue()
    key = lab.freeze()
    (lab.folder / "mesh.inp").unlink()
    assert q.model(key).model_dump()["model_id"] == key
    hold = Event()
    jobs._worker.submit(hold.wait, 10)
    try:
        first = q.submit(key, "queued")
        assert first == q.submit(key, "queued")
        # 连同元数据一起替换输入。只比对磁盘输入的摘要无法发现这项故障。
        frozen = q.root / key
        raw = b"changed after submit"
        model = json.loads((frozen / "model.json").read_bytes())
        model["input_sha256"] = sha256(raw).hexdigest()
        (frozen / "input.inp").write_bytes(raw)
        (frozen / "model.json").write_bytes(
            _Frozen.model_validate(model).model_dump_json().encode()
        )
    finally:
        hold.set()
        _drain()
    assert q.read()[0].status == "failed" and not lab.calls
    with pytest.raises(Conflict):
        q.submit(key, "recompute")


def test_missing_extractor_stops_before_dispatch(
    lab: _Lab, monkeypatch: pytest.MonkeyPatch
) -> None:
    q = lab.queue()
    key = lab.freeze()
    monkeypatch.delattr(_Synthetic, "extract")
    with pytest.raises(Conflict, match="读取器"):
        q.submit(key, "missing")
    assert q.read() == [] and not lab.calls


@pytest.mark.parametrize("bad_version", [None, 2])
def test_receipt_requires_known_version(lab: _Lab, bad_version: int | None) -> None:
    q = lab.queue()
    key = lab.freeze()
    _result(q, q.submit(key, "once"))
    receipt = next(q.root.glob("request-*.bin"))
    data = json.loads(receipt.read_bytes()[32:])
    if bad_version is None:
        del data["version"]
    else:
        data["version"] = bad_version
    raw = json.dumps(data).encode()
    receipt.write_bytes(sha256(raw).digest() + raw)
    with pytest.raises(Conflict):
        q.submit(key, "once")
    assert len(lab.calls) == 1


@pytest.mark.parametrize(
    ("fault", "status"),
    [
        ("timeout", "failed"),
        ("exit", "failed"),
        ("extract", "incomplete"),
        ("mod.frd", "incomplete"),
    ],
)
def test_failure_never_reuses_results(lab: _Lab, fault: str, status: str) -> None:
    q = lab.queue()
    key = lab.freeze()
    ok = _result(q, q.submit(key, "ok"))
    lab.fault = fault
    bad = _result(q, q.submit(key, "bad"))
    assert bad.status == status and bad.results is None
    assert q.log(bad.job_id)["run_id"] == bad.run_id
    assert q.read(ok.job_id) == [ok] and ok.results
    assert q.submit(key, "bad") == bad and len(lab.calls) == 2


@pytest.mark.parametrize(
    "name",
    [
        "topology.json",
        "summary.json",
        "mesh.inp",
        "input.step",
        "input.inp",
        "model.json",
        "run/started.json",
        "run/mod.inp",
        "run/ccx.log",
        "run/mod.frd",
        "run/finished.sha256",
    ],
)
def test_corrupt_snapshot_or_run_withholds_results(lab: _Lab, name: str) -> None:
    q = lab.queue("friction")
    key = lab.freeze("friction")
    ticket = _result(q, q.submit(key, "original"))
    assert ticket.status == "completed"
    if name.startswith("run/"):
        path = q.root / ticket.job_id / name
    else:
        path = q.root / key / name
    path.write_bytes(b"broken")
    bad = lab.queue("friction").submit(key, "original")
    assert bad.status == "incomplete" and bad.results is None and len(lab.calls) == 1
    if name in ("run/started.json", "run/ccx.log"):
        with pytest.raises(Conflict):
            q.log(bad.job_id)


def test_receipt_survives_job_loss(lab: _Lab) -> None:
    q = lab.queue()
    key = lab.freeze()
    t = _result(q, q.submit(key, "request"))
    (q.root / t.job_id).rename(q.root / "lost")
    assert q.read()[0].status == "unknown"
    assert q.submit(key, "request").ticket_id == t.ticket_id
    receipt = next(q.root.glob("request-*.bin"))
    receipt.write_bytes(b"broken")
    with pytest.raises(Conflict):
        q.submit(key, "request")
    assert len(lab.calls) == 1
