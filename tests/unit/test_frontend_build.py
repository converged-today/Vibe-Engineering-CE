"""生产资源清单、离线验收包与本机服务的隔离回归。"""

import json
from hashlib import sha256
from importlib import import_module
from pathlib import Path
from types import ModuleType

import pytest
from fastapi.testclient import TestClient
from vibe_engineering.api.app import create_app

IMAGE = b"\x89PNG\r\n\x1a\nfixture"
HANDBOOK = b"<!doctype html><body>fixture</body>"
PICTURE = f"assets/ve-preview-drive-{sha256(IMAGE).hexdigest()}.png"
BOOK = f"assets/ve-handbook-{sha256(HANDBOOK).hexdigest()}.bin"
CHUNK = "assets/viewer-v1Kz03JT.js"
LATIN = "assets/inter-latin-wght-normal-CYcOjjCb.woff2"
CHINESE = "assets/noto-sans-sc-chinese-simplified-wght-normal-114-CO-_kDmp.woff2"
# 仅用于资源清单的 WOFF2 头部测试，真实字体由前端构建与浏览器回归核对。
FONT = b"wOF2\x00\x01\x00\x00" + (64).to_bytes(4, "big") + bytes(52)
FILES = {
    "assets/index-build.css": b"body{color:blue}",
    "assets/index-build.js": f'import("./{CHUNK[7:]}");'.encode(),
    CHUNK: f'["./{PICTURE}","./{BOOK}"]'.encode(),
    PICTURE: IMAGE,
    BOOK: HANDBOOK,
    LATIN: FONT,
    CHINESE: FONT,
}


def write_manifest(dist: Path, files: dict[str, bytes]) -> None:
    digests = {name: sha256(data).hexdigest() for name, data in files.items()}
    raw = json.dumps({"schema": 1, "assets": digests}).encode()
    (dist / "ve-build.json").write_bytes(raw)
    digest = sha256(raw).hexdigest()
    (dist / "index.html").write_text(
        '<script src="./assets/index-build.js"></script>'
        '<link href="./assets/index-build.css">'
        f'<meta name="ve-build" content="{digest}" /><div id="shell"></div>',
        encoding="utf-8",
    )


@pytest.fixture
def build(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> tuple[ModuleType, ModuleType, Path]:
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "scripts"))
    kit = import_module("build_acceptance_kit")
    preview = import_module("start_workbench")
    dist = tmp_path / "frontend/dist"
    for name in [*kit.SOURCE, "frontend/src/v1/index.js"]:
        path = tmp_path / name
        path.parent.mkdir(exist_ok=True, parents=True)
        path.write_bytes(b"fixture")
    (dist / "assets").mkdir(parents=True)
    for name in ["frontend-licenses.md", "Lucide-LICENSE.txt", "assets/old-test.js"]:
        (dist / name).write_bytes(b"unrelated")
    for name, content in FILES.items():
        (dist / name).write_bytes(content)
    write_manifest(dist, FILES)
    return kit, preview, dist


def test_exact_bundle_and_mime(
    build: tuple[ModuleType, ModuleType, Path], tmp_path: Path
) -> None:
    kit, preview, dist = build
    preview.check_build(dist.parent)
    contents = kit.application(tmp_path, dist)
    assert {
        k[14:] for k in contents if k.startswith("frontend/dist/assets/")
    } == FILES.keys()
    assert contents["frontend/dist/" + BOOK] == HANDBOOK
    workspace = tmp_path / "isolated"
    with TestClient(
        create_app(workspace, web_dist=dist), base_url="http://127.0.0.1:8765"
    ) as client:
        for name, mime in [
            (PICTURE, "image/png"),
            (BOOK, "application/octet-stream"),
            (LATIN, "font/woff2"),
            (CHINESE, "font/woff2"),
        ]:
            response = client.get("/" + name)
            assert response.content == FILES[name]
            assert response.headers["content-type"] == mime
            assert response.headers["x-content-type-options"] == "nosniff"


@pytest.mark.parametrize("name", [CHUNK, PICTURE, BOOK, CHINESE, "ve-build.json"])
def test_changed_asset_refused_by_both_readers(
    build: tuple[ModuleType, ModuleType, Path], tmp_path: Path, name: str
) -> None:
    kit, preview, dist = build
    (dist / name).write_bytes(b"changed")
    with pytest.raises(ValueError, match="前端"):
        preview.check_build(dist.parent)
    with pytest.raises(ValueError, match="前端"):
        kit.application(tmp_path, dist)


@pytest.mark.parametrize(
    "key",
    [
        "../outside",
        "assets/index-test.js.map",
        "assets/other.bin",
        "assets/custom-latin-wght-normal-CYcOjjCb.woff2",
        "assets/inter-latin-wght-normal-CYcOjjCb.woff",
        "assets/noto-sans-sc-chinese-simplified-wght-normal-CYcOjjCb.woff2",
    ],
)
def test_only_build_asset_names_may_be_read(
    build: tuple[ModuleType, ModuleType, Path], tmp_path: Path, key: str
) -> None:
    kit, _, dist = build
    write_manifest(dist, FILES | {key: IMAGE})
    with pytest.raises(ValueError, match="名称或类型"):
        kit.application(tmp_path, dist)


@pytest.mark.parametrize("payload", [b"wOF2", IMAGE, FONT[:-1], b"abcd" + FONT[4:]])
def test_invalid_font_header_rejected_even_with_matching_manifest(
    build: tuple[ModuleType, ModuleType, Path], tmp_path: Path, payload: bytes
) -> None:
    kit, preview, dist = build
    (dist / LATIN).write_bytes(payload)
    write_manifest(dist, FILES | {LATIN: payload})
    with pytest.raises(ValueError, match="字体"):
        preview.check_build(dist.parent)
    with pytest.raises(ValueError, match="字体"):
        kit.application(tmp_path, dist)


def test_incomplete_kit_refused_before_extract(
    build: tuple[ModuleType, ModuleType, Path], tmp_path: Path
) -> None:
    kit, _, dist = build
    files = dict.fromkeys(kit.REQUIRED, b"fixture") | kit.application(tmp_path, dist)
    del files["frontend/dist/" + BOOK]
    archive = tmp_path / "broken.zip"
    kit.write_archive(archive, files, {})
    target = tmp_path / "must-not-exist"
    with pytest.raises(ValueError, match="缺少前端资源"):
        kit.verify(archive, extract=target)
    assert not target.exists()
