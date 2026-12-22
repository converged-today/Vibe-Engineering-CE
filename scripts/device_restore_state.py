"""在 VE-P1 ZIP 校验之后核对 V1 界面引用，生成只有一个系统的新工作台。"""

import base64
import math
import re
from collections import Counter
from collections.abc import Iterator
from copy import deepcopy
from hashlib import sha256
from typing import Any
from zipfile import ZipFile

from device_restore_cover import inspect_cover, replay_source
from device_restore_documents import check_attachment, inspect_documents
from device_restore_external import inspect_external
from device_restore_mesh import inspect_versions
from device_restore_parametric import Parametric
from device_restore_replay import step_replay_source
from vibe_engineering.workspace.portable import Invalid, checked_digest
from vibe_engineering.workspace.project_files import MAX_BODY_BYTES
from vibe_engineering.workspace.project_state import decode, encode_state

type Row = dict[str, Any]

# portable_state 已拒绝 jobs、会话、凭据、原浏览器索引和启用的插件。
# 这里也拒绝额外的执行入口、标记和工作台无法解析的外部引用。
_LOCAL = re.compile(
    r"^(?:cmd|args|argv|cwd|env|environment|exec|execution|execute|shell|script|"
    r"externalsubmissions|queue|queuedjobs|pendingjobs|job|jobs|jobid|processes|pluginconfig|trust|trusted|"
    r"auth|granted|authorized|tickets?|commands|privatekey|passwords|accesskey|"
    r"runonopen|onload|onopen|startup|schedule|trigger|agent|chat|chathistory|"
    r"auto(?:exec.*|run.*|launch|submit|dispatch|resume|solve|start.*)|"
    r".*(?:credential|secret|token|password|apikey|authorization|session|grant|"
    r"credentials|secrets|tokens|sessions|grants|command|commandline|permissions))$"
)
_PROTOTYPE = {
    "toString",
    "toLocaleString",
    "valueOf",
    "isPrototypeOf",
    "hasOwnProperty",
    "propertyIsEnumerable",
    "__defineGetter__",
    "__defineSetter__",
    "__lookupGetter__",
    "__lookupSetter__",
    "constructor",
    "prototype",
    "__proto__",
}
_REF = {"scDraft", "modelRef", "ref", "preview"}
_SYSTEM_KEYS = frozenset(
    [
        "nodes",
        "edges",
        "rev",
        "rib",
        "cadDirty",
        "assembly",
        "selected",
        "threshold",
        "runs",
        "cae",
        "templates",
        "lib",
        "enabled",
        "tabs",
        "active",
        "cadVersions",
        "nativeCover",
        "parametric",
        "externalMesh",
        "externalBinding",
        "snaps",
        "history",
        "mode",
        "fold",
        "jobsConfig",
        "log",
        "paused",
        "activeCase",
        "treeTab",
        "catalogV",
        "systemKey",
        "cadLedger",
        "ceData",
        "vt",
        "split",
        "graph",
        "flowSelected",
        "frozen",
        "activeLeft",
        "cleaned",
        "ops",
        "paneViews",
        "pluginsAgent",
        "showToolsSide",
        "treeWidth",
        "recoveredFrom",
    ]
)
_BAD = "工程引用无效，请检查对象、设计、工况、运行与快照。"

# mesh-actions.js 仅复制这些不可变字段，工况条件及版本选择可以独立改变。
_REUSED = {
    "mesh_id",
    "mesh",
    "topology",
    "strategy",
    "nodes",
    "elements",
    "solids",
    "element_type",
    "size_mm",
    "min_quality",
    "quality_metric",
    "source_unit",
    "gmsh_version",
    "settings",
    "worst_element",
    "volume_mm3",
    "mesh_volume_mm3",
}


def require(ok: object, message: str = _BAD) -> None:
    if not ok:
        raise Invalid(message)


def _index(rows: object) -> dict[str, Row]:
    if not isinstance(rows, list):
        raise Invalid(_BAD)
    result = {}
    for row in rows:
        key = row.get("id") if isinstance(row, dict) else None
        if (
            not isinstance(key, str)
            or not key.strip()
            or key in _PROTOTYPE
            or key in result
        ):
            raise Invalid(_BAD)
        result[key] = row
    return result


