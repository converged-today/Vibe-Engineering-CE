"""只用合成的构建和归档检验离线导出，不打开浏览器。"""

import json
import re
from base64 import b64decode, b64encode
from hashlib import sha256
from importlib import import_module
from pathlib import Path
from types import ModuleType

import pytest


@pytest.fixture
def exporter(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "scripts"))
    module = import_module("export_workbench")
    monkeypatch.setattr(module, "WORKSPACE", tmp_path / "workspace")
    return module


@pytest.fixture
def dist(tmp_path: Path) -> Path:
    root = tmp_path / "dist"
    assets = root / "assets"
    assets.mkdir(parents=True)
    (root / "index.html").write_text(
        """<!doctype html><html><head>
        <script type="module" crossorigin src="/assets/main.js"></script>
        <link rel="stylesheet" crossorigin href="./assets/main.css">
        </head><body><div id="root"></div></body></html>""",
        encoding="utf-8",
    )
    (assets / "main.js").write_bytes(
        b'document.getElementById("ve-offline"); const text = "</ScRiPt>";\r\n'
    )
    (assets / "main.css").write_bytes(b'p::before {content: "</STYLE>"}')
    (root / "frontend-licenses.md").write_bytes(b"License A & B </template><script>")
    return root


@pytest.fixture
def archive(tmp_path: Path) -> Path:
    root = tmp_path / "对比包"
    root.mkdir()
    report: dict[str, object] = {"pairs": [], "note": "原始记录 </script>"}
    runs = {}
    hashes = {}

    def save(name: str, obj: object) -> None:
        data = (json.dumps(obj, ensure_ascii=False) + "\r\n").encode()
        (root / name).write_bytes(data)
        hashes[name] = sha256(data).hexdigest()

    for revision in ("R04", "R05"):
        run = f"run-{revision}"
        review = sha256(run.encode()).hexdigest()
        runs[revision] = {"run_id": run, "review_sha256": review}
        report[revision.lower()] = {
            "revision": revision,
            "run_id": run,
            "nodes": 10,
            "elements": 1,
            "design_mass_kg": 1.1,
            "mesh_mass_kg": 1.2,
            "frequencies_hz": list(range(1, 7)),
        }
        save(
            f"{revision}.json",
            {
                "revision": revision,
                "run": run,
                "hashes": {"review.json": review},
                "fields": [{"mode": i, "dat_hz": str(i)} for i in range(1, 7)],
            },
        )
    save("comparison.json", report)
    (root / "manifest.json").write_bytes(
        json.dumps({"sha256": hashes, "runs": runs}).encode()
    )
    return root


def digest(archive: Path) -> str:
    return sha256((archive / "manifest.json").read_bytes()).hexdigest()


def test_offline_cli(
    exporter: ModuleType,
    archive: Path,
    dist: Path,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    out = tmp_path / "离线预览.html"
    exporter.main(
        [
            "--dist",
            str(dist),
            "--modal-archive",
            str(archive),
            "--manifest-sha256",
            digest(archive).upper(),
            "--out",
            str(out),
        ]
    )
    html = out.read_bytes().decode()
    assert sha256(out.read_bytes()).hexdigest() in capsys.readouterr().out
    assert "default-src 'none'" in html and "connect-src 'none'" in html
    assert " src=" not in html and " href=" not in html
    assert html.lower().count("</script>") == 2
    assert html.lower().count("</style>") == 1
    assert r"<\/ScRiPt>" in html and r"<\/STYLE>" in html
    assert "License A &amp; B &lt;/template&gt;&lt;script&gt;" in html
    script = re.search(r'<script type="module">(.*?)</script>', html, re.DOTALL)
    assert script
    script_hash = b64encode(sha256(script[1].encode()).digest()).decode()
    assert f"script-src 'sha256-{script_hash}'" in html
    payload = re.search(
        r'<script id="ve-offline" type="application/json">(.*?)</script>', html
    )
    assert payload and payload.end() < script.start()
    records = json.loads(payload[1])
    assert set(records) == {"comparison.json", "R04.json", "R05.json"}
    for name, record in records.items():
        raw = (archive / name).read_bytes()
        assert b64decode(record["base64"], validate=True) == raw
        assert record["sha256"] == sha256(raw).hexdigest()


@pytest.mark.parametrize("change", ["manifest", "field", "run"])
def test_archive_binding(
    exporter: ModuleType, archive: Path, dist: Path, tmp_path: Path, change: str
) -> None:
    expected = digest(archive)
    out = tmp_path / "preview.html"
    if change == "manifest":
        expected = "f" * 64
    elif change == "field":
        (archive / "R05.json").write_bytes(b"{}")
    else:
        manifest = archive / "manifest.json"
        manifest.write_bytes(manifest.read_bytes().replace(b"run-R05", b"run-R04"))
        expected = digest(archive)
    with pytest.raises(ValueError):
        exporter.export_workbench(dist, archive, expected, out)
    assert not out.exists()


@pytest.mark.parametrize(
    ("name", "bad"),
    [
        ("index.html", b"https://example.com/assets/main.js"),
        ("index.html", b"file:///assets/main.js"),
        ("index.html", b"assets/../main.js"),
        ("assets/main.js", b"document.getElementById('root')"),
        (
            "assets/main.js",
            b'document.getElementById("ve-offline");import("./extra.js")',
        ),
        ("assets/main.css", b"@import 'theme.css';"),
        ("assets/main.css", b"p {background:url(file:///x.png)}"),
        ("frontend-licenses.md", b""),
    ],
)
def test_reject_incomplete_assets(
    exporter: ModuleType,
    archive: Path,
    dist: Path,
    tmp_path: Path,
    name: str,
    bad: bytes,
) -> None:
    path = dist / name
    if name == "index.html":
        bad = path.read_bytes().replace(b"/assets/main.js", bad)
    path.write_bytes(bad)
    out = tmp_path / "preview.html"
    with pytest.raises(ValueError):
        exporter.export_workbench(dist, archive, digest(archive), out)
    assert not out.exists()


def test_new_html_only(
    exporter: ModuleType, archive: Path, dist: Path, tmp_path: Path
) -> None:
    exporter.WORKSPACE.mkdir()
    existing = tmp_path / "saved.html"
    existing.write_bytes(b"original")
    for out in (
        existing,
        tmp_path / "saved.txt",
        archive / "preview.html",
        dist / "preview.html",
        exporter.WORKSPACE / "preview.html",
    ):
        with pytest.raises(ValueError):
            exporter.export_workbench(dist, archive, digest(archive), out)
        assert not out.exists() or out == existing
    assert existing.read_bytes() == b"original"
