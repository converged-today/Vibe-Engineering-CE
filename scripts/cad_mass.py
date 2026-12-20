"""只读计算 CAD 设计预算，或单独检查 M0 待发布质量来源。"""

import argparse
import json
import sys
from decimal import Decimal
from hashlib import sha256
from pathlib import Path

from vibe_engineering.cad import (
    AssemblyBudget,
    Position,
    PublishedMass,
    inspect_pending,
    summarize_budget,
)


def example(revision: str) -> AssemblyBudget:
    """产品文档 §6.1 的合成数值。文件摘要取自合成标识，与 M0 样件隔离。"""
    branch = "main" if revision == "R04" else "proposal"
    parts = []
    positions = []
    cover = Decimal("1.36" if revision == "R04" else "1.418")
    for part, rev, mass in (
        ("front-cover", revision, cover),
        ("housing", "R01", Decimal(20)),
        ("rotor", "R01", Decimal("1.54")),
    ):
        label = f"synthetic/{part}/{rev}"
        item = PublishedMass(
            source="cad",
            status="published",
            synthetic=True,
            project_id="synthetic-motor",
            source_branch=branch if part == "front-cover" else "main",
            part_id=part,
            design_revision=rev,
            geometry_revision="G-" + rev,
            native_sha256=sha256(f"{label}/native".encode()).hexdigest(),
            step_sha256=sha256(f"{label}/step".encode()).hexdigest(),
            material_id="synthetic-M",
            material_revision="M01",
            volume=mass * Decimal(400000),
            volume_unit="mm3",
            density=Decimal(2500),
            density_unit="kg/m3",
            mass=mass,
            mass_unit="kg",
        )
        parts.append(item)
        positions.append(
            Position(
                position="motor/" + part,
                part_id=part,
                design_revision=rev,
                evidence_sha256=item.digest,
                limit_kg=Decimal("1.50") if part == "front-cover" else None,
            )
        )
    return AssemblyBudget(
        project_id="synthetic-motor",
        branch=branch,
        synthetic=True,
        required_positions=tuple(positions),
        evidence=tuple(parts),
        limit_kg=Decimal("23.10"),
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    demo = commands.add_parser("demo", help="回放独立的合成发布记录")
    demo.add_argument("--revision", choices=["R04", "R05"], default="R05")
    demo.add_argument(
        "--request", action="store_true", help="仅打印可供 budget 读取的 JSON"
    )
    commands.add_parser("budget", help="按装配清单核对预算").add_argument(
        "file", help="UTF-8 JSON 文件或 - 表示标准输入"
    )
    commands.add_parser("inspect-m0", help="只核对待发布资料").add_argument(
        "manifest", type=Path, help="M0 原生件回读目录中的 geometry.json"
    )
    args = parser.parse_args()
    try:
        if args.command == "inspect-m0":
            print(
                json.dumps(inspect_pending(args.manifest), ensure_ascii=False, indent=2)
            )
            return
        if args.command == "demo":
            request = example(args.revision)
            if args.request:
                print(request.model_dump_json(indent=2))
                return
        else:
            raw = (
                sys.stdin.buffer.read()
                if args.file == "-"
                else Path(args.file).read_bytes()
            )
            request = AssemblyBudget.model_validate(
                json.loads(raw, parse_float=Decimal)
            )
        result = summarize_budget(request)
        print(result.model_dump_json(indent=2))
    except (OSError, ValueError, TypeError, KeyError, ArithmeticError) as exc:
        parser.error(f"无法核对质量来源或预算。{exc}")
    if result.verdict != "passed":
        sys.exit(1)


if __name__ == "__main__":
    main()
