"""手动回归：仅在独立模拟复核包的副本上执行 recover，不启动任何外部程序。"""

import argparse
import io
import json
import runpy
import shutil
import sys
from contextlib import redirect_stderr, redirect_stdout
from hashlib import sha256
from pathlib import Path
from typing import Any, NamedTuple
from unittest.mock import patch

from r04_negative import (
    MARKER,
    ROOT,
    Record,
    read,
    remove_field,
    remove_frame,
    require,
    simulation,
    snapshot,
)


class Fixture(NamedTuple):
    revision: str
    run: str
    digest: str
    nodes: int

    @property
    def package(self) -> Path:
        return ROOT.parent / "outputs/Vibe-Engineering-CE" / f"M0-20261219-{self.run}"


R04 = Fixture(
    "R04",
    "Rztnykz9i",
    "b62c51b08ceca5a8a807c636885c21bbf4ea96c78ee2635d51d0fb8a563fd05e",
    10650,
)
R05 = Fixture(
    "R05",
    "Rc5fj00ri",
    "a4192d47831ce52f4cc537c2518cf8d97ef0329f571c7c8976ecb39d89ac2f41",
    10647,
)
BASE = ROOT.parent / "tmp/ce-r05/recovery01"
LEGACY_BASE = ROOT.parent / "tmp/m0next01"


def forbid_process(event: str, args: tuple[object, ...]) -> None:
    if event in {"subprocess.Popen", "os.system", "os.spawn", "os.exec"}:
        raise RuntimeError(f"恢复测试禁止启动子进程 {event}")


def invoke(
    source: Path, out: Path | None, run: str, digest: str, error: str = ""
) -> str:
    from vibecae.tools import registry

    script = ROOT / "scripts/m0_modal.py"
    argv = [
        str(script),
        "recover" if out else "readback",
        "--review",
        str(source),
        "--sha256",
        digest,
        "--run-id",
        run,
    ]
    if out is not None:
        argv.extend(["--out", str(out)])
    execute = registry.execute
    calls: list[str] = []

    def extract_only(name: str, *args: Any, **kwargs: Any) -> Any:
        calls.append(name)
        require(out and not error and calls == ["extract_results"], f"禁止调用 {name}")
        return execute(name, *args, **kwargs)

    stdout, stderr = io.StringIO(), io.StringIO()
    before = snapshot(source)
    with (
        patch.object(registry, "execute", extract_only),
        patch.object(sys, "argv", argv),
        patch.object(sys, "path", [str(script.parent), *sys.path]),
        redirect_stdout(stdout),
        redirect_stderr(stderr),
    ):
        code = 0
        try:
            runpy.run_path(str(script), run_name="__main__")
        except SystemExit as exc:
            code = int(str(exc.code))
        finally:
            require(snapshot(source) == before, "回读或恢复更改了来源副本")
    require(calls == (["extract_results"] if out and not error else []), "命令调用不符")
    message = stderr.getvalue().strip()
    if error:
        require(
            code == 1 and not stdout.getvalue() and error in message,
            f"未按预期拒绝 {error}，{message[-500:]}",
        )
        return message
    require(code == 0, f"恢复失败 {message[-500:]}")
    require(
        json.loads(stdout.getvalue()) == read((out or source) / "result.json"),
        "恢复回读不一致",
    )
    return "已在新目录重提取" if out else "指定运行回读一致"


def check_restored(review: Path, target: Path, original: Record, case: Fixture) -> None:
    result = read(target / "result.json")
    require(
        result == original
        and result["input"]["revision"] == case.revision
        and result["run_id"] == case.run
        and [f["mode"] for f in result["fields"]] == list(range(1, 7))
        and all(f["covered_nodes"] == case.nodes for f in result["fields"]),
        "六阶结果或运行归属不一致",
    )
    for name in (
        "ticket.json",
        "raw.json",
        "confirmation.json",
        "review.json",
        "precheck.json",
        "result.json",
    ):
        require(
            (target / name).read_bytes() == (review / name).read_bytes(),
            f"恢复改变了 {name}",
        )
    old = review / "jobs" / original["job_id"]
    new = target / "jobs" / original["job_id"]
    require(
        (old / "log.jsonl").read_bytes() == (new / "log.jsonl").read_bytes(),
        "恢复产生了新的运行日志",
    )
    for folder in ("run", "review", "results"):
        require(
            snapshot(old / folder) == snapshot(new / folder), f"{folder} 文件有变化"
        )
    require(snapshot(review / "source") == snapshot(target / "source"), "冻结输入变化")
    invoke(target, None, case.run, case.digest)


