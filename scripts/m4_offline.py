"""将指定版本的公开八孔、四孔演练导出为断网只读工作台。"""

import argparse
import json
import os
import re
from base64 import b64decode, b64encode
from hashlib import sha256
from html import escape
from pathlib import Path
from typing import Any, Never

from export_workbench import _Index
from vibe_engineering.api.modal import ModalArchive
from vibe_engineering.cad.iteration import Iterations
from vibe_engineering.cad.solver import Solver
from vibe_engineering.flow.validation import Validation

type Record = dict[str, Any]
ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT.parent
ARCHIVE = BASE / "outputs/Vibe-Engineering-CE/M0-20261219-Rztnykz9i-Rc5fj00ri-design"
NAMES = ("state", "eight", "four", "pairing")
TAG = '<script id="ve-conditions" type="application/json">'


def check(ok: object, reason: str) -> None:
    if not ok:
        raise ValueError(reason)


def encode(data: object) -> bytes:
    return json.dumps(
        data, ensure_ascii=False, allow_nan=False, separators=(",", ":")
    ).encode()


def read_file(path: Path) -> bytes:
    check(
        path.resolve(strict=True) == path and path.is_file(),
        f"{path.name} 缺失或已重定向",
    )
    return path.read_bytes()


class _Existing(Iterations):
    """避开常规构造器中的建目录和首个提案初始化，禁止中断恢复取得写锁。"""

    def __init__(self, workspace: Path, state: Record) -> None:
        self.root = workspace / "proposals"
        self.tools = BASE
        self.source = BASE / "outputs/Vibe-Engineering-CE/M0-20261219-Rztnykz9i/native"
        self.solver = Solver(BASE)
        self.base = state["base"]
        self.original = state
        reference = json.loads(ModalArchive(ARCHIVE).read(None))["r04"]
        public = reference | reference["native_pair"]["R04"]
        check(
            self.base["revision"] == "R04"
            and self.base["run_id"] == "Rztnykz9i"
            and all(public[key] == value for key, value in self.base.items()),
            "提案未绑定公开 R04 基线",
        )
        self._baseline()

    def _writer(self) -> Never:
        raise ValueError("导出期间不允许写入提案或恢复中断操作")

    def _read(self, folder: Path) -> Record:
        current = super()._read(folder)
        check(current == self.original, "读取期间八孔提案已变化")
        return current


def _sources(workspace: Path, key: str) -> tuple[bytes, bytes, bytes]:
    return (
        read_file(workspace / "PUBLIC-FIXTURE"),
        read_file(workspace / "proposals" / key / "state.json"),
        read_file(workspace / "validation.json"),
    )


def _collect(workspace: Path, key: str, version: int) -> dict[str, Record]:
    check(
        re.fullmatch("P[0-9]{4,8}", key) and type(version) is int and version > 0,
        "提案或版本无效",
    )
    original = _sources(workspace, key)
    marker, raw, validation = original
    eight, book = json.loads(raw), json.loads(validation)
    four = book["entries"][key]["four"]
    check(
        eight["id"] == key
        and eight["version"] + book["serial"] == version
        and eight["adopted"] is True
        and eight["release"]["revision"] == "R05",
        "请指定已采用 R05 的提案及当前验证版本",
    )
    for row in (eight, four):
        check(
            row["phase"] == "completed"
            and row["result"]
            and row["review"]
            and str(row["reviewer"]).startswith("PYTEST-SIMULATION-ONLY"),
            "仅允许已完成的双工况公开演练",
        )
    check(
        marker == eight["review"]["sha256"].encode("ascii"),
        "公开演练标记与八孔输入不符",
    )
    service = Validation(_Existing(workspace, eight))
    state = service.read(key)
    check(state["id"] == key and state["version"] == version, "验证版本已变化")
    records = {"state": state}
    for name in NAMES[1:]:
        records[name] = service.asset(key, version, name)
    check(
        service.read(key) == state and _sources(workspace, key) == original,
        "导出期间提案或验证记录已变化",
    )
    _bindings(records)
    return records


