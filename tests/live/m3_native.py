"""显式实测 SolidCraft 改参和 Gmsh 回读，止于核对内存中的模态输入。"""

import json
import os
import subprocess
from hashlib import sha256
from importlib import import_module
from pathlib import Path

import pytest

CE = Path(__file__).resolve().parents[2]
BASE = CE.parent
SCRIPTS = CE / "scripts"


@pytest.mark.skipif(os.getenv("VE_CE_TEST_M3_NATIVE") != "1", reason="仅手动实测")
def test_edit_public_r04(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.syspath_prepend(str(SCRIPTS))
    audit = import_module("m0_audit")
    modal = import_module("m0_modal")
    mesh_check = import_module("m0_check_mesh")
    checker = import_module("m3_native_check")
    gmsh = BASE / "Vibe-CAE/build/gmsh-local/Scripts/python.exe"
    editor = BASE / "outputs/Vibe-Engineering-开源个人版V1文档/SolidCraft"
    package = BASE / "outputs/Vibe-Engineering-CE/M0-20261219-Rztnykz9i"
    # 仅提供 R04 原生件。隔离来源目录没有 STEP、R05 或旧运行。
    raw = (package / "native/R04.native.json").read_bytes()
    source = tmp_path / "公开 原生件" / "R04.native.json"
    source.parent.mkdir()
    source.write_bytes(raw)
    before = source.stat().st_mtime_ns
    out = tmp_path / "独立 草稿"
    geometry = out / "geometry.json"

    def run(*args: Path | str) -> None:
        subprocess.run(
            args,
            cwd=tmp_path,
            env=dict(os.environ, PYTHONUTF8="1", PYTHONDONTWRITEBYTECODE="1"),
            check=True,
            timeout=240,
        )

    run(
        "node",
        SCRIPTS / "m3_solidcraft.mjs",
        "--editor",
        editor,
        "--source",
        source,
        "--rib-mm",
        "5",
        "--out",
        out,
    )
    assert source.stat().st_mtime_ns == before
    assert source.read_bytes() == (out / "R04.native.json").read_bytes() == raw
    run(gmsh, SCRIPTS / "m3_native_check.py", "--native", out, "--out", geometry)
    report = json.loads((out / "native.json").read_bytes())
    assert (
        report["generator_sha256"]
        == sha256((SCRIPTS / "m3_solidcraft.mjs").read_bytes()).hexdigest()
    )
    assert report["edit"]["source_native_sha256"] == sha256(raw).hexdigest()
    assert report["edit"]["command"] == "parameters.change"
    geo = mesh_check.check_native(out)
    assert geo["material"]["name"] == "示例铝"
    assert geo["revisions"]["R05"]["mass_kg"] - geo["revisions"]["R04"][
        "mass_kg"
    ] == pytest.approx(0.0028512)
    for name, fixture in audit.FIXTURES.items():
        assert geo["revisions"][name]["native_sha256"] == checker.NATIVE[name]
        step = out / f"{name}.step"
        assert sha256(step.read_bytes()).hexdigest() == fixture.step
        mesh = tmp_path / name
        run(gmsh, SCRIPTS / "m0_mesh.py", "--step", step, "--out", mesh)
        files = {
            step.name: step.read_bytes(),
            "mesh.json": (mesh / "mesh.json").read_bytes(),
            geometry.name: geometry.read_bytes(),
        }
        deck, record = modal.inputs(files, name)
        sources = record["source_sha256"]
        assert sources["mesh.json"] == fixture.mesh
        assert audit.physical_digest(deck, sources["geometry.json"]) == fixture.physical
