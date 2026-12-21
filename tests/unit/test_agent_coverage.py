"""第 07 章 PL-03 / AC-068。只读合成摘要，无工程、进程或网络依赖。"""

import json
from copy import deepcopy
from hashlib import sha256
from pathlib import Path
from typing import Any

import pytest
from vibe_engineering.agent.coverage import export_coverage, inspect_coverage

ROOT = Path(__file__).resolve().parents[2] / "examples" / "agent"
type Payload = dict[str, Any]


def digest(data: object) -> str:
    return sha256(
        json.dumps(data, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


def sample(name: str = "complete") -> Payload:
    return dict(json.loads((ROOT / f"{name}.json").read_bytes()))


def link(data: Payload) -> None:
    data["mesh"]["expected_sha256"] = digest(data["expected"])
    data["constraints"]["mesh_sha256"] = digest(data["mesh"])


@pytest.mark.parametrize(
    ("name", "coverage", "output_hash"),
    [
        (
            "complete",
            "8/8",
            "9da5791debf6eceb7190db038509c893deaceed9f46b1eeb09a4537bcd0118c6",
        ),
        (
            "missing-h04",
            "7/8",
            "5489ec5020138cbdfb91c2f59d818f84743ef402e40b9bee8be12328acf7cc9d",
        ),
    ],
)
def test_public_inputs(name: str, coverage: str, output_hash: str) -> None:
    data = sample(name)
    original = deepcopy(data)
    result = inspect_coverage(data)
    assert result["coverage"] == coverage
    assert result["unit"] == "1"
    assert result["input_sha256"] == digest(original)
    for port in original:
        assert result[f"{port}_sha256"] == digest(original[port])
    assert result["location"]["instance_id"] == "front-01"
    assert result["location"]["body_id"] == "solid-1"
    assert len(result["holes"]) == 8
    first, fourth = result["holes"][0], result["holes"][3]
    assert first["status"] == "covered"
    assert [f["face"] for f in first["faces"]] == [11, 12]
    assert fourth["hole_id"] == "H04"
    assert fourth["center_mm"] == [30, -40, 3]
    if coverage == "8/8":
        assert result["missing"] == []
        side = fourth["faces"][0]["sides"][0]
        assert (side["element"], side["side"]) == (141, 4)
        assert side["mid_nodes"] == [417, 420, 418]
        assert sorted(side["nodes"]) == side["fixed_nodes"]
        assert side["dofs"] == ["UX", "UY", "UZ"]
    else:
        assert result["missing"] == ["H04"]
        assert fourth["status"] == "missing_face"
        assert fourth["faces"] == []
    assert json.loads(export_coverage(data)) == result
    assert export_coverage(data) == export_coverage(dict(reversed(data.items())))
    assert result.pop("output_sha256") == digest(result) == output_hash
    first["faces"][0]["sides"][0]["fixed_nodes"].clear()
    assert data == original == sample(name)


def test_alternatives_require_review_even_if_one_is_fixed() -> None:
    data = sample()
    data["expected"]["holes"][3]["candidates"].append([42])
    link(data)
    before = digest(data)
    result = inspect_coverage(data)
    assert result["coverage"] == "待确认"
    assert result["ambiguous"] == ["H04"]
    assert result["holes"][3]["candidates"] == [[41], [42]]
    assert result["input_sha256"] == before == digest(data)


def test_free_modal_has_no_support_defects() -> None:
    data = sample()
    data["constraints"].update(mode="free_modal", case_id="free", supports=[])
    before = digest(data)
    result = inspect_coverage(data)
    assert result["coverage"] == "不适用"
    assert result["missing"] == result["ambiguous"] == []
    assert all(row["status"] == "not_applicable" for row in result["holes"])
    assert result["holes"][0]["faces"][0]["sides"][0]["missing_dofs"] == []
    assert result["input_sha256"] == before == digest(data)


@pytest.mark.parametrize("part", ["nodes", "dofs", "support", "side"])
def test_split_face_requires_every_side_node_and_dof(part: str) -> None:
    data = sample()
    supports = data["constraints"]["supports"]
    if part in ("nodes", "dofs"):
        supports[1][part].pop()
    else:
        supports.pop(1)
        if part == "side":
            data["mesh"]["sides"].pop(1)
            link(data)
    result = inspect_coverage(data)
    assert result["coverage"] == "7/8"
    assert result["missing"] == ["H01"]
    sides = result["holes"][0]["faces"][1]["sides"]
    if part == "nodes":
        assert sides[0]["missing_nodes"] == [127]
    if part == "dofs":
        assert sides[0]["missing_dofs"] == ["UZ"]


@pytest.mark.parametrize(
    ("port", "key", "value"),
    [
        ("expected", "instance_id", "other"),
        ("expected", "design_revision", "D2"),
        ("mesh", "mesh_revision", "M2"),
        ("mesh", "expected_sha256", "0" * 64),
        ("constraints", "mesh_sha256", "0" * 64),
        ("constraints", "mesh_revision", "M2"),
        ("constraints", "mode", "free_modal"),
        ("constraints", "type", "cad.namedRegions"),
        ("constraints", "unit", "m"),
        ("constraints", "command", "run"),
    ],
)
def test_invalid_or_stale_input(port: str, key: str, value: str) -> None:
    data = sample()
    data[port][key] = value
    before = digest(data)
    with pytest.raises(ValueError):
        export_coverage(data)
    assert digest(data) == before


@pytest.mark.parametrize(
    "fault",
    ["face", "center", "side", "node", "duplicate", "dof", "mid", "bool", "hole"],
)
def test_false_evidence_rejected_even_with_current_hashes(fault: str) -> None:
    data = sample()
    support = data["constraints"]["supports"][0]
    side = data["mesh"]["sides"][0]
    match fault:
        case "face":
            support["face"] = 21
        case "center":
            side["hole_center_mm"] = [30, 40, 3]
        case "side":
            support["side"] = 2
        case "node":
            support["nodes"][0] = 211
        case "duplicate":
            data["mesh"]["sides"].append(side)
        case "dof":
            support["dofs"][0] = "UZ"
        case "mid":
            side["connectivity"][5] = 999
            support["nodes"][4] = 999
        case "bool":
            support["side"] = True
        case "hole":
            data["expected"]["holes"][1]["center_mm"] = [0, 50, 3]
    link(data)
    with pytest.raises(ValueError):
        inspect_coverage(data)


def test_manifests() -> None:
    manifest = json.loads((ROOT / "support-coverage/manifest.json").read_bytes())
    data = sample()
    result = inspect_coverage(data)
    assert manifest["id"] == result["tool_id"] == "example.support-coverage"
    assert manifest["version"] == result["tool_version"] == "1.0.0"
    assert manifest["capabilities"] == ["inspect.supportCoverage"]
    assert manifest["inputs"] == [
        {"name": k, "type": v["type"], "required": True} for k, v in data.items()
    ]
    assert manifest["outputs"] == [
        {"name": "coverage", "type": result["type"], "unit": result["unit"]}
    ]
    assert manifest["permissions"] == ["read.selectedInputs", "write.ownOutput"]
    assert manifest["network"] is False
    skill = json.loads((ROOT / "skill/manifest.json").read_bytes())
    assert skill["entry"] == "SKILL.md"
    assert (ROOT / "skill" / skill["entry"]).read_text(encoding="utf-8")
    assert skill["permissions"] == skill["inputs"] == skill["outputs"] == []
    assert skill["network"] is False
    assert skill["capabilities"] == ["read.method"]


def test_linear_mesh_and_missing_support() -> None:
    data = sample()
    data["mesh"].update(element_type="C3D4", mesh_revision="M3")
    data["constraints"]["mesh_revision"] = "M3"
    supports = data["constraints"]["supports"]
    for surface, fixed in zip(data["mesh"]["sides"], supports, strict=True):
        surface["connectivity"] = surface["connectivity"][:4]
        fixed["nodes"] = [n for n in fixed["nodes"] if n in surface["connectivity"]]
    link(data)
    result = inspect_coverage(data)
    assert result["coverage"] == "8/8"
    assert result["holes"][0]["faces"][1]["sides"][0]["mid_nodes"] == []
    supports.pop(4)
    result = inspect_coverage(data)
    assert result["coverage"] == "7/8"
    assert result["missing"] == ["H04"]
    assert result["holes"][3]["status"] == "incomplete_support"
