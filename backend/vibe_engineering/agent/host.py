"""第 07 章。插件安装、工程启用、单次外发与动作授权分别核验。"""

import json
import re
import secrets
import sqlite3
import threading
import time
from contextlib import suppress
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from typing import Any

from ..application.session import MissingReceipt, SessionCommand, SessionService
from ..workspace.project import MissingCheckpoint, ProjectStore
from ..workspace.project_files import entry
from . import codex, script_reviews
from .actions import apply_setting, propose, valid_frequency
from .coverage import inspect_coverage
from .journal import Journal, Memory
from .registry import PluginRegistry
from .runtime import Runtime

Data = dict[str, Any]
Plugin = tuple[str, str, str]


def fingerprint(value: object) -> str:
    return sha256(
        json.dumps(value, sort_keys=True, allow_nan=False).encode()
    ).hexdigest()


@dataclass(frozen=True)
class Context:
    scope: str
    project: str
    system: str
    revision: int
    state: Data

    @property
    def key(self) -> str:
        return fingerprint([self.scope, self.system])

    @classmethod
    def load(
        cls, sessions: SessionService, project: str, catalog: str, system: str
    ) -> "Context":
        snap = sessions.snapshot()
        state = snap.state
        if (
            snap.project_id != project
            or not isinstance(state, dict)
            or system not in state["states"]
            or not any(row[:2] == [system, catalog] for row in state["systems"])
        ):
            raise ValueError("工程或系统已切换，请重新打开。")
        return cls(
            fingerprint([project, catalog]), project, system, snap.revision, state
        )

    def command_id(self, request: str) -> str:
        return "agent-" + fingerprint([self.key, request])

    def target(self, node_id: str, case_id: str) -> Data:
        current = self.state["states"][self.system]
        node: Data | None = next(
            (n for n in current["nodes"] if n["id"] == node_id), None
        )
        if node is None:
            raise ValueError("请重新选择工程对象。")
        cases = node.get("cases") or []
        selected = current.get("activeCase", {}).get(node_id) or (
            cases[0]["id"] if cases else "default"
        )
        if (
            selected != case_id
            or (cases and sum(c.get("id") == case_id for c in cases) != 1)
            or (not cases and case_id != "default")
        ):
            raise ValueError("工况已切换，请重新确认。")
        return node


def _mapping(current: Data, node: Data, case_id: str) -> dict[str, str]:
    """只读已保存的选区提示和内容地址，不推断任何候选已与原面匹配。"""
    cases = node.get("cases") or []
    case: Data = next((c for c in cases if c["id"] == case_id), {})
    owner = case if cases and case is not cases[0] else node
    source_id = node.get("input") or node.get("parent")
    source: Data = next(
        (
            n
            for n in current["nodes"]
            if n["id"] == source_id and node.get("type") == "analysis"
        ),
        {},
    )
    result: dict[str, str] = {}
    for role, item in (("当前工况", case), ("选中对象", node), ("几何来源", source)):
        issue = item.get("mappingIssue")
        if issue or item.get("status") == "待复核":
            result.update(mapping="映射有歧义，需人工复核", mapping_source=role)
            # 自由文本可能是路径、私有标记或提示指令。只附明确登记的孔位号。
            if isinstance(issue, str) and re.fullmatch(r"H[0-9]{2,4}", issue):
                result["mapping_position"] = issue
            break
    step = node.get("stepMesh") or source.get("stepMesh") or {}
    versions = step.get("versions", [])
    index = step.get("selected")
    version = (
        versions[index] if type(index) is int and 0 <= index < len(versions) else {}
    )
    mesh_id = version.get("mesh_id")
    if isinstance(mesh_id, str) and re.fullmatch("[0-9a-f]{64}", mesh_id):
        result["step_mesh_id"] = mesh_id
    for key, ref in (
        ("step_digest", step.get("source")),
        ("step_mesh_digest", version.get("mesh")),
        ("topology_digest", version.get("topology")),
        ("external_mesh_digest", (owner.get("externalMesh") or {}).get("source")),
    ):
        if ref:
            value = ref.get("blob_sha256")
            if not isinstance(value, str) or not re.fullmatch("[0-9a-f]{64}", value):
                raise ValueError("网格引用摘要无效。")
            result[key] = value
    return result


