"""双工况离线导出的合成回归，不启动任何真实工具。"""

import json
import re
from base64 import b64decode, b64encode
from dataclasses import dataclass
from hashlib import sha256
from importlib import import_module
from pathlib import Path
from types import ModuleType
from typing import Any
from unittest.mock import Mock, call

import pytest

type Record = dict[str, Any]


@dataclass
class Fixture:
    script: ModuleType
    work: Path
    dist: Path
    out: Path
    data: dict[str, Record]
    service: Mock

    def export(self) -> str:
        return str(self.script.export(self.work, "P0001", 16, self.dist, self.out))


def save(path: Path, raw: bytes) -> str:
    path.parent.mkdir(exist_ok=True, parents=True)
    path.write_bytes(raw)
    return sha256(raw).hexdigest()


@pytest.fixture
def lab(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Fixture:
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "scripts"))
    script = import_module("m4_offline")
    monkeypatch.setattr(script, "BASE", tmp_path)
    work, dist, out = tmp_path / "work", tmp_path / "dist", tmp_path / "离线 导出"
    source = tmp_path / "outputs/Vibe-Engineering-CE/M0-20261219-Rztnykz9i/native"
    base = {
        "revision": "R04",
        "run_id": "Rztnykz9i",
        "native_pair": {"R04": {}},
        "native_sha256": save(source / "R04.native.json", b"source"),
        "step_sha256": save(source / "R04.step", b"R04"),
    }
    archive = Mock()
    archive.return_value.read.return_value = script.encode({"r04": base})
    monkeypatch.setattr(script, "ModalArchive", archive)
    sources: Record = {
        "proposal_id": "P0001",
        "release_id": "release",
        "step_sha256": "R05",
    }
    state: Record = {
        "id": "P0001",
        "version": 16,
        "sources": sources,
        "note": "公开 </script>",
    }
    pairing: Record = {
        "revision": "R05",
        "nodes": 10,
        "step_sha256": "R05",
        "mesh_sha256": "mesh",
        "pairs": [{"mode8": i} for i in range(1, 7)],
        "mac_matrix": [[0] * 6 for _ in range(6)],
    }
    data = {"state": state, "pairing": pairing}
    for name, n, ids in (("eight", "8", range(1, 9)), ("four", "4", range(1, 9, 2))):
        sha, run, inp = n * 64, "R" + n, "inp" + n
        sources[name] = {
            "run_id": run,
            "review_sha256": sha,
            "inp_sha256": inp,
            "simulated": True,
        }
        state[name] = {
            "phase": "completed",
            "reviewer": "PYTEST-SIMULATION-ONLY",
            "review": {
                "sha256": sha,
                "inp_sha256": inp,
                "mesh_sha256": "mesh",
                "nodes": 10,
            },
            "result": {"run_id": run, "frequencies_hz": list(range(1, 7))},
            "trace": {
                "run_id": run,
                "ticket_id": n,
                "simulated": True,
                "hashes": {"model.vtu": n},
            },
        }
        data[name] = {
            "revision": "R05",
            "run": run,
            "simulated": True,
            "ticket": n,
            "vtu_sha256": n,
            "hashes": {
                "review.json": sha,
                "R05.inp": inp,
                "R05.step": "R05",
                "mesh.json": "mesh",
            },
            "supports": {f"H{i:02}": [1] for i in ids},
            "points": [[1, 0, 0, 0]],
            "fields": [
                {"mode": i, "dat_hz": str(i), "vectors": [[1, 0, 0]]}
                for i in range(1, 7)
            ],
        }
        pairing.update(
            {"run" + n: run, "sha" + n: sha, f"frequencies{n}_hz": list(range(1, 7))}
        )
    state["eight"].update(
        id="P0001",
        version=10,
        base=base,
        adopted=True,
        release={"revision": "R05", "id": "release"},
    )
    save(work / "PUBLIC-FIXTURE", b"8" * 64)
    save(work / "proposals/P0001/state.json", script.encode(state["eight"]))
    save(
        work / "validation.json",
        script.encode({"serial": 6, "entries": {"P0001": {"four": state["four"]}}}),
    )
    factory = Mock()
    factory.return_value.read.return_value = state
    factory.return_value.asset.side_effect = lambda key, version, name: data[name]
    monkeypatch.setattr(script, "Validation", factory)
    save(
        dist / "index.html",
        b'<script type="module" src="/assets/main.js"></script>'
        b'<link rel="stylesheet" href="/assets/main.css"><div id="root"></div>',
    )
    save(
        dist / "assets/main.js",
        b'document.getElementById("ve-conditions");const s="</ScRiPt>";\r\n',
    )
    save(dist / "assets/main.css", b'p::before{content:"</STYLE>"}')
    save(dist / "frontend-licenses.md", b"License & </template><script>")
    return Fixture(script, work, dist, out, data, factory)