def _acyclic(links: dict[str, str]) -> None:
    done: set[str] = set()
    for origin in links:
        key = origin
        visited: set[str] = set()
        while key and key not in done:
            require(key in links and key not in visited)
            visited.add(key)
            key = links[key]
        done.update(visited)


def _content(data: bytes, role: str) -> None:
    if role.startswith("attachment:"):
        check_attachment(data, role.removeprefix("attachment:"))
        return
    if role == "preview":
        mime, _, payload = data.partition(b";base64,")
        signatures = {
            b"data:image/jpeg": b"\xff\xd8\xff",
            b"data:image/png": b"\x89PNG\r\n\x1a\n",
            b"data:image/webp": b"RIFF",
        }
        image = base64.b64decode(payload, validate=True)
        require(
            mime in signatures
            and image.startswith(signatures[mime])
            and (
                (mime == b"data:image/jpeg" and image.endswith(b"\xff\xd9"))
                or (mime == b"data:image/png" and image.endswith(b"IEND\xaeB\x60\x82"))
                or (mime == b"data:image/webp" and image[8:12] == b"WEBP")
            ),
            "预览不是有效的工作台图片。",
        )
        return
    doc = decode(data.removeprefix(b"\xef\xbb\xbf"))
    if not (
        isinstance(doc, dict)
        and re.fullmatch(r"solidcraft/\d+", doc.get("format", ""))
        and isinstance(doc.get("features"), list)
    ):
        raise Invalid("缺少 SolidCraft 原生文档。")
    # 原生文档也可能带外部文件、命令或会话。只验证数据，绝不加载引用。
    list(_references(doc, native=True))
    for feature in doc["features"]:
        require(isinstance(feature.get("type"), str))
        if feature["type"] == "import":
            step = feature.get("step", "").strip()
            require(
                step.startswith("ISO-10303-21;") and step.endswith("END-ISO-10303-21;"),
                "导入特征缺少随文档保存的 STEP。",
            )


def _references(
    value: object,
    depth: int = 0,
    *,
    native: bool = False,
    roles: dict[int, str] | None = None,
    report_refs: set[int] | None = None,
) -> Iterator[tuple[str, str]]:
    require(depth <= 60, "备份层级过深。")
    if isinstance(value, float):
        require(math.isfinite(value))
    elif isinstance(value, list):
        for item in value:
            yield from _references(
                item, depth + 1, native=native, roles=roles, report_refs=report_refs
            )
    elif isinstance(value, dict):
        if roles and id(value) in roles:
            yield checked_digest(value["blob_sha256"]), roles[id(value)]
            return
        for key, item in value.items():
            field = re.sub(r"[\W_]+", "", key.casefold())
            if _LOCAL.fullmatch(field) or key in _PROTOTYPE or field == "blobsha256":
                raise Invalid("存在本机上下文、执行入口或未知文件引用。")
            if isinstance(item, str):
                if (
                    not native
                    and key != "text"
                    and re.search(r"<\s*/?\s*[a-z][^>]*>", item, re.IGNORECASE)
                ):
                    raise Invalid("备份包含未经核验的标记。")
                if re.match(
                    r"^(?:[a-z]:[\\/]|\\\\|/|file:)", item.strip(), re.IGNORECASE
                ):
                    raise Invalid("存在绝对路径或外部文件引用。")
            if (
                native
                and field in {"link", "linked", "external", "href", "url", "path"}
                and item
            ):
                raise Invalid("存在外部链接的原生文档。")
            if not native and key in _REF and item is not None:
                # 固定报告和手工来源编号也叫 ref，只在已登记的位置接受纯文本。
                if key == "ref" and report_refs and id(value) in report_refs:
                    require(isinstance(item, str))
                    continue
                if (
                    key == "ref"
                    and isinstance(item, str)
                    and "kind" in value
                    and "x" in value
                ):
                    continue
                role = "preview" if key == "preview" else "document"
                require(isinstance(item, dict), "CAD 文件引用无效。")
                if item.keys() == {"text"}:
                    _content(item["text"].encode("utf-8"), role)
                else:
                    require(item.keys() == {"blob_sha256"}, "CAD 文件来源不明。")
                    yield checked_digest(item["blob_sha256"]), role
            else:
                yield from _references(
                    item, depth + 1, native=native, roles=roles, report_refs=report_refs
                )


