"""独立临时目录中的合成记录，不读取真实运行或启动求解器。"""

import json
from hashlib import sha256
from importlib import import_module
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

type Pair = tuple[ModuleType, Path, Path]


def digest(path: Path) -> str:
    return sha256(path.read_bytes()).hexdigest()


def put(path: Path, data: object) -> None:
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


@pytest.fixture
def pair(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Pair:
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "scripts"))
    module = import_module("m0_reference_request")
    steps = {name: name.encode() + b" synthetic STEP" for name in ("R04", "R05")}
    hashes = {name: sha256(blob).hexdigest() for name, blob in steps.items()}
    monkeypatch.setattr(module, "STEPS", hashes)
    shapes = {
        name: {
            "step": name + ".step",
            "step_sha256": hashes[name],
            "native_sha256": sha256(name.encode()).hexdigest(),
            "unit": "mm",
            "solids": 1,
            "rib_mm": int(name[-1]),
        }
        for name in steps
    }
    native = {
        name: {
            "step_sha256": item["step_sha256"],
            "native_sha256": item["native_sha256"],
            "reopened": {"parameter": {"value": item["rib_mm"]}},
        }
        for name, item in shapes.items()
    }
    holes = {f"H{i:02d}": {"node_count": 1} for i in range(1, 9)}
    for name, blob in steps.items():
        review = tmp_path / name / "review"
        folder = review / "source"
        folder.mkdir(parents=True)
        put(
            folder / "geometry.json",
            {
                "source": "SECRET",
                "solidcraft_verified": True,
                "revisions": shapes,
                "material": {"name": "示例铝", **module.MATERIAL},
                "native_design": {
                    "revisions": native,
                    "build": "test",
                    "generator_sha256": "synthetic",
                    "completed_utc": "independent-" + name,
                },
            },
        )
        put(
            folder / "mesh.json",
            {
                "step_sha256": hashes[name],
                "units": "mm",
                "coverage": "8/8",
                "fixed_dofs": [1, 2, 3],
                "faces": {hole: ["SECRET"] for hole in holes},
                "supports": {hole: [i] for i, hole in enumerate(holes, 1)},
            },
        )
        (folder / (name + ".step")).write_bytes(blob)
        inp = name + ".inp"
        (folder / inp).write_bytes(b"SECRET")
        refs = {p.name: digest(p) for p in folder.iterdir()}
        put(
            review / "review.json",
            {
                **module.CONDITIONS,
                "revision": name,
                "rib_mm": int(name[-1]),
                "source": "SECRET",
                "source_sha256": refs,
                "mesh": {"holes": holes},
                "design_mass_kg": 123.456,
                "target": {
                    "version": "work/v001/" + inp,
                    "submission": {
                        "units": "mm-N-MPa",
                        "sources": {inp: refs[inp]},
                        "files": {"model.inp": refs[inp]},
                    },
                },
            },
        )
        (review / "result.json").write_bytes(b"SECRET 9876.543 Rprivate")
    return module, tmp_path / "R04/review", tmp_path / "R05/review"


def prepare(pair: Pair, out: Path) -> None:
    module, a, b = pair
    module.prepare(a, digest(a / "review.json"), b, digest(b / "review.json"), out)


def pending(record: dict[str, Any]) -> None:
    assert record
    for value in record.values():
        if isinstance(value, dict):
            pending(value)
        else:
            assert value == "待定"


