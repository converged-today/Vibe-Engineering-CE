"""生成可重放的 R04 八孔合成样本。频率和测试字节均不来自求解器。"""

import argparse
from decimal import Decimal
from pathlib import Path

from vibe_engineering.evidence import InputSnapshot, archive_run
from vibe_engineering.flow.models import Run
from vibe_engineering.flow.operations import Accept, RecordRun
from vibe_engineering.workspace.store import FlowStore


def seed(root: Path, *, failed_rerun: bool = False) -> None:
    target = root.resolve()
    for base in (Path.cwd(), Path(__file__).resolve().parents[1]):
        if target.is_relative_to((base / "workspace").resolve()):
            raise ValueError("请在默认 workspace 及其子目录之外生成合成样本。")
    root.mkdir()  # 独占创建，拒绝重用已有目录或在已有工程中追加记录。
    store = FlowStore(root)
    project = store.read()
    a = next(run for run in project.runs if run.run_id == "A")
    if a.value is None:
        raise ValueError("合成样本 A 缺少一阶频率。")
    snapshot = InputSnapshot(
        geometry="合成前端盖 R04 · 加强筋厚 4 mm",
        materials="合成材料卡 AL-01 · 赋予前端盖实体",
        mesh="合成网格 M01 · 十节点四面体，八孔内壁固定三个平移自由度",
        solver="合成安装模态 · 方案 modal-01，未启动求解器",
        output_requests="前四阶固有频率与第四阶场校验样本",
        dependencies=["合成材料卡 AL-01", "合成支承集 H01–H08"],
        input_digest=a.source.input_digest,
    )
    archive_run(
        root,
        a,
        {1: a.value, 2: Decimal("640.5"), 3: Decimal("762.6"), 4: Decimal("881.7")},
        {4: b"synthetic/A/mode-4\n"},
        input_snapshot=snapshot,
        log="合成日志 · 运行 A 完成。已记录四阶频率和第四阶测试字节。",
    )
    accepted = store.commit(Accept(run_id=a.run_id, expected_revision=project.revision))

    b = Run(
        run_id="B",
        source=a.source,
        result_version=None if failed_rerun else "P02",
        origin="synthetic",
        metric="first_frequency",
        unit="Hz",
        value=None if failed_rerun else Decimal("498.6"),
        status="failed" if failed_rerun else "completed",
        failure_reason="合成重跑在生成频率表前中止。" if failed_rerun else None,
    )
    store.commit(RecordRun(run=b, expected_revision=accepted.revision))
    if b.status == "failed":
        archive_run(
            root,
            b,
            {},
            {},
            input_snapshot=snapshot,
            log=f"合成日志 · 运行 B 失败。{b.failure_reason}未发布结果。",
        )
        return
    assert b.value is not None
    archive_run(
        root,
        b,
        {1: b.value, 2: Decimal("624.3"), 3: Decimal("751.2"), 4: Decimal("864.9")},
        {4: b"synthetic/B/mode-4/rerun\n"},
        input_snapshot=snapshot,
        log="合成日志 · 运行 B 重跑完成。已记录四阶频率和第四阶测试字节。",
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--workspace",
        required=True,
        type=Path,
        help="指定尚不存在的目录，父目录须已存在",
    )
    parser.add_argument(
        "--failed-rerun",
        action="store_true",
        help="采信 A 后模拟 B 失败，保留 B 的原输入和日志，不生成 B 的频率与场",
    )
    args = parser.parse_args()
    try:
        seed(args.workspace, failed_rerun=args.failed_rerun)
    except (ValueError, OSError) as exc:
        parser.error(str(exc))
    state = "重跑失败" if args.failed_rerun else "待复核"
    print(f"合成样本已写入 {args.workspace.resolve()}，A 已采信，B {state}。")


if __name__ == "__main__":
    main()
