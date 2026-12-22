"""V1 AC-030，按实际截面赋材核对 INP 的必需物性。"""

from hashlib import sha256
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sample_inputs import sample_file
from vibe_engineering.api.models import model_router
from vibe_engineering.solver.model_input import InvalidModel, parse_model
from vibe_engineering.solver.model_jobs import FrozenModel

EXAMPLES = Path(__file__).resolve().parents[2] / "examples/personal-v1"
MODAL = EXAMPLES / "cantilever.inp"
STATIC = EXAMPLES / "axial.inp"
ELASTIC = "*ELASTIC\n70000000000,0.33\n"
DENSITY = "*DENSITY\n2700\n"
SPARE = "*MATERIAL,NAME=Unused\n"


def _text(path: Path) -> str:
    return sample_file(path).read_text(encoding="utf-8")


def _append(content: str, extra: str) -> str:
    return content.replace("*BOUNDARY", extra + "*BOUNDARY")


@pytest.mark.parametrize(
    ("path", "baseline", "with_spare"),
    [
        (
            MODAL,
            "8a974126ff413a6f402f454d69499e9fa0dfb10726af538e727f4d7ded21d1e4",
            "1e853b07f32588cadb4eaa716c34797429635b387dfa183164dc312601e52c3d",
        ),
        (
            STATIC,
            "0e8d72f37645375ba997a886af43fc91a554b5898fc11ca374f8017a25932478",
            "4b3ad65992a08eaf9971c1e34becc032fb93a5f78e89dc787ec8d79deedf6aa3",
        ),
    ],
)
def test_existing_inputs_keep_solver_bytes(
    path: Path, baseline: str, with_spare: str
) -> None:
    # B9 两个原件及附加完整未指派材料的旧求解文件摘要。
    source = _text(path)
    original = parse_model(source)
    assert original.ignored_materials == ()
    assert sha256(original.normalized).hexdigest() == baseline
    extra = parse_model(_append(source, SPARE + ELASTIC + DENSITY))
    assert extra.ignored_materials == ("UNUSED",)
    assert sha256(extra.normalized).hexdigest() == with_spare


@pytest.mark.parametrize("properties", ["", ELASTIC, DENSITY])
def test_incomplete_unused_material_is_reported_without_being_assigned(
    properties: str,
) -> None:
    original = parse_model(_text(MODAL))
    deck = parse_model(_append(_text(MODAL), SPARE + properties))
    assert deck.ignored_materials == ("UNUSED",)
    assert deck.normalized == original.normalized


def test_skipping_material_does_not_renumber_or_change_assignments() -> None:
    content = _text(MODAL).replace(
        "*MATERIAL,NAME=STEEL", SPARE + ELASTIC + "*MATERIAL,NAME=STEEL"
    )
    deck = parse_model(_append(content, "*MATERIAL,NAME=Last\n"))
    assert deck.ignored_materials == ("UNUSED", "LAST")
    assert b"*ELEMENT,TYPE=C3D8,ELSET=EM2\n" in deck.normalized
    assert b"*MATERIAL,NAME=M2\n" in deck.normalized
    assert b"*SOLID SECTION,ELSET=EM2,MATERIAL=M2\n" in deck.normalized
    assert deck.normalized.count(b"*MATERIAL,") == 1
    assert b"UNUSED" not in deck.normalized


def test_assigned_second_material_needs_its_own_density() -> None:
    two = _text(MODAL).replace(
        "\n2,2,9,10,3,6,11,12,7",
        "\n*ELEMENT,TYPE=C3D8,ELSET=TIP\n2,2,9,10,3,6,11,12,7",
    )
    section = "*SOLID SECTION,ELSET=TIP,MATERIAL=Unused\n"
    with pytest.raises(InvalidModel, match="单元 2 的材料 UNUSED 缺少模态密度"):
        parse_model(_append(two, SPARE + ELASTIC + section))
    valid = parse_model(_append(two, SPARE + ELASTIC + DENSITY + section))
    assert valid.ignored_materials == ()
    assert valid.normalized.count(b"*DENSITY\n") == 2


def test_static_keeps_elastic_requirement_but_not_modal_density() -> None:
    content = _text(STATIC).replace("*DENSITY\n7850\n", "")
    deck = parse_model(_append(content, SPARE))
    assert deck.ignored_materials == ("UNUSED",)
    assert b"*DENSITY" not in deck.normalized
    with pytest.raises(InvalidModel, match="材料 BLOCK 缺少各向同性弹性参数"):
        parse_model(content.replace("*ELASTIC\n2.1e11,0.0\n", ""))


@pytest.mark.parametrize(
    "invalid",
    ["*DENSITY\n0\n", "*DENSITY\n-1\n", DENSITY * 2, "*ELASTIC\n1,0.5\n", SPARE],
)
def test_unused_material_still_checks_explicit_cards(invalid: str) -> None:
    with pytest.raises(InvalidModel):
        parse_model(_append(_text(MODAL), SPARE + invalid))


def test_missing_density_never_freezes_and_warning_is_review_only(
    tmp_path: Path,
) -> None:
    app = FastAPI()
    app.include_router(model_router(tmp_path, tmp_path / "ccx.exe"))
    path = "/api/personal/models"
    with TestClient(app) as client:
        missing = _text(MODAL).replace("*DENSITY\n7850\n", "")
        invalid = client.post(path, json={"name": "beam.inp", "content": missing})
        assert invalid.status_code == 422
        assert "STEEL 缺少模态密度" in invalid.json()["detail"]
        assert not (tmp_path / "model-jobs").exists()
        base = client.post(path, json={"name": "beam.inp", "content": _text(MODAL)})
        assert base.status_code == 200
        assert "ignored_materials" not in base.json()
        spare = _append(_text(MODAL), SPARE + ELASTIC)
        result = client.post(path, json={"name": "copy.inp", "content": spare})
        assert result.status_code == 200
        review = result.json()
        assert review.pop("ignored_materials") == ["UNUSED"]
        assert set(review) == set(FrozenModel.model_fields)
        assert review["input_sha256"] != base.json()["input_sha256"]
        assert review["normalized_sha256"] == base.json()["normalized_sha256"]
        assert client.get("/api/personal/model-jobs").json() == {"jobs": []}