def _bindings(records: dict[str, Record]) -> None:
    state, pair = records["state"], records["pairing"]
    sources = state["sources"]
    check(
        sources["proposal_id"] == state["id"]
        and sources["release_id"] == state["eight"]["release"]["id"]
        and sources["eight"]["run_id"] != sources["four"]["run_id"]
        and pair["revision"] == "R05"
        and pair["step_sha256"] == sources["step_sha256"]
        and len(pair["pairs"]) == len(pair["mac_matrix"]) == 6
        and all(len(row) == 6 for row in pair["mac_matrix"]),
        "发布件或工况对照不符",
    )
    for name, number, holes in (
        ("eight", "8", range(1, 9)),
        ("four", "4", range(1, 9, 2)),
    ):
        row, model, src = state[name], records[name], sources[name]
        review, proof, fields = row["review"], row["trace"], model["fields"]
        check(
            row["phase"] == "completed"
            and src["simulated"] is proof["simulated"] is model["simulated"] is True
            and model["revision"] == "R05"
            and model["run"] == src["run_id"] == proof["run_id"] == pair["run" + number]
            and model["ticket"] == proof["ticket_id"]
            and model["vtu_sha256"] == proof["hashes"]["model.vtu"]
            and model["hashes"]["review.json"]
            == src["review_sha256"]
            == pair["sha" + number]
            and model["hashes"]["R05.inp"] == src["inp_sha256"] == review["inp_sha256"]
            and model["hashes"]["R05.step"] == sources["step_sha256"]
            and model["hashes"]["mesh.json"]
            == review["mesh_sha256"]
            == pair["mesh_sha256"]
            and review["nodes"] == pair["nodes"]
            and sorted(model["supports"]) == [f"H{i:02}" for i in holes]
            and [field["mode"] for field in fields] == list(range(1, 7))
            and [float(f["dat_hz"]) for f in fields]
            == row["result"]["frequencies_hz"]
            == pair[f"frequencies{number}_hz"]
            and model["points"]
            and all(len(f["vectors"]) == len(model["points"]) for f in fields),
            f"{name} 的输入、固定孔位、运行或六阶振型不符",
        )


def _page(dist: Path, payload: bytes) -> bytes:
    def text(name: str) -> str:
        s = (
            read_file(dist / name)
            .decode("utf-8")
            .replace("\r\n", "\n")
            .replace("\r", "\n")
        )
        check(s.strip() and "\0" not in s, f"构建内容无效 {name}")
        return s

    index = _Index()
    index.feed(text("index.html"))
    index.close()
    check(index.roots == 1 and set(index.files) == {"js", "css"}, "构建缺少脚本或样式")
    js, css = text(index.files["js"]), text(index.files["css"])
    check("ve-conditions" in js, "构建不含工况对照离线入口")
    check(
        not re.search(r"\bimport\b(?!\s*\.)|\bexport\s*[{*][^;]*\bfrom\b", js)
        and not re.search(
            r"""@import\b|url\s*\((?!\s*['"]?(?:data:|#))""", css, re.IGNORECASE
        ),
        "离线构建不能依赖其他资源",
    )
    js = re.sub(r"</(?=script)", r"<\\/", js, flags=re.IGNORECASE).replace(
        "<!--", r"\x3c!--"
    )
    css = re.sub(r"</(?=style)", r"<\\/", css, flags=re.IGNORECASE)
    licenses = escape(text("frontend-licenses.md"))
    token = b64encode(sha256(js.encode()).digest()).decode("ascii")
    csp = (
        f"default-src 'none'; script-src 'sha256-{token}'; style-src 'unsafe-inline'; "
        "img-src data: blob:; font-src data:; connect-src 'none'; base-uri 'none'; form-action 'none'"
    )
    return f"""<!doctype html>
<html lang="zh-CN"><head>
<meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="{csp}">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Vibe Engineering CE · 八孔与四孔</title>
<style>{css}</style></head>
<body><div id="root"></div>
<template id="ve-licenses"><pre>{licenses}</pre></template>
{TAG}{payload.decode("ascii")}</script>
<script type="module">{js}</script>
</body></html>
""".encode()


