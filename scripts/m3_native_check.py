"""独立回读公开端盖 4 → 5 mm 草稿，仅生成几何复核清单。"""

import argparse
import json
import re
from hashlib import sha256
from pathlib import Path

from m0_geometry import REVISIONS
from m0_native_check import Obj, require
from m0_native_check import verify as verify_pair

CE = Path(__file__).resolve().parents[1]
# 公开件的四个固定摘要独立于草稿目录和生成报告，重写报告不能换源。
NATIVE = {
    "R04": "78c23af60eb371e5fedc1af54e87915d61d9b86b5f89644ee9d005d5017ef429",
    "R05": "d8b890cf430ec0296f7e1c5a4450580d92e2ef5629485fce84b1e23126428340",
}
STEP = {
    "R04": "fee62ccb2a84cd143eaf54515682b0da2bac02edb36b434b6445f312a194ebe9",
    "R05": "14d1fcdc13a462ad19a24eb3f6b04b3d4e6d9ec35d4b7384a25868ffb5072804",
}
EMBED = "83983306c9097282a29b3518b31b82544efe91d9e3f8a4f445a8c154dda50ec6"
DATA = "99fe9b8a560d52ab28686b55fc3cd530a1f9e072903d98d8306d34c45a2379c0"


def read_local(folder: Path, name: str) -> bytes:
    path = folder / name
    require(
        path.is_file() and not path.is_symlink() and path.resolve().parent == folder,
        f"{name} 缺失或未指向本目录原件",
    )
    return path.read_bytes()


def check_public(folder: Path) -> str:
    raw = read_local(folder, "native.json")
    meta = json.loads(raw)
    require(
        meta["embed_sha256"] == EMBED and meta.get("data_sha256") == DATA,
        "SolidCraft 离线编辑器来源不符",
    )
    require(
        meta.get("edit")
        == {
            "source_native_sha256": NATIVE["R04"],
            "command": "parameters.change",
            "params": {"name": "ribThickness", "expression": "5 mm", "unit": "mm"},
        },
        "需要从公开 R04 改参到 5 mm 的记录",
    )
    for name, width in REVISIONS.items():
        row = meta["revisions"][name]
        native = read_local(folder, f"{name}.native.json")
        step = read_local(folder, f"{name}.step")
        require(
            sha256(native).hexdigest() == row["native_sha256"] == NATIVE[name]
            and sha256(step).hexdigest() == row["step_sha256"] == STEP[name],
            f"{name} 原生件或 STEP 与公开模板不符",
        )
        png = read_local(folder, f"{name}.png")
        require(
            png.startswith(b"\x89PNG\r\n\x1a\n")
            and sha256(png).hexdigest() == row["png_sha256"],
            f"{name} 重开截图不符",
        )
        body = row["reopened"]
        require(
            body["parameter"]["expression"] == f"{width} mm" and body["faces"] == 52,
            f"{name} 驱动表达式或面数不符",
        )
    return sha256(raw).hexdigest()


def verify(folder: Path) -> Obj:
    folder = folder.resolve(strict=True)
    digest = check_public(folder)
    result = verify_pair(folder, generator_name="m3_solidcraft.mjs")
    require(
        check_public(folder) == result["native_report_sha256"] == digest,
        "回读期间草稿资料已变动",
    )
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--native", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    try:
        folder = args.native.resolve(strict=True)
        out = args.out.parent.resolve(strict=True) / args.out.name
        for path in (folder, out):
            require(
                not path.is_relative_to((CE / "workspace").resolve())
                and not path.is_relative_to((CE / "frontend/dist").resolve())
                and not any(
                    re.match(r"M0-\d{8}-R", p, re.IGNORECASE) for p in path.parts
                ),
                "请在默认工作区、前端构建目录和历史包之外使用独立草稿",
            )
        require(not out.exists() and not out.is_symlink(), "输出文件已存在，拒绝覆盖")
        result = verify(folder)
        data = json.dumps(result, ensure_ascii=False, allow_nan=False, indent=2)
        with out.open("x", encoding="utf-8") as stream:
            stream.write(data)
    except (OSError, ImportError, ValueError, KeyError, TypeError) as exc:
        parser.error(f"草稿回读失败，{exc}")
    for key, item in result["revisions"].items():
        print(
            key, item["rib_mm"], "mm", item["volume_mm3"], "mm³", item["mass_kg"], "kg"
        )


if __name__ == "__main__":
    main()
