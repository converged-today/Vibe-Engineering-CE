"""R04、R05 回读反例。仅接收自动化测试包，每个反例使用单独的新副本。"""

import argparse
import json
import re
import shutil
import subprocess
import sys
from collections.abc import Iterator
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from typing import Any
from xml.etree import ElementTree as ET

ROOT = Path(__file__).resolve().parents[2]
MARKER = "PYTEST-SIMULATION-ONLY (no engineer sign-off)"
type Record = dict[str, Any]


def require(ok: object, message: str) -> None:
    if not ok:
        raise ValueError(message)


def read(path: Path) -> Record:
    obj = json.loads(path.read_bytes())
    if not isinstance(obj, dict):
        raise TypeError(f"记录格式错误 {path.name}")
    return obj


def snapshot(folder: Path) -> dict[Path, str]:
    files = {}
    for path in folder.rglob("*"):
        require(not path.is_symlink() and not path.is_junction(), "禁止使用重定向路径")
        if path.is_file():
            files[path.relative_to(folder)] = sha256(path.read_bytes()).hexdigest()
    return files


def simulation(source: Path, run: str, digest: str) -> Record:
    marker = source.parent / "TEST-ONLY.txt"
    require(
        source.name == "review"
        and (
            source.parent.name == "fixture"
            or re.fullmatch(r"M0-\d{8}-" + re.escape(run), source.parent.name)
        )
        and not source.is_relative_to(ROOT / "workspace")
        and marker.read_text(encoding="utf-8").splitlines()[0] == MARKER,
        "仅允许带有回归标识的独立测试夹具",
    )
    receipt = read(source / "confirmation.json")
    require(receipt["confirmation"]["reviewer"] == MARKER, "拒绝非模拟确认包")
    result = read(source / "result.json")
    job = result["job_id"]
    require(
        re.fullmatch(r"J[0-9]{8}-[0-9]{3,}", job)
        and re.fullmatch(r"R[A-Za-z0-9_-]+", run)
        and result["input"]["revision"] in ("R04", "R05")
        and result["input"] == read(source / "review.json")
        and result["run_id"] == run
        and result["signoff"] == receipt
        and result["review_sha256"] == receipt["review_sha256"] == digest
        and sha256((source / "review.json").read_bytes()).hexdigest() == digest
        and read(source / "jobs" / job / "review/confirm-001.json")
        == receipt["confirmation"],
        "指定运行与自动化回归证据不符",
    )
    return result


def readback(folder: Path, run: str, digest: str, expected_error: str = "") -> str:
    before = snapshot(folder)
    proc = subprocess.run(
        [
            sys.executable,
            "-B",
            "-X",
            "utf8",
            str(ROOT / "scripts/m0_modal.py"),
            "readback",
            "--review",
            str(folder),
            "--sha256",
            digest,
            "--run-id",
            run,
        ],
        cwd=ROOT,
        capture_output=True,
        encoding="utf-8",
        timeout=120,
        check=False,
    )
    require(before == snapshot(folder), "回读修改了包内文件")
    if expected_error:
        require(
            proc.returncode == 1
            and not proc.stdout.strip()
            and expected_error in proc.stderr,
            f"{folder.name} 未按预期拒绝，{proc.stderr[-500:]}",
        )
        return proc.stderr.strip()
    require(proc.returncode == 0, f"原包回读失败，{proc.stderr[-500:]}")
    require(json.loads(proc.stdout) == read(folder / "result.json"), "原包回读不一致")
    return "六阶回读一致"


def remove_frame(frd: Path) -> None:
    """保留 FRD 网格和相邻阶次，去掉第四阶完整结果块。"""
    raw = frd.read_bytes()
    frames = list(re.finditer(rb"(?m)^ +1PSTEP +(\d+)", raw))
    require([int(f[1]) for f in frames] == list(range(1, 7)), "FRD 不是六阶单步输出")
    start, end = frames[3].start(), frames[4].start()
    require(re.search(rb"1PMODE +4\s", raw[start:end]), "第四阶 FRD 块未定位")
    frd.write_bytes(raw[:start] + raw[end:])


