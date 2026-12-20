"""仅用临时目录的合成记录验证只读模态对比接口。"""

import json
import os
import sys
from hashlib import sha256
from importlib import import_module
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient
from vibe_engineering.api import server
from vibe_engineering.api.app import create_app

URL = "/api/modal-comparison"
HOST = "http://127.0.0.1:8765"


def save(path: Path, data: object) -> str:
    raw = (json.dumps(data, ensure_ascii=False, indent=2) + "\n").encode()
    path.write_bytes(raw)
    return sha256(raw).hexdigest()


@pytest.fixture
def archive(tmp_path: Path) -> Path:
    root = tmp_path / "合成 对比包"
    root.mkdir()
    hashes, runs = {}, {}
    report: dict[str, Any] = {"pairs": [], "notes": ["仅用于对比接口测试"]}
    for revision, base in (("R04", 500), ("R05", 520)):
        run = f"run-{base}"
        review = sha256(revision.encode()).hexdigest()
        source = {"mesh.json": sha256(f"mesh-{base}".encode()).hexdigest()}
        vtu = sha256(f"vtu-{base}".encode()).hexdigest()
        runs[revision] = {"run_id": run, "review_sha256": review}
        frequencies = [base + mode / 10 for mode in range(1, 7)]
        report[revision.lower()] = {
            "revision": revision,
            "run_id": run,
            "job_id": "J1",
            "ticket_id": "Q1",
            "review_sha256": review,
            "source_sha256": source,
            "result_sha256": {"results/modes.vtu": vtu},
            "design_mass_kg": 0.18,
            "mesh_mass_kg": 0.181,
            "nodes": 10,
            "elements": 1,
            "frequencies_hz": frequencies,
        }
        view = {
            "revision": revision,
            "run": run,
            "job": "J1",
            "ticket": "Q1",
            "vtu_sha256": vtu,
            "mass": 0.18,
            "mesh_mass_g": 181,
            "points": [[1, 0, 0, 0]],
            "hashes": {"review.json": review, **source},
            "fields": [
                {"mode": mode, "dat_hz": f"{hz:.6E}", "vectors": [[0, 0, 1]]}
                for mode, hz in enumerate(frequencies, 1)
            ],
        }
        name = revision + ".json"
        hashes[name] = save(root / name, view)
    hashes["comparison.json"] = save(root / "comparison.json", report)
    save(root / "manifest.json", {"sha256": hashes, "runs": runs})
    return root


def client(tmp_path: Path, root: Path | None = None) -> TestClient:
    app = create_app(tmp_path / "workspace", modal_archive=root)
    return TestClient(app, base_url=HOST)


def test_read_exact_archive_without_creating_project(
    tmp_path: Path, archive: Path
) -> None:
    original = {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in archive.iterdir()}
    with client(tmp_path, archive) as api:
        for suffix, filename in [
            ("", "comparison.json"),
            ("/R04", "R04.json"),
            ("/R05", "R05.json"),
        ]:
            response = api.get(URL + suffix)
            assert response.status_code == 200
            assert response.headers["content-type"] == "application/json"
            assert response.headers["cache-control"] == "no-store"
            assert response.content == original[archive / filename][0]
    assert not (tmp_path / "workspace").exists()
    assert original == {
        p: (p.read_bytes(), p.stat().st_mtime_ns) for p in archive.iterdir()
    }


def test_only_configured_local_reads(tmp_path: Path, archive: Path) -> None:
    with client(tmp_path) as api:
        assert api.get(URL).status_code == api.get(URL + "/R04").status_code == 404
    with client(tmp_path, archive) as api:
        for revision in (
            "R06",
            "r04",
            "manifest.json",
            "R04.json",
            "latest",
            "..%5Cprivate",
        ):
            assert api.get(f"{URL}/{revision}").status_code == 404
        assert api.get(URL, params={"path": str(tmp_path)}).status_code == 422
        assert (
            api.get(URL, headers={"Origin": "http://localhost:8000"}).status_code == 403
        )
        assert api.post(URL + "/R04").status_code == 405
    assert not (tmp_path / "workspace").exists()


@pytest.mark.parametrize(
    "name", ["manifest.json", "comparison.json", "R04.json", "R05.json"]
)
def test_recheck_even_unrequested_files(
    tmp_path: Path, archive: Path, name: str
) -> None:
    with client(tmp_path, archive) as api:
        assert api.get(URL).status_code == 200
        target = archive / name
        target.write_bytes(target.read_bytes() + b" ")
        response = api.get(URL + "/R04")
        assert response.status_code == 409
        assert response.json()["error"]["code"] == "EVIDENCE_CORRUPT"
        assert str(tmp_path) not in str(response.json())


@pytest.mark.parametrize(
    ("filename", "keys", "value"),
    [
        ("R04.json", ("revision",), "R05"),
        ("R04.json", ("run",), "run-520"),
        ("R04.json", ("hashes", "review.json"), "0" * 64),
        ("R04.json", ("hashes", "mesh.json"), "0" * 64),
        ("R04.json", ("vtu_sha256",), "0" * 64),
        ("R04.json", ("ticket",), "Q2"),
        ("R04.json", ("mass",), 0.181),
        ("R04.json", ("mesh_mass_g",), 180),
        ("R04.json", ("fields", 3, "vectors"), []),
        ("R04.json", ("fields", 3, "field"), "MODE_5"),
        ("R04.json", ("fields",), []),
        ("R04.json", ("fields", 3, "mode"), 3),
        ("R04.json", ("fields", 3, "dat_hz"), "500.4001"),
        ("R04.json", ("fields", 3, "dat_hz"), "bad"),
        ("comparison.json", ("r05", "run_id"), "run-500"),
        ("comparison.json", ("r05", "review_sha256"), "0" * 64),
        ("comparison.json", ("r05", "frequencies_hz"), [0] * 6),
        ("comparison.json", ("r04", "frequencies_hz"), [500.1]),
    ],
)
def test_matching_hash_cannot_hide_wrong_evidence(
    tmp_path: Path,
    archive: Path,
    filename: str,
    keys: tuple[str | int, ...],
    value: object,
) -> None:
    manifest = archive / "manifest.json"
    index = json.loads(manifest.read_bytes())
    path = archive / filename
    body = json.loads(path.read_bytes())
    part = body
    for key in keys[:-1]:
        part = part[key]
    part[keys[-1]] = value
    index["sha256"][filename] = save(path, body)
    save(manifest, index)
    with client(tmp_path, archive) as api:
        assert api.get(URL).status_code == 409
        assert api.get(URL + "/R05").status_code == 409


