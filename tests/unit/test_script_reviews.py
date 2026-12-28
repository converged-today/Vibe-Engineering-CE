"""第 07 章 AC-063–069 的脚本复盘扩展，隔离计时、版本和实测结果。"""

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from vibe_engineering.tools.engineering import inspect_artifact
from vibe_engineering.tools.nodal_report import read_nodal
from vibe_engineering.tools.reviews import Reviews
from vibe_engineering.tools.script_inventory import MAX_SCRIPT, inspect_script


def test_review_time_and_count(tmp_path: Path) -> None:
    s = Reviews(tmp_path)
    s.update([], force=True, now=0)
    assert not s.read()["reports"]
    a = inspect_script("mesh.py", b"import gmsh\ngmsh.model.mesh.generate(3)")
    s.update([a], now=1)
    s.update([a], now=7 * 86400)
    assert s.read()["pending"] == 1
    s.update([], now=7 * 86400 + 1)
    data = Reviews(tmp_path).read()
    assert data["reports"][0]["reason"] == "到达周期" and data["due"] is None
    b = inspect_script("mesh.py", b"import gmsh\ngmsh.model.mesh.getNodes()")
    s.update([b, a], settings={"enabled": False, "batch": 2, "days": 1})
    assert s.read()["pending"] == 2
    s.update([], settings={"enabled": True, "batch": 2, "days": 1})
    new = s.read()
    assert new["reports"][0]["changes"] == 2
    assert new["reports"][0]["reason"] == "达到条数"
    assert new["events"][0]["previous"] == b.version
    assert "读取节点" in new["events"][0]["detail"]
    assert "本版未识别 读取节点" in new["reports"][0]["highlights"][0]
    assert "生成网格" in new["reports"][0]["highlights"][0]
    assert s.read(1)["events"][0]["version"] == a.version
    s.update([b], settings={"enabled": False, "batch": 1, "days": 1}, force=True)
    assert s.read()["reports"][0]["reason"] == "手动"
    assert "读取节点" in s.markdown(3)
    with pytest.raises(ValueError):
        s.update([], settings={"enabled": True, "batch": True, "days": 1})
    with pytest.raises(ValueError):
        s.read(42)


def test_local_scan_never_executes_or_stores_source(tmp_path: Path) -> None:
    s = Reviews(tmp_path)
    marker = tmp_path / "private-output"
    source = f"open({str(marker)!r}, 'w').write('sensitive literal')\nimport odbAccess\nodbAccess.openOdb('secret')\n"
    (s.scripts / "results.py").write_text(source, encoding="utf8")
    (s.scripts / "wrong.py").write_bytes(b"def x(: pass")
    (s.scripts / "large.ps1").write_bytes(b"x" * (MAX_SCRIPT + 1))
    (s.scripts / "subfolder").mkdir()
    (s.scripts / "subfolder" / "hidden.js").write_bytes(b"throw Error()")
    assert len(s.update([], force=True)) == 1
    assert not marker.exists()
    assert s.read()["reports"][0]["issues"] == 1
    text = s.markdown(1)
    assert "读取 ODB" in text and "hidden.js" not in text
    assert b"sensitive literal" not in s.path.read_bytes()
    with pytest.raises(ValueError):
        inspect_script("../file.py", b"")
    for i in range(65):
        (s.scripts / f"file{i}.js").touch()
    assert "64" in s.update([])[0]
    assert s.read()["pending"] == 0


def test_concurrent_review_once(tmp_path: Path) -> None:
    s = Reviews(tmp_path)
    (s.scripts / "a.py").write_bytes(b"import fitz")
    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(lambda _: Reviews(tmp_path).update([], force=True), range(8)))
    assert len(s.read()["reports"]) == 1
    assert len(s.read()["events"]) == 1


def test_artifacts(tmp_path: Path) -> None:
    deck = tmp_path / "mesh.inp"
    deck.write_text("*Node\n1,0,0,0\n*Element, type=c3d8\n")
    assert "显式节点行 1" in inspect_artifact(deck, None).detail
    deck.write_text("*INCLUDE, INPUT=unknown.inp\n")
    assert inspect_artifact(deck, None).status == "warning"
    odb = tmp_path / "case.odb"
    odb.touch()
    with pytest.raises(ValueError, match="launcher"):
        inspect_artifact(odb, None)
    text = tmp_path / "x.dat"
    ccx = (
        " displacements (vx,vy,vz) for set RIGHT and time  0.1E+01\n\n"
        " 41 5.0E-03 0.0 0.0\n\n forces (fx,fy,fz) for set LEFT and time  0.1E+01\n\n"
        " 1 -250.0 0.0 0.0\n 2 -250.0 0.0 0.0\n\n"
    )
    text.write_text(ccx)
    assert read_nodal(text).displacement[41][0] == 0.005
    assert "-500, 0, 0" in inspect_artifact(text, None).detail
    text.write_text(ccx * 2)
    with pytest.raises(ValueError):
        read_nodal(text)
    text.write_text(ccx.replace("5.0E-03", "NaN"))
    with pytest.raises(ValueError):
        read_nodal(text)
    head = "THE FOLLOWING TABLE IS PRINTED FOR NODES BELONGING TO NODE SET "
    text.write_text(
        f"INCREMENT 1 SUMMARY\n{head}RIGHT\n NODE FOOT- U1 U2 U3\n NOTE\n\n"
        f" 41 5.0E-03 0.0 0.0\n\n{head}LEFT\n NODE FOOT- RF1 RF2 RF3\n NOTE\n\n"
        " 1 -250.0 0.0 0.0\n\n THE ANALYSIS HAS BEEN COMPLETED"
    )
    assert inspect_artifact(text, None).tool == "Abaqus"
