"""只读核对 M0 SolidCraft 双版本资料，不产生发布记录。"""

import json
from decimal import Decimal, localcontext
from hashlib import sha256
from pathlib import Path


def _positive(value: object) -> Decimal:
    if isinstance(value, bool) or not isinstance(value, int | Decimal):
        raise TypeError("M0 属性须为正数")
    number = Decimal(value)
    if not number.is_finite() or number <= 0:
        raise ValueError("M0 属性须为有限正数")
    return number


def _file(folder: Path, name: str) -> bytes:
    path = folder / name
    if path.resolve(strict=True).parent != folder or path.is_symlink():
        raise ValueError(f"{name} 未指向同目录原件")
    return path.read_bytes()


def inspect_pending(manifest: Path) -> dict[str, object]:
    """检查文件对应关系和回读数值。仅支持 M0 样件，不从报告推断发布状态。"""
    folder = manifest.parent.resolve(strict=True)
    raw = _file(folder, manifest.name)
    meta = json.loads(raw, parse_float=Decimal)
    original = _file(folder, "native.json")
    native = json.loads(original, parse_float=Decimal)
    if (
        meta["solidcraft_verified"] is not True
        or meta["native_report_sha256"] != sha256(original).hexdigest()
        or meta["native_design"] != native
        or set(native["revisions"]) != {"R04", "R05"}
        or set(meta["revisions"]) != set(native["revisions"])
    ):
        raise ValueError("原生报告、修订清单或摘要不符")
    material = meta["material"]
    density = _positive(material["rho_kg_m3"])
    if density != _positive(material["rho_t_mm3"]) * Decimal("1e12"):
        raise ValueError("材料密度单位换算不符")
    rows = []
    for rev, width in (("R04", 4), ("R05", 5)):
        row = meta["revisions"][rev]
        reference = native["revisions"][rev]
        reopened = reference["reopened"]
        files = {}
        for key, filename in (
            ("native", f"{rev}.native.json"),
            ("step", f"{rev}.step"),
        ):
            data = _file(folder, filename)
            digest = sha256(data).hexdigest()
            if (
                row[key] != filename
                or row[key + "_sha256"] != digest
                or reference[key + "_sha256"] != digest
            ):
                raise ValueError(f"{rev} 的 {key} 文件名或摘要不符")
            files[key] = data
        design = json.loads(files["native"])
        if (
            reference["before"] != reopened
            or reopened["closed"] is not True
            or reopened["units"] != "mm"
            or design["units"] != "mm"
            or design["format"] != "solidcraft/91"
            or design["params"]
            != [
                {
                    "name": "ribThickness",
                    "expr": f"{width} mm",
                    "unit": "mm",
                    "model": False,
                }
            ]
            or reopened["parameter"]["name"] != "ribThickness"
            or reopened["parameter"]["unit"] != "mm"
            or reopened["parameter"]["error"] is not None
            or reopened["parameter"]["value"] != width
            or row["rib_mm"] != width
            or row["unit"] != "mm"
            or row["solids"] != 1
            or b"SI_UNIT(.MILLI.,.METRE.)"
            not in b"".join(files["step"].upper().split())
        ):
            raise ValueError(f"{rev} 原生件重开记录、单位、筋厚或实体数量不符")
        volume = _positive(row["volume_mm3"])
        mass = _positive(row["mass_kg"])
        with localcontext() as ctx:
            ctx.prec = 80
            if abs(volume - _positive(reopened["volume_mm3"])) > Decimal("1e-5") or abs(
                volume * density * Decimal("1e-9") - mass
            ) > Decimal("1e-15"):
                raise ValueError(f"{rev} 原生与 STEP 体积或质量不符")
        rows.append(
            {
                "design_revision": rev,
                "native_sha256": row["native_sha256"],
                "step_sha256": row["step_sha256"],
                "volume_mm3": str(volume),
                "mass_kg": str(mass),
            }
        )
    return {
        "status": "pending_publication",
        "budget_eligible": False,
        "reason": "待发布。M0 回读资料未附设计材料修订与 CAD 发布记录。",
        "manifest_sha256": sha256(raw).hexdigest(),
        "material": material["name"],
        "material_revision": None,
        "density_kg_m3": str(density),
        "revisions": rows,
    }
