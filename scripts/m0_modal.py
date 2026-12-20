"""M0 独立联调件。预检、人工复核、授权求解、只读查证分别调用。"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory, mkdtemp
from typing import Any

from m0_geometry import REVISIONS
from m0_modal_input import MATERIAL, UNITS, build, check, checked_revision
from m0_modal_results import (
    FOUR_HOLES,
    chain,
    checked_condition,
    dat_table,
    digest,
    inspect,
    raw_record,
    read,
    readback,
)

BASELINE = "1ebfc9389911adbdcca30e4f5427ee58e4ec883c"
BACKEND_SHA = "0cfda776d0d2b7a54cf346d6de952918975f327b393da1b8e57c784c31a0ee4f"
CCX_SHA = "169fd8aa08231db949e8e68ab7cbf84c3b6d477638bf154593ab085936270f71"
type Record = dict[str, Any]


def save(path: Path, data: Record) -> None:
    with path.open("x", encoding="utf-8", newline="\n") as stream:
        json.dump(data, stream, indent=2, ensure_ascii=False, allow_nan=False)
        stream.write("\n")


def baseline() -> None:
    import vibecae

    backend = Path(vibecae.__file__).resolve().parent
    content = sha256()
    for file in sorted(backend.rglob("*.py")):
        content.update(file.relative_to(backend).as_posix().encode())
        content.update(sha256(file.read_bytes().replace(b"\r\n", b"\n")).digest())
    check(
        content.hexdigest() == BACKEND_SHA, "请在 PYTHONPATH 指定固定基线的 ref/backend"
    )
    os.environ.setdefault("CCX_EXECUTABLE", r"E:\VibeCAE\.local\CalculiX\2.24\ccx.exe")


@contextmanager
def workspace(root: Path) -> Iterator[Path]:
    """参考后端要求纯 ASCII 根。仅临时换位本包的 jobs 子目录，保留失败记录。"""
    jobs = root / "jobs"
    if str(jobs).isascii():
        yield jobs
        return
    base = next(p for p in root.parents if str(p).isascii())
    stage = Path(mkdtemp(prefix="m0-", dir=base))
    active = stage / "jobs"
    try:
        jobs.rename(active)
        try:
            yield active
        finally:
            active.rename(jobs)
    finally:
        if not active.exists():
            stage.rmdir()


def command(ws: Path, name: str, /, **params: Any) -> Record:
    from vibecae.tools.registry import execute

    result = execute(name, params, root=ws, actor="human")
    if not result.ok:
        raise ValueError(f"{name} 失败，{result.error}")
    if not isinstance(result.data, dict):
        raise TypeError(f"{name} 没有返回记录")
    return result.data


def inputs(
    files: dict[str, bytes], revision: str = "R04", condition: str = "eight"
) -> tuple[bytes, Record]:
    step = f"{checked_revision(revision)}.step"
    check(set(files) == {"geometry.json", step, "mesh.json"}, f"{revision} 源文件不符")
    if checked_condition(condition) == "four":
        # 四孔构造器基于原八孔输入生成。旧包的八孔重建无需加载该模块。
        from m4_input import build_four

        deck, summary = build_four(files, revision)
        check(
            summary["condition"] == "four"
            and summary["revision"] == revision
            and set(summary["mesh"]["holes"]) == set(FOUR_HOLES),
            "四孔工况的修订或固定孔位不符",
        )
        return deck, summary
    hashes = {name: sha256(raw).hexdigest() for name, raw in files.items()}
    geometry = json.loads(files["geometry.json"])
    mesh = json.loads(files["mesh.json"])
    deck, counts = build(geometry, files[step], mesh, hashes, revision)
    hashes[f"{revision}.inp"] = sha256(deck).hexdigest()
    rev = geometry["revisions"][revision]
    return deck, {
        "scope": "M0 公开联调件，待人工复核。无求解授权、产品判定或独立参照结论。",
        "baseline": BASELINE,
        "backend_sha256": BACKEND_SHA,
        "python": sys.version.split()[0],
        "ccx": "CalculiX 2.24",
        "source": geometry["source"],
        "revision": revision,
        "rib_mm": REVISIONS[revision],
        "volume_mm3": rev["volume_mm3"],
        "design_mass_kg": rev["mass_kg"],
        "units": UNITS,
        "material": MATERIAL,
        "loads": "无外加载荷",
        "constraints": "H01–H08 整孔壁，含中间节点，固定平移 1–3",
        "mesh": {
            "element_type": "C3D10",
            "gmsh": mesh["gmsh_version"],
            "quality": mesh["quality"],
            **counts,
        },
        "request": "约束模态，第 1 至 6 阶，DAT 频率 Hz，FRD 振型 U（相对值）",
        "source_sha256": hashes,
    }


@contextmanager
def parse_source(source: Path) -> Iterator[Path]:
    """基线的输入指纹计算也要求 ASCII 根目录，查阅时只复制单文件 INP。"""
    if str(source).isascii():
        yield source
        return
    base = next(p for p in source.parents if str(p).isascii())
    with TemporaryDirectory(dir=base, prefix="m0-inp-") as folder:
        yield shutil.copyfile(source, Path(folder) / source.name)


def review_record(out: Path, summary: Record, reviewed: Record) -> Record:
    from vibecae.core.fingerprint import fingerprint_inp
    from vibecae.core.units import UnitSystem
    from vibecae.inp.conversion import conversion_summary
    from vibecae.inp.parser import parse_inp
    from vibecae.review import ReviewChecklist, ReviewTarget

    target = ReviewTarget.model_validate(reviewed)
    sub = target.submission
    check(
        sub and sub.solver == "calculix" and sub.units == UNITS,
        "未冻结 CalculiX 提交物",
    )
    check(sub and sub.executable_sha256 == CCX_SHA, "需核实本机 CalculiX 2.24 程序摘要")
    inp = f"{checked_revision(summary['revision'])}.inp"
    check(target.version == f"work/v001/{inp}", "冻结路径不符")
    with parse_source(out / "source" / inp) as source:
        check(
            target.fingerprint == fingerprint_inp(source, root=source.parent),
            "源输入指纹不符",
        )
        model = parse_inp(source, root=source.parent)
        conversion = conversion_summary(model, UnitSystem.MM_N_MPA).model_dump(
            mode="json"
        )
    inp_sha = summary["source_sha256"][inp]
    check(
        sub and sub.files == {"model.inp": inp_sha} and sub.sources == {inp: inp_sha},
        "目标文件摘要不符",
    )
    prepared = json.loads((out / "precheck.json").read_bytes())
    check(
        prepared
        == {
            "version": "v001",
            "entry": target.version,
            "changes": [],
            "conversion": conversion,
        },
        "预检明细与重建输入不符",
    )
    converted = conversion["scopes"]["MODEL"]
    mesh = json.loads((out / "source/mesh.json").read_bytes())
    check(
        converted["node_count"] == len(mesh["nodes"])
        and converted["element_counts"] == {"C3D10": len(mesh["elements"])},
        "预检后实体网格不符",
    )
    # 四孔输入仍保留全部八个 NSET，只有 *Boundary 的作用范围改变。
    for hole, members in mesh["supports"].items():
        check(
            sorted(converted["nsets"][hole]["members"]) == sorted(members),
            f"预检后 {hole} 支承改变",
        )
    return {
        **summary,
        "precheck_sha256": digest(out / "precheck.json"),
        "target": target.model_dump(mode="json"),
        "submission_path": f"jobs/{target.job_id}/work/v001/.submission/model.inp",
        "required_checklist": ReviewChecklist.required_for(target),
    }


def new_output(path: Path) -> Path:
    out = path.resolve()
    check(
        not out.is_relative_to(Path(__file__).resolve().parents[1] / "workspace"),
        "不能写入默认工作区",
    )
    path.mkdir()
    return out


def prepare(args: argparse.Namespace) -> Record:
    revision = checked_revision(getattr(args, "revision", "R04"))
    condition = checked_condition(getattr(args, "condition", "eight"))
    inp = f"{revision}.inp"
    files = {
        "geometry.json": args.geometry.read_bytes(),
        f"{revision}.step": args.step.read_bytes(),
        "mesh.json": args.mesh.read_bytes(),
    }
    deck, summary = inputs(files, revision, condition)
    out = new_output(args.out)
    source = out / "source"
    source.mkdir()
    files[inp] = deck
    for name, raw in files.items():
        (source / name).write_bytes(raw)
    (out / "jobs").mkdir()
    with workspace(out) as ws:
        created = command(
            ws,
            "create_job",
            source=source / inp,
            name=f"{revision}-{condition}",
            project="M0-public-fixture",
            solver="calculix",
        )
        job = created["id"]
        save(out / "precheck.json", command(ws, "precheck", job_id=job, units=UNITS))
        target = command(ws, "request_review", job_id=job)
        record = review_record(out, summary, target)
        verified_target(ws, record, signed=False)
    save(out / "review.json", record)
    return {
        "state": "pending_review",
        "job_id": job,
        "review": str(out),
        "sha256": digest(out / "review.json"),
        "checklist": record["required_checklist"],
    }


def load_review(root: Path, expected: str) -> Record:
    raw = (root / "review.json").read_bytes()
    check(sha256(raw).hexdigest() == expected.lower(), "复核包摘要不匹配")
    record = json.loads(raw)
    if not isinstance(record, dict):
        raise TypeError("复核记录格式错误")
    revision = checked_revision(record.get("revision"))
    condition = checked_condition(record.get("condition", "eight"))
    inp = f"{revision}.inp"
    expected_sources = ("geometry.json", f"{revision}.step", "mesh.json")
    check(
        set(record["source_sha256"]) == {*expected_sources, inp}
        and record["target"]["version"] == f"work/v001/{inp}",
        "复核修订与冻结路径或摘要清单不符",
    )
    for path in root.rglob("*"):
        check(
            not path.is_symlink() and not path.is_junction(),
            f"包内禁止重定向路径 {path.name}",
        )
    files = {name: (root / "source" / name).read_bytes() for name in expected_sources}
    deck, summary = inputs(files, revision, condition)
    check((root / "source" / inp).read_bytes() == deck, "冻结源重建 INP 不一致")
    check(
        record == review_record(root, summary, record["target"]),
        "复核包展示、路径或冻结源不一致",
    )
    job = root / "jobs" / record["target"]["job_id"]
    details = read(job / "job.json")
    check(
        details["id"] == job.name
        and details["source_file"] == f"input/{inp}"
        and details["name"] == f"{revision}-{condition}",
        "任务记录与复核修订或工况不一致",
    )
    for path in (
        job / "input" / inp,
        job / "work/v001" / inp,
        root / record["submission_path"],
    ):
        check(path.read_bytes() == deck, f"输入与冻结源重建结果不符 {path.name}")
    return record


def verified_target(ws: Path, record: Record, *, signed: bool) -> None:
    from vibecae.review import ReviewTarget
    from vibecae.review.gate import capture_target, verify_confirmation
    from vibecae.review.submission import verify_prepared
    from vibecae.workspace.job_store import job_operation

    target = ReviewTarget.model_validate(record["target"])
    inp = f"{checked_revision(record['revision'])}.inp"
    with job_operation(ws, target.job_id) as op:
        current, _ = capture_target(op)
        check(current == target, "工作输入、提交物或运行环境已改变")
        verify_prepared(op, current.version, current.submission)
        check(
            current.submission and current.submission.executable_sha256 == CCX_SHA,
            "求解程序摘要不一致",
        )
        check(
            op.job.source_file == f"input/{inp}"
            and digest(op.directory / op.job.source_file)
            == record["source_sha256"][inp],
            "导入源文件已变",
        )
        if signed:
            check(op.job.status == "confirmed", "需要人工签署且未提交的复核包")
            verify_confirmation(op, current)
        else:
            check(op.job.status == "pending_review", "当前任务并非待复核状态")


def validate_checklist(
    reviewer: str, items: list[str], required: list[str]
) -> dict[str, bool]:
    check(reviewer.strip(), "缺少复核人")
    check(sorted(items) == sorted(required), f"逐项复核后须完整提供清单 {required}")
    return {key: True for key in items}


def extraction_ready() -> None:
    import numpy as np
    import pyvista as pv
    from vibecae.results.publish import publish_results
    from vibecae.solvers.calculix.results import _frd_modes
    from vibecae.tools.registry import commands

    check(
        "extract_results" in commands()
        and all(
            callable(f) for f in (np.asarray, pv.read, publish_results, _frd_modes)
        ),
        "缺少提取或回读组件",
    )


def extract(
    root: Path, ws: Path, record: Record, run_id: str, *, recovery: bool
) -> Record:
    job, raw, _ = chain(root, ws, record, run_id)
    check(not any((job / "results").iterdir()), "已有结果，拒绝覆盖")
    try:
        table = dat_table(raw / "model.dat")
        inputs_before = raw_record(raw, run_id, table)
        if recovery:
            check(
                read(root / "raw.json") == inputs_before, "原始结果摘要不符，拒绝重提取"
            )
        else:
            save(root / "raw.json", inputs_before)
        command(ws, "extract_results", job_id=job.name)
        result = inspect(root, ws, record, run_id)
        check(raw_record(raw, run_id, table) == inputs_before, "提取期间原始结果已变")
        save(root / "result.json", result)
        return result
    except Exception as exc:
        save(
            root / "extraction-error.json",
            {"run_id": run_id, "reason": str(exc), "stage": "提取或回读"},
        )
        raise


def recover(root: Path, record: Record, args: argparse.Namespace) -> Record:
    job, raw, _ = chain(root, root / "jobs", record, args.run_id)
    check(
        read(root / "raw.json")
        == raw_record(raw, args.run_id, dat_table(raw / "model.dat")),
        "原始结果摘要不符",
    )
    check(not args.out.resolve().is_relative_to(root), "恢复目录不能在原包内")
    out = new_output(args.out)
    for name in (
        "review.json",
        "precheck.json",
        "confirmation.json",
        "ticket.json",
        "raw.json",
    ):
        shutil.copyfile(root / name, out / name)
    shutil.copytree(root / "source", out / "source")
    shutil.copytree(
        root / "jobs", out / "jobs", ignore=shutil.ignore_patterns("results")
    )
    (out / "jobs" / job.name / "results").mkdir()
    copy = load_review(out, args.sha256)
    with workspace(out) as ws:
        return extract(out, ws, copy, args.run_id, recovery=True)


def operate(args: argparse.Namespace) -> Record:
    root = args.review.resolve(strict=True)
    expected = args.sha256.lower()
    record = load_review(root, expected)
    job = record["target"]["job_id"]
    if args.action == "readback":
        return readback(root, record, args.run_id)
    if args.action == "recover":
        extraction_ready()
        return recover(root, record, args)
    with workspace(root) as ws:
        if args.action == "confirm":
            from vibecae.review import ReviewChecklist, ReviewTarget

            required = ReviewChecklist.required_for(
                ReviewTarget.model_validate(record["target"])
            )
            checklist = validate_checklist(args.reviewer, args.checklist, required)
            check(not (root / "confirmation.json").exists(), "复核包已有签署回执")
            verified_target(ws, record, signed=False)
            signed = command(
                ws,
                "confirm_review",
                targets=[record["target"]],
                reviewer=args.reviewer.strip(),
                checklist=checklist,
            )
            save(
                root / "confirmation.json",
                {"review_sha256": expected, "confirmation": signed},
            )
            return {"state": "confirmed", "job_id": job, "reviewer": signed["reviewer"]}
        verified_target(ws, record, signed=True)
        extraction_ready()
        receipt = json.loads((root / "confirmation.json").read_bytes())
        original = json.loads((ws / job / "review/confirm-001.json").read_bytes())
        check(
            receipt == {"review_sha256": expected, "confirmation": original},
            "签署未绑定本复核包",
        )
        check(
            not any((ws / job / "run").iterdir())
            and not (root / "ticket.json").exists(),
            "不可重复提交",
        )
        solved = command(ws, "solve", job_id=job, wait=True, idempotency_key=expected)
        save(root / "ticket.json", solved)
        check(
            solved["job_status"] == "succeeded",
            f"求解未成功，见 ticket.json 和原始日志 {job}",
        )
        return extract(root, ws, record, solved["run"]["run_id"], recovery=False)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest="action", required=True)
    prep = actions.add_parser("prepare")
    prep.add_argument("--revision", choices=tuple(REVISIONS), default="R04")
    prep.add_argument("--condition", choices=("eight", "four"), default="eight")
    for key in ("geometry", "step", "mesh", "out"):
        prep.add_argument("--" + key, required=True, type=Path)
    for name in ("confirm", "run", "readback", "recover"):
        action = actions.add_parser(name)
        action.add_argument("--review", type=Path, required=True)
        action.add_argument("--sha256", required=True)
        if name == "confirm":
            action.add_argument("--reviewer", required=True)
            action.add_argument("--checklist", nargs="+", required=True)
        if name in ("readback", "recover"):
            action.add_argument("--run-id", required=True)
        if name == "recover":
            action.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    try:
        from vibecae.core.errors import VibeCAEError
    except ImportError as exc:
        parser.exit(1, f"请使用参考虚拟环境并指定固定基线 PYTHONPATH，{exc}\n")
    try:
        baseline()
        result = prepare(args) if args.action == "prepare" else operate(args)
        print(json.dumps(result, ensure_ascii=False, indent=2))
    except KeyError as exc:
        parser.exit(1, f"{args.action} 未完成，缺少必要字段 {exc}\n")
    except (
        VibeCAEError,
        OSError,
        ValueError,
        TypeError,
        RuntimeError,
        ArithmeticError,
        ImportError,
        IndexError,
    ) as exc:
        parser.exit(1, f"{args.action} 未完成，{type(exc).__name__} {exc}\n")


if __name__ == "__main__":
    main()
