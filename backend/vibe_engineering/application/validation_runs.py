"""受控算例实算，由已配置的本机服务派发，不采信为关联 CAD 的工程结果。"""

import re
import subprocess
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

from vibe_engineering.solver import (
    ccx_structural,
    r05,
    thermal_bench,
    validation_models,
)
from vibe_engineering.solver.scheduler import DispatchKey, LocalScheduler, Resources
from vibe_engineering.solver.trial_models import digest
from vibe_engineering.workspace.project_state import decode
from vibe_engineering.workspace.validation_runs import (
    ACTIVE,
    RunStore,
    compatible_source,
    owner,
)

from .analysis_trials import IDENTITY, AnalysisTrials, Changed

type Data = dict[str, Any]


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _key(scope: Data) -> str:
    return "疲劳计算" if scope["analysis"] == "fatigue" else "CalculiX"


class ValidationRuns:
    def __init__(
        self, workspace: Path, solver: Path | None, scheduler: LocalScheduler | None
    ):
        self.solver = solver
        self.scheduler = scheduler
        self.trials = AnalysisTrials(workspace)
        self.store = RunStore(workspace)
        self.instance = uuid4().hex

    def _receipt(self, job: Data) -> Data:
        receipt = {k: v for k, v in job.items() if k != "instance"}
        if "solver_sha256" not in receipt:
            receipt["solver_sha256"] = self.store.frozen(job["freeze_id"])["params"]["solver_sha256"]
        if job["instance"] != self.instance and job["status"] in ACTIVE:
            receipt.update(status="unverified", message="服务已重启，请核实原作业，未重新派发。")
        return receipt

    def _dispatch_key(self, job: Data) -> DispatchKey:
        return self.store.root / job["job_id"], job["ticket_id"], bytes.fromhex(job["input_sha256"])

    def _thermal_source(self, scope: Data, job: Data) -> Data:
        if not compatible_source(job, scope):
            raise Changed("请选用同一设计下核验通过的稳态传热运行。")
        result = self._extract(job)
        if not result["comparison"]["passed"]:
            raise Changed("源温度场未通过核验。")
        return {
            "run_id": job["run_id"], "time_s": 0, "state": "completed",
            "field": result["observed"]["field"],
        }

    def _prepare(self, scope: Data, p: Data, binding: str) -> tuple[Data, bytes]:
        source = None
        if scope["analysis"] == "thermal_stress":
            run = p.get("run_id")
            if not isinstance(run, str) or not re.fullmatch(r"run-[0-9a-f]{32}", run):
                raise ValueError("请先选择本机稳态传热实算记录。")
            thermal_bench.stress_input(p)
            job = self.store.get(run=run)
            field = self._thermal_source(scope, job)
            if p.get("source") != field or p.get("time_s") != 0:
                raise Changed("温度场、原始热运行或时刻不一致。")
            # 网页往返会把整数温度 300.0 表示为 300，冻结保留原件数值。
            p = {**p, "source": field}
            source = {k: job[k] for k in IDENTITY | {"scope"}}
        return validation_models.prepare(scope, p, binding, source)

    def _checked(self, job: Data) -> tuple[Data, bytes]:
        frozen = self.store.frozen(job["freeze_id"])
        params = frozen["params"]
        prepared, data = self._prepare(job["scope"], params["values"], params["binding_sha256"])
        if (prepared != {k: frozen[k] for k in prepared}
                or job.get("solver_sha256", params["solver_sha256"]) != params["solver_sha256"]
                or job["input_sha256"] != prepared["input_sha256"]):
            raise Changed("实算输入、上游来源或求解器与冻结记录不符。")
        return frozen, data

    def _extract(self, job: Data) -> Data:
        if job["status"] != "completed" or not job["run_id"] or digest(job["files"]) != job["output_sha256"]:
            raise Changed("实算尚未完成或缺少原始输出。")
        frozen, _ = self._checked(job)
        run = self.store.root / job["job_id"] / "run"
        readings = validation_models.extract(run, frozen, job["files"])
        return {**self._receipt(job), **frozen, **readings}

    def _run(self, queued: Data) -> None:
        job = queued
        plastic: tuple[Path, Data, bytes] | None = None
        message = "原工况或已启用工具发生变化，未派发。"
        try:
            _, snapshot, project, _ = self.trials.project.snapshot()
            scope = job["scope"]
            state = decode(snapshot) if snapshot else None
            if (project != scope["project_id"] or not isinstance(state, dict)
                    or state["states"][scope["system_id"]]["enabled"].get(_key(scope)) is not True):
                raise Changed(message)
            frozen, data = self._checked(job)
            folder = self.store.root / job["job_id"]
            r05.check_path(folder, directory=True)
            job = self.store.update(job, status="running", started_at=_now(), run_id="run-" + uuid4().hex)
            if scope["analysis"] == "plastic":
                plastic = folder / "run", frozen["params"]["values"], data
            message = "本机求解未正常完成，请检查原件与求解日志。"
            validation_models.execute(folder, self.solver, frozen, data)
            message = "原件或增量不完整，无法核验算例结果。"
            files = validation_models.manifest(folder / "run", scope["analysis"])
            result = validation_models.extract(folder / "run", frozen, files)
            passed = result["comparison"]["passed"]
            self.store.update(
                job, status="completed", ended_at=_now(), files=files,
                output_sha256=digest(files), passed=passed,
                message="算例核对通过" if passed else "算例核对超差，请复核原始读数。",
            )
        except (ValueError, OSError, TypeError, LookupError, ArithmeticError, subprocess.SubprocessError) as exc:
            if type(exc) is ValueError and str(exc) and not isinstance(exc, UnicodeError):
                message = str(exc)
            last = ccx_structural.last_converged(*plastic) if plastic else None
            if last:
                message += f" STA 最后连续收敛位置为第 {last['step']} 步、第 {last['increment']} 增量。"
            self.store.update(
                job, status="failed", ended_at=_now(), message=message, last_converged=last
            )

    def _abandon(self, ticket: str) -> None:
        job = self.store.get(ticket=ticket)
        if job["status"] in ACTIVE:
            self.store.update(job, status="failed", ended_at=_now(), message="调度中断，未重新派发。")

    def _submit(self, body: Data, binding: str) -> Data:
        request = body["request_id"]
        if (body["confirmed"] is not True or not isinstance(request, str)
                or not re.fullmatch("[!-~]{1,128}", request)):
            raise ValueError("请确认本工况冻结输入，并提供有效的请求号。")
        job = {
            "scope": body["scope"], "request_id": request,
            "ticket_id": "ticket-" + uuid4().hex, "job_id": "job-" + uuid4().hex,
            "input_sha256": body["input_sha256"], "freeze_id": body["freeze_id"],
            "status": "queued", "run_id": None, "output_sha256": None,
            "instance": self.instance, "submitted_at": _now(), "message": "",
        }
        frozen, _ = self._checked(job)
        if binding != frozen["params"]["binding_sha256"]:
            raise Changed("工况已变化，请重新预检查。")
        job["solver_sha256"] = frozen["params"]["solver_sha256"]
        job, created = self.store.register(job)
        if created:
            key = self._dispatch_key(job)
            try:
                key[0].mkdir()
                if self.scheduler:
                    self.scheduler.submit(
                        lambda: self._run(job), abandon=lambda: self._abandon(job["ticket_id"]),
                        key=key, resources=Resources(disk_mib=128),
                    )
                elif job["scope"]["analysis"] == "fatigue":
                    # 本机内置计数最多 1024 点，无外部进程。
                    self._run(job)
                else:
                    raise RuntimeError
            except (RuntimeError, OSError):
                self._abandon(job["ticket_id"])
            return self._receipt(self.store.get(ticket=job["ticket_id"]))
        return self._receipt(job)

    def execute(self, op: str, project: str, body: Data) -> Data:
        scope = body["scope"]
        if not isinstance(scope, dict) or "analysis" not in scope:
            raise ValueError("请提供工况和分析类型。")
        binding, _ = self.trials.context(op, project, body, solver=_key(scope))
        if op == "history":
            return {"tickets": [self._receipt(j) for j in self.store.history(scope)]}
        if op == "sources" and scope["analysis"] == "thermal_stress":
            sources = []
            for job in self.store.thermal_sources(scope):
                try:
                    field = self._thermal_source(scope, job)
                except (ValueError, LookupError, OSError):
                    continue
                sources.append({"scope": job["scope"], "source": field, "output_sha256": job["output_sha256"]})
            return {"sources": sources}
        if op in ("extract", "cancel"):
            job = self.store.get(ticket=body["ticket_id"])
            if owner(scope) != owner(job["scope"]) or any(body[k] != job[k] for k in IDENTITY):
                raise Changed("原票据、请求、运行或工况身份不符。")
            if op == "extract":
                result = self._extract(job)
                return {**result, "prior": job["scope"] != scope or binding != result["params"]["binding_sha256"]}
            if (not self.scheduler or job["instance"] != self.instance or job["status"] != "queued"
                    or self.scheduler.withdraw(self._dispatch_key(job)) != "withdrawn"):
                raise Changed("作业已领取或不在当前队列中。")
            return self._receipt(self.store.update(job, status="cancelled", ended_at=_now()))
        if scope["analysis"] != "fatigue":
            if not self.solver or not self.scheduler:
                raise Changed("本机未配置 CalculiX 2.24。")
            r05.check_solver(self.solver)
        if op == "submit":
            return self._submit(body, binding)
        if op not in ("preflight", "freeze") or not isinstance(body.get("params"), dict):
            raise ValueError("请核对算例操作和参数。")
        prepared, _ = self._prepare(scope, body["params"], binding)
        if op == "preflight":
            return prepared
        if prepared["input_sha256"] != body["input_sha256"]:
            raise Changed("参数或来源已变更，请重新预检查。")
        return self.store.freeze(prepared)
