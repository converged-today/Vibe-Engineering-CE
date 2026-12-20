"""只核对已绑定票据的一次运行。DAT 原始显示精度与工程参照容差分开。"""

from __future__ import annotations

import json
import math
import re
from decimal import Decimal
from hashlib import file_digest
from pathlib import Path
from typing import Any

from m0_modal_input import HOLES, UNITS, check, checked_revision

type Record = dict[str, Any]
MODES = list(range(1, 7))
FOUR_HOLES = ("H01", "H03", "H05", "H07")


def checked_condition(value: object) -> str:
    if not isinstance(value, str) or value not in ("eight", "four"):
        raise ValueError("安装工况必须为 eight 或 four")
    return value


def mesh_for_condition(mesh: Record, record: Record) -> Record:
    """保持完整网格及节点标签，只为回读和显示选取该次冻结的固定孔壁。"""
    if checked_condition(record.get("condition", "eight")) == "eight":
        return mesh
    supports = mesh["supports"]
    check(
        set(supports) == set(HOLES)
        and set(record["mesh"]["holes"]) == set(FOUR_HOLES)
        and all(supports[hole] for hole in FOUR_HOLES),
        "四孔工况与冻结网格的孔位不符",
    )
    return mesh | {"supports": {hole: supports[hole] for hole in FOUR_HOLES}}


def missing_hint(path: Path) -> str:
    """仅在摘要失效时读字段头定位缺项，不解析或展示未通过校验的场值。"""
    if not path.is_file():
        return f"，缺少 {path.name}"
    found: set[int] = set()
    active = None
    with path.open("rb") as source:
        for line in source:
            if path.suffix == ".vtu":
                for name in re.findall(
                    rb'<DataArray\b[^>]*\bName="MODE_([1-6])"', line
                ):
                    found.add(int(name))
            elif path.suffix == ".frd":
                header = re.match(rb"\s*1PMODE\s+([1-6])\s*$", line)
                if header:
                    active = int(header[1])
                elif active and line.strip().startswith(b"-4  DISP"):
                    found.add(active)
                    active = None
    missing = sorted(set(MODES) - found)
    return f"，{path.suffix[1:].upper()} 缺阶 {missing}" if missing else ""


def digest(path: Path) -> str:
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def read(path: Path) -> Record:
    data = json.loads(path.read_bytes())
    if not isinstance(data, dict):
        raise TypeError(f"记录无效 {path.name}")
    return data


def dat_table(dat: Path) -> list[str]:
    """独立解析原表第四列 cycles/time，保留尾零和指数精度。"""
    rows: list[str] = []
    active = False
    for line in dat.read_text(encoding="latin-1").splitlines():
        if "EIGENVALUEOUTPUT" in "".join(line.upper().split()):
            check(not active and not rows, "DAT 有多张特征值表")
            active = True
        elif active:
            tokens = line.split()
            if tokens and tokens[0].isdigit() and len(tokens) >= 4:
                check(int(tokens[0]) == len(rows) + 1, "DAT 阶次跳号或重复")
                value = tokens[3].upper().replace("D", "E")
                hz = Decimal(value)
                check(hz.is_finite() and hz >= 0, "DAT 频率异常")
                rows.append(value)
            elif rows:
                active = False
    check(len(rows) == 6, f"DAT 频率表应为六阶，实际为 {len(rows)} 阶")
    return rows


def check_table(dat: list[str], metrics: Record) -> None:
    frequencies = metrics["frequencies"]
    check(
        len(frequencies) == 6 and metrics["first_frequency"] == frequencies[0],
        "一阶或六阶表不符",
    )
    for i, (raw, q) in enumerate(zip(dat, frequencies, strict=True), 1):
        check(
            q["unit"] == "Hz" and Decimal(str(q["value"])) == Decimal(raw),
            f"第 {i} 阶与 DAT 显示值或单位不符",
        )
    mass = metrics["mass"]
    check(
        mass["unit"] == "t" and math.isfinite(mass["value"]) and mass["value"] > 0,
        "计算质量无效",
    )


