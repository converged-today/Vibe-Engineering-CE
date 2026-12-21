"""第 05 章 AC-037。用合成冻结内容和只记录请求的调度器验证资源预留。"""

import json
from collections.abc import Iterator
from pathlib import Path
from unittest.mock import Mock

import pytest
from test_contact import MID, _boxes, _params
from test_mechanics_jobs import _Lab, _Synthetic
from test_models import TET
from vibe_engineering.solver import (
    contact_geometry,
    contact_jobs,
    jobs,
    mechanics_jobs,
    model_jobs,
    r05,
)
from vibe_engineering.solver.contact import Conditions
from vibe_engineering.solver.scheduler import LocalScheduler, Resources


@pytest.fixture
def dispatcher(monkeypatch: pytest.MonkeyPatch) -> Iterator[Mock]:
    monkeypatch.setattr(r05, "check_solver", lambda _: None)
    monkeypatch.setattr(
        "subprocess.Popen", Mock(side_effect=AssertionError("禁止启动求解器"))
    )
    recorder = Mock(spec=LocalScheduler)
    try:
        yield recorder
    finally:
        for call in recorder.submit.call_args_list:
            call.kwargs["abandon"]()


def _reservation(recorder: Mock, disk_mib: int, *, uses_temp: bool = False) -> None:
    recorder.submit.assert_called_once()
    assert recorder.submit.call_args.kwargs["resources"] == Resources(
        cpu_threads=1, memory_mib=2048, disk_mib=disk_mib, uses_temp=uses_temp
    )


def _fixed_queue(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, dispatcher: Mock
) -> jobs.Queue:
    deck = tmp_path / "synthetic.inp"
    deck.write_bytes(b"synthetic R05")
    monkeypatch.setattr(r05, "INPUTS", {r05.digest(deck)})
    return jobs.Queue(tmp_path, tmp_path / "ccx.exe", deck, scheduler=dispatcher)


def test_fixed_model(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, dispatcher: Mock
) -> None:
    queue = _fixed_queue(tmp_path, monkeypatch, dispatcher)
    ticket = queue.submit("fixed")
    assert queue.submit("fixed") == ticket
    _reservation(dispatcher, 64)


def test_imported_model(tmp_path: Path, dispatcher: Mock) -> None:
    queue = model_jobs.ModelQueue(tmp_path, tmp_path / "ccx.exe", scheduler=dispatcher)
    model = queue.freeze("synthetic.inp", TET)
    ticket = queue.submit(model.model_id, "tet")
    assert queue.submit(model.model_id, "tet") == ticket
    _reservation(dispatcher, 128)


def test_contact_uses_system_temp(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, dispatcher: Mock
) -> None:
    mesh, topology = _boxes()
    raw = json.dumps(topology).encode()
    stack = contact_geometry.inspect(MID, mesh, raw)
    monkeypatch.setattr(contact_jobs, "read_stack", lambda *_: (stack, mesh, raw))
    queue = contact_jobs.ContactQueue(
        tmp_path, tmp_path / "ccx.exe", scheduler=dispatcher
    )
    model = queue.freeze(
        Conditions.model_validate(_params(stack.candidate.model_dump()))
    )
    ticket = queue.submit(model.model_id, "contact")
    assert queue.submit(model.model_id, "contact") == ticket
    _reservation(dispatcher, 256, uses_temp=True)


@pytest.mark.parametrize("kind", mechanics_jobs.KINDS)
def test_mechanics_budget_uses_adapter_limits(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    dispatcher: Mock,
    kind: mechanics_jobs.Kind,
) -> None:
    # 只使用各适配器的真实回读清单。冻结、提交和派发均使用隔离样本。
    limits = mechanics_jobs._adapter(kind).OUTPUTS
    monkeypatch.setattr(_Synthetic, "OUTPUTS", limits)
    monkeypatch.setattr(mechanics_jobs, "_adapter", _Synthetic)
    lab = _Lab(tmp_path)
    queue = mechanics_jobs.MechanicsQueue(
        lab.root, lab.solver, kind, scheduler=dispatcher
    )
    model_id = lab.freeze(kind)
    ticket = queue.submit(model_id, "mechanics")
    assert queue.submit(model_id, "mechanics") == ticket
    _reservation(
        dispatcher, 256 if kind in {"joint", "statics"} else 512, uses_temp=True
    )


def test_failed_admission_never_leaves_an_active_job(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, dispatcher: Mock
) -> None:
    queue = _fixed_queue(tmp_path, monkeypatch, dispatcher)
    dispatcher.submit.side_effect = ValueError("synthetic scheduler rejection")
    with pytest.raises(OSError):
        queue.submit("failed")
    assert queue.submit("failed").status == "unknown"
    dispatcher.submit.assert_called_once()
