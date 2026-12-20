"""公开端盖提案的进程适配器。各入口只执行对应阶段，不隐式签署或提交。"""

import json
import math
import os
import re
import subprocess
from collections.abc import Iterator
from contextlib import contextmanager
from hashlib import sha256
from pathlib import Path
from typing import Any, Literal

from vibe_engineering.cad.pending import inspect_pending

ROOT = Path(__file__).resolve().parents[3]
type Record = dict[str, Any]
type Stage = Literal[
    "audit", "mesh", "prepare", "confirm", "submit", "readback", "result", "preview"
]
_HINTS: dict[Stage, str] = {
    "audit": "技术核验失败，请核对 R05 冻结输入、复核摘要和求解环境。",
    "mesh": "划网未完成，请检查八孔支承和网格记录。",
    "prepare": "R05 预检未完成，请核对原生件、STEP 摘要和材料。",
    "confirm": "复核未完成，请核对复核人、清单和原签署记录。",
    "submit": "提交或求解状态待核实，请检查本次票据和日志，勿重复提交。",
    "readback": "求解已返回，提取或六阶回读未通过。请保留原始结果，勿重复提交。",
    "result": "本包无指定运行或结果校验失败，请核对运行号、复核摘要和六阶场。",
    "preview": "网格预览未完成，请核对复核摘要和冻结输入。",
}
_FAILURES = (
    OSError,
    ValueError,
    TypeError,
    LookupError,
    ArithmeticError,
    RuntimeError,
    AttributeError,
    subprocess.SubprocessError,
)


class SolverFailure(ValueError):
    """工作页可按 stage 分流，str(exc) 只包含可公开的中文提示。"""

    def __init__(self, stage: Stage, message: str | None = None) -> None:
        self.stage = stage
        default = _HINTS[stage]
        self.message = message or default
        super().__init__(self.message)


@contextmanager
def _stage(stage: Stage) -> Iterator[None]:
    """保留更具体的内层阶段，不把原始路径、日志或损坏的字段带到工作页。"""
    try:
        yield
    except SolverFailure:
        raise
    except _FAILURES:
        raise SolverFailure(stage) from None


def _record(raw: bytes | str) -> Record:
    data = json.loads(raw)
    if not isinstance(data, dict):
        raise TypeError("预期为 CAE 记录")
    return data


def _reference(review: Path, sha: str) -> tuple[str, Path, str, str]:
    if not isinstance(sha, str) or not re.fullmatch(r"[a-fA-F0-9]{64}", sha):
        raise ValueError("复核包摘要格式不符")
    return "--review", review.resolve(strict=True), "--sha256", sha.lower()


def _submitted(review: Path) -> bool:
    # 根回执在 solve(wait=True) 返回后才写。入队后中断也不能重提。
    return (
        any(
            os.path.lexists(review / name)
            for name in (
                "ticket.json",
                "raw.json",
                "extraction-error.json",
                "result.json",
            )
        )
        or any((review / "jobs/queue/tickets").glob("Q*.json"))
        or any((review / "jobs").glob("J*/run/*"))
    )


def _completed_receipt(review: Path, sha: str, target: Record) -> bool:
    """仅判断失败发生在哪个阶段。正式读场仍须通过完整的 readback。"""
    path = review / "ticket.json"
    try:
        if path.is_symlink() or not path.is_file():
            return False
        solved = _record(path.read_bytes())
        ticket, run = solved["ticket"], solved["run"]
        return (
            solved["job_status"] == "succeeded"
            and ticket["state"] == "completed"
            and ticket["idempotency_key"] == sha.lower()
            and ticket["job_id"] == run["job_id"] == target["job_id"]
            and ticket["fingerprint"] == target["fingerprint"]
            and ticket["version"] == target["version"]
            and ticket["solver"] == run["solver"] == "calculix"
            and ticket["run_id"] == run["run_id"]
            and re.fullmatch(r"R[A-Za-z0-9_-]+", run["run_id"]) is not None
        )
    except _FAILURES:
        return False