def check_fields(
    mesh: Record, dat: list[str], frd: Path, vtu: Path, job_id: str, run_id: str
) -> list[Record]:
    import numpy as np
    import pyvista as pv
    from vibecae.solvers.calculix.results import FRAME_TIME_RTOL, _frd_modes

    modes, _ = _frd_modes(frd)
    check(
        sorted(modes) == MODES,
        f"FRD 阶次为 {sorted(modes)}，缺少 {sorted(set(MODES) - modes.keys())}",
    )
    grid = pv.read(vtu)
    for key, expected in (("job_id", job_id), ("run_id", run_id), ("units", UNITS)):
        check(list(grid.field_data[key]) == [expected], f"VTU {key} 不符")
    nodes = {n: point for n, *point in mesh["nodes"]}
    labels = grid.point_data["node_label"].tolist()
    check(
        len(labels) == len(nodes) and set(labels) == nodes.keys(),
        "VTU 节点编号覆盖不完整",
    )
    check(
        np.allclose(grid.points, [nodes[n] for n in labels], atol=1e-9, rtol=0),
        "VTU 节点位置不符",
    )
    cells = {e: ids for e, *ids in mesh["elements"]}
    eids = grid.cell_data["element_label"].tolist()
    check(len(eids) == len(cells) and set(eids) == cells.keys(), "VTU 单元不符")
    check(np.all(grid.celltypes == pv.CellType.QUADRATIC_TETRA), "VTU 单元类型不符")
    actual = np.asarray(labels)[grid.cell_connectivity.reshape((-1, 10))]
    check(np.array_equal(actual, [cells[e] for e in eids]), "VTU 实体单元连接关系不符")
    evidence = []
    fixed = {n for region in mesh["supports"].values() for n in region}
    constrained = [label in fixed for label in labels]
    for i, raw in enumerate(dat, 1):
        freq, disp = modes[i]
        check(
            math.isclose(freq, float(raw), rel_tol=FRAME_TIME_RTOL),
            f"第 {i} 阶 FRD 频率不符",
        )
        check(disp.keys() == nodes.keys(), f"第 {i} 阶 FRD 节点缺失或错配")
        key = f"MODE_{i}"
        check(
            key in grid.point_data and np.all(grid.point_data[key + "_valid"] == 1),
            f"第 {i} 阶 VTU 缺场或缺节点",
        )
        values = np.asarray([disp[n] for n in labels])
        check(np.all(values[constrained] == 0), f"第 {i} 阶的固定孔壁有非零位移")
        peak = np.linalg.norm(values, axis=1).max()
        check(np.isfinite(peak) and peak > 0, f"第 {i} 阶振型无效")
        published = grid.point_data[key]
        check(
            published.shape == (len(nodes), 3)
            and np.allclose(published, values / peak, atol=1e-12, rtol=1e-10),
            f"第 {i} 阶 VTU 与 FRD 归一化场不符",
        )
        evidence.append(
            {
                "mode": i,
                "dat_hz": raw,
                "frd_hz": freq,
                "field": key,
                "covered_nodes": len(nodes),
            }
        )
    return evidence


def chain(
    root: Path, ws: Path, record: Record, run_id: str
) -> tuple[Path, Path, Record]:
    """先锁定唯一运行，再允许使用基线按任务提取结果的接口。"""
    inp = f"{checked_revision(record['revision'])}.inp"
    target = record["target"]
    check(target["version"] == f"work/v001/{inp}", "冻结输入路径异常")
    job_id = target["job_id"]
    check(re.fullmatch(r"J[0-9]{8}-[0-9]{3,}", job_id), "非法任务号")
    check(re.fullmatch(r"R[A-Za-z0-9_-]+", run_id), "非法运行号")
    job = ws / job_id
    solved = read(root / "ticket.json")
    ticket = solved["ticket"]
    check(
        solved["job_status"] == "succeeded" and ticket["state"] == "completed",
        "求解没有成功",
    )
    check(
        solved["run"] == {"job_id": job_id, "run_id": run_id, "solver": "calculix"},
        "提交回执未指向指定运行",
    )
    check(
        ticket["job_id"] == job_id
        and ticket["run_id"] == run_id
        and ticket["solver"] == "calculix",
        "票据与运行不符",
    )
    check(
        ticket["fingerprint"] == target["fingerprint"]
        and ticket["version"] == target["version"],
        "票据输入不符",
    )
    review_sha = digest(root / "review.json")
    check(ticket["idempotency_key"] == review_sha, "票据未绑定该复核包")
    (ticket_file,) = (ws / "queue/tickets").glob("Q*.json")
    check(read(ticket_file) == ticket, "票据回读不一致")
    check(
        [p.name for p in (job / "run").iterdir()] == [run_id],
        "本包应且仅应有一次指定运行",
    )
    raw = job / "run" / run_id / "ccx"
    signed = job / "review/confirm-001.json"
    confirmation = read(signed)
    check(
        read(root / "confirmation.json")
        == {"review_sha256": review_sha, "confirmation": confirmation},
        "签署回执不符",
    )
    check(
        confirmation["targets"] == [target]
        and all(
            confirmation["checklist"][k] is True for k in record["required_checklist"]
        ),
        "签署目标或复核清单不符",
    )
    history = [json.loads(row) for row in (job / "log.jsonl").read_bytes().splitlines()]
    events = [e for e in history if e["new_state"] != e["previous_state"]]
    check(
        [e["new_state"] for e in events]
        == [
            "draft",
            "prepared",
            "pending_review",
            "confirmed",
            "queued",
            "running",
            "succeeded",
        ],
        "复核至求解的状态链不完整",
    )
    _, _, review, sign, queue, start, finish = events
    check(
        all(
            e["input_fingerprint"] == target["fingerprint"]
            for e in (review, sign, queue, start, finish)
        ),
        "复核到求解的输入指纹变化",
    )
    check(
        sign["actor"] == "human"
        and sign["tool"] == "confirm_review"
        and sign["details"]["sha256"] == digest(signed),
        "复核记录与审计不符",
    )
    check(
        queue["details"]["ticket_id"]
        == start["details"]["ticket_id"]
        == ticket["ticket_id"],
        "入队或启动票据不符",
    )
    check(
        start["details"]["run_id"] == finish["details"]["run_id"] == run_id,
        "运行日志不符",
    )
    check(
        start["details"]["submission"] == target["submission"]
        and finish["details"]["units"] == UNITS,
        "启动提交物或单位已变",
    )
    for path in (
        job / "input" / inp,
        job / target["version"],
        job / "work/v001/.submission/model.inp",
        raw.parent / inp,
        raw / "model.inp",
    ):
        check(
            digest(path) == record["source_sha256"][inp],
            f"复核前后输入字节不一致 {path.name}",
        )
    return job, raw, finish["details"]