def test_offline_cli_and_manifest(
    lab: Fixture, capsys: pytest.CaptureFixture[str]
) -> None:
    before = {file: file.read_bytes() for file in lab.work.rglob("*") if file.is_file()}
    lab.script.main(
        [
            "--workspace",
            str(lab.work),
            "--proposal",
            "P0001",
            "--version",
            "16",
            "--dist",
            str(lab.dist),
            "--out",
            str(lab.out),
        ]
    )
    assert before == {
        file: file.read_bytes() for file in lab.work.rglob("*") if file.is_file()
    }
    reader = lab.service.call_args.args[0]
    with pytest.raises(ValueError, match="写入"):
        reader._writer()
    assert lab.service.return_value.asset.call_args_list == [
        call("P0001", 16, name) for name in ("eight", "four", "pairing")
    ]
    assert {file.name for file in lab.out.iterdir()} == {
        "Workbench.html",
        "snapshot.json",
        "manifest.json",
    }
    manifest = (lab.out / "manifest.json").read_bytes()
    digest = sha256(manifest).hexdigest()
    assert digest in capsys.readouterr().out
    html = (lab.out / "Workbench.html").read_bytes().decode()
    assert "connect-src 'none'" in html and "default-src 'none'" in html
    assert (
        " src=" not in html and " href=" not in html and 'id="ve-offline"' not in html
    )
    assert html.lower().count("</script>") == 2 and html.lower().count("</style>") == 1
    assert "License &amp; &lt;/template&gt;&lt;script&gt;" in html
    js = re.search(r'<script type="module">(.*?)</script>', html, re.DOTALL)
    assert js and b64encode(sha256(js[1].encode()).digest()).decode() in html
    embedded = json.loads(
        html.split('<script id="ve-conditions" type="application/json">')[1].split(
            "</script>"
        )[0]
    )
    assert set(embedded) == set(lab.data)
    for name, row in embedded.items():
        raw = b64decode(row["base64"], validate=True)
        assert json.loads(raw) == lab.data[name]
        assert (
            sha256(raw).hexdigest()
            == row["sha256"]
            == json.loads(manifest)["assets"][name]
        )
    assert json.loads((lab.out / "snapshot.json").read_bytes()) == lab.data["state"]
    with pytest.raises(ValueError, match="新目录"):
        lab.export()
    with pytest.raises(ValueError, match="清单摘要"):
        lab.script.verify(lab.out, "f" * 64)
    (lab.out / "Workbench.html").write_bytes(b"changed")
    with pytest.raises(ValueError, match="页面"):
        lab.script.verify(lab.out, digest)


@pytest.mark.parametrize(
    "change", ["active8", "active4", "reviewer", "marker", "stale"]
)
def test_stop_before_opening_service(lab: Fixture, change: str) -> None:
    state = lab.work / "proposals/P0001/state.json"
    book = lab.work / "validation.json"
    if change == "active8":
        state.write_bytes(state.read_bytes().replace(b"completed", b"preparing"))
    elif change == "active4":
        book.write_bytes(book.read_bytes().replace(b"completed", b"running"))
    elif change == "reviewer":
        book.write_bytes(book.read_bytes().replace(b"PYTEST-SIMULATION-ONLY", b"human"))
    elif change == "marker":
        (lab.work / "PUBLIC-FIXTURE").write_bytes(b"0" * 64)
    else:
        book.write_bytes(book.read_bytes().replace(b'"serial":6', b'"serial":7'))
    with pytest.raises(ValueError):
        lab.export()
    lab.service.assert_not_called()
    assert not lab.out.exists()


@pytest.mark.parametrize(
    "change", ["run", "mixed", "support", "field", "review", "origin", "build"]
)
def test_refuse_unbound_results_or_old_build(lab: Fixture, change: str) -> None:
    if change == "run":
        lab.data["four"]["run"] = "R8"
    elif change == "mixed":
        lab.data["pairing"]["sha8"] = "4" * 64
    elif change == "support":
        lab.data["four"]["supports"]["H02"] = [1]
    elif change == "field":
        lab.data["eight"]["fields"][3]["vectors"] = []
    elif change == "review":
        lab.data["state"]["four"]["trace"]["simulated"] = False
    elif change == "origin":
        (lab.dist / "assets/main.css").write_bytes(
            b"p{background:url(file:///local.png)}"
        )
    else:
        (lab.dist / "assets/main.js").write_bytes(
            b'document.getElementById("ve-offline")'
        )
    with pytest.raises(ValueError):
        lab.export()
    assert not lab.out.exists()


def test_reject_output_inside_sources(lab: Fixture) -> None:
    for folder in (lab.work, lab.dist):
        lab.out = folder / "out"
        with pytest.raises(ValueError):
            lab.export()
        assert not lab.out.exists()
    lab.service.assert_not_called()
