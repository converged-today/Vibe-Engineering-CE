"""只用标准库校验指定回归 ZIP，仅读取文件，不解压或执行内容。"""

import argparse
import json
from hashlib import file_digest, sha256
from pathlib import Path, PurePosixPath
from typing import Any
from zipfile import BadZipFile, ZipFile

REVISIONS = {"R04": 4, "R05": 5}
type Record = dict[str, Any]


def _verify_revision(
    z: ZipFile, manifest: Record, result: Record, audit: Record, requested: str | None
) -> None:
    review = json.loads(z.read("review/review.json"))
    revision = review["revision"]
    if revision not in REVISIONS or (requested is not None and requested != revision):
        raise ValueError("复核包与指定修订不符")
    # 首批 R04 的 replay.json 未记录修订。复核记录本身必须明确写出修订。
    replay = json.loads(z.read("replay.json"))
    source = review["source_sha256"]
    target = review["target"]
    if not (
        replay.get("revision", "R04") == revision
        and replay["review_sha256"] == manifest["review_sha256"]
        and result["signoff"]["review_sha256"] == manifest["review_sha256"]
        and result["input"] == review
        and result["job_id"] == target["job_id"]
        and audit["source_sha256"] == source
        and all(
            item.get("revision", revision) == revision
            for item in (manifest, result, audit)
        )
    ):
        raise ValueError("重放、核对或运行输入与复核修订不符")

    step, inp = f"{revision}.step", f"{revision}.inp"
    hashes = manifest["sha256"]
    if set(source) != {step, inp, "geometry.json", "mesh.json"} or any(
        hashes.get("review/source/" + key) != value for key, value in source.items()
    ):
        raise ValueError("复核源文件与修订不符")
    # native/ 与 mesh/ 可保留两版，真正用于求解的 STEP、INP 只能属于所选修订。
    geometry = json.loads(z.read("review/source/geometry.json"))["revisions"][revision]
    mesh = json.loads(z.read("review/source/mesh.json"))
    if not (
        review["rib_mm"] == geometry["rib_mm"] == REVISIONS[revision]
        and hashes["native/geometry.json"] == source["geometry.json"]
        and hashes[f"native/{revision}.native.json"] == geometry["native_sha256"]
        and hashes[f"native/{step}"]
        == geometry["step_sha256"]
        == mesh["step_sha256"]
        == source[step]
        and hashes[f"mesh/{revision}/nominal/mesh.json"] == source["mesh.json"]
    ):
        raise ValueError("原生件、STEP 或网格混版")

    job = f"review/jobs/{result['job_id']}/"
    run = f"run/{result['run_id']}/"
    paths = {
        "review/source/" + inp,
        job + "input/" + inp,
        job + "work/v001/" + inp,
        job + "work/v001/.submission/model.inp",
        job + run + inp,
        job + run + "ccx/model.inp",
    }
    actual = {
        name: checksum
        for name, checksum in hashes.items()
        if name.startswith("review/") and name.lower().endswith((".inp", ".step"))
    }
    expected = {path: source[inp] for path in paths}
    expected["review/source/" + step] = source[step]
    if not (
        actual == expected
        and target["version"] == "work/v001/" + inp
        and target["submission"]["sources"] == {inp: source[inp]}
        and target["submission"]["files"] == {"model.inp": source[inp]}
    ):
        raise ValueError("输入文件混版或与冻结 INP 不符")


def _verify_results(z: ZipFile, hashes: Record, result: Record) -> None:
    job = "review/jobs/" + result["job_id"] + "/"
    run = result["run_id"]
    files = result["sha256"]
    for path, checksum in files.items():
        if hashes.get(job + path) != checksum:
            raise ValueError("运行结果与归档不符 " + path)
    modes = result["fields"]
    if [f["mode"] for f in modes] != list(range(1, 7)):
        raise ValueError("振型清单不完整")
    # 防止删去结果索引后仅靠逐文件循环通过，以及混入另一版同名任务的表或场。
    metrics = json.loads(z.read(job + "results/metrics.json"))
    raw = json.loads(z.read("review/raw.json"))
    vtu = [name for name in files if name.endswith(".vtu")]
    if not (
        raw["run_id"] == metrics["run_id"] == run
        and metrics["job_id"] == result["job_id"]
        and metrics["metrics"] == result["metrics"]
        and "results/metrics.json" in files
        and vtu == ["results/" + metrics["vtu"]]
        and raw["dat_hz"] == [mode["dat_hz"] for mode in modes]
        and set(raw["sha256"]) == {"model.inp", "model.dat", "model.frd", "ccx.log"}
        and all(
            files.get(f"run/{run}/ccx/{name}") == value
            for name, value in raw["sha256"].items()
        )
        and json.loads(z.read("review/confirmation.json")) == result["signoff"]
    ):
        raise ValueError("运行号、原表、场或结果索引不符")


def verify_bundle(
    archive: Path, expected: str, run_id: str, *, revision: str | None = None
) -> int:
    with archive.open("rb") as src:
        if file_digest(src, "sha256").hexdigest() != expected.lower():
            raise ValueError("整包摘要与预期不符")
        with ZipFile(src) as z:
            names = z.namelist()
            if names.count("manifest.json") != 1 or len(set(names)) != len(names):
                raise ValueError("清单缺失或文件名重复")
            manifest = json.loads(z.read("manifest.json"))
            hashes = manifest["sha256"]
            if manifest["run_id"] != run_id:
                raise ValueError("运行号与清单不符")
            if set(names) != set(hashes) | {"manifest.json"}:
                raise ValueError("ZIP 内容与清单不符")
            for name, expected_hash in hashes.items():
                path = PurePosixPath(name)
                if (
                    path.is_absolute()
                    or ".." in path.parts
                    or path.as_posix() != name
                    or ":" in name
                    or "\\" in name
                ):
                    raise ValueError("异常文件路径")
                with z.open(name) as f:
                    actual = sha256()
                    for block in iter(lambda: f.read(1024 * 1024), b""):
                        actual.update(block)
                    if actual.hexdigest() != expected_hash:
                        raise ValueError("内容摘要不符 " + name)
            result = json.loads(z.read("review/result.json"))
            audit = json.loads(z.read("audit.json"))
            if not (
                manifest["review_sha256"]
                == hashes["review/review.json"]
                == result["review_sha256"]
                == audit["review_sha256"]
                and result["run_id"] == run_id
                and result["signoff"]["confirmation"]["reviewer"]
                == "PYTEST-SIMULATION-ONLY (no engineer sign-off)"
            ):
                raise ValueError("回归标记、运行或复核记录不符")
            _verify_revision(z, manifest, result, audit, revision)
            _verify_results(z, hashes, result)
            return len(hashes)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("--sha256", required=True, help="从可信记录取得的整个 ZIP 摘要")
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--revision", choices=REVISIONS, help="额外限定预期的端盖修订")
    args = parser.parse_args()
    try:
        n = verify_bundle(
            args.archive, args.sha256, args.run_id, revision=args.revision
        )
    except (OSError, ValueError, KeyError, BadZipFile, TypeError) as exc:
        parser.exit(1, f"核验失败，{exc}\n")
    print(f"{args.run_id} 共 {n} 个文件校验通过。仅核对归档完整性，未作工程验收。")