class Solver:
    def __init__(self, base: Path) -> None:
        self.base = base.resolve(strict=True)

    def _output(self, path: Path, stage: Stage) -> Path:
        resolved = path.resolve()
        protected = (
            ROOT / "workspace",
            ROOT / "frontend/dist",
            self.base / "Vibe-CAE/workspace",
        )
        if (
            Path(os.path.abspath(path)) != resolved
            or any(re.match(r"M0-\d{8}-R", p, re.IGNORECASE) for p in resolved.parts)
            or any(resolved.is_relative_to(p.resolve()) for p in protected)
        ):
            raise SolverFailure(stage, "请使用独立的提案运行目录。")
        return resolved

    def _call(self, script: str, *args: str | Path) -> str:
        env = {
            k: v
            for k, v in os.environ.items()
            if not k.upper().startswith(("PYTHON", "CCX_"))
        }
        env.update(PYTHONUTF8="1", PYTHONDONTWRITEBYTECODE="1", PYTHONNOUSERSITE="1")
        if script == "m0_mesh.py":
            python = self.base / "Vibe-CAE/build/gmsh-local/Scripts/python.exe"
        else:
            python = self.base / "Vibe-CAE/.venv/Scripts/python.exe"
            backend = self.base / "tmp/m0next01/ref/backend"
            env["PYTHONPATH"] = str(backend.resolve(strict=True))
            env["CCX_EXECUTABLE"] = str(self.base / ".local/CalculiX/2.24/ccx.exe")
        action = str(args[0]) if script == "m0_modal.py" else script
        proc = subprocess.run(
            [python, "-B", ROOT / "scripts" / script, *args],
            cwd=ROOT,
            env=env,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            # 提交后由现有队列管理生命周期，避免超时杀掉回执进程。
            timeout=None if action == "run" else 240,
            check=False,
        )
        if script == "m0_mesh.py" and proc.returncode == 2:
            # 只把可定位的孔位反馈给工作页，保留独立网格进程的 check.json。
            issue = re.search(
                r"^([0-7]/8) (缺失|待确认) (.+)$", proc.stdout, re.MULTILINE
            )
            if issue:
                holes = "、".join(sorted(set(re.findall(r"H0[1-8]", issue[3]))))
                raise SolverFailure(
                    "mesh", f"支承覆盖 {issue[1]}，{issue[2]} {holes}。请逐孔复核。"
                )
        if proc.returncode:
            raise RuntimeError("子进程未完成")
        return proc.stdout

    @_stage("audit")
    def _audit(self, review: Path, sha: str) -> tuple[Record, Record]:
        report = _record(
            self._call("m0_audit.py", *_reference(review, sha), "--revision", "R05")
        )
        raw = (review / "review.json").read_bytes()
        record = _record(raw)
        if not (
            sha256(raw).hexdigest() == report["review_sha256"] == sha.lower()
            and record["revision"] == "R05"
            and record["source_sha256"] == report["source_sha256"]
        ):
            raise ValueError("技术核验与本次 R05 复核包不匹配")
        return record, report

    @_stage("prepare")
    def prepare(self, native: Path, out: Path) -> Record:
        """上层已显式采用 R05。重新划网并在 out/review 冻结待复核输入。"""
        native = native.resolve(strict=True)
        out = self._output(out, "prepare")
        if out.is_relative_to(native) or any(
            os.path.lexists(out / name) for name in ("mesh", "review", "audit.json")
        ):
            raise SolverFailure(
                "prepare", "请选择独立的预检目录，不能覆盖设计或既有输入。"
            )
        geometry, step = native / "geometry.json", native / "R05.step"
        source = inspect_pending(geometry)
        if source["material"] != "示例铝":
            raise ValueError("公开端盖仅支持示例铝")
        mesh, review = out / "mesh", out / "review"
        with _stage("mesh"):
            self._call("m0_mesh.py", "--case", "nominal", "--step", step, "--out", mesh)
        pending = _record(
            self._call(
                "m0_modal.py",
                "prepare",
                "--revision",
                "R05",
                "--geometry",
                geometry,
                "--step",
                step,
                "--mesh",
                mesh / "mesh.json",
                "--out",
                review,
            )
        )
        if pending["state"] != "pending_review":
            raise ValueError("未进入待复核状态")
        record, audit = self._audit(review, pending["sha256"])
        hashes = record["source_sha256"]
        if (
            hashes["geometry.json"] != source["manifest_sha256"]
            or inspect_pending(geometry) != source
        ):
            raise ValueError("预检期间发布的几何或原生件已变化")
        return self._summary(out, pending, record, audit)

    @staticmethod
    def _summary(out: Path, pending: Record, record: Record, audit: Record) -> Record:
        hashes = record["source_sha256"]
        holes = audit["constraints"]
        quality = audit["mesh_quality"]
        with (out / "audit.json").open("x", encoding="utf-8") as stream:
            json.dump(audit, stream, ensure_ascii=False, indent=2, allow_nan=False)
        return {
            "sha256": pending["sha256"],
            "revision": record["revision"],
            "nodes": record["mesh"]["nodes"],
            "elements": record["mesh"]["elements"],
            "fixed_nodes": sum(h["corners"] + h["midpoints"] for h in holes.values()),
            "midpoints": sum(h["midpoints"] for h in holes.values()),
            "min_sicn": quality["minSICN"],
            "min_det_jac": quality["minDetJac"],
            "mesh_volume_delta_percent": audit["mesh_volume_delta_percent"],
            "inp_sha256": hashes["R05.inp"],
            "step_sha256": hashes["R05.step"],
            "geometry_sha256": hashes["geometry.json"],
            "mesh_sha256": hashes["mesh.json"],
            "design_mass_kg": record["design_mass_kg"],
            "material": record["material"],
            "units": record["units"],
            "loads": record["loads"],
            "constraints": record["constraints"],
            "request": record["request"],
            "checklist": record["required_checklist"],
        }

    @_stage("confirm")
    def confirm(
        self, review: Path, sha: str, reviewer: str, checklist: list[str]
    ) -> None:
        """仅转交调用方明确提供的复核人和逐项确认，不提交。"""
        review = self._output(review, "confirm")
        record, _ = self._audit(review, sha)
        if not reviewer.strip() or sorted(checklist) != sorted(
            record["required_checklist"]
        ):
            raise ValueError("需明确复核人并逐项确认完整清单")
        receipt = _record(
            self._call(
                "m0_modal.py",
                "confirm",
                *_reference(review, sha),
                f"--reviewer={reviewer.strip()}",
                "--checklist",
                *checklist,
            )
        )
        if (
            receipt["state"] != "confirmed"
            or receipt["job_id"] != record["target"]["job_id"]
            or receipt["reviewer"] != reviewer.strip()
        ):
            raise ValueError("复核回执与本次任务不匹配")

    @_stage("submit")
    def run(self, review: Path, sha: str) -> Record:
        """提交已签署的 R05，按回执中的运行号重验同一次原始结果。"""
        review = self._output(review, "submit")
        record, _ = self._audit(review, sha)
        ref = _reference(review, sha)
        if _submitted(review):
            raise SolverFailure(
                "submit", "已有提交记录，请核对原票据和运行，勿重复提交。"
            )
        try:
            output = self._call("m0_modal.py", "run", *ref)
        except _FAILURES:
            # m0_modal 在同一进程完成提交、求解和提取。提取失败时可能尚无错误文件。
            if _completed_receipt(review, sha, record["target"]):
                raise SolverFailure("readback") from None
            raise SolverFailure("submit") from None
        with _stage("readback"):
            solved = _record(output)
            run_id = solved["run_id"]
            checked = _record(
                self._call("m0_modal.py", "readback", *ref, "--run-id", run_id)
            )
            if not (
                checked == solved
                and checked["review_sha256"] == sha.lower()
                and checked["input"] == record
            ):
                raise SolverFailure("readback")
            frequencies = [q["value"] for q in checked["metrics"]["frequencies"]]
            if len(frequencies) != 6 or not all(
                type(hz) in (float, int) and math.isfinite(hz) and hz >= 0
                for hz in frequencies
            ):
                raise SolverFailure("readback")
            return {
                "run_id": run_id,
                "frequencies_hz": frequencies,
                "nodes": record["mesh"]["nodes"],
                "elements": record["mesh"]["elements"],
                "revision": record["revision"],
            }

    @_stage("preview")
    def preview(self, review: Path, sha: str) -> Record:
        """仅返回冻结网格、支承和输入属性，不读取运行或振型。"""
        return _record(
            self._call("m3_result.py", *_reference(review, sha), "--preview")
        )

    @_stage("result")
    def result(self, review: Path, sha: str, run_id: str) -> Record:
        """只读查证，也支持历史 R04。不得查找或替换为其他运行。"""
        if not isinstance(run_id, str) or not re.fullmatch(r"R[A-Za-z0-9_-]+", run_id):
            raise ValueError("请指定有效的运行号")
        return _record(
            self._call("m3_result.py", *_reference(review, sha), "--run-id", run_id)
        )