def remove_field(results: Path, metrics: Record, *, changed_name: bool) -> None:
    """删除第四阶全部数组，分别检查文件摘要及实际场内容。"""
    name = metrics["vtu"]
    require(re.fullmatch(r"[0-9a-f]{24}\.vtu", name), "不支持的 VTU 引用")
    tree = ET.parse(results / name)
    data = tree.find("./UnstructuredGrid/Piece/PointData")
    if data is None:
        raise ValueError("无节点场")
    for key in ("MODE_4", "MODE_4_valid", "MODE_4_magnitude"):
        array = data.find(f"./DataArray[@Name='{key}']")
        if array is None:
            raise ValueError(f"原始场已缺少 {key}")
        data.remove(array)
    raw = ET.tostring(tree.getroot(), encoding="utf-8", xml_declaration=True)
    if not changed_name:
        (results / name).write_bytes(raw)
        return
    metrics["vtu"] = sha256(raw).hexdigest()[:24] + ".vtu"
    with (results / metrics["vtu"]).open("xb") as target:
        target.write(raw)


@dataclass(frozen=True)
class Fixture:
    source: Path
    run: str
    digest: str
    revision: str
    job: str
    raw: Record
    files: dict[Path, str]

    def duplicate(self, out: Path, name: str) -> Path:
        folder = shutil.copytree(self.source, out / name)
        require(snapshot(folder) == self.files, "副本与原包不一致")
        return folder


@contextmanager
def verified(source: Path, run: str, digest: str, out: Path) -> Iterator[Fixture]:
    source = source.resolve(strict=True)
    require(
        not out.is_relative_to(source.parent) and not out.is_relative_to(ROOT),
        "反例副本必须在夹具和 CE 工程之外",
    )
    result = simulation(source, run, digest)
    before = snapshot(source)
    try:
        readback(source, run, digest)
        raw = read(source / "raw.json")
        require(
            len(raw["dat_hz"]) == len(result["fields"]) == 6
            and raw["dat_hz"] == [f["dat_hz"] for f in result["fields"]],
            "频率表与六阶回读不一致",
        )
        yield Fixture(
            source,
            run,
            digest,
            result["input"]["revision"],
            result["job_id"],
            raw,
            before,
        )
    finally:
        require(snapshot(source) == before, f"原始测试包已改变 {run}")


def single_checks(case: Fixture, out: Path) -> dict[str, str]:
    status = {"original": "六阶回读一致"}
    run, raw = case.run, case.raw
    cases = {
        "wrong-run": "指定运行",
        "missing-index": "振型缺阶 [4]",
        "missing-frd": "FRD 缺阶 [4]",
        "missing-vtu": "VTU 缺阶 [4]",
        "missing-field": "第 4 阶 VTU 缺场",
        "broken-submission": "输入与冻结源重建结果不符 model.inp",
    }
    for name, expected in cases.items():
        copy = case.duplicate(out, name)
        job = copy / "jobs" / case.job
        if name == "missing-frd":
            remove_frame(job / "run" / run / "ccx/model.frd")
        elif name.startswith("missing-"):
            results = job / "results"
            metrics = read(results / "metrics.json")
            if name == "missing-index":
                metrics["field_sources"]["modes"].remove(4)
            else:
                remove_field(results, metrics, changed_name=name == "missing-field")
            if name != "missing-vtu":
                (results / "metrics.json").write_text(
                    json.dumps(metrics), encoding="utf-8"
                )
        elif name == "broken-submission":
            with (job / "work/v001/.submission/model.inp").open("ab") as deck:
                deck.write(b"** TEST-ONLY changed submission\n")
        request = run + "-other" if name == "wrong-run" else run
        status[name] = readback(copy, request, case.digest, expected)
        dat = job / "run" / run / "ccx/model.dat"
        require(
            read(copy / "raw.json") == raw
            and sha256(dat.read_bytes()).hexdigest() == raw["sha256"]["model.dat"],
            "同次 DAT 或原始频率表变化",
        )
    return status


