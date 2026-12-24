"""AC-037、044–052。冻结与派发相互独立，重启仅凭原件回读。"""

import os
import time
from contextlib import ExitStack
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from test_trial_routes import IDENTITY, Workbench
from vibe_engineering.api.app import create_app
from vibe_engineering.solver import model_run, r05, thermal_bench, trial_models

type Data = dict[str, Any]


class Lab(Workbench):
    def __init__(self, root: Path, kind: str, stack: ExitStack, solver: Path | None = None):
        self.solver = solver
        super().__init__(root, kind, stack)
        self.system["enabled"] = {"CalculiX": True, "疲劳计算": True}
        self.system["nodes"][1]["solver"] = "疲劳计算" if kind == "fatigue" else "CalculiX"
        self.save()

    def start(self) -> None:
        app = create_app(self.root / "project", agent_home=self.root / "agent", solver=self.solver)
        self.scheduler = app.state.scheduler
        self.client = self.stack.enter_context(TestClient(app, base_url="http://localhost"))

    def invoke(self, op: str, data: Data | None = None, status: int = 200) -> Data:
        response = self.client.post(
            "/api/personal/validation-runs/" + op,
            json={"revision": self.revision, "scope": self.scope, **(data or {})},
            headers=self.headers,
        )
        assert response.status_code == status, (op, response.text)
        result = dict(response.json())
        if status == 200:
            assert result["source"] == "validation" and result["adoptable"] is False
        else:
            assert "observed" not in result
        return result

    def command(self, name: str) -> Data:
        params = {"params": self.params}
        preview = self.invoke("preflight", params)
        args = {"input_sha256": preview["input_sha256"]}
        frozen = self.invoke("freeze", params | args)
        assert preview["params"] == frozen["params"]
        return {**args, "freeze_id": frozen["freeze_id"], "confirmed": True, "request_id": name}

    def complete(self, name: str) -> Data:
        command = self.command(name)
        ticket = self.invoke("submit", command)
        assert ticket["ticket_id"] == self.invoke("submit", command)["ticket_id"]
        until = time.monotonic() + 90
        while time.monotonic() < until:
            items = self.invoke("history")["tickets"]
            if items[0]["status"] not in ("queued", "running"):
                break
            time.sleep(0.15)
        assert items[0]["status"] == "completed", items[0]
        identity = {k: items[0][k] for k in IDENTITY}
        result = self.invoke("extract", identity)
        assert result["comparison"]["passed"] is True, result["comparison"]
        assert self.post("history")["tickets"] == []
        return result


def test_fatigue_levels_history_identity_and_restart(tmp_path: Path) -> None:
    with ExitStack() as stack:
        t = Lab(tmp_path, "fatigue", stack)
        command = t.command("first")
        t.invoke("submit", command | {"confirmed": 1}, 422)
        t.invoke("submit", command | {"input_sha256": "a" * 64}, 409)
        t.invoke("submit", command | {"path": "mod.inp"}, 422)
        t.invoke("submit", command | {"group_id": "unconfirmed"}, 422)
        assert not t.invoke("history")["tickets"]
        first = t.complete("levels")
        assert first["observed"]["damage"] == pytest.approx(0.3)
        del t.params["levels"]
        t.params["history"] = [[0, 100e6], [1, -100e6], [2, 100e6]]
        second = t.complete("history")
        assert [r["count"] for r in second["observed"]["cycles"]] == [0.5, 0.5]
        t.invoke("submit", t.command("levels"), 422)
        t.stack.close()
        t.start()
        identity = {k: first[k] for k in IDENTITY}
        assert t.invoke("extract", identity) == first
        t.invoke("extract", identity | {"run_id": second["run_id"]}, 409)
        t.system["enabled"]["疲劳计算"] = False
        t.save()
        t.invoke("submit", command, 409)
        assert t.invoke("extract", identity) == first
        path = t.root / "project" / "validation-runs" / first["job_id"] / "run" / "cycles.json"
        path.write_bytes(b"{}")
        t.invoke("extract", identity, 422)


