"""第 07 章 AC-063–065。仅使用独立工作区和仓库内的离线 CLI。"""

from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from uuid import uuid4

import pytest
from test_agent_api import KEY, Workbench, _project
from test_agent_receipts import REQUEST, _lookup
from vibe_engineering.agent import host
from vibe_engineering.agent.actions import apply_setting, propose

type Data = dict[str, Any]
FREQ = "frequency_hz"
CONTROL = KEY.replace("modal", "harm").replace("frequency", "harmonic")
TARGET = ("ice", "harm", "drive", 12.5)


def _fixture() -> Data:
    state = _project()
    s = state["states"]["ice"]
    values = {"scope": "单频", "frequency": 10, "modes": 12, "high": 100}
    s["nodes"].append(
        {
            "id": "harm",
            "kind": "谐响应分析",
            "type": "analysis",
            "input": "block",
            "rev": "V8",
            "vtRun": "run",
            "value": "0.8 mm",
            "vtCaeKey": CONTROL,
            "cases": [{"id": "drive", "value": "0.8 mm", "vtRun": "run"}],
        }
    )
    s["cae"]["harm"] = {**s["cae"]["modal"], "key": CONTROL}
    s["ceData"]["configs"][CONTROL] = {
        "mesh": "",
        "version": 7,
        "nodes": [{"id": "control", "uid": "control", "v": values}],
        "runs": [{"id": "frozen", "version": 7, "control": deepcopy(values)}],
    }
    s["runs"] = [{"id": "run", "node": "harm", "accepted": True, "value": "0.8 mm"}]
    s["jobs"] = [{"id": "job", "status": "done", "node": "harm"}]
    return state


def _ask(bench: Workbench, cli: Data, question: str = "激励频率改为 12.5 Hz") -> Data:
    return bench.post(
        "ask",
        {
            **cli,
            "question": question,
            "node_id": "harm",
            "case_id": "drive",
            "confirmed": True,
            "request_id": uuid4().hex,
        },
    )


def test_frequency_cli_reject_revoke_expire_reapply_and_verify(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    bench = Workbench(tmp_path)
    initial = _fixture()
    bench.save(initial, 1)
    cli = bench.connect("cli")
    for question in (
        "激励频率改为 12.5 kHz",
        "如果激励频率改为 5 Hz 呢？",
        "改为 8 阶",
        "激励频率改为 -1 Hz",
    ):
        assert "proposal" not in _ask(bench, cli, question)
    answer = _ask(bench, cli)
    assert answer["reference"]["frequency_hz"] == 10
    plan = answer["proposal"]
    assert (plan["field"], plan["unit"], plan["before"], plan["after"]) == (
        FREQ,
        "Hz",
        10,
        12.5,
    )
    token = {"token": plan["token"]}
    assert bench.post("reject", token)["rejected"]
    bench.post("grant", token, error=409)

    def grant() -> Data:
        return bench.post("grant", {"token": _ask(bench, cli)["proposal"]["token"]})

    revoked = grant()
    bench.post("revoke", revoked)
    bench.post("apply", {**revoked, "request_id": "revoked"}, error=409)
    with monkeypatch.context() as patch:
        now = 0
        patch.setattr(host, "time", SimpleNamespace(monotonic=lambda: now))
        expired = grant()
        now = 301
        bench.post("apply", {**expired, "request_id": "stale"}, error=409)
    assert bench.snapshot()["state"] == initial
    command = {**grant(), "request_id": REQUEST}
    result = bench.post("apply", command)
    assert (
        result["revision"] == 3
        and result["applied_version"] == 8
        and result["unit"] == "Hz"
    )
    assert result == bench.post("apply", command)
    bench.start()
    _lookup(bench, "applied", result=result)
    expected = deepcopy(initial)
    node = expected["states"]["ice"]["nodes"][-1]
    for target in (node, node["cases"][0]):
        target.pop("vtRun")
        target["value"] = ""
    node["status"] = "待复算"
    cfg = expected["states"]["ice"]["ceData"]["configs"][CONTROL]
    cfg["version"] += 1
    cfg["nodes"][0]["v"]["frequency"] = 12.5
    assert bench.snapshot()["state"] == expected


def test_frequency_prevents_stale_writes_and_scan_changes(tmp_path: Path) -> None:
    bench = Workbench(tmp_path)
    state = _fixture()
    bench.save(state, 1)
    cli = bench.connect("cli")
    granted = bench.post("grant", {"token": _ask(bench, cli)["proposal"]["token"]})
    values = state["states"]["ice"]["ceData"]["configs"][CONTROL]["nodes"][0]["v"]
    values["scope"] = "频率列表"
    bench.save(state, 2)
    bench.post("apply", {**granted, "request_id": "changed"}, error=409)
    answer = _ask(bench, cli)
    assert "proposal" not in answer and FREQ not in answer["reference"]
    assert bench.snapshot()["state"] == state


@pytest.mark.parametrize(
    "value", [0, -1, True, "12", 2**53, float("inf"), float("nan")]
)
def test_frequency_rejects_invalid_values(value: Any) -> None:
    with pytest.raises(ValueError, match="Hz"):
        propose(_fixture(), *TARGET[:3], value, field=FREQ)


def test_frequency_bound_to_control_and_target() -> None:
    state = _fixture()
    with pytest.raises(ValueError, match="谐响应"):
        propose(state, "ice", "modal", "bare", 8, field=FREQ)
    preview = propose(state, *TARGET, field=FREQ)
    for patch in (
        {"frozen": True},
        {"readOnly": True},
        {"vendor": {"status": "returned"}},
        {"version": 8},
    ):
        copy = deepcopy(state)
        copy["states"]["ice"]["ceData"]["configs"][CONTROL].update(patch)
        with pytest.raises(ValueError):
            apply_setting(copy, *TARGET, preview["evidence"], field=FREQ)
    with pytest.raises(ValueError, match="模态"):
        apply_setting(state, *TARGET[:3], 8, preview["evidence"], field="modes")


def test_display_unit_does_not_change_storage_or_grant_conversion() -> None:
    state = _fixture()
    ctrl = state["states"]["ice"]["ceData"]["configs"][CONTROL]["nodes"][0]
    ctrl["units"] = {"frequency": "kHz"}
    assert propose(state, *TARGET, field=FREQ)["before"] == 10
    ctrl["units"]["frequency"] = "N"
    with pytest.raises(ValueError, match="单位"):
        propose(state, *TARGET, field=FREQ)
