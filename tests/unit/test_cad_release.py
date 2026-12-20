"""仅在 pytest 临时提案中测试端盖保存和发布，原包只作只读输入。"""

import json
import os
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from pathlib import Path
from threading import Barrier
from typing import Any

import pytest
from vibe_engineering.cad.release import (
    native_dir,
    publish,
    read_draft,
    read_release,
    stage,
)

BASE = "78c23af60eb371e5fedc1af54e87915d61d9b86b5f89644ee9d005d5017ef429"
ORIGINAL = (
    Path(__file__).resolve().parents[3]
    / "outputs/Vibe-Engineering-CE/M0-20261219-Rztnykz9i/native"
)
FILES = {
    "geometry.json",
    "native.json",
    "R04.native.json",
    "R04.step",
    "R05.native.json",
    "R05.step",
}


@pytest.fixture
def source() -> Path:
    override = os.environ.get("VE_CE_M3_NATIVE")
    if override:
        return Path(override).resolve(strict=True)
    if not ORIGINAL.is_dir():
        pytest.skip("本机缺少 M0 公开件，请指定 VE_CE_M3_NATIVE")
    return ORIGINAL


@pytest.fixture
def copy_native(tmp_path: Path, source: Path) -> Path:
    folder = tmp_path / "独立原件"
    folder.mkdir()
    for name in FILES:
        (folder / name).write_bytes((source / name).read_bytes())
    return folder


def _digest(path: Path) -> str:
    return sha256(path.read_bytes()).hexdigest()


def _state(folder: Path) -> dict[Path, tuple[int, str]]:
    return {
        path: (path.stat().st_mtime_ns, _digest(path))
        for path in folder.rglob("*")
        if path.is_file()
    }


def _write(path: Path, obj: object) -> None:
    path.write_text(json.dumps(obj, ensure_ascii=False), encoding="utf-8")


def _refresh(folder: Path, geo: dict[str, Any]) -> None:
    """同步所有摘要，避免把业务校验用例误测成简单的文件摘要错误。"""
    report = geo["native_design"]
    for rev in ("R04", "R05"):
        for key, suffix in (("step", "step"), ("native", "native.json")):
            value = _digest(folder / f"{rev}.{suffix}")
            for doc in (report, geo):
                doc["revisions"][rev][f"{key}_sha256"] = value
        report["revisions"][rev]["step_bytes"] = (folder / f"{rev}.step").stat().st_size
    _write(folder / "native.json", report)
    geo["native_report_sha256"] = _digest(folder / "native.json")
    _write(folder / "geometry.json", geo)


def test_stage_publish_and_reopen(tmp_path: Path, source: Path) -> None:
    before = _state(source)
    root = tmp_path / "独立 提案"
    draft = stage(root, source, BASE)
    other = stage(root, source, BASE)
    assert other["id"] != draft["id"]
    assert draft["status"] == "draft" and "draft_id" not in draft
    assert draft["base_sha256"] == _digest(source / "R04.native.json") == BASE
    assert draft["revision"] == "R05" and draft["rib_mm"] == 5
    assert draft["native_sha256"] == _digest(source / "R05.native.json")
    assert draft["step_sha256"] == _digest(source / "R05.step")
    assert draft["geometry_sha256"] == _digest(source / "geometry.json")
    assert draft["volume_mm3"] == pytest.approx(68011.322106881, abs=1e-5)
    assert draft["design_mass_kg"] == pytest.approx(0.18363056968857833, abs=1e-15)
    assert draft["material_revision"] == "sample-aluminum-v1"
    assert draft["material"]["rho_kg_m3"] == 2700
    assert not (root / "cad/R05").exists()
    assert read_draft(root, draft["id"]) == draft
    release = publish(root, draft["id"], BASE)
    assert release["id"] != draft["id"] and release["draft_id"] == draft["id"]
    assert release == {
        **draft,
        "id": release["id"],
        "draft_id": draft["id"],
        "status": "published",
    }
    first, second = native_dir(root, draft), native_dir(root, release)
    assert first != second
    for native in (first, second):
        assert native.is_relative_to(root / "cad")
        assert {p.name for p in native.iterdir()} == FILES
        for name in FILES:
            assert (native / name).read_bytes() == (source / name).read_bytes()
    saved = _state(root)
    assert (
        read_release(root, release["id"]) == publish(root, draft["id"], BASE) == release
    )
    with pytest.raises(ValueError):
        publish(root, other["id"], BASE)
    with pytest.raises(ValueError):
        native_dir(root, {**release, "design_mass_kg": 1})
    assert _state(root) == saved
    assert {p.name for p in root.iterdir()} == {"cad"}
    (first / "R05.native.json").write_bytes(b"{}")
    with pytest.raises(ValueError):
        read_draft(root, draft["id"])
    assert read_release(root, release["id"]) == release
    assert _state(source) == before


