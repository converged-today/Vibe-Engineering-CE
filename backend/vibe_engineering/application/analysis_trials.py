"""把 SI 验证模型绑定到当前项目工况。合成结果不能进入求解队列及采信路径。"""

from pathlib import Path
from typing import Any

from vibe_engineering.solver import trial_models as models
from vibe_engineering.workspace.analysis_trials import TrialStore
from vibe_engineering.workspace.project import ProjectStore
from vibe_engineering.workspace.project_state import decode

type Data = dict[str, Any]
IDENTITY = {
    "freeze_id",
    "input_sha256",
    "ticket_id",
    "request_id",
    "run_id",
    "output_sha256",
}
_KEYS = {
    "project_id",
    "system_id",
    "object_id",
    "analysis_id",
    "analysis",
    "case_id",
    "revision",
    "snapshot_id",
}


class Changed(ValueError):
    """工作台或冻结记录已变化。"""


def _check_geometry(edges: list[Data], part: Data, scope: Data) -> None:
    # 新建分析的默认几何边只记来源。经 Flow 改绑的端口还必须与原契约相符。
    if len(edges) != 1 or edges[0]["a"] != part["id"]:
        raise Changed("独立模拟须有唯一的几何来源，不能带入外部场。")
    edge = edges[0]
    if (
        edge.get("sourceRev", scope["revision"]) != scope["revision"]
        or edge.get("sourceVersion", 0) != (part.get("inputVersion") or 0)
        or edge.get("targetCaseId", "default") != scope["case_id"]
        or edge.get("sourceCaseId") is not None
    ):
        raise Changed("几何版本或目标工况已变化。")
    if edge.keys() & {"input", "output", "dataType", "port", "unit", "sourceSnap"}:
        contract = {
            "output": "geometry",
            "input": "geometry",
            "dataType": "geometry",
            "unit": "mm",
            "port": "参与几何",
            "sourceRev": scope["revision"],
            "sourceVersion": part.get("inputVersion") or 0,
            "sourceSnap": part.get("vtSnap"),
        }
        if (part.get("unit") or "mm") != "mm" or any(
            edge.get(k) != v for k, v in contract.items()
        ):
            raise Changed("请复核几何端口、单位与来源。")


def _binding(state: Data, scope: Data, readonly: bool) -> str:
    system = scope["system_id"]
    row = next((row for row in state["systems"] if row[0] == system), None)
    if not row or len(row) < 7 or row[6] != "user" or state["index"] != system:
        raise Changed("请先打开原自建系统。")
    s = state["states"][system]
    nodes = {n["id"]: n for n in s["nodes"]}
    n, part = nodes.get(scope["analysis_id"]), nodes.get(scope["object_id"])
    if (
        not n
        or not part
        or part["type"] not in ("assembly", "part")
        or n["type"] != "analysis"
        or n.get("input") != part["id"]
        or n.get("kind") != models.NAMES[scope["analysis"]]
        or s.get("systemKey")
        or s.get("recoveredFrom")
        or any(item.get("standalone") or item.get("counterpart") for item in (n, part))
    ):
        raise Changed("系统、分析类型或来源对象不符。")
    cases = n.get("cases") or [{"id": "default"}]
    case = cases[0]
    if (
        case.get("id") != scope["case_id"]
        or sum(item.get("id") == scope["case_id"] for item in cases) != 1
        or s.get("activeCase", {}).get(n["id"], case["id"]) != case["id"]
        or (n.get("rev") or "") != scope["revision"]
        or (n.get("vtSnap") or "") != scope["snapshot_id"]
    ):
        raise Changed("当前分析版本或工况已切换。")
    tab: Data = next(
        (t for t in s.get("tabs", []) if t.get("key") == s.get("active")), {}
    )
    if not readonly and (
        tab.get("k") != "cae"
        or tab.get("id") != n["id"]
        or tab.get("vtLook")
        or case.get("rev", scope["revision"]) != scope["revision"]
        or any(
            k in obj for obj in (n, case) for k in ("externalMesh", "externalBinding")
        )
        or case.get("externalCase")
        or (part.get("rev") or "") != scope["revision"]
        or (part.get("vtSnap") or "") != scope["snapshot_id"]
        or any(
            obj.get(k)
            for obj in (tab, part, n, case)
            for k in ("readOnly", "historic", "flowMissing", "mappingIssue")
        )
    ):
        raise Changed("请回到当前可编辑分析，复核设计版本和输入。")
    edges = [
        e for e in s.get("edges", []) if e.get("kind") == "data" and e["b"] == n["id"]
    ]
    if not readonly:
        _check_geometry(edges, part, scope)
    key = n.get("vtCaeKey") or s.get("cae", {}).get(n["id"], {}).get("key")
    version = s.get("ceData", {}).get("configs", {}).get(key, {}).get("version")
    return models.digest(
        [
            row[1],
            part.get("rev"),
            part.get("vtSnap"),
            part.get("inputVersion"),
            part.get("unit"),
            n.get("inputVersion"),
            n.get("solver"),
            n.get("strategyId"),
            case.get("version"),
            case.get("rev"),
            case.get("externalCase"),
            [
                bool(obj.get(field))
                for obj in (part, n, case)
                for field in ("historic", "flowMissing", "mappingIssue", "readOnly")
            ],
            [
                field in obj
                for obj in (n, case)
                for field in ("externalMesh", "externalBinding")
            ],
            case.get("inputVersion"),
            case.get("solver"),
            case.get("strategyId"),
            key,
            version,
            edges,
        ]
    )


