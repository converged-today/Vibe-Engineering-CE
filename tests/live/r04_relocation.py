"""本机离线移位回归。只接受两份指定公开夹具，R05 另从固定 ZIP 独立回读。"""

import argparse
import json
import os
import shutil
import subprocess
import sys
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from typing import NamedTuple
from zipfile import ZipFile

from r04_negative import MARKER, ROOT, Record, read, require, simulation, snapshot

BASE = ROOT.parent / "tmp/m0next01"
PACKAGE = ROOT.parent / "outputs/Vibe-Engineering-CE/M0-20261219-Rztnykz9i"
PACKAGE05 = PACKAGE.with_name("M0-20261219-Rc5fj00ri")
BASE05 = ROOT.parent / "tmp/ce-r05/relocation02"
ZIP05 = PACKAGE05.with_suffix(".zip")
ZIP_SHA = "e7ca984634cce2d3ce85f19bcef20b43a1dfc888459d144a87182ef9c592405b"
PARTS = ("native", "mesh", "review")


class Fixture(NamedTuple):
    revision: str
    run: str
    digest: str


FIXTURES = {
    PACKAGE: Fixture(
        "R04",
        "Rztnykz9i",
        "b62c51b08ceca5a8a807c636885c21bbf4ea96c78ee2635d51d0fb8a563fd05e",
    ),
    PACKAGE05: Fixture(
        "R05",
        "Rc5fj00ri",
        "a4192d47831ce52f4cc537c2518cf8d97ef0329f571c7c8976ecb39d89ac2f41",
    ),
}


def inspect_copy(
    copy: Path, results: Record, expected: dict[Path, str], fixture: Fixture
) -> None:
    native = copy / "native"
    review = ["--review", str(copy / "review"), "--sha256", fixture.digest]
    ce = Path(sys.executable)
    ref = ROOT.parent / "Vibe-CAE/.venv/Scripts/python.exe"
    commands = (
        (
            ce,
            "m0_check_mesh.py",
            ["--native", str(native), "--mesh", str(copy / "mesh")],
        ),
        (ce, "cad_mass.py", ["inspect-m0", str(native / "geometry.json")]),
        (ref, "m0_modal.py", ["readback", *review, "--run-id", fixture.run]),
        (ref, "m0_audit.py", [*review, "--revision", fixture.revision]),
    )
    for interpreter, script, args in commands:
        backend = BASE / "ref/backend" if interpreter == ref else ROOT / "backend"
        proc = subprocess.run(
            [interpreter, "-B", "-X", "utf8", ROOT / "scripts" / script, *args],
            env={
                **os.environ,
                "PYTHONPATH": str(backend),
                "PYTHONDONTWRITEBYTECODE": "1",
            },
            cwd=ROOT,
            capture_output=True,
            encoding="utf-8",
            timeout=120,
            check=False,
        )
        require(snapshot(copy) == expected, f"{script} 改动了副本文件")
        require(proc.returncode == 0, f"{script} 失败 {proc.stderr or proc.stdout}")
        results[script] = json.loads(proc.stdout)


def compare(results: Record, original: Record, audit: Record) -> None:
    mesh = results["m0_check_mesh.py"]
    cad = results["cad_mass.py"]
    result = results["m0_modal.py"]
    require(mesh["ok"] is True, "网格检查失败")
    require(
        cad["status"] == "pending_publication"
        and cad["budget_eligible"] is False
        and cad["material_revision"] is None,
        "待发布质量状态不符",
    )
    require(result == original, "移位回读与原运行结果不一致")
    require(results["m0_audit.py"] == audit, "移位审计与原包不一致")
    frozen = audit["source_sha256"]
    revision = original["input"]["revision"]
    run = original["run_id"]
    selected = mesh["revisions"][revision]
    (mass,) = (row for row in cad["revisions"] if row["design_revision"] == revision)
    require(
        frozen["geometry.json"] == cad["manifest_sha256"]
        and frozen["mesh.json"] == selected["mesh_sha256"]
        and frozen[f"{revision}.step"] == selected["step_sha256"] == mass["step_sha256"]
        and frozen[f"{revision}.inp"] == result["sha256"][f"run/{run}/ccx/model.inp"]
        and float(mass["mass_kg"]) == result["input"]["design_mass_kg"],
        "原生回读、网格与冻结输入摘要未对应",
    )
    require(
        [(row["mode"], row["covered_nodes"]) for row in result["fields"]]
        == [(mode, selected["nodes"]) for mode in range(1, 7)],
        "六阶场节点覆盖不符",
    )