def _designs(s: Row, nodes: dict[str, Row]) -> dict[str, tuple[str, str]]:
    parts = s.get("vt", {}).get("parts", {})
    require(parts.keys() == {k for k, n in nodes.items() if n["type"] == "part"})
    if parts:
        require(s["vt"]["schema"] == 1)
    designs: dict[str, tuple[str, str]] = {}
    ledger = s.get("cadLedger", {})
    require(ledger.keys() <= nodes.keys())
    for pid, part in parts.items():
        entries = part["entries"]
        live = nodes[pid]
        active = part["active"]
        require(live["rev"] == active and part["view"] in entries)
        require(not entries[part["adopted"]]["trial"])
        if pid == "block":
            require(part["adopted"] == s["assembly"] and s["rev"] == active)
        records: dict[str, Row] = {}
        for rev, item in entries.items():
            require(item["key"] == rev and rev not in _PROTOTYPE)
            require(
                not entries[item["base"]]["trial"] and isinstance(item["trial"], str)
            )
            for key, record in _index(item["records"]).items():
                require(key not in designs and record["rev"] == rev)
                records[key] = record
                designs[key] = pid, rev
            for name in ("states", "cache", "focus"):
                require(isinstance(item[name], dict))
                for analysis in item[name]:
                    require(
                        nodes[analysis]["type"] == "analysis"
                        and nodes[analysis].get("input") == pid
                    )
        _acyclic({k: r.get("source", "") for k, r in records.items()})
        for rev, item in entries.items():
            for key in ("source", "parent"):
                if item.get(key):
                    require(item[key] in records)
            cad = item["cad"]
            snap = cad["vtSnap"]
            if snap in records:
                record = records[snap]
                require(record["rev"] == rev)
                if record.get("ref"):
                    require(
                        (cad.get("scDraft") or cad.get("modelRef") or record["ref"])
                        == record["ref"]
                    )
            else:
                # T 可有尚未登记的工作草稿，它不能被当作历史设计。
                require(
                    item["trial"]
                    and (cad.get("scDirty") or (pid == "block" and s.get("cadDirty")))
                )
            if rev == active:
                require(live["vtSnap"] == snap)
                for key in ("scDraft", "modelRef"):
                    require(live.get(key) == cad.get(key))
            for analysis, cached in item["states"].items():
                _index(cached.get("cases", []))
                require(
                    cached["id"] == analysis
                    and cached["input"] == pid
                    and cached["rev"] == rev
                    and cached["vtSnap"] == snap
                )
        formal = s["cadVersions"] if pid == "block" else ledger[pid]
        require(
            {row["rev"] for row in formal}
            == {k for k, v in entries.items() if not v["trial"]}
        )
        for key, row in _index(formal).items():
            require(row == records[key])
    return designs


