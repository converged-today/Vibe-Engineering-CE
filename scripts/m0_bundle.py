"""把已验证的 M0 自动回归记录与六阶只读页面打包。只读取已有结果。"""

import argparse
import json
import re
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile

from m0_audit import audit
from m0_check_mesh import CASES, verify
from m0_modal import load_review
from m0_modal_input import check
from m0_modal_results import digest, read, readback
from m0_view import export

SIM = "PYTEST-SIMULATION-ONLY (no engineer sign-off)"
EXCLUDE = {"native/editor.html", "review/jobs/queue/.queue.lock"}
ARTIFACT = re.compile(
    r"native/(?:geometry\.json|native\.json|R0[45]\.(?:native\.json|png|step))"
    r"|mesh/R0[45]/(?:nominal/mesh\.json|(?:same-name|split-h01|missing-h04|split-missing-h04|symmetric)/check\.json)"
    r"|review/(?:review|result|confirmation|raw|precheck|ticket)\.json"
    r"|review/source/(?:R0[45]\.(?:step|inp)|(?:geometry|mesh)\.json)"
    r"|review/jobs/queue/(?:state|tickets/Q[0-9]+-J[0-9-]+)\.json"
    r"|review/jobs/J\d{8}-\d{3,}/(?:job\.json|log\.jsonl|review/confirm-001\.json"
    r"|results/(?:metrics\.json|[0-9a-f]{24}\.vtu)|input/R0[45]\.inp|work/v001/(?:R0[45]\.inp|\.submission/model\.inp)"
    r"|run/R[\w-]+/(?:R0[45]\.inp|ccx/(?:ccx\.log|spooles\.out|model\.(?:inp|cvg|dat|frd|sta|12d))))"
)


def files(root: Path) -> dict[str, str]:
    selected = {}
    for name in ("native", "mesh", "review"):
        folder = root / name
        check(
            folder.is_dir() and not folder.is_symlink() and not folder.is_junction(),
            "目录不可用",
        )
        for p in folder.rglob("*"):
            check(not p.is_symlink() and not p.is_junction(), "包内含重定向路径")
            key = p.relative_to(root).as_posix()
            if p.is_file() and key not in EXCLUDE and p.name != ".job.lock":
                check(
                    ARTIFACT.fullmatch(key) and p.stat().st_nlink == 1,
                    "意外文件或链接 " + key,
                )
                selected[key] = digest(p)
    for name in ("audit.json", "replay.json", "TEST-ONLY.txt", "modes.html"):
        path = root / name
        check(
            path.is_file() and not path.is_symlink() and path.stat().st_nlink == 1,
            "缺少独立文件 " + name,
        )
        selected[name] = digest(path)
    return selected


def pack(root: Path, run: str, expected: str, out: Path) -> None:
    root = root.resolve(strict=True)
    check(
        not out.resolve().is_relative_to(root) and out.suffix.lower() == ".zip",
        "须指定原包以外的 ZIP 文件",
    )
    check(
        not out.resolve().is_relative_to(
            (Path(__file__).resolve().parents[1] / "workspace").resolve()
        ),
        "拒绝向默认工作区导出",
    )
    before = files(root)
    review = root / "review"
    check(
        (root / "TEST-ONLY.txt").read_text(encoding="utf-8").splitlines()[0] == SIM,
        "仅限测试夹具",
    )
    checked = audit(review, expected)
    check(checked == read(root / "audit.json"), "技术核对记录不同")
    record = load_review(review, expected)
    revision = record["revision"]
    check(read(root / "replay.json").get("revision", "R04") == revision, "重放版本不符")
    for key in before:
        if key.startswith("review/") and key.endswith((".step", ".inp")):
            check(Path(key).stem in {revision, "model"}, f"混入其他版本输入 {key}")
    result = readback(review, record, run)
    check(result["signoff"]["confirmation"]["reviewer"] == SIM, "缺少模拟回归标记")
    cases = verify(root / "native", root / "mesh")
    replay = read(root / "replay.json")
    check(
        replay["checks"] == cases and replay["review_sha256"] == expected,
        "重放与复核记录不符",
    )
    check(
        all(set(rev["cases"]) == set(CASES) for rev in cases["revisions"].values()),
        "反例缺失",
    )
    for path, name in (
        ("native/geometry.json", "geometry.json"),
        (f"native/{revision}.step", f"{revision}.step"),
        (f"mesh/{revision}/nominal/mesh.json", "mesh.json"),
    ):
        check(before[path] == checked["source_sha256"][name], f"证据链断开 {name}")
    with TemporaryDirectory() as tmp:
        view = Path(tmp) / "modes.html"
        export(review, expected, run, view)
        check(digest(view) == before["modes.html"], "离线页面与本次运行不一致")
    check(files(root) == before, "资料在检查时发生变化")
    manifest = {
        "scope": "仅供实机回归。模拟复核，不可代替工程师签署。",
        "run_id": run,
        "review_sha256": expected,
        "sha256": before,
    }
    payload = json.dumps(
        manifest, indent=2, ensure_ascii=False, sort_keys=True
    ).encode()
    with ZipFile(out, "x", compression=ZIP_DEFLATED) as archive:
        archive.writestr("manifest.json", payload)
        for key in sorted(before):
            data = (root / key).read_bytes()
            check(sha256(data).hexdigest() == before[key], f"压缩期间文件变化 {key}")
            archive.writestr(key, data)
    with ZipFile(out, "r") as archive:
        check(
            archive.read("manifest.json") == payload
            and len(archive.infolist()) == len(before) + 1,
            "ZIP 清单异常",
        )
        for key, value in before.items():
            check(sha256(archive.read(key)).hexdigest() == value, f"解压核对失败 {key}")
    print(len(before), "个已核验文件", run, "ZIP SHA-256", digest(out))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--sha256", required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    pack(args.root, args.run_id, args.sha256, args.out)