def test_missing_file_or_link_is_rejected(
    tmp_path: Path, archive: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = archive / "R04.json"
    # 只模拟链接属性，测试无需系统创建链接的权限。
    lstat = Path.lstat
    link = Mock(st_mode=path.stat().st_mode, st_nlink=2, st_file_attributes=0)
    with client(tmp_path, archive) as api:
        with monkeypatch.context() as patch:
            patch.setattr(Path, "lstat", lambda p: link if p == path else lstat(p))
            assert api.get(URL + "/R04").status_code == 409
        path.rename(tmp_path / "another-run.json")
        assert api.get(URL + "/R04").status_code == 409


def test_server_option(monkeypatch: pytest.MonkeyPatch, archive: Path) -> None:
    launch = Mock()
    monkeypatch.setattr("uvicorn.run", launch)
    monkeypatch.setattr(sys, "argv", ["vibe-ce-api", "--modal-archive", str(archive)])
    server.main()
    assert launch.call_args.kwargs["host"] == "127.0.0.1"
    with TestClient(launch.call_args.args[0], base_url=HOST) as api:
        assert api.get(URL).content == (archive / "comparison.json").read_bytes()


@pytest.fixture
def preview(
    tmp_path: Path, archive: Path, monkeypatch: pytest.MonkeyPatch
) -> tuple[ModuleType, list[str], Mock]:
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "scripts"))
    script = import_module("start_workbench")
    frontend = tmp_path / "frontend"
    out = frontend / "dist"
    (frontend / "src").mkdir(parents=True)
    (frontend / "src/main.tsx").write_bytes(b"source")
    (out / "assets").mkdir(parents=True)
    for ext in ("js", "css"):
        (out / f"assets/demo.{ext}").write_bytes(b"bundle")
    (out / "index.html").write_text(
        '<script src="/assets/demo.js"></script><link href="/assets/demo.css">',
        encoding="utf-8",
    )
    monkeypatch.setattr(script, "FRONTEND", frontend)
    monkeypatch.setattr(script, "ROOT", tmp_path)
    monkeypatch.setattr(script, "sys", SimpleNamespace(prefix=str(tmp_path / ".venv")))
    launch = Mock()
    monkeypatch.setattr("uvicorn.run", launch)
    args = ["--workspace", str(tmp_path / "隔离 预览"), "--modal-archive", str(archive)]
    return script, args, launch


def test_preview_check_is_read_only_and_restart_uses_same_directory(
    preview: tuple[ModuleType, list[str], Mock], capsys: pytest.CaptureFixture[str]
) -> None:
    script, args, launch = preview
    workspace = Path(args[1])
    script.main([*args, "--check"])
    text = capsys.readouterr().out
    assert "run-500" in text and "run-520" in text
    assert not workspace.exists()
    launch.assert_not_called()
    workspace.mkdir()
    marker = workspace / "previous.txt"
    marker.write_bytes(b"keep")
    script.main(args)
    assert launch.call_args.kwargs == {
        "host": "127.0.0.1",
        "port": 8769,
        "proxy_headers": False,
        "server_header": False,
    }
    script.main([*args, "--port", "8881"])
    assert launch.call_args.kwargs["port"] == 8881
    assert list(workspace.iterdir()) == [marker]
    assert marker.read_bytes() == b"keep"


@pytest.mark.parametrize("case", ["missing", "assets", "stale"])
def test_preview_refuses_incomplete_or_old_build(
    preview: tuple[ModuleType, list[str], Mock],
    case: str,
    capsys: pytest.CaptureFixture[str],
) -> None:
    script, args, launch = preview
    frontend = script.FRONTEND
    index = frontend / "dist/index.html"
    if case == "stale":
        later = index.stat().st_mtime_ns + 10**9
        os.utime(frontend / "src/main.tsx", ns=(later, later))
    else:
        file = index if case == "missing" else frontend / "dist/assets/demo.js"
        file.rename(frontend / "old")
    with pytest.raises(SystemExit, match="1"):
        script.main(args)
    assert "npm --prefix frontend run build" in capsys.readouterr().err
    assert not Path(args[1]).exists()
    launch.assert_not_called()


def test_preview_refuses_default_or_overlapping_paths_and_changed_archive(
    preview: tuple[ModuleType, list[str], Mock], archive: Path
) -> None:
    script, args, launch = preview
    for directory in (
        script.ROOT / "workspace",
        archive,
        archive / "child",
        archive.parent,
    ):
        with pytest.raises(SystemExit, match="1"):
            script.main(["--workspace", str(directory), *args[2:]])
    (archive / "R05.json").write_bytes(b"changed")
    with pytest.raises(SystemExit, match="1"):
        script.main([*args, "--check"])
    launch.assert_not_called()