def _system(
    s: Row,
    totals: Counter[str],
    step_records: list[Row],
    roles: dict[int, str],
    parametric: Parametric,
    archive: ZipFile,
    report_refs: set[int],
) -> None:
    require(s.keys() <= _SYSTEM_KEYS, "存在未知工作台字段，请用同版 CE 导出。")
    nodes = _index(s["nodes"])
    parents = {}
    case_sources: dict[str, str] = {}
    cases = {}
    for key, n in nodes.items():
        require(
            isinstance(n["name"], str)
            and n["name"].strip()
            and n["type"] in {"assembly", "part", "analysis", "plugin", "req", "doc"}
        )
        parent = n.get("parent", "")
        require(
            (not parent and (key == "engine" or n.get("standalone")))
            or (key != "engine" and parent in nodes)
        )
        parents[key] = parent
        for field in ("input", "counterpart", "forAnalysis"):
            if n.get(field):
                require(n[field] in nodes)
        cases[key] = _index(n.get("cases", []))
        if "stepMesh" in n:
            require(n["type"] == "part")
            step_records.append(n["stepMesh"])
        if "meshCaseOf" in n:
            origin = n["meshCaseOf"]
            require(
                isinstance(origin, str)
                and origin in nodes
                and "stepMesh" in n
                and "stepMesh" in nodes[origin],
                "复用网格的来源零件不存在。",
            )
            case_sources[key] = origin
    _acyclic(parents)
    inspect_cover(s, roles)
    parametric.inspect(s)
    lineage = {key: case_sources.get(key, "") for key in nodes}
    provenance = {
        "nativeRevision",
        "parametricRevision",
        "coverReplay",
        "stepReplay",
        "stepEdit",
    }
    for key, n in nodes.items():
        require(len(n.keys() & provenance) <= 1, "同一零件不能同时登记多种来源。")
        if key in case_sources:
            origin_node = nodes[case_sources[key]]
            require(
                n.keys() & provenance == origin_node.keys() & provenance
                and all(n[k] == origin_node[k] for k in n.keys() & provenance),
                "复用工况的 CAD 来源与原件不一致。",
            )
        elif "coverReplay" in n:
            lineage[key] = replay_source(n, nodes)
        elif "stepReplay" in n or "stepEdit" in n:
            lineage[key] = step_replay_source(n, nodes, archive)
    _acyclic(lineage)
    for case, origin in case_sources.items():
        current = nodes[case]["stepMesh"]
        source = nodes[origin]["stepMesh"]
        # 可独立增补版本和改变选中项。网格号对应的 INP 与拓扑由 inspect_versions 统一核对。
        shared = {v["mesh_id"]: v for v in source["versions"] if "topology" in v}
        common = [v for v in current["versions"] if v["mesh_id"] in shared]
        require(
            current["source"] == source["source"]
            and common
            and all(
                v.get(k) == shared[v["mesh_id"]].get(k) for v in common for k in _REUSED
            ),
            "复用工况必须与来源零件保留同一 STEP 和至少一个共同网格版本。",
        )
    require(nodes["engine"]["type"] == "assembly" and s["selected"] in nodes)
    for edge in s["edges"]:
        require(edge["a"] in nodes and edge["b"] in nodes and edge["a"] != edge["b"])
    for key, case in s.get("activeCase", {}).items():
        require(case in cases[key])
    for name in ("cae", "lib", "fold", "activeCase", "ceData", "graph"):
        require(isinstance(s.get(name, {}), dict))
    for name in ("templates", "history", "log", "snaps", "frozen", "edges"):
        require(isinstance(s.get(name, []), list))
    for key in s.get("cae", {}):
        require(nodes[key]["type"] == "analysis")
    graph = s.get("graph", {})
    if "pos" in graph:
        require(isinstance(graph["pos"], dict) and isinstance(graph["pick"], list))
        for group in _index(graph["groups"]).values():
            require(
                isinstance(group["ids"], list) and set(group["ids"]) <= nodes.keys()
            )
        for point in graph["pos"].values():
            require(all(type(point[axis]) in (int, float) for axis in ("x", "y")))
    for name in ("docs", "req"):
        for key, item in s.get("lib", {}).get(name, {}).items():
            require(nodes[key]["type"] == ("doc" if name == "docs" else "req"))
            if name == "req":
                require(
                    item.get("kind") != "external",
                    "本工具只恢复自包含工程，请先处理外链资料。",
                )
            if item.get("parent"):
                require(item["parent"] in nodes)
            if name == "req":
                for metric in item["list"]:
                    for source in metric["sources"]:
                        if source.get("key"):
                            require(source["key"] in nodes)
                            if source.get("caseId"):
                                require(source["caseId"] in cases[source["key"]])
    inspect_documents(s.get("lib", {}).get("docs", {}), archive, roles, report_refs)
    designs = _designs(s, nodes)
    runs = _index(s["runs"] + s.get("frozen", []))
    _acyclic({k: r.get("sourceRun", "") for k, r in runs.items()})
    for r in runs.values():
        node = nodes[r["node"]]
        owner = node.get("input") or node["parent"]
        require(node["type"] == "analysis")
        if r.get("caseId") and cases[r["node"]]:
            require(r["caseId"] in cases[r["node"]])
        if r.get("vtSnap"):
            require(designs[r["vtSnap"]] == (owner, r["rev"]))
        origin = runs[r["sourceRun"]] if r.get("sourceRun") else r
        if r is not origin:
            require(
                origin["node"] == r["node"]
                and origin["vtSnap"] == r["sourceSnap"]
                and origin["input"] == r["input"]
                and origin["value"] == r["value"]
            )
        data = r.get("input", {})
        require(isinstance(data, dict))
        geometry = data.get("geometry", {})
        if "vtSnap" in geometry:
            require(geometry["vtSnap"] == origin.get("vtSnap"))
        if "revision" in geometry:
            require(geometry["revision"] == origin["rev"])
        if "pid" in geometry:
            require(
                geometry["pid"] == owner
                or (owner == "engine" and geometry["pid"] == "drive")
            )
        for key, expected in (
            ("analysisId", r["node"]),
            ("object", owner),
            ("caseId", r.get("caseId")),
            ("vtSnap", origin.get("vtSnap")),
            ("revision", origin["rev"]),
        ):
            if key in data:
                require(data[key] == expected)
        if r.get("applied"):
            blocks, parts = r["blocks"], s["ceData"]["appliedParts"]
            require(
                len(blocks) >= 2
                and len(blocks) % 2 == 0
                and all(type(i) is int and 0 <= i < len(parts) for i in blocks)
            )
    for key, node in nodes.items():
        if node.get("vtRun"):
            run = runs[node["vtRun"]]
            require(run["node"] == key and run.get("vtSnap") == node.get("vtSnap"))
        if node["type"] == "analysis" and node.get("vtSnap"):
            parent = nodes[node.get("input") or node["parent"]]
            require(node["vtSnap"] == parent["vtSnap"] and node["rev"] == parent["rev"])
    snapshots = _index(s.get("snaps", []))
    totals.update(
        nodes=len(nodes),
        designs=len(designs),
        runs=len(s["runs"]),
        frozen=len(s.get("frozen", [])),
        snapshots=len(snapshots),
    )
    for snapshot in snapshots.values():
        _system(
            snapshot["data"],
            totals,
            step_records,
            roles,
            parametric,
            archive,
            report_refs,
        )


