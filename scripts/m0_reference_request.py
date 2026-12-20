"""为两版公开端盖准备本机独立参照材料。只读冻结输入，不启动任何工程工具。"""

import argparse
import json
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
# 限定本次公开几何。第三方 STEP 的文件头和自定义属性可能夹带其他资料。
STEPS = {
    "R04": "fee62ccb2a84cd143eaf54515682b0da2bac02edb36b434b6445f312a194ebe9",
    "R05": "14d1fcdc13a462ad19a24eb3f6b04b3d4e6d9ec35d4b7384a25868ffb5072804",
}
MATERIAL = {"E_MPa": 70000, "nu": 0.33, "rho_kg_m3": 2700, "rho_t_mm3": 2.7e-9}
CONDITIONS = {
    "units": "mm-N-MPa",
    "material": MATERIAL,
    "loads": "无外加载荷",
    "constraints": "H01–H08 整孔壁，含中间节点，固定平移 1–3",
    "request": "约束模态，第 1 至 6 阶，DAT 频率 Hz，FRD 振型 U（相对值）",
}
type Record = dict[str, Any]


def require(condition: object, message: str) -> None:
    if not condition:
        raise ValueError(message)


def verified_bytes(path: Path, expected: str) -> bytes:
    require(path.is_file() and not path.is_symlink(), f"缺少独立文件 {path.name}")
    data = path.read_bytes()
    require(sha256(data).hexdigest() == expected, f"{path.name} 摘要不符")
    return data


def source(review: Path, digest: str, revision: str) -> tuple[bytes, Record]:
    folder = review / "source"
    for path in (review, folder):
        require(
            path.is_dir() and not path.is_symlink() and not path.is_junction(),
            f"{revision} 缺少独立复核目录或冻结源目录",
        )
    record = json.loads(verified_bytes(review / "review.json", digest.lower()))
    require(record["revision"] == revision, f"复核记录不是 {revision}")
    for key, value in CONDITIONS.items():
        require(record[key] == value, f"{revision} 建模条件不符 {key}")

    step, inp = f"{revision}.step", f"{revision}.inp"
    hashes = record["source_sha256"]
    require(
        set(hashes) == {"geometry.json", step, "mesh.json", inp}
        and hashes[step] == STEPS[revision],
        f"{revision} 冻结源清单或公开 STEP 标识不符",
    )
    payload = verified_bytes(folder / step, hashes[step])
    geometry = json.loads(
        verified_bytes(folder / "geometry.json", hashes["geometry.json"])
    )
    native = geometry["native_design"]
    require(
        geometry["solidcraft_verified"] is True
        and geometry["source"] == record["source"]
        and geometry["material"] == {"name": "示例铝", **MATERIAL},
        f"{revision} 原生几何来源或材料不符",
    )
    for name, width in (("R04", 4), ("R05", 5)):
        shape = geometry["revisions"][name]
        original = native["revisions"][name]
        require(
            shape["step"] == f"{name}.step"
            and shape["step_sha256"] == original["step_sha256"] == STEPS[name]
            and shape["native_sha256"] == original["native_sha256"]
            and shape["unit"] == "mm"
            and shape["solids"] == 1
            and shape["rib_mm"] == original["reopened"]["parameter"]["value"] == width,
            f"{revision} 的 {name} 几何来源或尺寸不符",
        )
    require(
        record["rib_mm"] == geometry["revisions"][revision]["rib_mm"],
        f"{revision} 筋宽与复核记录不符",
    )
    # 仅在本机核对冻结源归属。只将已经验证的 STEP 字节交给写出步骤。
    mesh = json.loads(verified_bytes(folder / "mesh.json", hashes["mesh.json"]))
    verified_bytes(folder / inp, hashes[inp])
    target = record["target"]
    submission = target["submission"]
    positions = {f"H{i:02d}" for i in range(1, 9)}
    holes = record["mesh"]["holes"]
    require(
        set(holes) == set(mesh["supports"]) == set(mesh["faces"]) == positions
        and all(
            mesh["faces"][name]
            and holes[name]["node_count"] == len(mesh["supports"][name]) > 0
            for name in positions
        ),
        f"{revision} 八孔约束记录不完整",
    )
    require(
        mesh["step_sha256"] == hashes[step]
        and mesh["units"] == "mm"
        and mesh["fixed_dofs"] == [1, 2, 3]
        and mesh["coverage"] == "8/8"
        and target["version"] == f"work/v001/{inp}"
        and submission["units"] == record["units"]
        and submission["sources"] == {inp: hashes[inp]}
        and submission["files"] == {"model.inp": hashes[inp]},
        f"{revision} 冻结源与复核条件不一致",
    )
    # 两次导出的时间、耗时和报告摘要可以不同，须来自同一模板与同一对原生件。
    return payload, {
        "source": geometry["source"],
        "build": native["build"],
        "generator": native["generator_sha256"],
        "revisions": native["revisions"],
    }


