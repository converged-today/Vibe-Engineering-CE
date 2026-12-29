"""启动和打包共用的 V1 资源检查，只读取本次构建列出的文件。"""

import json
import re
from collections.abc import Callable
from hashlib import sha256

_ENTRY = re.compile(rb"""(?:src|href)=["'](?:\./|/)?(assets/[\w-]+\.(?:js|css))["']""")
_ASSET = re.compile(
    r"assets/(?:[A-Za-z0-9_-]+-[A-Za-z0-9_-]+\.(?:js|css)"
    r"|native-revision-A-[A-Za-z0-9_-]+\.json"
    # 仅接收桌面使用的两种本地可变字体，中文按字符分片。
    r"|(?:inter-(?:cyrillic(?:-ext)?|greek(?:-ext)?|latin(?:-ext)?|extra|vietnamese)-wght-normal"
    r"|noto-sans-sc-(?:cyrillic|latin(?:-ext)?|extra|vietnamese)-wght-normal"
    r"|noto-sans-sc-chinese-simplified-wght-normal-[1-9][0-9]{0,2})-[A-Za-z0-9_-]{8}\.woff2"
    r"|ve-preview-[A-Za-z0-9_-]+-[0-9a-f]{64}\.(?:png|webp)"
    r"|ve-handbook-[0-9a-f]{64}\.bin)"
)


def checked_assets(index: bytes, read: Callable[[str], bytes]) -> dict[str, bytes]:
    entries = {name.decode("ascii") for name in _ENTRY.findall(index)}
    if {name.rsplit(".", 1)[-1] for name in entries} != {"js", "css"}:
        raise ValueError("前端构建缺少脚本或样式。")
    marks = re.findall(rb'<meta name="ve-build" content="([0-9a-f]{64})"', index)
    if not marks:
        # 旧版单入口离线对比页没有 V1 资源清单。
        if b'id="shell"' in index or b"ve-build" in index or len(entries) != 2:
            raise ValueError("前端缺少构建清单，请重新构建。")
        return {name: read(name) for name in entries}
    raw = read("ve-build.json")
    if marks != [sha256(raw).hexdigest().encode()]:
        raise ValueError("前端资源清单与入口不匹配。")
    record = json.loads(raw)
    if not isinstance(record, dict) or record.get("schema") != 1:
        raise ValueError("前端资源清单格式无法识别。")
    assets = record.get("assets")
    if not isinstance(assets, dict) or not entries <= assets.keys():
        raise ValueError("前端资源清单缺少入口依赖。")
    files = {"ve-build.json": raw}
    for name, digest in assets.items():
        if not _ASSET.fullmatch(name):
            raise ValueError("前端资源名称或类型不符合要求。")
        content = read(name)
        if name.endswith(".woff2") and (
            len(content) <= 48
            or not content.startswith(b"wOF2\x00\x01\x00\x00")
            or int.from_bytes(content[8:12], "big") != len(content)
        ):
            raise ValueError(f"前端字体签名或长度无效 {name}")
        if sha256(content).hexdigest() != digest or (
            name.endswith((".png", ".webp", ".bin")) and f"-{digest}." not in name
        ):
            raise ValueError(f"前端资源摘要不匹配 {name}")
        files[name] = content
    return files
