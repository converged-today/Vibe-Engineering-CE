"""工作台的复盘来源受当前保存点和系统身份限制，不读取浏览器提供的路径。"""

import re
from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING, Any

from ..tools.reviews import Reviews
from ..tools.script_inventory import Fact, checked_directory, digest, inspect_script

if TYPE_CHECKING:
    from .host import Context

Data = dict[str, Any]


def review_store(root: Path, ctx: "Context") -> Reviews:
    row = next(r for r in ctx.state["systems"] if r[0] == ctx.system)
    if len(row) < 7 or row[6] != "user":
        raise ValueError("请打开自建项目的系统。示例记录不参与脚本复盘。")
    return Reviews(checked_directory(root / "rsi") / ctx.key)


def _id(value: object, pattern: str = "[0-9a-f]{64}") -> str:
    return value if isinstance(value, str) and re.fullmatch(pattern, value) else ""


def observations(ctx: "Context") -> list[Fact]:
    items = []
    for node in ctx.state["states"][ctx.system].get("nodes", []):
        if not isinstance(node, dict):
            continue
        cad = node.get("parametricRevision")
        if isinstance(cad, dict) and cad.get("kind") == "solidcraft-parametric-v1":
            sha = _id(cad.get("native_sha256"))
            if sha:
                items.append(
                    Fact(
                        "SolidCraft",
                        "reference",
                        sha,
                        sha,
                        "linked",
                        "已保存参数化实体版本。按原生文档摘要去重，不能据此判定求解状态。",
                    )
                )
        record = node.get("stepMesh")
        versions = record.get("versions") if isinstance(record, dict) else None
        if isinstance(versions, list):
            for m in versions:
                if not isinstance(m, dict):
                    continue
                mesh = _id(m.get("mesh_id"))
                nodes, elements = m.get("nodes"), m.get("elements")
                base = _id(m.get("element_type"), "[A-Z0-9]{2,12}")
                if (
                    mesh
                    and base
                    and type(nodes) is int
                    and type(elements) is int
                    and 0 < nodes < 10**9
                    and 0 < elements < 10**9
                ):
                    detail = f"{base} · {nodes} 节点 · {elements} 单元"
                    if nodes > 1000:
                        detail += "。超出 Abaqus 学习版结构模型上限，转入前需单独制备验收网格。"
                    items.append(
                        Fact("Gmsh", "reference", mesh, mesh, "linked", detail)
                    )
        s = node.get("staticRecord")
        if isinstance(s, dict):
            run = _id(s.get("run"), "run-[a-f0-9]{32}")
            field = _id(s.get("field"))
            mesh = _id(s.get("mesh"))
            if field and mesh and run and _id(s.get("input")):
                items.append(
                    Fact(
                        "CalculiX",
                        "reference",
                        run,
                        field,
                        "linked",
                        f"静力结果关联 · 网格 {mesh[:12]} · 输入 {s['input'][:12]}，核对结果须回到原作业。",
                    )
                )
    return items


def handle(root: Path, ctx: "Context", op: str, data: Data) -> Data:
    store = review_store(root, ctx)
    if op in {"rsi_export", "rsi_history"}:
        report = data["report"]
        if type(report) is not int or not 0 < report < 2**63:
            raise ValueError("复盘编号无效。")
        if op == "rsi_history":
            return store.read(report)
        return {"markdown": store.markdown(report)}
    facts = observations(ctx)
    if op == "rsi_import":
        if not isinstance(data["name"], str) or not isinstance(data["source"], str):
            raise ValueError("请选择一个 UTF-8 脚本。")
        facts.append(
            replace(
                inspect_script(data["name"], data["source"].encode()), kind="snapshot"
            )
        )
    alerts = store.update(
        facts,
        force=op == "rsi_review",
        settings=data if op == "rsi_settings" else None,
    )
    if op == "rsi_tick":
        return dict(store.progress(), warnings=alerts)
    return dict(store.read(), warnings=alerts)


def note_call(root: Path, ctx: "Context", data: Data, success: bool) -> None:
    if data.get("id") != "ce.codex.bracket" or not _id(data.get("digest")):
        return
    key = digest(str(data["request_id"]).encode())
    review_store(root, ctx).update(
        [
            Fact(
                "Codex",
                "consultation",
                key,
                data["digest"],
                "completed" if success else "failed",
                "支架 CLI 咨询返回。建模和求解另行确认。"
                if success
                else "咨询未完成。检查插件测试、登录和输入范围。",
            )
        ],
        collect=False,
    )
