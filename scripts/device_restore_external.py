"""对归档和实算批次复用同一外部网格与手动绑定核验。"""

import re
from typing import Any
from zipfile import ZipFile

from vibe_engineering.solver.external_mesh import _SCALE, _check, _read, check_owner
from vibe_engineering.workspace.portable import Invalid, checked_digest

type Row = dict[str, Any]


def inspect_external(state: Row, archive: ZipFile, roles: dict[int, str]) -> None:
    pending: dict[tuple[str, str], list[Row]] = {}
    systems = [state]
    while systems:
        current = systems.pop()
        systems.extend(snapshot["data"] for snapshot in current.get("snaps", []))
        inputs = {
            node["id"]
            for node in current["nodes"]
            if node["type"] in {"assembly", "part"}
        }
        nodes = {node["id"]: node for node in current["nodes"]}
        sources = [(current, current), *((node, node) for node in nodes.values())]
        for part in current.get("vt", {}).get("parts", {}).values():
            for entry in part["entries"].values():
                for key, cached in entry["states"].items():
                    sources.append((nodes[key], cached))
        # V/T 缓存独立保存每个方案的输入，但分析类别仍由原节点确定。
        for node, record in sources.copy():
            if "externalCaseSchema" in record:
                schema = record["externalCaseSchema"]
                _check(
                    node.get("type") == "analysis"
                    and type(schema) is int
                    and schema == 1
                )
            for index, case in enumerate(record.get("cases", [])):
                if any(
                    k in case
                    for k in ("externalCase", "externalMesh", "externalBinding")
                ):
                    _check(
                        index > 0
                        and node.get("type") == "analysis"
                        and case.get("externalCase") is True
                        and not case.get("historic")
                        and not case.get("value")
                    )
                    sources.append((node, case))
        for node, owner in sources:
            if "externalMesh" not in owner:
                _check("externalBinding" not in owner)
                continue
            if node is not current and node["type"] == "analysis":
                _check(
                    node.get("input") in inputs and node["input"] == node.get("parent")
                )
                kind = {"静力分析": "static", "模态分析": "frequency"}.get(
                    node.get("kind", "")
                )
                _check(kind is not None)
                if "externalBinding" in owner:
                    binding = owner["externalBinding"]
                    _check(
                        isinstance(binding, dict) and binding.get("analysis") == kind
                    )
            else:
                _check(node is current or node["type"] == "part")
            item = owner["externalMesh"]
            _check(isinstance(item, dict))
            name, ref, unit = item.get("name"), item.get("source"), item.get("unit")
            _check(
                isinstance(name, str)
                and re.fullmatch(r"[^/\\:\x00-\x1f]*\.(?:inp|txt)", name, re.IGNORECASE)
            )
            _check(isinstance(unit, str) and unit in _SCALE)
            _check(isinstance(ref, dict) and ref.keys() == {"blob_sha256"})
            digest = checked_digest(ref["blob_sha256"])
            # 同一份 INP 可被单独复查，其只读摘要仍不得成为 STEP 版本或求解输入。
            roles[id(ref)] = "mesh"
            pending.setdefault((digest, unit), []).append(owner)
    for (digest, unit), owners in pending.items():
        try:
            entry = archive.getinfo("blobs/" + digest)
            _check(0 < entry.file_size <= 2 * 1024 * 1024)
            prepared = _read(archive.read(entry), _SCALE[unit])
        except (UnicodeDecodeError, KeyError) as exc:
            raise Invalid("外部网格文件缺失或编码错误。") from exc
        for owner in owners:
            check_owner(owner, digest, unit, prepared)