@dataclass(frozen=True)
class Plan:
    plugin: Plugin
    key: str
    node: str
    case: str
    preview: Data
    expires: float
    message: str


def _verified(
    sessions: SessionService, system: str, revision: int, stored: Data
) -> bool:
    # 旧回执没有 field，固定为模态阶数。以实际写入前后的两个保存点回读，
    # 不再执行授权动作，也不让活动摘要或后续版本充当成功依据。
    if revision < 2 or not re.fullmatch(
        r"[a-zA-Z0-9_.:-]{1,128}", stored["message_id"]
    ):
        return False
    field = stored.get("field", "modes")
    node, case, value = stored["node_id"], stored["case_id"], stored["after"]

    def read(point: int) -> Data:
        state = sessions.snapshot(point).state
        if not isinstance(state, dict):
            raise TypeError
        return propose(
            {**state, "index": system}, system, node, case, value, field=field
        )

    before = read(revision - 1)
    after = read(revision)
    expected = {
        **before,
        "revision": revision,
        "node_id": node,
        "case_id": case,
        "message_id": stored["message_id"],
    }
    # 旧助手只写入预览版本。按原样返回旧回执，不能猜测并补写字段。
    if "applied_version" in stored:
        expected["applied_version"] = after["version"]
    return (
        fingerprint(stored) == fingerprint(expected)
        and before["before"] != value == after["before"]
        and after["version"] == before["version"] + 1
        and after["mesh"] == before["mesh"]
    )


def lookup_receipt(
    root: Path,
    workspace: Path,
    project: str,
    catalog: str,
    system: str,
    request_id: str,
) -> Data:
    """查询不构造 Host。进程重启或插件停用后仍可核对已写入的原回执。"""
    # 普通会话查询允许 SQLite 自动恢复回滚日志。此处不主动恢复任何库。
    database = ProjectStore(workspace).files.database
    for suffix in ("-journal", "-wal", "-shm"):
        if entry(database.with_name(database.name + suffix)):
            raise OSError("工程数据库正在变更或尚待恢复。")
    sessions = SessionService(workspace)
    ctx = Context.load(sessions, project, catalog, system)
    response: Data = {
        "project_id": project,
        "catalog": catalog,
        "system": system,
        "request_id": request_id,
        "status": "unknown",
        "receipt": None,
    }
    try:
        reserved, result = Journal.lookup(root, ctx.key, request_id)
        try:
            saved = sessions.receipt(ctx.command_id(request_id), project)
        except MissingReceipt:
            if not reserved:
                response["status"] = "not_found"
            return response
        if (
            result
            and saved.method == "PATCH"
            and _verified(sessions, system, saved.revision, result)
        ):
            response.update(status="applied", receipt=result)
    except (
        OSError,
        sqlite3.Error,
        ValueError,
        MissingCheckpoint,
        KeyError,
        TypeError,
        AttributeError,
        IndexError,
        RecursionError,
    ):
        # 已占号但没有可核实的完整回执，一律留待用户核对，不重发。
        pass
    return response