def export(workspace: Path, key: str, version: int, dist: Path, out: Path) -> str:
    workspace = Path(os.path.abspath(workspace))
    dist = dist.resolve(strict=True)
    protected = (ROOT / "workspace", BASE / "Vibe-CAE/workspace", ARCHIVE, dist)
    check(
        workspace.resolve(strict=True) == workspace
        and workspace.is_relative_to(BASE)
        and not any(workspace.is_relative_to(path) for path in protected),
        "请指定独立的本机公开演练目录",
    )
    check(
        not os.path.lexists(out)
        and not out.is_reserved()
        and ":" not in out.name
        and not any(
            out.resolve().is_relative_to(path) for path in (*protected, workspace)
        ),
        "输出须为工作区和构建目录之外的新目录",
    )
    records = _collect(workspace, key, version)
    blobs = {name: encode(records[name]) for name in NAMES}
    digests = {name: sha256(raw).hexdigest() for name, raw in blobs.items()}
    payload = encode(
        {
            name: {"base64": b64encode(raw).decode("ascii"), "sha256": digests[name]}
            for name, raw in blobs.items()
        }
    )
    files = {"Workbench.html": _page(dist, payload), "snapshot.json": blobs["state"]}
    state = records["state"]
    manifest = encode(
        {
            "schema": 1,
            "proposal_id": key,
            "version": version,
            "release_id": state["sources"]["release_id"],
            "runs": {name: state["sources"][name] for name in ("eight", "four")},
            "assets": digests,
            "sha256": {name: sha256(raw).hexdigest() for name, raw in files.items()},
        }
    )
    out.mkdir()
    for name, raw in (files | {"manifest.json": manifest}).items():
        with (out / name).open("xb") as stream:
            stream.write(raw)
    return sha256(manifest).hexdigest()


def verify(folder: Path, expected: str) -> None:
    """只读复验外部给定的清单摘要、页面、状态和四份内联数据，不执行页面代码。"""
    folder = folder.resolve(strict=True)
    raw = read_file(folder / "manifest.json")
    check(sha256(raw).hexdigest() == expected.lower(), "清单摘要不符")
    manifest = json.loads(raw)
    html = read_file(folder / "Workbench.html")
    snapshot = read_file(folder / "snapshot.json")
    check(
        sha256(html).hexdigest() == manifest["sha256"]["Workbench.html"]
        and sha256(snapshot).hexdigest() == manifest["sha256"]["snapshot.json"]
        and html.count(TAG.encode()) == 1,
        "页面或快照摘要不符",
    )
    payload = json.loads(html.split(TAG.encode())[1].split(b"</script>", 1)[0])
    check(set(payload) == set(NAMES), "内联记录不完整")
    records = {}
    for name, row in payload.items():
        blob = b64decode(row["base64"], validate=True)
        check(
            sha256(blob).hexdigest() == row["sha256"] == manifest["assets"][name],
            "内联摘要不符",
        )
        if name == "state":
            check(blob == snapshot, "快照与内联状态不一致")
        records[name] = json.loads(blob)
    _bindings(records)
    state = records["state"]
    check(
        state["id"] == manifest["proposal_id"]
        and state["version"] == manifest["version"]
        and state["sources"]["release_id"] == manifest["release_id"]
        and all(
            state["sources"][name] == manifest["runs"][name]
            for name in ("eight", "four")
        ),
        "清单与指定提案或运行不符",
    )


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    for flag in ("workspace", "dist", "out"):
        parser.add_argument("--" + flag, required=True, type=Path)
    parser.add_argument("--proposal", required=True)
    parser.add_argument("--version", required=True, type=int)
    args = parser.parse_args(argv)
    try:
        digest = export(
            args.workspace, args.proposal, args.version, args.dist, args.out
        )
        verify(args.out, digest)
    except (ValueError, KeyError, TypeError, IndexError, OSError, RuntimeError) as exc:
        parser.exit(1, f"离线演练导出失败，{exc}\n")
    print(f"已导出并复验 {args.out}，manifest.json SHA-256 {digest}")


if __name__ == "__main__":
    main()