def inspect(root: Path, ws: Path, record: Record, run_id: str) -> Record:
    job, raw, finish = chain(root, ws, record, run_id)
    dat = dat_table(raw / "model.dat")
    results = job / "results"
    doc = read(results / "metrics.json")
    check(
        doc["job_id"] == job.name and doc["run_id"] == run_id and doc["units"] == UNITS,
        "提取结果并非指定运行或单位",
    )
    check_table(dat, doc["metrics"])
    mesh_mass_t = record["mesh"]["corner_volume_mm3"] * record["material"]["rho_t_mm3"]
    check(
        math.isclose(doc["metrics"]["mass"]["value"], mesh_mass_t, rel_tol=1e-9),
        "结果质量与直边 C3D10 单元积分质量不符",
    )
    modes = doc.get("field_sources", {}).get("modes", [])
    check(
        modes == MODES,
        f"振型缺阶 {sorted(set(MODES) - set(modes))}，保留同次 DAT 六阶表",
    )
    name = doc["vtu"]
    check(re.fullmatch(r"[0-9a-f]{24}\.vtu", name), "VTU 文件引用异常")
    vtu = results / name
    if not vtu.is_file() or not digest(vtu).startswith(name[:24]):
        raise ValueError("VTU 文件摘要不符" + missing_hint(vtu))
    mesh = mesh_for_condition(read(root / "source/mesh.json"), record)
    fields = check_fields(mesh, dat, raw / "model.frd", vtu, job.name, run_id)
    files = [raw / f for f in ("model.inp", "model.dat", "model.frd", "ccx.log")]
    files.extend(
        [
            job / "log.jsonl",
            job / "review/confirm-001.json",
            results / "metrics.json",
            vtu,
        ]
    )
    return {
        "scope": "仅核对同次输出及归属，未作独立参照验收或产品判定",
        "job_id": job.name,
        "run_id": run_id,
        "review_sha256": digest(root / "review.json"),
        "ticket_id": read(root / "ticket.json")["ticket"]["ticket_id"],
        "solver_version": finish["solver_version"],
        "units": UNITS,
        "warnings": finish["status"]["warnings"],
        "input": record,
        "signoff": read(root / "confirmation.json"),
        "metrics": doc["metrics"],
        "fields": fields,
        "sha256": {f.relative_to(job).as_posix(): digest(f) for f in files},
    }


def raw_record(raw: Path, run_id: str, table: list[str]) -> Record:
    return {
        "run_id": run_id,
        "dat_hz": table,
        "sha256": {
            f: digest(raw / f)
            for f in ("model.inp", "ccx.log", "model.dat", "model.frd")
        },
    }


def readback(root: Path, record: Record, run_id: str) -> Record:
    prior = read(root / "result.json")
    check(prior["run_id"] == run_id, "本包无指定运行")
    _, raw, _ = chain(root, root / "jobs", record, run_id)
    frd = raw / "model.frd"
    if not frd.is_file() or read(root / "raw.json") != raw_record(
        raw, run_id, dat_table(raw / "model.dat")
    ):
        raise ValueError("原始材料已变化，保留原始频率记录" + missing_hint(frd))
    result = inspect(root, root / "jobs", record, run_id)
    check(prior == result, "同次原始结果、日志或回读记录已变")
    return result