def test_geometry_and_blank_terms_only(pair: Pair, tmp_path: Path) -> None:
    _, a, b = pair
    out = tmp_path / "独立 建模"
    prepare(pair, out)
    assert {p.name for p in out.iterdir()} == {
        "R04.step",
        "R05.step",
        "建模要求.md",
        "约定.json",
    }
    for review, name in ((a, "R04.step"), (b, "R05.step")):
        assert digest(out / name) == digest(review / "source" / name)
    text = (out / "建模要求.md").read_text(encoding="utf-8")
    for word in (
        "独立参照计算前",
        "开发回归",
        "H04",
        "H08",
        "三向平移固定",
        "MPa",
        "前六阶",
        "近重根",
    ):
        assert word in text
    agreement = json.loads((out / "约定.json").read_bytes())
    pending(agreement)
    assert agreement["总质量容差"]["单位"] == agreement["频率容差"]["单位"] == "待定"
    content = b"".join(p.read_bytes() for p in out.iterdir()).decode()
    for leak in (
        "SECRET",
        "Rprivate",
        "9876.543",
        "123.456",
        ".inp",
        "面号",
        "网格",
        "设计质量",
    ):
        assert leak not in content
    with pytest.raises(ValueError, match="新目录"):
        prepare(pair, out)


@pytest.mark.parametrize(
    "key",
    [
        "revision",
        "source",
        "rib_mm",
        "material",
        "units",
        "constraints",
        "loads",
        "request",
    ],
)
def test_rehashed_wrong_condition_is_refused(
    pair: Pair, tmp_path: Path, key: str
) -> None:
    _, _, b = pair
    path = b / "review.json"
    put(path, json.loads(path.read_bytes()) | {key: "changed"})
    out = tmp_path / "ref"
    with pytest.raises(ValueError):
        prepare(pair, out)
    assert not out.exists()


@pytest.mark.parametrize("file", ["R04.step", "geometry.json", "mesh.json", "R04.inp"])
def test_frozen_file_change(pair: Pair, tmp_path: Path, file: str) -> None:
    _, a, _ = pair
    (a / "source" / file).write_bytes(b"changed")
    with pytest.raises(ValueError, match="摘要"):
        prepare(pair, tmp_path / "ref")


def test_incomplete_support_despite_coverage_label(pair: Pair, tmp_path: Path) -> None:
    _, _, b = pair
    path = b / "source/mesh.json"
    mesh = json.loads(path.read_bytes())
    mesh["supports"]["H04"] = []
    put(path, mesh)
    record = json.loads((b / "review.json").read_bytes())
    record["source_sha256"]["mesh.json"] = digest(path)
    put(b / "review.json", record)
    with pytest.raises(ValueError, match="八孔"):
        prepare(pair, tmp_path / "ref")


def test_other_template_and_nonpublic_step(pair: Pair, tmp_path: Path) -> None:
    _, a, _ = pair
    geo = a / "source/geometry.json"
    data = json.loads(geo.read_bytes())
    data["native_design"]["generator_sha256"] = "other"
    put(geo, data)
    path = a / "review.json"
    review = json.loads(path.read_bytes())
    review["source_sha256"]["geometry.json"] = digest(geo)
    put(path, review)
    with pytest.raises(ValueError, match="模板"):
        prepare(pair, tmp_path / "ref")
    step = a / "source/R04.step"
    step.write_bytes(b"private")
    review["source_sha256"]["R04.step"] = digest(step)
    put(path, review)
    with pytest.raises(ValueError, match="公开 STEP"):
        prepare(pair, tmp_path / "ref")


def test_wrong_review_digest_and_protected_paths(
    pair: Pair, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    module, a, b = pair
    monkeypatch.setattr(module, "ROOT", tmp_path)
    with pytest.raises(ValueError, match="review.json 摘要"):
        module.prepare(a, "0" * 64, b, digest(b / "review.json"), tmp_path / "ref")
    for out in (a / "out", b.parent / "out", module.ROOT / "workspace/out"):
        with pytest.raises(ValueError, match="禁止写入"):
            prepare(pair, out)


def test_failed_write_leaves_no_partial_set(
    pair: Pair, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    write = Path.write_bytes

    def interrupted(path: Path, data: bytes) -> int:
        if path.name == "约定.json":
            raise OSError("写入中断")
        return write(path, data)

    monkeypatch.setattr(Path, "write_bytes", interrupted)
    with pytest.raises(OSError, match="写入中断"):
        prepare(pair, tmp_path / "ref")
    assert {p.name for p in tmp_path.iterdir()} == {"R04", "R05"}
