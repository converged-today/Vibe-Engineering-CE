"""力学作业与归档边界。合成适配器故障注入和可选原生静力复验。"""

import asyncio
import json
import os
import subprocess
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from pathlib import Path
from threading import Event
from typing import ClassVar
from unittest.mock import Mock

import pytest
from pydantic import BaseModel, ConfigDict, ValidationError
from vibe_engineering.solver import jobs, mechanics_jobs, model_run, r05, step_mesh
from vibe_engineering.solver.contact_jobs import _receipt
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


class _StaticResults(_Results):
    frd_sha256: str


class _FieldData(_Strict):
    frd_sha256: str
    nodes: int
    elements: int
    sample: int


class _Synthetic:
    Candidate = _Candidate
    Conditions = _Conditions
    Frozen = _Frozen
    Results = _Results
    FieldData = _FieldData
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
        result = _Results(
            max_displacement_mm=0.05, balance_error=0, history=[{"pressure": 0.03}]
        )
        if self.kind == "statics":
            return _StaticResults(
                **result.model_dump(),
                frd_sha256=sha256((run / "mod.frd").read_bytes()).hexdigest(),
            )
        return result

    def read_field(self, run: Path, model: _Frozen, deck: Deck) -> _FieldData:
        assert self.kind == "statics"
        assert (run / "mod.inp").read_bytes() == deck.normalized
        assert sha256(deck.normalized).hexdigest() == model.input_sha256
        raw = (run / "mod.frd").read_bytes()
        return _FieldData(
            frd_sha256=sha256(raw).hexdigest(),
            nodes=len(deck.points),
            elements=len(deck.cells),
            sample=int(raw),
        )

    def precision(self, run: Path, model: _Frozen, deck: Deck) -> dict[str, object]:
        assert self.kind in ("gap", "clamp")
        assert (run / "mod.inp").read_bytes() == deck.normalized
        assert sha256(deck.normalized).hexdigest() == model.input_sha256
        return {
            "region": "复核选区",
            "metrics": [{"key": "peak", "value": int((run / "mod.frd").read_bytes())}],
            "details": [self.kind],
        }


