"""单个提案的公开端盖草稿与 R05 发布。查阅和发布均不改变 CAE 引用。"""

import json
import math
import re
import stat
from hashlib import sha256
from os.path import lexists
from pathlib import Path
from secrets import token_hex
from tempfile import TemporaryDirectory
from typing import Any

from .pending import inspect_pending

type Record = dict[str, Any]

# 固定公开模板。两次独立导出均得到这些 STEP 字节，历史记录见 git show b57ce0a:docs/r05-validation.md。
# 仅绑定实际几何，生成器及采集报告随本次改参保存。
_BASE = "78c23af60eb371e5fedc1af54e87915d61d9b86b5f89644ee9d005d5017ef429"
_R05 = "d8b890cf430ec0296f7e1c5a4450580d92e2ef5629485fce84b1e23126428340"
_EMBED = "83983306c9097282a29b3518b31b82544efe91d9e3f8a4f445a8c154dda50ec6"
_DATA = "99fe9b8a560d52ab28686b55fc3cd530a1f9e072903d98d8306d34c45a2379c0"
_CE = Path(__file__).resolve().parents[3]
_STEPS = {
    "R04": "fee62ccb2a84cd143eaf54515682b0da2bac02edb36b434b6445f312a194ebe9",
    "R05": "14d1fcdc13a462ad19a24eb3f6b04b3d4e6d9ec35d4b7384a25868ffb5072804",
}
_FILES = (
    "geometry.json",
    "native.json",
    "R04.native.json",
    "R04.step",
    "R05.native.json",
    "R05.step",
)
_ALUMINUM = {
    "name": "示例铝",
    "E_MPa": 70000,
    "nu": 0.33,
    "rho_kg_m3": 2700,
    "rho_t_mm3": 2.7e-9,
}


def _require(ok: object, reason: str) -> None:
    if not ok:
        raise ValueError(reason)


def _check_path(path: Path, *, directory: bool) -> None:
    info = path.lstat()
    reparse = getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    normal = (
        stat.S_ISDIR(info.st_mode)
        if directory
        else stat.S_ISREG(info.st_mode) and info.st_nlink == 1
    )
    _require(normal and not reparse, f"CAD 路径类型异常或含链接 {path.name}")


def _directory(path: Path, *, create: bool = False) -> Path:
    _require(".." not in path.parts, "CAD 路径不允许上级目录引用")
    path = path.absolute()
    for part in (*reversed(path.parents), path):
        try:
            _check_path(part, directory=True)
        except FileNotFoundError:
            if not create:
                raise
            part.mkdir(exist_ok=True)
            _check_path(part, directory=True)
    return path


def _encode(data: object) -> bytes:
    return json.dumps(
        data, ensure_ascii=False, allow_nan=False, sort_keys=True, separators=(",", ":")
    ).encode()


def _unique(pairs: list[tuple[str, Any]]) -> Record:
    obj = dict(pairs)
    _require(len(obj) == len(pairs), "CAD 文件含重复字段")
    return obj


def _load(raw: bytes) -> Record:
    obj = json.loads(raw, object_pairs_hook=_unique)
    if not isinstance(obj, dict):
        raise TypeError("CAD 清单应为 JSON 对象")
    _encode(obj)  # 同时拒绝 NaN、无穷和非法 UTF-8 字符。
    return obj


def _near(actual: object, expected: float, tol: float = 1e-5) -> bool:
    if isinstance(actual, bool) or not isinstance(actual, int | float):
        return False
    return math.isclose(actual, expected, abs_tol=tol, rel_tol=0)


def _vector(values: list[float], expected: list[float]) -> bool:
    return isinstance(values, list) and all(
        _near(a, b) for a, b in zip(values, expected, strict=True)
    )