def agreement() -> bytes:
    tolerance = {
        "绝对或相对": "待定",
        "数值": "待定",
        "单位": "待定",
        "比较基准与误差计算方法": "待定",
    }
    fields = {
        "约定状态": "待定",
        "几何核验": {"R04 STEP 摘要": "待定", "R05 STEP 摘要": "待定"},
        "建模软件与版本": "待定",
        "求解器与版本": "待定",
        "离散方法与收敛检查": "待定",
        "总质量容差": tolerance,
        "频率容差": {**tolerance, "适用阶次或模态组": "待定"},
        "振型配对": {
            "坐标对齐与采样方法": "待定",
            "归一化及符号处理": "待定",
            "单阶配对方法和判据": "待定",
            "近重根识别与分组规则": "待定",
            "近重根配对方法与组内频率比较": "待定",
            "无法配对或超差时的处理": "待定",
        },
        "独立建模人": "待定",
        "复核人": "待定",
        "约定日期与时间（含时区）": "待定",
    }
    return (json.dumps(fields, indent=2, ensure_ascii=False) + "\n").encode()


def requirements() -> bytes:
    return f"""# 前端盖独立参照建模要求

仅在本机准备。两版此前均已进行开发回归。请在首次独立参照计算前，由独立建模人和复核人共同填写《约定.json》，按实际日期留存原件。各项约定均待定，不得追溯用于此前的开发回归。此材料没有签署或执行授权。

## 独立建模

请独立建模，先核对文件 SHA-256 和导入长度单位。分别从两份单实体 STEP 新建模型，自行识别约束区域、选择离散方法、检查收敛并生成输入。不得复用待验收程序的自动选面、输入生成逻辑或既有分析模型。两版采用一致的物理条件，记录并固定软件版本。

| 几何 | 筋宽 | SHA-256 |
| --- | --- | --- |
| R04.step | 4 mm | {STEPS["R04"]} |
| R05.step | 5 mm | {STEPS["R05"]} |

单位采用 mm、N、MPa、t、s。整个实体使用均匀各向同性线弹性示例铝，
弹性模量 70 000 MPa，泊松比 0.33，密度 2 700 kg/m³（2.70 × 10⁻⁹ t/mm³）。
不施加外载荷。

## 八孔固定

以圆盘中心轴为 Z 轴，底面为 z = 0。从 +Z 一侧向原点俯视，+X 向右，+Y 向上。八个直径 8 mm 的安装通孔均布在半径 50 mm 的圆上。从 +Y 开始顺时针每隔 45° 一个。下表为名义孔心坐标，单位 mm，a = 25√2。

| 孔位 | H01 | H02 | H03 | H04 | H05 | H06 | H07 | H08 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| x | 0 | a | 50 | a | 0 | −a | −50 | −a |
| y | 50 | a | 0 | −a | −50 | −a | 0 | a |

将上述八孔在 z = 0 至 6 mm 范围的整个内圆柱壁沿 X、Y、Z 三向平移固定，
包括使用高阶单元时的中间节点。逐孔核对整圈覆盖，拆分区域须合并核查。
中心通孔及其余表面不加约束。

## 约定和留证

请事先约定总质量和频率容差的数值、单位、误差定义、振型配对及近重根处理方法。
两版分别做约束模态分析，留存独立输入、单位、材料、实际支承范围、模型总质量（kg）、前六阶固有频率（Hz）、各阶相对位移振型和原始输出。保留未配对和超差记录。

对每一版先核对条件和总质量，再按约定配对振型并比较频率，不能仅按阶号对应。
同次原始输出与读回值按文件显示精度另行核查，与独立参照容差分开记录。
""".encode()


def prepare(r04: Path, sha04: str, r05: Path, sha05: str, out: Path) -> None:
    require(
        not out.exists() and not out.is_symlink() and not out.is_junction(),
        "须指定新目录",
    )
    originals = [p.parent if p.name == "review" else p for p in (r04, r05)]
    for protected in (ROOT / "workspace", *originals):
        require(
            not out.resolve().is_relative_to(protected.resolve()),
            "禁止写入原包或默认工作区",
        )
    first, origin = source(r04, sha04, "R04")
    second, other = source(r05, sha05, "R05")
    require(origin == other, "两版模板或原生件来源不同")
    files = {
        "R04.step": first,
        "R05.step": second,
        "建模要求.md": requirements(),
        "约定.json": agreement(),
    }
    with TemporaryDirectory(dir=out.parent, prefix="reference-") as tmp:
        stage = Path(tmp)
        for name, data in files.items():
            (stage / name).write_bytes(data)
            require((stage / name).read_bytes() == data, f"{name} 写入回读不符")
        require(not out.exists(), "输出目录已存在")
        stage.rename(out)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--r04", type=Path, required=True)
    parser.add_argument("--sha04", required=True)
    parser.add_argument("--r05", type=Path, required=True)
    parser.add_argument("--sha05", required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    try:
        prepare(args.r04, args.sha04, args.r05, args.sha05, args.out)
    except (OSError, KeyError, ValueError, TypeError, IndexError) as exc:
        parser.exit(1, f"材料准备失败，{exc}\n")
    print("本机参照材料已准备，计算前约定待定。")