def test_base_and_report_identity(tmp_path: Path, copy_native: Path) -> None:
    root = tmp_path / "proposal"
    geo = json.loads((copy_native / "geometry.json").read_bytes())
    geo["native_design"]["generator_sha256"] = sha256(b"new-generator").hexdigest()
    _refresh(copy_native, geo)
    with pytest.raises(ValueError, match="基线"):
        stage(root, copy_native, "0" * 64)
    draft = stage(root, copy_native, BASE)
    with pytest.raises(ValueError, match="基线"):
        publish(root, draft["id"], "0" * 64)
    with pytest.raises(OSError):
        publish(tmp_path / "another", draft["id"], BASE)
    folder = native_dir(root, draft)
    geo["native_design"]["elapsed_seconds"] += 1
    _refresh(folder, geo)
    with pytest.raises(ValueError):
        publish(root, draft["id"], BASE)
    assert not (root / "cad/R05").exists()


@pytest.mark.parametrize(
    "key",
    [
        "",
        "..",
        "../other",
        "C:/x",
        "R05",
        "a:b",
        "d-" + "a" * 16 + "-" + "b" * 32 + ".",
    ],
)
def test_invalid_id_never_creates_storage(tmp_path: Path, key: str) -> None:
    for read in (read_draft, read_release):
        with pytest.raises(ValueError):
            read(tmp_path, key)
    with pytest.raises(ValueError):
        publish(tmp_path, key, BASE)
    with pytest.raises(ValueError):
        native_dir(tmp_path, {"id": key, "status": "published"})
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("name", [*sorted(FILES), "../record.json"])
def test_release_tamper_never_repaired_from_draft(
    tmp_path: Path, source: Path, name: str
) -> None:
    draft = stage(tmp_path, source, BASE)
    release = publish(tmp_path, draft["id"], BASE)
    path = native_dir(tmp_path, release) / name
    path.write_bytes(path.read_bytes() + b" ")
    before = _state(tmp_path)
    with pytest.raises(ValueError):
        read_release(tmp_path, release["id"])
    with pytest.raises(ValueError):
        publish(tmp_path, draft["id"], BASE)
    with pytest.raises(ValueError):
        native_dir(tmp_path, release)
    assert read_draft(tmp_path, draft["id"]) == draft
    assert before == _state(tmp_path)


@pytest.mark.parametrize(
    "fault",
    [
        "material",
        "density",
        "mass",
        "volume",
        "unit",
        "feature",
        "step",
        "step_unit",
        "base",
        "holes",
        "ribs",
        "solids",
        "report",
        "NaN",
        "edit",
        "embed",
        "data",
        "generator",
        "native_bytes",
        "malformed",
    ],
)
def test_invalid_sources_even_when_rehashed(
    tmp_path: Path, copy_native: Path, fault: str
) -> None:
    root = tmp_path / "proposal"
    geo = json.loads((copy_native / "geometry.json").read_bytes())
    row = geo["revisions"]["R05"]
    native = geo["native_design"]
    report = native["revisions"]["R05"]
    step = copy_native / "R05.step"
    match fault:
        case "material":
            geo["material"]["nu"] = 0.34
        case "density":
            geo["material"]["rho_t_mm3"] = 2.7e-6
        case "mass":
            row["mass_kg"] *= 1000
        case "volume":
            row["volume_mm3"] = 70000
            row["mass_kg"] = 0.189
            for k in ("reopened", "before"):
                report[k]["volume_mm3"] = 70000
        case "unit":
            row["unit"] = "m"
        case "feature":
            path = copy_native / "R05.native.json"
            doc = json.loads(path.read_bytes())
            doc["features"][-1]["suppressed"] = True
            _write(path, doc)
        case "step":
            step.write_bytes((copy_native / "R04.step").read_bytes())
        case "step_unit":
            step.write_bytes(step.read_bytes().replace(b".MILLI.", b".CENTI."))
        case "base":
            path = copy_native / "R04.native.json"
            path.write_bytes(path.read_bytes() + b" ")
        case "holes":
            del row["cylinders_x_y_radius_mm"]["H08"]
        case "ribs":
            row["measured_rib_widths_mm"][0] = 4
        case "solids":
            row["solids"] = True
        case "report":
            report["reopened"]["parameter"]["value"] = 4
        case "NaN":
            row["mass_kg"] = float("nan")
        case "edit":
            native["data_sha256"] = (
                "99fe9b8a560d52ab28686b55fc3cd530a1f9e072903d98d8306d34c45a2379c0"
            )
            native["edit"] = {"source_native_sha256": "0" * 64}
        case "embed":
            native["embed_sha256"] = "0" * 64
        case "data":
            native["data_sha256"] = "0" * 64
        case "generator":
            native["generator_sha256"] = "invalid"
        case "native_bytes":
            path = copy_native / "R05.native.json"
            path.write_bytes(path.read_bytes() + b" ")
        case "malformed":
            row["cylinders_x_y_radius_mm"] = None
    _refresh(copy_native, geo)
    with pytest.raises(ValueError):
        stage(root, copy_native, BASE)
    assert not list((root / "cad").iterdir())