def _shape(folder: Path, geo: Record, rev: str, width: int, design: Record) -> None:
    row = geo["revisions"][rev]
    report = geo["native_design"]["revisions"][rev]
    reopened = report["reopened"]
    bbox = [-60.0, -60.0, 0.0, 60.0, 60.0, 12.0]
    _require(
        row["step_sha256"] == _STEPS[rev]
        and report["step_bytes"] == (folder / f"{rev}.step").stat().st_size
        and type(row["solids"]) is int
        and row["faces"] == reopened["faces"] == 52
        and reopened["feature_count"] == 13
        and reopened["parameter"]["expression"] == f"{width} mm"
        and reopened["parameter"]["model"] is False
        and row["nominal_rib_mm"] == width
        and _vector(row["measured_rib_widths_mm"], [float(width)] * 8)
        and _vector(row["bbox_mm"], bbox)
        and _vector(reopened["bbox"]["min"], bbox[:3])
        and _vector(reopened["bbox"]["max"], bbox[3:]),
        f"{rev} 公开 STEP、重开特征、筋厚或包围盒异常",
    )
    cylinders = {"center": [0.0, 0.0, 12.0], "outer": [0.0, 0.0, 60.0]}
    for hole in design["features"][-8:]:
        cylinders[hole["name"]] = [*hole["base"][:2], 4.0]
    measured = row["cylinders_x_y_radius_mm"]
    _require(
        measured.keys() == cylinders.keys()
        and all(_vector(measured[k], v) for k, v in cylinders.items()),
        f"{rev} 中心孔、外圆或八孔位置异常",
    )
    volume = math.pi * (60**2 - 12**2 - 8 * 4**2) * 6 + 8 * 22 * width * 6
    mass = volume * 2700 / 1e9
    _require(
        _near(row["volume_mm3"], volume)
        and _near(row["theoretical_volume_mm3"], volume)
        and _near(row["theoretical_mass_kg"], mass, 1e-15)
        and _near(row["volume_error_mm3"], row["volume_mm3"] - volume, 1e-10)
        and _near(row["mass_error_kg"], row["mass_kg"] - mass, 1e-15),
        f"{rev} 体积或质量与公开端盖尺寸不符",
    )


def _source(geo: Record, meta: Record) -> None:
    _require(
        geo["revisions"]["R04"]["native_sha256"] == _BASE
        and geo["revisions"]["R05"]["native_sha256"] == _R05
        and _encode(meta) == _encode(geo["native_design"])
        and re.fullmatch("[0-9a-f]{64}", meta["generator_sha256"])
        and meta["embed_sha256"] == _EMBED
        and meta["build"] == "0.64.0-4eaee762965508a4"
        and isinstance(geo["source"], str)
        and "SolidCraft" in geo["source"]
        and isinstance(geo["gmsh"], str)
        and geo["gmsh"].strip(),
        "原生件摘要、SolidCraft 生成来源或回读报告异常",
    )
    # M0 没有改参事件。M3 的编辑器模块与命令必须成对出现并指向本基线。
    if "edit" in meta or "data_sha256" in meta:
        _require(
            meta["data_sha256"] == _DATA
            and meta["edit"]
            == {
                "source_native_sha256": _BASE,
                "command": "parameters.change",
                "params": {"name": "ribThickness", "expression": "5 mm", "unit": "mm"},
            },
            "SolidCraft 改参来源或指令不符",
        )


def _properties(folder: Path) -> Record:
    _require(
        {item.name for item in folder.iterdir()} == set(_FILES), "CAD 原件清单异常"
    )
    for name in _FILES:
        _check_path(folder / name, directory=False)
    raw = (folder / "geometry.json").read_bytes()
    geo = _load(raw)
    meta = _load((folder / "native.json").read_bytes())
    base = _load((folder / "R04.native.json").read_bytes())
    design = _load((folder / "R05.native.json").read_bytes())
    # M1 核对文件名、双侧摘要、重开记录、参数、单位、密度换算和质量。
    pending = inspect_pending(folder / "geometry.json")
    _require(
        pending["manifest_sha256"] == sha256(raw).hexdigest(), "回读期间几何清单已变"
    )
    _require(geo["material"] == _ALUMINUM, "设计材料须为指定示例铝及其完整物性")
    # 固定 R04 的全部 13 个特征、顺序、启用状态和参数引用，只允许改名及改筋厚。
    expected = {
        **base,
        "name": "R05",
        "params": [{**base["params"][0], "expr": "5 mm"}],
    }
    _require(_encode(design) == _encode(expected), "R05 原生件特征或参数存在额外改动")
    _source(geo, meta)
    _shape(folder, geo, "R04", 4, base)
    _shape(folder, geo, "R05", 5, design)
    row = geo["revisions"]["R05"]
    return {
        "revision": "R05",
        "base_sha256": _BASE,
        "rib_mm": 5,
        "volume_mm3": row["volume_mm3"],
        "design_mass_kg": row["mass_kg"],
        "native_sha256": row["native_sha256"],
        "step_sha256": row["step_sha256"],
        "geometry_sha256": pending["manifest_sha256"],
        "material_revision": "sample-aluminum-v1",
        "material": geo["material"],
    }