def unpack_r05(
    folder: Path, before: dict[Path, str], original: Record
) -> dict[Path, str]:
    """从原包已知文件名建立输出清单，拒绝 ZIP 中的缺项、重名及额外路径。"""
    require(
        not ZIP05.is_symlink() and ZIP05.resolve(strict=True) == ZIP05, "拒绝重定向 ZIP"
    )
    payload = ZIP05.read_bytes()
    require(sha256(payload).hexdigest() == ZIP_SHA, "R05 ZIP 摘要不符")
    excluded = {
        "mesh.html",
        "native/editor.html",
        "review/jobs/queue/.queue.lock",
        f"review/jobs/{original['job_id']}/.job.lock",
    }
    expected = {p: h for p, h in before.items() if p.as_posix() not in excluded}
    entries = {p.as_posix(): h for p, h in expected.items()}
    with ZipFile(BytesIO(payload)) as archive:
        require(
            sorted(archive.namelist()) == sorted([*entries, "manifest.json"]),
            "ZIP 条目与原包不符",
        )
        raw = archive.read("manifest.json")
        manifest = json.loads(raw)
        require(
            manifest["review_sha256"] == original["review_sha256"]
            and manifest["run_id"] == original["run_id"]
            and manifest["sha256"] == entries,
            "ZIP 清单、运行或原包摘要不符",
        )
        folder.mkdir(parents=True)
        (folder / "manifest.json").write_bytes(raw)
        for path, digest in expected.items():
            data = archive.read(path.as_posix())
            require(sha256(data).hexdigest() == digest, f"解压文件摘要不符 {path}")
            target = folder / path
            target.parent.mkdir(parents=True, exist_ok=True)
            with target.open("xb") as stream:
                stream.write(data)
    expected[Path("manifest.json")] = sha256(raw).hexdigest()
    require(snapshot(folder) == expected, "解压落盘文件与原包或清单不符")
    return expected


def verify(package: Path, out: Path) -> None:
    require(package in FIXTURES, "仅允许指定的 R04、R05 公开测试包")
    fixture = FIXTURES[package]
    base = BASE if package == PACKAGE else BASE05
    require(
        out.parent == base and out.name.startswith("rel02-"),
        f"须在 {base} 下另建 rel02-* 目录",
    )
    before = snapshot(package)
    original = simulation(package / "review", fixture.run, fixture.digest)
    require(original["input"]["revision"] == fixture.revision, "复核修订与样件不符")
    audit = read(package / "audit.json")
    expected = {
        p: h
        for p, h in before.items()
        if p.parts[0] in PARTS or p == Path("TEST-ONLY.txt")
    }
    copy = out / "中文 移位回读"
    out.mkdir(parents=True)
    copy.mkdir()
    report: Record = {
        "ok": False,
        "scope": MARKER,
        "revision": fixture.revision,
        "run_id": fixture.run,
        "review_sha256": fixture.digest,
        "package": str(package),
        "copy": str(copy),
        "results": {},
        "source_sha256": {p.as_posix(): h for p, h in before.items()},
    }
    try:
        shutil.copy2(package / "TEST-ONLY.txt", copy)
        for name in PARTS:
            shutil.copytree(package / name, copy / name)
        require(snapshot(copy) == expected, "移位复制摘要不一致")
        inspect_copy(copy, report["results"], expected, fixture)
        compare(report["results"], original, audit)
        if package == PACKAGE05:
            extracted = out / "中文 解压回读" / "fixture"
            archive: Record = {
                "path": str(ZIP05),
                "sha256": ZIP_SHA,
                "copy": str(extracted),
                "results": {},
            }
            report["zip"] = archive
            contents = unpack_r05(extracted, before, original)
            archive["files"] = len(contents)
            archive["manifest_sha256"] = contents[Path("manifest.json")]
            require(
                simulation(extracted / "review", fixture.run, fixture.digest)
                == original,
                "解压后运行归属不符",
            )
            require(read(extracted / "audit.json") == audit, "解压后审计资料不符")
            inspect_copy(extracted, archive["results"], contents, fixture)
            compare(archive["results"], original, audit)
            require(
                read(extracted / "replay.json")["checks"]
                == archive["results"]["m0_check_mesh.py"],
                "解压后网格重放记录不符",
            )
            require(archive["results"] == report["results"], "移位与解压回读结果不同")
            archive["copy_unchanged"] = snapshot(extracted) == contents
            archive["source_unchanged"] = (
                sha256(ZIP05.read_bytes()).hexdigest() == ZIP_SHA
            )
            require(
                archive["copy_unchanged"] and archive["source_unchanged"],
                "ZIP 或解压资料发生变化",
            )
        report["ok"] = True
    except Exception as exc:
        report["error"] = str(exc)
        raise
    finally:
        report["source_unchanged"] = snapshot(package) == before
        report["copy_unchanged"] = snapshot(copy) == expected
        report["ok"] = (
            report["ok"] and report["source_unchanged"] and report["copy_unchanged"]
        )
        (out / "relocation.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
        )
    require(report["ok"], "源包或移位副本发生变化")
    print(
        f"{fixture.run} 四项通过，原包 {len(before)} 文件、副本 {len(expected)} 文件摘要一致。{out}"
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--package", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    verify(args.package.resolve(strict=True), args.out.resolve())
