"""产品文档 §4 的公开合成样本。摘要仅标识这里的合成输入。"""

from decimal import Decimal
from hashlib import sha256

from .models import InputRef, Project, Role, Run, VerificationItem


def example_project() -> Project:
    items: list[VerificationItem] = []
    runs: list[Run] = []
    cases: list[tuple[str, str, Role, str, str]] = [
        ("eight", "八孔固定", "required", "A", "512.4"),
        ("four", "四孔固定", "reference", "F", "486.2"),
    ]
    for condition, name, role, run_id, frequency in cases:
        source = InputRef(
            project_id="front-cover",
            branch="main",
            position="motor/front-cover",
            design_revision="R04",
            analysis_id="installation-modal",
            condition_id=condition,
            scheme_id="modal-01",
            input_version="I01",
            input_digest=sha256(
                f"synthetic/R04/{condition}/modal-01/I01".encode()
            ).hexdigest(),
        )
        items.append(VerificationItem(name=name, role=role, source=source))
        runs.append(
            Run(
                run_id=run_id,
                source=source,
                origin="synthetic",
                result_version="P01",
                metric="first_frequency",
                unit="Hz",
                value=Decimal(frequency),
            )
        )
    return Project(
        requirement_id="REQ-001",
        title="正常安装一阶固有频率",
        target_version=1,
        limit_hz=Decimal(500),
        items=tuple(items),
        runs=tuple(runs),
    )