class AnalysisTrials:
    def __init__(self, workspace: Path) -> None:
        self.project = ProjectStore(workspace)
        self.store = TrialStore(workspace)

    def execute(self, op: str, project_id: str, body: Data) -> Data:
        scope = body["scope"]
        if (
            not isinstance(scope, dict)
            or scope.keys() != _KEYS
            or any(not isinstance(v, str) or len(v) > 256 for v in scope.values())
            or scope["analysis"] not in models.NAMES
            or type(body["revision"]) is not int
        ):
            raise ValueError("请检查工况标识和保存点。")
        revision, raw, project, _ = self.project.snapshot()
        if (
            not raw
            or project != project_id
            or project_id != scope["project_id"]
            or revision != body["revision"]
        ):
            raise Changed("工程或保存点已变化，请在当前工作区重开分析。")
        state = decode(raw)
        if not isinstance(state, dict):
            raise Changed("工程快照不可用。")
        try:
            fingerprint = _binding(state, scope, op in ("history", "extract"))
        except (KeyError, TypeError, IndexError, AttributeError) as error:
            raise Changed("保存点缺少有效的工况信息。") from error
        if op in ("preflight", "freeze"):
            if not isinstance(body["params"], dict):
                raise ValueError("请核对模拟参数。")
            prepared = models.prepare(scope, body["params"], fingerprint)
            if op == "preflight":
                return prepared
            if prepared["input_sha256"] != body["input_sha256"]:
                raise Changed("参数或来源已变更，请重新预检查。")
            return self.store.freeze(**prepared)
        if op == "submit":
            if body["confirmed"] is not True:
                raise ValueError("请先核对本工况的冻结输入并确认模拟。")
            frozen = self.store.get(body["freeze_id"])
            if (
                frozen["scope"] != scope
                or frozen["input_sha256"] != body["input_sha256"]
                or frozen["params"]["binding_sha256"] != fingerprint
            ):
                raise Changed("冻结输入与当前工况不一致，请重新预检查。")
            record = self.store.submit(
                frozen["freeze_id"],
                frozen["input_sha256"],
                body["request_id"],
                models.simulate,
            )
            return {k: record[k] for k in IDENTITY | {"scope"}}
        if op == "history":
            return {"tickets": self.store.list_tickets(scope, include_history=True)}
        if op != "extract":
            raise ValueError("未知操作。")
        record = self.store.read(body["ticket_id"])
        if any(record[k] != body[k] for k in IDENTITY) or any(
            record["scope"][k] != scope[k] for k in _KEYS - {"revision", "snapshot_id"}
        ):
            raise Changed("原始票据、运行、工况或输入输出摘要不符。")
        prior = (
            scope != record["scope"]
            or fingerprint != record["params"]["binding_sha256"]
        )
        return {**record, "prior": prior, **models.extract(record)}