def test_linked_source_or_archive_is_rejected(
    tmp_path: Path, copy_native: Path
) -> None:
    root = tmp_path / "proposal"
    draft = stage(root, copy_native, BASE)
    archived = native_dir(root, draft)
    try:
        (tmp_path / "outside").hardlink_to(copy_native / "R05.step")
    except PermissionError:
        pytest.skip("当前环境禁止建立测试硬链接")
    with pytest.raises(ValueError, match="链接"):
        stage(root, copy_native, BASE)
    (tmp_path / "alias").hardlink_to(archived / "native.json")
    with pytest.raises(ValueError, match="链接"):
        publish(root, draft["id"], BASE)
    assert not (root / "cad/R05").exists()


def test_corrupt_source_keeps_previous_draft(tmp_path: Path, copy_native: Path) -> None:
    root = tmp_path / "proposal"
    draft = stage(root, copy_native, BASE)
    saved = _state(root)
    geometry = copy_native / "geometry.json"
    raw = geometry.read_bytes()
    geometry.write_bytes(raw.replace(b"{", b'{"solidcraft_verified":false,', 1))
    with pytest.raises(ValueError, match="重复字段"):
        stage(root, copy_native, BASE)
    geometry.write_bytes(raw)
    (copy_native / "R05.step").write_bytes((copy_native / "R04.step").read_bytes())
    with pytest.raises(ValueError, match="摘要"):
        stage(root, copy_native, BASE)
    assert _state(root) == saved
    assert read_draft(root, draft["id"]) == draft


def test_missing_published_step_is_not_replaced(tmp_path: Path, source: Path) -> None:
    draft = stage(tmp_path, source, BASE)
    release = publish(tmp_path, draft["id"], BASE)
    step = native_dir(tmp_path, release) / "R05.step"
    step.rename(tmp_path / "removed.step")
    with pytest.raises((ValueError, OSError)):
        read_release(tmp_path, release["id"])
    with pytest.raises((ValueError, OSError)):
        publish(tmp_path, draft["id"], BASE)
    assert not step.exists()


def test_failed_rename_keeps_draft(
    tmp_path: Path, source: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    draft = stage(tmp_path, source, BASE)
    before = _state(tmp_path)

    def fail(*args: object) -> None:
        raise OSError("写入失败")

    with monkeypatch.context() as patch:
        patch.setattr(Path, "rename", fail)
        with pytest.raises(OSError, match="写入失败"):
            publish(tmp_path, draft["id"], BASE)
    assert before == _state(tmp_path)
    assert not (tmp_path / "cad/R05").exists()
    assert publish(tmp_path, draft["id"], BASE)["status"] == "published"


@pytest.mark.parametrize("same", [True, False])
def test_competing_publishes(
    tmp_path: Path, source: Path, same: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    first = stage(tmp_path, source, BASE)
    second = first if same else stage(tmp_path, source, BASE)
    barrier = Barrier(2, timeout=10)
    rename = Path.rename

    def race(folder: Path, target: Path) -> Path:
        barrier.wait()
        return rename(folder, target)

    def attempt(draft_id: str) -> dict[str, Any] | None:
        try:
            return publish(tmp_path, draft_id, BASE)
        except ValueError:
            return None

    monkeypatch.setattr(Path, "rename", race)
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(attempt, [first["id"], second["id"]]))
    accepted = [r for r in results if r is not None]
    assert len(accepted) == (2 if same else 1)
    winner = read_release(tmp_path, accepted[0]["id"])
    assert all(r == winner for r in accepted)
    assert winner["draft_id"] in {first["id"], second["id"]}
    assert len(list((tmp_path / "cad").iterdir())) == (2 if same else 3)