def verify(review: Path, out: Path, run: str, digest: str) -> Record:
    review = review.resolve(strict=True)
    case = R04 if run == R04.run else R05
    require(
        review == case.package / "review" and run == case.run and digest == case.digest,
        "仅允许指定的 R04 或 R05 公开模拟回归包、运行号和摘要组合",
    )
    parent = out.resolve().parent
    require(
        (parent == BASE or (case == R04 and parent == LEGACY_BASE))
        and out.name.startswith("recovery-"),
        "请在指定的隔离目录下新建 recovery- 前缀目录",
    )
    before = snapshot(case.package)
    original = simulation(review, run, digest)
    require(original["input"]["revision"] == case.revision, "包内修订与指定运行不符")
    job = original["job_id"]
    out.mkdir()
    (out / "TEST-ONLY.txt").write_text(
        MARKER + "\n仅限恢复测试，无工程师签署。\n", encoding="utf-8"
    )
    try:
        # 去掉所有已发布结果，防止把复制旧 VTU 当作重新提取。
        source = shutil.copytree(
            review,
            out / "source",
            ignore=shutil.ignore_patterns("result.json", "results"),
        )
        require(
            not (source / "result.json").exists() and not list(source.rglob("*.vtu")),
            "副本仍有旧结果",
        )
        target = out / "restored"
        invoke(source, target, run, digest)
        check_restored(review, target, original, case)
        restored = snapshot(target)

        # 只删第 4 阶的发布数组。保留同次原始 FRD、DAT 和其他阶次的场。
        partial = shutil.copytree(review, out / "missing-field")
        results = partial / "jobs" / job / "results"
        remove_field(results, read(results / "metrics.json"), changed_name=False)
        errors = {
            "missing_field": invoke(partial, None, run, digest, "VTU 缺阶 [4]"),
        }
        repaired = out / "restored-field"
        invoke(partial, repaired, run, digest)
        check_restored(review, repaired, original, case)
        require(
            snapshot(partial / "jobs" / job / "run")
            == snapshot(review / "jobs" / job / "run"),
            "第四阶缺场试验改变了原始资料",
        )

        # 错号使用另一版真实编号，但不读取另一版的任何资料。
        other_run = R05.run if case == R04 else R04.run
        errors["wrong_run"] = invoke(
            source, out / "wrong", other_run, digest, "指定运行"
        )
        errors["existing"] = invoke(source, target, run, digest, "FileExistsError")
        require(restored == snapshot(target), "已有恢复结果被覆盖")
        for damage in ("damaged_frd", "missing_frame"):
            broken = shutil.copytree(source, out / damage)
            frd = broken / "jobs" / job / "run" / run / "ccx/model.frd"
            if damage == "missing_frame":
                remove_frame(frd)
            else:
                with frd.open("ab") as stream:
                    stream.write(b"\nTEST-ONLY damaged FRD\n")
            errors[damage] = invoke(
                broken, out / "invalid", run, digest, "原始结果摘要不符"
            )
            require(not (out / "invalid").exists(), "无效原始资料产生了恢复目录")
        require(not (out / "wrong").exists(), "错号产生了恢复目录")
    finally:
        require(before == snapshot(case.package), "原包文件发生变化")
    hashes = {p.as_posix(): value for p, value in before.items()}
    return {
        "scope": MARKER,
        "revision": case.revision,
        "run_id": run,
        "review_sha256": digest,
        "source_files_unchanged": len(hashes),
        "package_manifest_sha256": sha256(
            json.dumps(hashes, sort_keys=True).encode()
        ).hexdigest(),
        "restored_result_sha256": {
            folder.name: sha256((folder / "result.json").read_bytes()).hexdigest()
            for folder in (target, repaired)
        },
        "fields": original["fields"],
        "sha256": original["sha256"],
        "rejected": errors,
        "original_files": hashes,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--review", type=Path, default=R04.package / "review")
    parser.add_argument("--run-id", default=R04.run)
    parser.add_argument("--sha256", default=R04.digest)
    args = parser.parse_args()
    sys.addaudithook(forbid_process)
    try:
        report = verify(args.review, args.out, args.run_id, args.sha256.lower())
        with (args.out / "recovery.json").open("x", encoding="utf-8") as output:
            json.dump(report, output, ensure_ascii=False, indent=2)
    except (ValueError, OSError, TypeError, RuntimeError, KeyError, IndexError) as exc:
        parser.exit(1, f"恢复测试未通过，{exc}\n")
    print(
        f"{args.run_id} 六阶恢复一致。原包 {report['source_files_unchanged']} 个文件未变。"
    )