def test_queue_cancel_and_stale_input(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    with ExitStack() as stack:
        t = Lab(tmp_path, "steady_heat", stack)
        t.invoke("preflight", {"params": t.params}, 409)
        t.stack.close()
        monkeypatch.setattr(r05, "check_solver", lambda _: None)
        t.solver = tmp_path / "unused"
        t.start()
        t.scheduler.configure(paused=True)
        command = t.command("heat")
        assert t.scheduler.state().queued == 0
        ticket = t.invoke("submit", command)
        assert ticket == t.invoke("submit", command)
        assert ticket["run_id"] is None and t.scheduler.state().queued == 1
        t.invoke("submit", command | {"request_id": "dup"}, 422)
        identity = {k: ticket[k] for k in IDENTITY}
        t.invoke("cancel", identity | {"request_id": "wrong"}, 409)
        assert t.invoke("cancel", identity)["status"] == "cancelled"
        assert t.scheduler.state().queued == 0
        t.system["nodes"][1]["inputVersion"] = 1
        t.save()
        t.invoke("submit", command | {"request_id": "stale"}, 409)
        t.system["nodes"][1]["solver"] = "Abaqus"
        t.save()
        t.invoke("preflight", {"params": t.params}, 409)


def test_disabling_tool_before_pickup_never_starts_solver(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(r05, "check_solver", lambda _: None)
    with ExitStack() as stack:
        t = Lab(tmp_path, "steady_heat", stack, tmp_path / "unused")
        t.scheduler.configure(paused=True)
        queued = t.invoke("submit", t.command("heat"))
        t.system["enabled"]["CalculiX"] = False
        t.save()
        t.scheduler.configure(paused=False)
        until = time.monotonic() + 10
        while time.monotonic() < until:
            job = t.invoke("history")["tickets"][0]
            if job["status"] != "queued":
                break
            time.sleep(0.05)
        assert job["ticket_id"] == queued["ticket_id"]
        assert job["status"] == "failed" and job["run_id"] is None
        assert not (tmp_path / "project" / "validation-runs" / job["job_id"] / "run").exists()


def test_foreign_queue_is_unverified_and_not_resubmitted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(r05, "check_solver", lambda _: None)
    with ExitStack() as stack:
        t = Lab(tmp_path, "steady_heat", stack, tmp_path / "unused")
        t.scheduler.configure(paused=True)
        command = t.command("heat")
        queued = t.invoke("submit", command)
        # 在首个服务释放票据前启动另一个实例，模拟残留的未确认状态。
        t.start()
        state = t.client.get("/api/personal/scheduler").json()
        assert state["startup_hold"] == "unverified" and state["paused"]
        assert t.invoke("submit", command)["status"] == "unverified"
        t.invoke("submit", command | {"request_id": "new"}, 422)
        t.invoke("cancel", {k: queued[k] for k in IDENTITY}, 409)
        assert t.scheduler.state().queued == 0
        assert t.invoke("history")["tickets"][0]["ticket_id"] == queued["ticket_id"]


def test_partial_plastic_run_keeps_diagnostic_without_result(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def interrupted(_solver: Path, folder: Path, deck: bytes, _started: Any) -> int:
        run = folder / "run"
        run.mkdir()
        (run / "mod.inp").write_bytes(deck)
        (run / "mod.sta").write_bytes(
            b"SUMMARY OF JOB INFORMATION\nSTEP INC ATT ITRS TOT TIME STEP TIME INC TIME\n"
            b"1 1 1 2 1 1 1\n1 2 1U 0 2 2 1\n"
        )
        return 1

    monkeypatch.setattr(r05, "check_solver", lambda _: None)
    monkeypatch.setattr(model_run, "solve_prepared", interrupted)
    with ExitStack() as stack:
        t = Lab(tmp_path, "plastic", stack, tmp_path / "unused")
        t.invoke("submit", t.command("partial"))
        until = time.monotonic() + 10
        while time.monotonic() < until:
            job = t.invoke("history")["tickets"][0]
            if job["status"] not in ("running", "queued"):
                break
            time.sleep(0.05)
        assert job["status"] == "failed" and job["output_sha256"] is None
        assert job["last_converged"]["step"] == job["last_converged"]["increment"] == 1
        assert "最后连续收敛" in job["message"] and "observed" not in job


@pytest.mark.parametrize("kind", sorted(set(trial_models.NAMES) - {"fatigue", "thermal_stress"}))
def test_real_service_and_original_outputs(tmp_path: Path, kind: str) -> None:
    if not (solver := os.getenv("VE_V1_CCX")):
        pytest.skip("设置 VE_V1_CCX 验证本机实算与热场传递。")
    with ExitStack() as stack:
        t = Lab(tmp_path, kind, stack, Path(solver))
        first = t.complete("first")
        identity = {k: first[k] for k in IDENTITY}
        t.stack.close()
        t.solver = None
        t.start()
        assert t.invoke("extract", identity) == first
        path = t.root / "project" / "validation-runs" / first["job_id"] / "run" / "mod.dat"
        if kind == "steady_heat":
            t.stack.close()
            t.solver = Path(solver)
            t.start()
            t.system["nodes"].append(dict(t.system["nodes"][1], id="stress", kind="热应力分析"))
            t.system["edges"].append(dict(t.system["edges"][0], b="stress"))
            t.system["tabs"][0]["id"] = "stress"
            t.scope.update(analysis_id="stress", analysis="thermal_stress")
            t.save()
            t.params = thermal_bench.example("thermal_stress")
            t.invoke("preflight", {"params": t.params}, 422)
            source = t.invoke("sources")["sources"][0]["source"]
            t.params.update(run_id=source["run_id"], source=source, right_k=300)
            stress = t.complete("stress")
            assert stress["params"]["upstream"]["ticket_id"] == first["ticket_id"]
            source["field"]["x_m"][0] = False
            t.invoke("preflight", {"params": t.params}, 422)
            source["field"]["x_m"][0] = 0
            source["field"]["temperature_k"][1] += 0.01
            t.invoke("preflight", {"params": t.params}, 409)
            identity = {k: stress[k] for k in IDENTITY}
        path.write_bytes(b"truncated")
        t.invoke("extract", identity, 422)
