"""公开端盖复核包的版本绑定规则。仅使用内存中的合成片段。"""

from hashlib import sha256
from importlib import import_module
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest


@pytest.fixture
def audit(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "scripts"))
    return import_module("m0_audit")


def review(audit: ModuleType, name: str) -> dict[str, Any]:
    fixture = audit.FIXTURES[name]
    inp = sha256(name.encode()).hexdigest()
    return {
        "revision": name,
        "rib_mm": fixture.rib_mm,
        "source_sha256": {
            f"{name}.step": fixture.step,
            "geometry.json": "a" * 64,
            "mesh.json": fixture.mesh,
            f"{name}.inp": inp,
        },
        "target": {"submission": {"files": {"model.inp": inp}}},
    }


@pytest.mark.parametrize(
    ("name", "width", "step", "mesh"),
    [("R04", 4, "fee62ccb", "78ae717e"), ("R05", 5, "14d1fcdc", "6033627a")],
)
def test_match_one_complete_revision(
    audit: ModuleType, name: str, width: int, step: str, mesh: str
) -> None:
    record = review(audit, name)
    fixture = audit.fixture_for(record, None)
    assert audit.fixture_for(record, name) == fixture
    assert (fixture.rib_mm, fixture.step[:8], fixture.mesh[:8]) == (width, step, mesh)
    assert len(bytes.fromhex(fixture.physical)) == 32
    assert audit.FIXTURES["R04"].physical != audit.FIXTURES["R05"].physical


def test_refuse_wrong_or_unknown_revision(audit: ModuleType) -> None:
    record = review(audit, "R05")
    with pytest.raises(ValueError, match="指定修订"):
        audit.fixture_for(record, "R04")
    with pytest.raises(ValueError, match="非公开"):
        audit.fixture_for(record | {"revision": "R06"}, None)


@pytest.mark.parametrize("part", ["width", "step", "mesh", "extra", "submission"])
def test_no_mixed_revision_evidence(audit: ModuleType, part: str) -> None:
    prior = review(audit, "R04")
    current = review(audit, "R05")
    hashes = current["source_sha256"]
    if part == "width":
        current["rib_mm"] = prior["rib_mm"]
    elif part == "step":
        hashes["R05.step"] = prior["source_sha256"]["R04.step"]
    elif part == "mesh":
        hashes["mesh.json"] = prior["source_sha256"]["mesh.json"]
    elif part == "extra":
        hashes["R04.inp"] = prior["source_sha256"]["R04.inp"]
    else:
        current["target"] = prior["target"]
    with pytest.raises(ValueError, match="不符"):
        audit.fixture_for(current, None)


def test_only_geometry_manifest_comment_can_vary(audit: ModuleType) -> None:
    comment = b"** geometry.json " + b"a" * 64 + b"\n"
    body = b"** R05.step abc\n*Frequency\n6,\n*Boundary\nH04,1,3\n*Node File\nU"
    expected = sha256(body).hexdigest()
    for token in ("a", "b"):
        deck = comment.replace(b"a" * 64, token.encode() * 64) + body
        assert audit.physical_digest(deck, token * 64) == expected
    for broken, token in (
        (body, "a"),
        (comment + body, "b"),
        (comment * 2 + body, "a"),
    ):
        with pytest.raises(ValueError, match="几何来源"):
            audit.physical_digest(broken, token * 64)
    for edited in (
        body.replace(b"6,", b"5,"),
        body.replace(b"H04", b"H01"),
        body.replace(b"R05", b"R04"),
    ):
        assert audit.physical_digest(comment + edited, "a" * 64) != expected