class Host:
    def __init__(
        self, root: Path, workspace: Path, commands: dict[str, list[str]] | None
    ) -> None:
        root.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.registry = PluginRegistry(root)
        try:
            self.runtime = Runtime(commands or {})
            self.configured = commands is not None
        except ValueError:
            self.runtime = Runtime({})
            self.configured = False
        self.codex = codex.Builtin(
            self.registry, workspace, self.configured, codex.ID in (commands or {})
        )
        self.journal = Journal(root)
        self.review_root = root
        self.sessions = SessionService(workspace)
        self.lock = threading.RLock()
        self.tested: set[Plugin] = set()
        self.probing: dict[Plugin, object] = {}
        self.plans: dict[str, Plan] = {}
        self.grants: dict[str, Plan] = {}
        self.pending: dict[str, Plugin] = {}

    def context(self, project: str, catalog: str, system: str) -> Context:
        return Context.load(self.sessions, project, catalog, system)

    def _list(self, scope: str) -> Data:
        plugins = self.registry.list(scope)
        defaults = self.journal.defaults(scope)
        for item in plugins:
            ref = (item["id"], item["digest"])
            item["default"] = item["enabled"] and ref in defaults
            item["tested"] = (scope, *ref) in self.tested
            if ref == (codex.ID, self.codex.digest) and self.codex.state == "available":
                item["builtin_codex"] = True
        return {"plugins": plugins, "activity": self.journal.recent(scope)}

    def _runtime(self, plugin: Plugin) -> Runtime:
        if plugin[1:] == (codex.ID, self.codex.digest):
            self.codex.verify()
            return self.codex.runtime
        return self.runtime

    def _codex_view(self, ctx: Context) -> Data:
        tool = self.codex
        rows = self._list(ctx.scope)["plugins"]
        versions = [row for row in rows if row["id"] == codex.ID]
        current: Data = next((r for r in versions if r["digest"] == tool.digest), {})
        state, message = tool.state, tool.message
        if any(r["digest"] != tool.digest for r in versions):
            # 已手动安装的 CLI 可能与内置清单使用不同的包摘要。展示项目实际连接状态，
            # 保持 configured，避免自动连接流程接管该安装或沿用其他版本的授权。
            state = "configured"
            selected = [r for r in versions if r["default"]]
            if len(selected) == 1 or len(versions) == 1:
                current = (selected or versions)[0]
                message = "已保留 Codex CLI 的手动配置。请在插件与集成中管理连接。"
            else:
                message = "已安装多个 Codex CLI 版本，请在插件与集成中核对默认连接。"
        elif any(
            r["default"] and r["manifest"]["kind"] == "cli" and r["id"] != codex.ID
            for r in rows
        ):
            state, message = (
                "configured",
                "当前项目已有其他默认 CLI，请在插件中管理默认连接。",
            )
        flags = {k: bool(current.get(k)) for k in ("tested", "enabled", "default")}
        result: Data = {
            "id": codex.ID,
            "digest": current.get("digest", tool.digest),
            **flags,
            "state": state,
            "message": message,
        }
        if state == "available":
            result["fingerprint"] = fingerprint(
                [
                    tool.salt,
                    ctx.key,
                    tool.digest,
                    bool(current),
                    flags,
                    self.journal.connection_revision(ctx.scope),
                ]
            )
        return result

    def _codex_status(self, ctx: Context) -> Data:
        with self.lock:
            status = self._codex_view(ctx)
        if status["state"] != "available":
            return status
        try:
            self.codex.verify()
            result = self.codex.runtime.probe(self.codex.manifest)
            self.codex.verify()
            with self.lock:
                if self._codex_view(ctx) != status:
                    raise ValueError
            if result["logged_in"]:
                return status
            status.update(
                state="signed-out", message="请先在本机完成 Codex 登录，再重新检测。"
            )
        except (OSError, ValueError):
            status.update(
                state="error",
                message="Codex 检测失败，请核对本机安装和登录状态后重试。",
            )
        status.pop("fingerprint", None)
        return status

    def _connect_codex(self, ctx: Context, data: Data) -> Data:
        tool = self.codex
        plugin = (ctx.scope, codex.ID, tool.digest)
        ref = {"id": codex.ID, "digest": tool.digest}

        def check() -> None:
            status = self._codex_view(ctx)
            if (
                data.get("confirmed") is not True
                or status["state"] != "available"
                or data["fingerprint"] != status["fingerprint"]
            ):
                raise ValueError("Codex 连接、默认工具或工程已变化，请重新检测并确认。")

        with self.lock:
            check()
            marker = object()
            self.probing[plugin] = marker
        try:
            # Verify the fixed, packaged descriptor before publishing any installation.
            self._probe(plugin, tool.manifest)
            with self.lock:
                latest = self.sessions.snapshot()
                if (
                    self.probing.get(plugin) is not marker
                    or latest.project_id != ctx.project
                    or latest.revision != ctx.revision
                ):
                    raise ValueError("工程、连接或测试已变化，本次确认已失效。")
                check()
                tool.verify()
                self.registry.install(tool.source, tool.digest)
                self.tested.add(plugin)
                self._manage(ctx.scope, "enable", ref)
                self._manage(ctx.scope, "default", ref, preserve_default=True)
                return self._list(ctx.scope)
        finally:
            with self.lock:
                if self.probing.get(plugin) is marker:
                    del self.probing[plugin]

    def _invalidate(self, plugin: Plugin) -> None:
        self.tested.discard(plugin)
        self.probing.pop(plugin, None)
        for store in (self.plans, self.grants):
            for token, plan in list(store.items()):
                if plan.plugin == plugin:
                    del store[token]
        for request, ref in list(self.pending.items()):
            if ref == plugin:
                del self.pending[request]
                self.runtime.cancel(request) or self.codex.runtime.cancel(request)
        self.journal.select(*plugin)

    def _method(self, plugin: Plugin, manifest: Data) -> str:
        return self.registry.read_file(
            plugin[1], plugin[2], manifest.get("entry", "SKILL.md")
        ).decode("utf-8")

    def _probe(self, plugin: Plugin, manifest: Data) -> Data:
        kind = manifest["kind"]
        # The only network client is a locally configured, read-only Codex CLI.
        # Never run code from the uploaded plugin or accept its command line.
        codex = (
            kind == "cli"
            and manifest["id"] == plugin[1] == "ce.codex.bracket"
            and manifest["version"] == "1.0.0"
            and manifest["capabilities"] == ["ask"]
            and manifest["permissions"] == ["read.selectedInputs"]
            and not any(
                manifest.get(key) for key in ("entry", "tools", "inputs", "outputs")
            )
        )
        if manifest["id"] == "ce.codex.bracket" and not (codex and manifest["network"]):
            raise ValueError("Codex 支架咨询必须声明联网和只读权限。")
        if (manifest["network"] and not codex) or set(manifest["permissions"]) - {
            "read.selectedInputs",
            "write.ownOutput",
        }:
            raise ValueError("当前适配器不提供网络或额外权限。")
        if kind == "skill":
            if (
                manifest["capabilities"] != ["read.method"]
                or manifest["permissions"]
                or not self._method(plugin, manifest).strip()
            ):
                raise ValueError("方法说明为空或申请了额外权限。")
        elif kind == "engineering":
            ports = {
                p["name"]: p["type"]
                for p in manifest["inputs"]
                if p.get("required") is True
            }
            if (
                len(manifest["inputs"]) != 3
                or ports
                != {
                    "expected": "cad.namedRegions",
                    "mesh": "cae.meshRevision",
                    "constraints": "cae.boundarySet",
                }
                or manifest["outputs"]
                != [
                    {"name": "coverage", "type": "engineering.checkResult", "unit": "1"}
                ]
                or manifest["capabilities"] != ["inspect.supportCoverage"]
                or "read.selectedInputs" not in manifest["permissions"]
            ):
                raise ValueError("仅支持已声明的安装孔只读检查。")
        else:
            if set(manifest["permissions"]) != {"read.selectedInputs"}:
                raise ValueError("请核对 CLI 或 MCP 的只读权限。")
            if not self.configured:
                raise ValueError("本机 commands.json 无效，请核对配置并重启服务。")
            result = self._runtime(plugin).probe(manifest)
            if not result.get("logged_in"):
                raise ValueError("请先在本机完成工具登录。")
            return result
        return {
            "version": manifest["version"],
            "capabilities": manifest["capabilities"],
            "logged_in": True,
        }

    def _manage(
        self, scope: str, op: str, data: Data, *, preserve_default: bool = False
    ) -> Data:
        plugin = (scope, data["id"], data["digest"])
        _, name, digest = plugin
        if op == "probe":
            with self.lock:
                item = next(
                    (
                        p
                        for p in self.registry.list(scope)
                        if (p["id"], p["digest"]) == (name, digest)
                    ),
                    None,
                )
                if not item:
                    raise ValueError("未找到此版本。")
                check = object()
                self.probing[plugin] = check
            try:
                result = self._probe(plugin, item["manifest"])
                with self.lock:
                    if self.probing.get(plugin) is not check:
                        raise ValueError("插件已停用、卸载或重新测试，本次结果已失效。")
                    self.tested.add(plugin)
                return result
            finally:
                with self.lock:
                    if self.probing.get(plugin) is check:
                        del self.probing[plugin]
        with self.lock:
            if op == "enable":
                if plugin not in self.tested:
                    raise ValueError("请先在当前工程测试此版本。")
                old = [
                    i["digest"]
                    for i in self.registry.list(scope)
                    if i["id"] == name and i["enabled"] and i["digest"] != digest
                ]
                result = self.registry.enable(*plugin)
                for previous in old:
                    self._invalidate((scope, name, previous))
                return result
            if op == "uninstall":
                if any(ref[1:] == plugin[1:] for ref in self.pending.values()):
                    raise ValueError("仍有调用使用该版本。")
                result = self.registry.uninstall(name, digest)
                self.tested = {p for p in self.tested if p[1:] != plugin[1:]}
                for candidate in list(self.probing):
                    if candidate[1:] == plugin[1:]:
                        del self.probing[candidate]
                return result
            manifest = self.registry.require(*plugin)
            if op == "disable":
                result = self.registry.disable(scope, name)
                self._invalidate(plugin)
                return result
            if op == "default":
                self.journal.select(
                    *plugin, manifest["kind"], preserve=preserve_default
                )
                return {"id": name, "digest": digest}
        raise ValueError("不支持此操作。")

    def _ask(
        self, ctx: Context, plugin: Plugin, manifest: Data, data: Data, request: str
    ) -> Data:
        if manifest["kind"] != "cli":
            raise ValueError("请选择 CLI。")
        node_id, case_id = data["node_id"], data["case_id"]
        node = ctx.target(node_id, case_id)
        summary: Data = {}
        for field in ("rev", "type", "kind"):
            value = node.get(field, "")
            if not isinstance(value, str) or len(value) > 100:
                raise ValueError("选定对象的类型或修订无效。")
            summary[field] = value
        current = ctx.state["states"][ctx.system]
        summary.update(_mapping(current, node, case_id))
        cfg = {}
        if node.get("type") == "analysis":
            key = current.get("cae", {}).get(node_id, {}).get("key")
            cfg = current.get("ceData", {}).get("configs", {}).get(key, {})
            if cfg.get("mesh"):
                # 同名重划不能沿用旧证据。只有唯一的已登记记录才能给出网格记录摘要。
                meshes = [
                    m
                    for m in current["ceData"].get("meshes", [])
                    if m.get("id") == cfg["mesh"]
                ]
                if len(meshes) == 1:
                    summary["mesh_digest"] = fingerprint(meshes[0])
        if node.get("kind") in ("模态分析", "谐响应分析"):
            control: Data = next(
                (row for row in cfg.get("nodes", []) if row.get("uid") == "control"), {}
            )
            values = control.get("v", {})
            if node["kind"] == "模态分析" and type(values.get("modes")) is int:
                summary["modes"] = str(values["modes"])
            if (
                node["kind"] == "谐响应分析"
                and not control.get("disabled")
                and values.get("scope") == "单频"
                and valid_frequency(values.get("frequency"))
            ):
                try:
                    # 当前工况未挂载时，不能向 CLI 发送另一工况缓存的单频值。
                    propose(
                        ctx.state,
                        ctx.system,
                        node_id,
                        case_id,
                        values["frequency"],
                        field="frequency_hz",
                    )
                except ValueError:
                    pass
                else:
                    summary["frequency_hz"] = values["frequency"]
        summary["evidence"] = fingerprint([node, case_id, cfg, summary])
        payload = {
            "question": data["question"],
            "node_id": node_id,
            "case_id": case_id,
            "context": summary,
        }
        answer = self._runtime(plugin).ask(manifest, payload, request)
        reference = {
            **summary,
            "node_id": node_id,
            "case_id": case_id,
            "system_id": ctx.system,
            "revision": ctx.revision,
        }
        result: Data = {"text": answer["text"], "reference": reference}
        suggestion = answer.get("proposal")
        if "mapping" in summary:
            result["text"] += "\n待人工复核。助手不能确认映射或发起计算。"
            return result
        if suggestion:
            if (suggestion["node_id"], suggestion["case_id"]) != (node_id, case_id):
                raise ValueError("助手建议超出当前对象或工况。")
            try:
                field = "frequency_hz" if "frequency_hz" in suggestion else "modes"
                preview = propose(
                    ctx.state,
                    ctx.system,
                    node_id,
                    case_id,
                    suggestion[field],
                    field=field,
                )
                if preview["before"] == preview["after"]:
                    raise ValueError("设置未发生变化。")
            except ValueError as err:
                result["text"] += "\n未生成操作建议。" + str(err)
                return result
            token = secrets.token_urlsafe()
            with self.lock:
                if self.pending.get(request) != plugin:
                    raise ValueError("已取消本次咨询。")
                self._expire_plans()
                self.plans[token] = Plan(
                    plugin,
                    ctx.key,
                    node_id,
                    case_id,
                    preview,
                    time.monotonic() + 300,
                    data["request_id"],
                )
            result["proposal"] = {
                **preview,
                "token": token,
                "node_id": node_id,
                "case_id": case_id,
            }
        return result

    def _invoke(self, plugin: Plugin, manifest: Data, data: Data, request: str) -> Data:
        tool, args = data["tool"], data["arguments"]
        if tool not in manifest["capabilities"]:
            raise ValueError("未声明此操作。")
        kind = manifest["kind"]
        if kind == "skill" and tool == "read.method" and not args:
            return {"text": self._method(plugin, manifest)}
        if kind == "mcp":
            return self.runtime.call(manifest, tool, args, request)
        if kind == "engineering" and tool == "inspect.supportCoverage":
            return {
                **inspect_coverage(args),
                "plugin_id": plugin[1],
                "plugin_digest": plugin[2],
                "plugin_version": manifest["version"],
            }
        raise ValueError("此操作不在插件授权范围。")

    def _call(self, ctx: Context, op: str, data: Data) -> Data:
        plugin = (ctx.scope, data["id"], data["digest"])
        request = fingerprint([ctx.key, data["request_id"]])
        with self.lock:
            manifest = self.registry.require(*plugin)
            if plugin not in self.tested:
                raise ValueError("请在当前服务重新测试该插件。")
            fresh, _ = self.journal.reserve(
                ctx.key, data["request_id"], fingerprint([op, data])
            )
            if not fresh:
                raise ValueError("该调用已登记，请核对最近活动，不会重复执行。")
            self.pending[request] = plugin
        try:
            result = (
                self._ask(ctx, plugin, manifest, data, request)
                if op == "ask"
                else self._invoke(plugin, manifest, data, request)
            )
            with self.lock:
                if self.pending.get(request) != plugin:
                    raise ValueError("调用已取消或插件已停用。")
                self.registry.require(*plugin)
            return result
        except Exception:
            if op == "ask":
                with suppress(OSError, ValueError, sqlite3.Error):
                    script_reviews.note_call(self.review_root, ctx, data, False)
            raise
        finally:
            with self.lock:
                self.pending.pop(request, None)

    def _expire_plans(self) -> None:
        for store in (self.plans, self.grants):
            for key, item in list(store.items()):
                if item.expires <= time.monotonic():
                    del store[key]

    def _action(self, ctx: Context, op: str, data: Data) -> Data:
        # 模型不能创设权限。计划和授权仅在本进程生效，写入回执由工程事务持久化。
        self._expire_plans()
        if op == "apply":
            request = data["request_id"]
            fresh, old = self.journal.reserve(ctx.key, request, fingerprint([op, data]))
            command_id = ctx.command_id(request)
            if not fresh:
                try:
                    receipt = self.sessions.receipt(command_id, ctx.project)
                except MissingReceipt as exc:
                    raise ValueError("没有成功回执，请核对工程后重新授权。") from exc
                if old and old["revision"] == receipt.revision:
                    return old
                return {"revision": receipt.revision, "recovered": True}
        suggestion = op in ("grant", "reject")
        store = self.plans if suggestion else self.grants
        key = data["token" if suggestion else "grant"]
        plan = store.get(key)
        if not plan or plan.key != ctx.key:
            raise ValueError("授权已失效或与当前系统不匹配。")
        del store[key]
        if op == "reject":
            return {"rejected": True}
        if op == "revoke":
            return {"revoked": True}
        self.registry.require(*plan.plugin)
        node = ctx.target(plan.node, plan.case)
        if "mapping" in _mapping(ctx.state["states"][ctx.system], node, plan.case):
            raise ValueError("选区映射待人工复核，旧建议已失效。")
        preview = plan.preview
        args = (ctx.state, ctx.system, plan.node, plan.case, preview["after"])
        field = preview.get("field", "modes")
        if op == "grant":
            if propose(*args, field=field)["evidence"] != preview["evidence"]:
                raise ValueError("建议所依据的输入已变更。")
            grant = secrets.token_urlsafe()
            self.grants[grant] = plan
            return {"grant": grant}
        updated = apply_setting(*args, preview["evidence"], field=field)
        patch = {
            "expected_revision": ctx.revision,
            "states": {ctx.system: updated["states"][ctx.system]},
        }
        command = SessionCommand.parse(
            "PATCH", bytearray(json.dumps(patch, ensure_ascii=False), "utf-8")
        )
        revision, _ = self.sessions.execute(command, command_id, ctx.project)
        result = {
            **preview,
            "revision": revision,
            "applied_version": preview["version"] + 1,
            "message_id": plan.message,
            "node_id": plan.node,
            "case_id": plan.case,
        }
        self.journal.finish(ctx.key, request, result)
        return result

    def run(self, ctx: Context, op: str, data: Data) -> Data:
        scope = ctx.scope
        if op in {
            "rsi",
            "rsi_tick",
            "rsi_review",
            "rsi_import",
            "rsi_history",
            "rsi_export",
            "rsi_settings",
        }:
            return script_reviews.handle(self.review_root, ctx, op, data)
        if op == "list":
            with self.lock:
                return self._list(scope)
        if op == "codex-status":
            return self._codex_status(ctx)
        if op == "preview":
            return self.registry.preview(data["source"])
        if op == "memories":
            return {"items": self.journal.memories(scope, False)}
        result: Data
        name = data.get("id", "")
        detail = data.get("request_id", "")
        try:
            if op == "codex-connect":
                name = codex.ID
                result = self._connect_codex(ctx, data)
            elif op == "recall":
                result = {"items": self.journal.memories(scope, True)}
            elif op == "remember":
                result = self.journal.remember(scope, Memory.model_validate(data))
                name = result["id"]
                detail = "已确认" if result["active"] else "已停用"
            elif op == "install":
                with self.lock:
                    result = self.registry.install(data["source"], data["digest"])
                    name = result["id"]
            elif op in ("grant", "reject", "revoke", "apply"):
                with self.lock:
                    result = self._action(ctx, op, data)
                    if op == "apply" and "before" in result:
                        unit = result.get("unit", "阶")
                        detail = f"{detail} · {result['node_id']} / {result['case_id']} · {result['before']} → {result['after']} {unit} · 保存点 {result['revision']}"
            elif op in ("invoke", "ask"):
                result = self._call(ctx, op, data)
            elif op == "cancel":
                with self.lock:
                    key = fingerprint([ctx.key, data["request_id"]])
                    if not self.pending.pop(key, None):
                        raise ValueError("没有可取消的调用。")
                    result = {
                        "cancelled": self.runtime.cancel(key)
                        or self.codex.runtime.cancel(key)
                    }
            else:
                result = self._manage(scope, op, data)
        except Exception:
            self.journal.record(scope, name, op, "失败", detail)
            raise
        self.journal.record(scope, name, op, "成功", detail)
        if op == "ask":
            with suppress(OSError, ValueError, sqlite3.Error):
                returned = not str(result.get("text", "")).startswith(
                    ("Codex 未返回有效结果", "Codex 咨询超时", "Codex 答复不符合")
                )
                script_reviews.note_call(self.review_root, ctx, data, returned)
        return result
