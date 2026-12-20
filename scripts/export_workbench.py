"""将指定的 R04、R05 归档和 CE 前端构建导出为单个只读离线 HTML。"""

import argparse
import json
import re
from base64 import b64encode
from hashlib import sha256
from html import escape
from html.parser import HTMLParser
from pathlib import Path

from vibe_engineering.api.modal import ModalArchive

WORKSPACE = Path(__file__).resolve().parents[1] / "workspace"


def _payload(root: Path, expected: str) -> str:
    archive = ModalArchive(root)
    comparison = archive.read(None)
    manifest = root / "manifest.json"
    pinned = manifest.read_bytes()
    if sha256(pinned).hexdigest() != expected.lower():
        raise ValueError("指定的清单 SHA-256 与归档不符。")
    records = {}
    for name, revision in (
        ("comparison.json", None),
        ("R04.json", "R04"),
        ("R05.json", "R05"),
    ):
        raw = comparison if revision is None else archive.read(revision)
        records[name] = {
            "base64": b64encode(raw).decode("ascii"),
            "sha256": sha256(raw).hexdigest(),
        }
    if manifest.read_bytes() != pinned or json.loads(pinned)["sha256"] != {
        name: data["sha256"] for name, data in records.items()
    }:
        raise ValueError("导出期间归档清单发生变化。")
    return json.dumps(records, separators=(",", ":"))


class _Index(HTMLParser):
    """只取 CE 入口和样式，不把构建目录中的任意 HTML 标签带入离线页。"""

    def __init__(self) -> None:
        super().__init__()
        self.files: dict[str, str] = {}
        self.roots = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attributes = dict(attrs)
        if tag == "script" and attributes.get("type") == "module":
            ext, url = "js", attributes.get("src")
        elif tag == "link" and attributes.get("rel") == "stylesheet":
            ext, url = "css", attributes.get("href")
        elif tag == "div" and attributes.get("id") == "root":
            self.roots += 1
            return
        elif tag in {"html", "head", "title", "meta", "body"}:
            return
        else:
            raise ValueError(f"离线构建含不支持的标签 {tag}。")
        match = re.fullmatch(rf"(?:\./|/)?(assets/[\w.-]+\.{ext})", url or "")
        if not match or ext in self.files:
            raise ValueError(f"离线构建需要唯一且位于 assets 下的 {ext} 文件。")
        self.files[ext] = match[1]


def _build(dist: Path) -> tuple[str, str, str]:
    def read(name: str) -> str:
        path = (dist / name).resolve(strict=True)
        if not path.is_relative_to(dist) or not path.is_file():
            raise ValueError("前端资源超出构建目录。")
        data = path.read_text(encoding="utf-8")
        if not data.strip() or "\0" in data:
            raise ValueError(f"构建内容无效，检查 {name}。")
        return data

    index = _Index()
    index.feed(read("index.html"))
    index.close()
    if index.roots != 1 or set(index.files) != {"js", "css"}:
        raise ValueError("需要带有 root、入口脚本和样式的 CE 构建。")
    js = read(index.files["js"])
    css = read(index.files["css"])
    if "ve-offline" not in js:
        raise ValueError("前端构建缺少离线读取入口，请重新构建 CE 工作台。")
    if re.search(r"\bimport\b(?!\s*\.)|\bexport\s*[{*][^;]*\bfrom\b", js) or re.search(
        r"""@import\b|url\s*\((?!\s*['"]?(?:data:|#))""", css, re.IGNORECASE
    ):
        raise ValueError("前端仍依赖其他资源，请使用单入口内联资源构建。")
    # 避免原始文本元素提前结束，保留 JS 和 CSS 字符串中的斜线。
    js = re.sub(r"</(?=script)", r"<\\/", js, flags=re.IGNORECASE).replace(
        "<!--", r"\x3c!--"
    )
    css = re.sub(r"</(?=style)", r"<\\/", css, flags=re.IGNORECASE)
    return js, css, escape(read("frontend-licenses.md"))


def export_workbench(dist: Path, archive: Path, manifest_sha256: str, out: Path) -> str:
    dist = dist.resolve(strict=True)
    if (
        out.suffix.lower() != ".html"
        or ":" in out.name
        or out.is_reserved()
        or out.is_symlink()
        or out.exists()
    ):
        raise ValueError("只允许导出到新的 .html 文件。")
    out = out.resolve()
    if any(
        out.is_relative_to(p) for p in (dist, archive.resolve(), WORKSPACE.resolve())
    ):
        raise ValueError("输出文件须放在归档、构建目录和默认工作区之外。")
    payload = _payload(archive, manifest_sha256)
    js, css, licenses = _build(dist)
    script_hash = b64encode(sha256(js.encode()).digest()).decode("ascii")
    policy = (
        f"default-src 'none'; script-src 'sha256-{script_hash}'; "
        "style-src 'unsafe-inline'; img-src data: blob:; font-src data:; "
        "connect-src 'none'; base-uri 'none'; form-action 'none'"
    )
    html = f"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="{policy}">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Vibe Engineering CE</title>
<style>{css}</style>
</head>
<body>
<div id="root"></div>
<template id="ve-licenses"><pre>{licenses}</pre></template>
<script id="ve-offline" type="application/json">{payload}</script>
<script type="module">{js}</script>
</body>
</html>
""".encode()
    with out.open("xb") as stream:
        stream.write(html)
    return sha256(html).hexdigest()


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dist", type=Path, required=True, help="Vite 构建目录")
    parser.add_argument("--modal-archive", type=Path, required=True, help="对比包目录")
    parser.add_argument("--manifest-sha256", required=True, help="指定的清单摘要")
    parser.add_argument("--out", type=Path, required=True, help="新建的离线 .html 文件")
    args = parser.parse_args(argv)
    try:
        digest = export_workbench(
            args.dist, args.modal_archive, args.manifest_sha256, args.out
        )
    except (ValueError, OSError) as exc:
        parser.exit(1, f"离线导出失败，{exc}\n")
    print(f"已导出 {args.out}，SHA-256 {digest}")


if __name__ == "__main__":
    main()
