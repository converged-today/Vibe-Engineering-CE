"""第 10、12 章独立实算。只运行本机重建的白名单算例，保留原件逐次回读。"""

from hashlib import sha256
from pathlib import Path
from typing import Any

from vibe_engineering.workspace.project_files import write_file
from vibe_engineering.workspace.project_state import _canonical, decode

from . import (
    archive_files,
    ccx_dynamics,
    ccx_structural,
    ccx_thermal,
    model_run,
    r05,
    structural_bench,
    thermal_bench,
    thermal_trials,
    trial_models,
)

type Data = dict[str, Any]
ADAPTERS = {
    kind: module
    for module in (ccx_dynamics, ccx_structural, ccx_thermal)
    for kind in module.KINDS
}


def prepare(scope: Data, params: Data, binding: str, source: Data | None) -> tuple[Data, bytes]:
    kind = scope["analysis"]
    values = trial_models.prepare(scope, params, binding)["params"]["values"]
    if kind == "fatigue":
        adapter = "miner-uniaxial-v1"
        data = _canonical(values)
    else:
        adapter = f"ccx-2.24-{kind}-v1"
        data = ADAPTERS[kind].build(kind, values)
    deck = {
        "adapter": adapter,
        "units": "SI",
        "binding_sha256": binding,
        "values": values,
        "deck_sha256": sha256(data).hexdigest(),
        "solver_sha256": r05.SOLVER_SHA256 if kind != "fatigue" else None,
        "upstream": source,
    }
    return {
        "scope": scope, "params": deck, "input_sha256": trial_models.digest([scope, deck])
    }, data


def execute(folder: Path, solver: Path | None, frozen: Data, data: bytes) -> None:
    if frozen["scope"]["analysis"] == "fatigue":
        run = folder / "run"
        run.mkdir()
        write_file(run / "spectrum.json", data)
        rows = thermal_trials.fatigue_cycles(frozen["params"]["values"])
        write_file(run / "cycles.json", _canonical(rows))
        return
    if not solver or model_run.solve_prepared(solver, folder, data, lambda _: None) != 0:
        raise ValueError("本机 CalculiX 未正常退出。")


def manifest(run: Path, kind: str) -> dict[str, str]:
    r05.check_path(run.parent, directory=True)
    r05.check_path(run, directory=True)
    names: tuple[str, ...] = ("spectrum.json", "cycles.json") if kind == "fatigue" else (
        "mod.inp", "mod.dat", "mod.frd", "ccx.log"
    )
    if kind == "plastic":
        names += ("mod.sta",)
    files = {}
    for name in names:
        path = run / name
        if not 0 < r05.check_path(path).st_size <= 64 * 1024**2:
            raise ValueError("实算原件为空或超出读取上限。")
        files[name] = r05.digest(path)
    return files


def extract(run: Path, frozen: Data, files: dict[str, str]) -> Data:
    kind = frozen["scope"]["analysis"]
    p = frozen["params"]["values"]
    name = "spectrum.json" if kind == "fatigue" else "mod.inp"
    if files.get(name) != frozen["params"]["deck_sha256"] or manifest(run, kind) != files:
        raise ValueError("算例输入或输出原件与归档不符。")
    if kind == "fatigue":
        raw = decode(archive_files.read(run / "cycles.json", 1024**2))
        if not isinstance(raw, dict):
            raise ValueError("循环表无效。")
        observed = thermal_trials.extract(kind, p, {
            **raw,
            "input_sha256": frozen["input_sha256"],
            "adapter": thermal_trials.ADAPTERS[kind],
            "status": "completed",
        })
    else:
        log = archive_files.read(run / "ccx.log", 16 * 1024**2)
        if (b"CalculiX Version 2.24," not in log or log.count(b"Job finished") != 1
                or b"*ERROR" in log.upper()):
            raise ValueError("求解版本或终态不符，不能读取未完成的结果。")
        observed = ADAPTERS[kind].read(kind, p, run)
    if manifest(run, kind) != files:
        raise ValueError("回读期间算例原件发生变化。")
    verify = structural_bench.verify if kind in structural_bench.MODELS else thermal_bench.verify
    return {"observed": observed, "comparison": verify(kind, p, observed)}