def cross_checks(case: Fixture, other: Fixture, out: Path) -> dict[str, str]:
    """两次真实回归的作业号可相同。只把另一运行的文件复制进新副本。"""
    donor = other.source / "jobs" / other.job
    materials = donor / "run" / other.run / "ccx"
    results = donor / "results"
    field = read(results / "metrics.json")["vtu"]
    require(re.fullmatch(r"[0-9a-f]{24}\.vtu", field), "不支持的 VTU 引用")
    cases = {
        "mixed-dat": "原始材料已变化",
        "mixed-frd": "原始材料已变化",
        "mixed-dat-index": "与 DAT 显示值或单位不符",
        "mixed-frd-index": "FRD 频率不符",
        "mixed-metrics": "提取结果并非指定运行或单位",
        "mixed-vtu": "VTU run_id 不符" if case.job == other.job else "VTU job_id 不符",
    }
    status = {}
    for name, expected in cases.items():
        copy = case.duplicate(out, name)
        job = copy / "jobs" / case.job
        target = job / "results/metrics.json"
        if name == "mixed-vtu":
            # 沿用外来文件的真实摘要名，原来的 VTU 仍在，必须按运行号拒绝。
            shutil.copyfile(results / field, target.parent / field)
            metrics = read(target)
            metrics["vtu"] = field
            target.write_text(json.dumps(metrics), encoding="utf-8")
        elif name == "mixed-metrics":
            shutil.copyfile(results / "metrics.json", target)
        else:
            filename = "model.dat" if name.startswith("mixed-dat") else "model.frd"
            shutil.copyfile(
                materials / filename, job / "run" / case.run / "ccx" / filename
            )
            if name.endswith("-index"):
                # 同步换掉该项摘要，检验内部表值和场频率，排除仅靠文件摘要拦截。
                index = read(copy / "raw.json")
                index["sha256"][filename] = other.raw["sha256"][filename]
                if filename == "model.dat":
                    index["dat_hz"] = other.raw["dat_hz"]
                (copy / "raw.json").write_text(json.dumps(index), encoding="utf-8")
        status[name] = readback(copy, case.run, case.digest, expected)
    return status


def verify(
    source: Path,
    out: Path,
    run: str,
    digest: str,
    other: tuple[Path, str, str] | None = None,
) -> Record:
    out = out.resolve()
    with ExitStack() as stack:
        case = stack.enter_context(verified(source, run, digest, out))
        donor = None
        if other is not None:
            donor = stack.enter_context(verified(*other, out))
            require(
                case.revision != donor.revision and case.run != donor.run,
                "混用反例须提供另一修订的独立运行",
            )
        out.mkdir()
        (out / "TEST-ONLY.txt").write_text(
            "故意损坏的测试副本，仅供回读反例使用。", encoding="utf-8"
        )
        status = single_checks(case, out)
        report: Record = {
            "run_id": run,
            "source_files_unchanged": len(case.files),
            "dat_hz": case.raw["dat_hz"],
            "checks": status,
        }
        # 保留原先单包命令的报告格式。
        if donor is not None:
            status.update(cross_checks(case, donor, out))
            report["revision"] = case.revision
            report["review_sha256"] = digest
            report["other"] = {
                "revision": donor.revision,
                "run_id": donor.run,
                "review_sha256": donor.digest,
                "source_files_unchanged": len(donor.files),
            }
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--review", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--sha256", required=True)
    parser.add_argument("--other-review", type=Path)
    parser.add_argument("--other-run-id")
    parser.add_argument("--other-sha256")
    args = parser.parse_args()
    pair = (args.other_review, args.other_run_id, args.other_sha256)
    if any(item is not None for item in pair) and not all(pair):
        parser.error(
            "混用反例须同时提供 --other-review、--other-run-id 和 --other-sha256"
        )
    try:
        report = verify(
            args.review,
            args.out,
            args.run_id,
            args.sha256.lower(),
            (args.other_review, args.other_run_id, args.other_sha256.lower())
            if args.other_review
            else None,
        )
    except (
        OSError,
        ValueError,
        KeyError,
        TypeError,
        IndexError,
        ET.ParseError,
        subprocess.TimeoutExpired,
    ) as exc:
        parser.exit(1, f"反例回归失败，{exc}\n")
    print(json.dumps(report, ensure_ascii=False, indent=2))