class _Lab:
    def __init__(
        self, root: Path, requested_size_mm: float = 0.0, strategy: str | None = None
    ):
        self.root = root
        self.solver = root / "ccx.exe"
        self.calls: list[bytes] = []
        self.fault = ""
        step = b"synthetic source"
        mesh = b"synthetic mesh"
        solids = 2 if strategy in step_mesh.REFINED else 1
        topo = json.dumps(
            {
                "schema": 1,
                "mesh_sha256": sha256(mesh).hexdigest(),
                "faces": [{}] * solids,
            }
        ).encode()
        source = sha256(step).hexdigest()
        self.mesh_id = step_mesh._identity(
            source, requested_size_mm, 1, 5, strategy=strategy
        )
        self.folder = step_mesh.mesh_root(root) / self.mesh_id
        self.folder.mkdir(parents=True)
        self.summary = MeshSummary(
            nodes=4,
            elements=1,
            solids=solids,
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
            requested_size_mm=requested_size_mm,
            strategy=strategy,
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
                raw = str(len(self.calls)) if name == "mod.frd" else name
                (run / name).write_bytes(raw.encode())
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


@pytest.fixture
def manual(lab: _Lab, monkeypatch: pytest.MonkeyPatch) -> _Lab:
    source = _Lab(lab.root, requested_size_mm=1.0, strategy="default")
    monkeypatch.setattr(model_run, "solve", source.solve)
    return source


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
    assert len(ids) == 8 and len(lab.calls) == 16


@pytest.mark.parametrize("kind", mechanics_jobs.VALIDATABLE)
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


def test_static_field_is_read_only_and_bound_to_one_run(lab: _Lab) -> None:
    q = lab.queue("statics")
    key = lab.freeze("statics")
    first = _result(q, q.submit(key, "first"))
    second = _result(q, q.submit(key, "second"))
    assert first.run_id != second.run_id
    # 本机网格已删除，给定作业仍应从其独立冻结库重建。禁止回退到最近一次运行。
    (lab.folder / "mesh.inp").unlink()
    before = {p: p.read_bytes() for p in q.root.rglob("*") if p.is_file()}
    for index, ticket in enumerate((first, second), 1):
        digest = sha256(str(index).encode()).hexdigest()
        assert ticket.results and digest == ticket.results["frd_sha256"]
        assert lab.queue("statics").field(ticket.job_id) == {
            "job_id": ticket.job_id,
            "run_id": ticket.run_id,
            "model_id": key,
            "mesh_id": ticket.mesh_id,
            "input_sha256": ticket.input_sha256,
            "frd_sha256": digest,
            "field": {"frd_sha256": digest, "nodes": 4, "elements": 1, "sample": index},
        }
    for ref in ("", "job-" + "0" * 32, "../" + first.job_id, first.job_id + "/run"):
        with pytest.raises(LookupError):
            q.field(ref)
    with pytest.raises(LookupError):
        lab.queue("joint").field(first.job_id)
    assert before == {p: p.read_bytes() for p in q.root.rglob("*") if p.is_file()}
    assert len(lab.calls) == 2


def test_static_field_rejects_unfinished_and_failed_job(lab: _Lab) -> None:
    q = lab.queue("statics")
    key = lab.freeze("statics")
    hold = Event()
    jobs._worker.submit(hold.wait, 15)
    lab.fault = "exit"
    try:
        t = q.submit(key, "pending")
        with pytest.raises(Conflict):
            q.field(t.job_id)
    finally:
        hold.set()
        _drain()
    failed = q.read(t.job_id)[0]
    assert failed.status == "failed" and "mod.frd" in failed.outputs_sha256
    with pytest.raises(Conflict):
        q.field(t.job_id)


def test_static_field_detects_swaps_and_partial_archives(
    lab: _Lab, monkeypatch: pytest.MonkeyPatch
) -> None:
    q = lab.queue("statics")
    first = _result(q, q.submit(lab.freeze("statics"), "first"))
    new = q.freeze(lab.params("statics") | {"force_n": 3.0})
    second = _result(q, q.submit(new.model_dump()["model_id"], "next"))
    src = q.root / first.job_id
    other = q.root / second.job_id

    def blocked(*args: object) -> None:
        pytest.fail("未核验的归档不能进入静力场读取器")

    monkeypatch.setattr(_Synthetic, "read_field", blocked)
    for name in (
        "ticket.bin",
        "run/mod.inp",
        "run/started.json",
        "run/mod.frd",
        "run/finished.sha256",
    ):
        original = (src / name).read_bytes()
        swapped = (other / name).read_bytes()
        assert original != swapped
        (src / name).write_bytes(swapped)
        with pytest.raises(Conflict):
            q.field(first.job_id)
        (src / name).write_bytes(original)
    for path in (
        _receipt(src),
        q.root / first.model_id / "input.inp",
        src / "run/mod.dat",
        src / "run/mod.frd",
    ):
        original = path.read_bytes()
        path.unlink()
        with pytest.raises(Conflict):
            q.field(first.job_id)
        path.write_bytes(original)
    assert q.read(first.job_id) == [first]
    # 共享工作区的权限可能禁止创建硬链接，模拟系统返回多链接计数。
    lstat = Path.lstat

    def linked(path: Path) -> os.stat_result | Mock:
        info = lstat(path)
        if path != src / "run/mod.frd":
            return info
        return Mock(
            st_mode=info.st_mode, st_file_attributes=0, st_nlink=2, st_size=info.st_size
        )

    monkeypatch.setattr(Path, "lstat", linked)
    with pytest.raises(Conflict):
        q.field(first.job_id)


def test_static_field_rejects_mismatched_summary(lab: _Lab) -> None:
    q = lab.queue("statics")
    ticket = _result(q, q.submit(lab.freeze("statics"), "once"))
    folder = q.root / ticket.job_id
    assert ticket.results
    ticket.results["frd_sha256"] = "0" * 64
    record = ticket.record()
    (folder / "ticket.bin").write_bytes(record)
    (folder / "run/finished.sha256").write_bytes(record[:32])
    assert q.read(ticket.job_id)[0].status == "incomplete"
    with pytest.raises(Conflict):
        q.field(ticket.job_id)


@pytest.mark.parametrize(
    "fault", ("frd_sha256", "nodes", "elements", "changed", "parse")
)
def test_static_field_checks_parser_and_concurrent_change(
    lab: _Lab, monkeypatch: pytest.MonkeyPatch, fault: str
) -> None:
    q = lab.queue("statics")
    ticket = _result(q, q.submit(lab.freeze("statics"), "once"))
    reader = _Synthetic.read_field

    def broken(self: _Synthetic, run: Path, model: _Frozen, deck: Deck) -> _FieldData:
        result = reader(self, run, model, deck)
        if fault == "changed":
            (run / "mod.dat").write_bytes(b"concurrent")
        elif fault == "parse":
            raise InvalidModel("private path")
        else:
            setattr(result, fault, "f" * 64 if fault == "frd_sha256" else 7)
        return result

    monkeypatch.setattr(_Synthetic, "read_field", broken)
    with pytest.raises(Conflict, match="静力场"):
        q.field(ticket.job_id)


@pytest.mark.parametrize("kind", ("gap", "clamp"))
def test_precision_keeps_original_job_and_manual_mesh(
    manual: _Lab, monkeypatch: pytest.MonkeyPatch, kind: Kind
) -> None:
    q = manual.queue(kind)
    model_id = manual.freeze(kind)
    first = _result(q, q.submit(model_id, "first"))
    second = _result(q, q.submit(model_id, "second"))
    before = {p: p.read_bytes() for p in q.root.parent.rglob("*") if p.is_file()}
    monkeypatch.setattr(r05, "check_solver", Mock(side_effect=AssertionError))
    for n, ticket in enumerate((first, second), 1):
        assert manual.queue(kind).precision(ticket.job_id) == {
            "job": ticket.model_dump(mode="json"),
            "precision": {
                "region": "复核选区",
                "metrics": [{"key": "peak", "value": n}],
                "details": [kind],
            },
            "source_sha256": sha256(b"synthetic source").hexdigest(),
            "mesh_size_mm": 1.0,
            "mesh_options": {
                "order": 1,
                "fineness": 5,
                "element_type": "C3D4",
                "gmsh_version": step_mesh.GMSH_VERSION,
                "strategy": "default",
                "source_unit": "mm",
            },
        }
    for ref in ("", "../" + first.job_id, first.job_id + "/run", "job-" + "0" * 32):
        with pytest.raises(LookupError):
            q.precision(ref)
    for other in mechanics_jobs.KINDS:
        if other != kind:
            with pytest.raises(LookupError):
                manual.queue(other).precision(first.job_id)
    assert before == {
        p: p.read_bytes() for p in q.root.parent.rglob("*") if p.is_file()
    }
    assert len(manual.calls) == 2


@pytest.mark.parametrize("kind", ("gap", "clamp"))
def test_refined_profile_is_bound_to_mesh_and_frozen_job(
    manual: _Lab, monkeypatch: pytest.MonkeyPatch, kind: Kind
) -> None:
    strategy = kind + "-refined"
    refined = _Lab(manual.root, requested_size_mm=1.0, strategy=strategy)
    monkeypatch.setattr(model_run, "solve", refined.solve)
    assert manual.mesh_id == step_mesh._identity(manual.summary.input_sha256, 1.0, 1, 5)
    assert manual.mesh_id != refined.mesh_id
    q = refined.queue(kind)
    key = refined.freeze(kind)
    ticket = _result(q, q.submit(key, "refined"))
    assert ticket.status == "completed"
    assert q.model(key).model_dump(mode="json") == ticket.model
    options = q.precision(ticket.job_id)["mesh_options"]
    assert isinstance(options, dict) and options["strategy"] == strategy
    # 改成自动尺寸或改回普通设置再重写摘要，均与该票据的网格身份不符。
    snapshot = q.root / key
    for change in (
        {"requested_size_mm": 0.0},
        {"order": 2},
        {"strategy": "default"},
        {"solids": 1},
        {"element_type": "C3D10"},
    ):
        raw = refined.summary.model_copy(update=change).model_dump_json().encode()
        (snapshot / "summary.json").write_bytes(raw)
        (snapshot / "summary.sha256").write_bytes(sha256(raw).digest())
        assert q.read(ticket.job_id)[0].status == "incomplete"
        with pytest.raises(Conflict):
            q.precision(ticket.job_id)


def test_precision_requires_completed_job_and_manual_size(
    lab: _Lab, monkeypatch: pytest.MonkeyPatch
) -> None:
    q = lab.queue("gap")
    key = lab.freeze("gap")
    hold = Event()
    jobs._worker.submit(hold.wait, 15)
    monkeypatch.setattr(_Synthetic, "precision", Mock(side_effect=AssertionError))
    try:
        pending = q.submit(key, "auto")
        with pytest.raises(Conflict):
            q.precision(pending.job_id)
    finally:
        hold.set()
        _drain()
    assert q.read(pending.job_id)[0].status == "completed"
    with pytest.raises(InvalidModel, match="手动"):
        q.precision(pending.job_id)
    lab.fault = "exit"
    failed = _result(q, q.submit(key, "failed"))
    with pytest.raises(Conflict):
        q.precision(failed.job_id)


def test_precision_rejects_damaged_source_and_archives_before_extract(
    manual: _Lab, monkeypatch: pytest.MonkeyPatch
) -> None:
    q = manual.queue("clamp")
    key = manual.freeze("clamp")
    t = _result(q, q.submit(key, "original"))
    job = q.root / t.job_id
    monkeypatch.setattr(_Synthetic, "extract", Mock(side_effect=AssertionError))
    for path in (
        manual.folder / "input.step",
        manual.folder / "mesh.inp",
        manual.folder / "topology.json",
        manual.folder / "summary.sha256",
        q.root / key / "input.step",
        q.root / key / "input.inp",
        _receipt(job),
        job / "ticket.bin",
        job / "run/started.json",
        job / "run/finished.sha256",
        job / "run/mod.inp",
        *(job / "run" / name for name in t.outputs_sha256),
    ):
        original = path.read_bytes()
        path.write_bytes(b"changed")
        with pytest.raises(Conflict):
            q.precision(t.job_id)
        path.write_bytes(original)
    assert q.read(t.job_id) == [t]
    # 同一 STEP、同一参数重建的另一份合法网格，不能代替该次作业的冻结网格。
    raw = b"replacement mesh"
    manual.summary.mesh_sha256 = sha256(raw).hexdigest()
    topo = json.dumps(
        {"schema": 1, "mesh_sha256": manual.summary.mesh_sha256, "faces": [{}]}
    ).encode()
    manual.summary.topology_sha256 = sha256(topo).hexdigest()
    (manual.folder / "mesh.inp").write_bytes(raw)
    (manual.folder / "topology.json").write_bytes(topo)
    manual.save_summary()
    assert q.detect(t.mesh_id).model_dump()["mesh_sha256"] == manual.summary.mesh_sha256
    with pytest.raises(Conflict):
        q.precision(t.job_id)


@pytest.mark.parametrize(
    "change", [{"history": [{"pressure": 2.0}]}, {"balance_error": False}]
)
def test_precision_reextracts_archived_results_even_if_ticket_hash_matches(
    manual: _Lab, monkeypatch: pytest.MonkeyPatch, change: dict[str, object]
) -> None:
    q = manual.queue("gap")
    t = _result(q, q.submit(manual.freeze("gap"), "original"))
    assert t.results
    t.results.update(change)
    job = q.root / t.job_id
    (job / "ticket.bin").write_bytes(t.record())
    (job / "run/finished.sha256").write_bytes(t.record()[:32])
    assert q.read(t.job_id) == [t]
    monkeypatch.setattr(_Synthetic, "precision", Mock(side_effect=AssertionError))
    with pytest.raises(Conflict):
        q.precision(t.job_id)


@pytest.mark.parametrize(
    "fault", ("output", "job", "source", "nonfinite", "error", "missing")
)
def test_precision_rechecks_after_adapter(
    manual: _Lab, monkeypatch: pytest.MonkeyPatch, fault: str
) -> None:
    q = manual.queue("clamp")
    t = _result(q, q.submit(manual.freeze("clamp"), "original"))
    precision = _Synthetic.precision

    def changed(
        self: _Synthetic, run: Path, model: _Frozen, deck: Deck
    ) -> dict[str, object]:
        report = precision(self, run, model, deck)
        if fault == "output":
            (run / "mod.dat").write_bytes(b"changed")
        elif fault == "job":
            (run.parent / "ticket.bin").unlink()
        elif fault == "source":
            (manual.folder / "input.step").unlink()
        elif fault == "nonfinite":
            report["metrics"] = [{"value": float("nan")}]
        else:
            raise ValueError("private path")
        return report

    if fault == "missing":
        monkeypatch.delattr(_Synthetic, "precision")
    else:
        monkeypatch.setattr(_Synthetic, "precision", changed)
    with pytest.raises(Conflict) as error:
        q.precision(t.job_id)
    assert "private path" not in str(error.value) and len(manual.calls) == 1


def test_real_static_materials_and_gravity_survive_reopen(tmp_path: Path) -> None:
    gmsh, solver = os.getenv("VE_STEP_GMSH"), os.getenv("VE_V1_CCX")
    if not gmsh or not solver:
        pytest.skip("设置 VE_STEP_GMSH 和 VE_V1_CCX 以验证静力分体材料归档。")

    async def connected() -> bool:
        return False

    source = Path(__file__).parents[2] / "examples/personal-v1/statics-twins.step"
    q = MechanicsQueue(tmp_path, Path(solver), "statics")
    mesh = asyncio.run(
        step_mesh.create_mesh(
            q.meshes, Path(gmsh), source.read_bytes(), 5.0, 2, 5, connected
        )
    )
    candidate = q.detect(mesh.mesh_id).model_dump()
    settings: dict[str, object] = {
        "mesh_id": mesh.mesh_id,
        "candidate_sha256": candidate["candidate_sha256"],
        "materials": [
            {
                "body": 1,
                "name": "A",
                "source": "自定义",
                "young_mpa": 200000,
                "poisson": 0,
                "density_kg_m3": 7800,
            },
            {
                "body": 2,
                "name": "B",
                "source": "自定义",
                "curve": [
                    {
                        "temperature_c": 0,
                        "young_mpa": 120000,
                        "poisson": 0,
                        "density_kg_m3": 3000,
                    },
                    {
                        "temperature_c": 100,
                        "young_mpa": 80000,
                        "poisson": 0,
                        "density_kg_m3": 2000,
                    },
                ],
            },
        ],
        "temperature_c": 50,
        "gravity": {"acceleration_m_s2": -10, "direction": [-2, 0, 0]},
        "support_faces": [1, 7],
        "loads": [],
        "confirmed": True,
    }
    assert q.validate(settings) == settings
    frozen = q.freeze(settings).model_dump(mode="json")
    assert frozen["settings"] == settings
    assert frozen["resolved_materials"][1]["young_mpa"] == 100000
    assert frozen["applied_n"] == pytest.approx([2.06, 0, 0])
    original = q.submit(frozen["model_id"], "twins")
    jobs._worker.submit(lambda: None).result(timeout=120)
    reopened = MechanicsQueue(tmp_path, Path(solver), "statics")
    done = reopened.submit(frozen["model_id"], "twins")
    assert done.job_id == original.job_id and done.model == frozen
    assert done.status == "completed" and done.results
    assert reopened.field(done.job_id)["frd_sha256"] == done.results["frd_sha256"]
    other = q.freeze(settings | {"temperature_c": 75}).model_dump()
    assert (
        other["model_id"] != done.model_id
        and other["input_sha256"] != done.input_sha256
    )
    with pytest.raises(Conflict):
        q.submit(other["model_id"], "twins")