def _record(folder: Path, nonce: str, published: bool) -> Record:
    try:
        data = _properties(folder)
    except (
        KeyError,
        TypeError,
        AttributeError,
        IndexError,
        ArithmeticError,
        RecursionError,
    ) as exc:
        raise ValueError("CAD 文件字段缺失或值无效") from exc
    # 同一次保存的标识绑定整份回读清单。发布副本可在原草稿已关闭后独立复验。
    key = nonce + "-" + sha256(nonce.encode() + _encode(data)).hexdigest()[:32]
    draft_id = "d-" + key
    if published:
        return {**data, "status": "published", "id": "r-" + key, "draft_id": draft_id}
    return {**data, "status": "draft", "id": draft_id}


def _location(root: Path, key: str, published: bool) -> Path:
    prefix = "r-" if published else "d-"
    _require(
        isinstance(key, str)
        and re.fullmatch(prefix + "[0-9a-f]{16}-[0-9a-f]{32}", key),
        "CAD 草稿或发布标识无效",
    )
    if published:
        return root / "cad" / "R05"
    # Windows 的长临时目录下，文件名再拼入完整摘要会超过 260 字符。
    # 目录只用草稿随机号定位，_read 仍须核对完整标识和摘要。兼容已存的长目录。
    old = root / "cad" / key
    return old if lexists(old) else root / "cad" / key[:18]


def _read(folder: Path, key: str, published: bool) -> Record:
    native = _directory(folder / "native")
    _check_path(folder / "record.json", directory=False)
    record = _record(native, key.split("-")[1], published)
    _require(
        record["id"] == key
        and (folder / "record.json").read_bytes() == _encode(record),
        "CAD 记录、原件摘要或草稿来源已变化",
    )
    return record


def read_draft(root: Path, draft_id: str) -> Record:
    """只读查证指定草稿。"""
    return _read(_location(root, draft_id, False), draft_id, False)


def read_release(root: Path, release_id: str) -> Record:
    """只读查证指定发布件，不从工作副本补缺。"""
    return _read(_location(root, release_id, True), release_id, True)


def native_dir(root: Path, record: Record) -> Path:
    """核实完整记录后定位其六个原始文件。"""
    _require(isinstance(record, dict), "CAD 记录无效")
    published = record.get("status") == "published"
    key = record.get("id", "")
    folder = _location(root, key, published)
    _require(_read(folder, key, published) == record, "CAD 记录与归档不一致")
    return folder.absolute() / "native"


def _save(root: Path, source: Path, draft_id: str | None) -> Record:
    source = _directory(source)
    published = draft_id is not None
    root = root.absolute()
    _require(
        not root.is_relative_to(_CE / "workspace")
        and not root.is_relative_to(_CE / "frontend/dist")
        and not root.is_relative_to(_CE.parent / "Vibe-CAE/workspace")
        and not any(
            re.match(r"M0-\d{8}-R", part, re.IGNORECASE) for part in root.parts
        ),
        "请使用独立的提案工作区",
    )
    cad = _directory(root / "cad", create=True)
    nonce = draft_id.split("-")[1] if draft_id else token_hex(8)
    with TemporaryDirectory(dir=cad) as tmp:
        folder = Path(tmp) / "snapshot"
        native = folder / "native"
        native.mkdir(parents=True)
        for name in _FILES:
            _check_path(source / name, directory=False)
            (native / name).write_bytes((source / name).read_bytes())
        record = _record(native, nonce, published)
        if draft_id is not None:
            _require(record["draft_id"] == draft_id, "发布期间草稿内容变化")
            read_draft(root, draft_id)
        (folder / "record.json").write_bytes(_encode(record))
        key = record["id"]
        _read(folder, key, published)
        target = _location(root, key, published)
        # 同级目录原子改名。提案只有一个 R05，竞争失败时仅接受同一草稿的完整发布。
        try:
            folder.rename(target)
        except OSError:
            if not published or not target.exists():
                raise
            return read_release(root, key)
        return record


def stage(root: Path, native: Path, expected_base: str) -> Record:
    """从 SolidCraft 回读目录另存独立草稿，不写回源文件。"""
    _require(expected_base == _BASE, "R04 基线摘要不符")
    _require(
        not (root / "cad").absolute().is_relative_to(native.absolute()),
        "源目录不能包含 CAD 存储",
    )
    return _save(root, native, None)


def publish(root: Path, draft_id: str, expected_base: str) -> Record:
    """仅发布指定草稿，重复提交同一草稿复验并返回原记录。"""
    _require(expected_base == _BASE, "R04 基线摘要不符")
    read_draft(root, draft_id)
    if lexists(root / "cad" / "R05"):
        return read_release(root, "r-" + draft_id.removeprefix("d-"))
    return _save(root, _location(root, draft_id, False) / "native", draft_id)