def inspect_state(state: Row, archive: ZipFile) -> Row:
    """ZIP 目录、清单、CRC 和全部逐字节摘要必须已由 portable_zip 验证。"""
    totals: Counter[str] = Counter()
    step_records: list[Row] = []
    roles: dict[int, str] = {}
    report_refs: set[int] = set()
    _system(
        state,
        totals,
        step_records,
        roles,
        Parametric(archive, roles),
        archive,
        report_refs,
    )
    roles.update(inspect_versions(step_records, archive))
    inspect_external(state, archive, roles)
    counts = Counter(_references(state, roles=roles, report_refs=report_refs))
    files = {}
    for (digest, role), count in sorted(counts.items()):
        require(digest not in files, "同一文件被当作两种不同格式使用。")
        data = archive.read("blobs/" + digest)
        require(sha256(data).hexdigest() == digest)
        if role not in ("step", "mesh", "topology"):
            _content(data, role)
        files[digest] = {
            "role": role.split(":")[0],
            "bytes": len(data),
            "references": count,
        }
    require(files, "请选择含 CAD 文件或受管附件的单系统 ZIP。")
    return {
        "state_sha256": sha256(archive.read("state.json")).hexdigest(),
        "counts": dict(totals),
        "files": files,
    }


def _reset(s: Row) -> None:
    # 对齐 work.js 的 importState。快照也不能在日后恢复时重新带入本机配置。
    s.pop("recoveredFrom", None)
    s.update(
        mode="只读",
        paused=True,
        tabs=[{"k": "flow", "id": "", "key": "flow:"}],
        active="flow:",
        split=None,
        jobsConfig={"max": 1, "cpu": 1, "mem": 2, "notify": False, "tray": False},
    )
    for key in ("fold", "cae", "lib", "activeCase"):
        s.setdefault(key, {})
    for key in ("log", "templates", "history"):
        s.setdefault(key, [])
    for node in s["nodes"]:
        if node.get("status") in ("运行中", "已排队", "running", "queued"):
            node["status"] = "待复核"
    for snap in s.get("snaps", []):
        _reset(snap["data"])


def checkpoint(state: Row, project_hash: str, state_hash: str) -> bytes:
    copy = deepcopy(state)
    _reset(copy)
    copy.update(jobs=[], messages=[], convos=[], memory="", chatDraft="")
    copy["recoveredFrom"] = {"format": "VE-P1", "state_sha256": state_hash}
    copy.setdefault("snaps", [])
    project, system = "P-" + project_hash[:12], "restore" + project_hash[12:36]
    name = copy["nodes"][0]["name"] + " · 副本"
    copy["nodes"][0]["name"] = name
    body = encode_state(
        {
            "catalog": [[project, "离线恢复"]],
            "systems": [[system, project, name, system[-7:], "engine", 0]],
            "index": system,
            "states": {system: copy},
        }
    )
    require(
        len(body) + len(b'{"expected_revision":1,"state":}') <= MAX_BODY_BYTES,
        "独立工程超出工作台 1 MiB 保存限制。",
    )
    return body
