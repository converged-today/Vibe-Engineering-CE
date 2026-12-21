"""从备份原文复核设置。无本机归档依赖，不保存冻结输入、签发票据或派发作业。"""

import json
from importlib import import_module
from typing import TYPE_CHECKING, Any

from vibe_engineering.workspace.portable import Invalid

if TYPE_CHECKING:
    from vibe_engineering.solver import assembly, friction_input

type Record = dict[str, Any]
_PAIRED = frozenset({"spatial", "multifriction", "gap", "clamp"})
_CONNECTED = frozenset({"joint", "clamp"})
_APPLIED = _PAIRED | _CONNECTED | {"statics"}
MODES = _APPLIED | {"assembly", "friction", "contact"}


def _conditions(raw: Record, *, validate: bool = False) -> Record:
    # 原文不能携带任何复核状态。纯校验函数需要完整请求形状，仅临时副本补位。
    if not isinstance(raw, dict) or "confirmed" in raw:
        raise Invalid("不能从备份继承工况复核或确认状态。")
    return {**raw, "confirmed": validate}


def _static_materials(raw: Record, solids: int) -> None:
    # solids 已逐体核对拓扑。保留原始行序和曲线，不按下标补配、排序或回填材料。
    if "materials" not in raw:
        if solids != 1 or "temperature_c" in raw or "gravity" in raw:
            raise Invalid("旧版静力材料只能用于单实体且不能附带温度或重力。")
        return
    materials = raw["materials"]
    if "young_mpa" in raw or "poisson" in raw:
        raise Invalid("逐体材料不能混入旧版全局材料参数。")
    if (
        not isinstance(materials, list)
        or len(materials) != solids
        or {
            m["body"]
            for m in materials
            if isinstance(m, dict) and type(m.get("body")) is int
        }
        != set(range(1, solids + 1))
    ):
        raise Invalid("静力材料必须按当前拓扑的实体编号逐体指定，每体恰有一条。")


class Mechanics:
    """相同网格与拓扑的版本和快照共享几何复核，条件和选面分别检查。"""

    def __init__(self, mesh: bytes, topology: bytes, width_mm: float):
        self.mesh = mesh
        self.topology = topology
        self.width_mm = width_mm
        self._assemblies: dict[str, assembly.Candidate] = {}
        self._frictions: dict[str, friction_input.Candidate] = {}
        self._checked: set[str] = set()

    def _assembly(self, mesh_id: str, raw: Record) -> None:
        from vibe_engineering.solver import assembly

        data = _conditions(raw)
        if not isinstance(data["pairs"], list):
            raise Invalid("装配接触对列表无效。")
        data["pairs"] = [_conditions(pair) for pair in data["pairs"]]
        settings = assembly.Conditions.model_validate(data, strict=True)
        if mesh_id not in self._assemblies:
            self._assemblies[mesh_id] = assembly.inspect_mesh(
                mesh_id, self.mesh, self.topology
            )
        candidate = self._assemblies[mesh_id]
        pairs = {(p.master_face, p.slave_face) for p in settings.pairs}
        if (
            settings.mesh_id != mesh_id
            or settings.candidate_sha256 != candidate.candidate_sha256
            or settings.support_face != candidate.support_face
            or settings.load_face != candidate.load_face
            or len(pairs) != len(settings.pairs)
            or pairs != {(p.master_face, p.slave_face) for p in candidate.pairs}
        ):
            raise Invalid("装配接触对、支承或加载面与当前网格候选不符。")

    def _friction(self, mesh_id: str, raw: Record) -> None:
        from vibe_engineering.solver import friction_input

        settings = friction_input.Conditions.model_validate(
            _conditions(raw), strict=True
        )
        if mesh_id not in self._frictions:
            self._frictions[mesh_id] = friction_input.inspect_mesh(
                mesh_id, self.mesh, self.topology
            )
        candidate = self._frictions[mesh_id]
        if (
            settings.mesh_id != mesh_id
            or settings.candidate_sha256 != candidate.candidate_sha256
            or settings.support_face != candidate.support_face
            or settings.load_face != candidate.load_face
            or settings.master_face != candidate.master_face
            or settings.slave_face != candidate.slave_face
        ):
            raise Invalid("摩擦接触对、支承或加载面与当前网格候选不符。")
        h = candidate.height_mm
        stiffness = settings.young_mpa / h
        if not (
            settings.friction
            and settings.use_friction
            and 0.01 * stiffness <= settings.t_penalty_n_mm3 <= 100 * stiffness
            and 1e-6 * h <= settings.compression_mm <= 0.001 * h
            and 0.01 * settings.compression_mm
            <= abs(settings.tangential_mm)
            <= 0.001 * min(self.width_mm, h)
        ):
            raise Invalid("摩擦开关、切向罚系数、压紧量或切向位移无效。")

    def _connectors(self, version: Record, mode: str) -> None:
        from vibe_engineering.solver.connector import ConnectorSet, validate_mesh

        mesh_id = version["mesh_id"]
        connectors = version["connectors"]
        if mode == "statics" and any(c.get("enabled") is True for c in connectors):
            raise Invalid("静力工况不能同时启用连接器。")
        contact = version[mode] if mode and mode not in {"joint", "statics"} else None
        pairs = contact.get("pairs", [contact]) if contact else []
        support = list(version.get("support", {}).get("ids", []))
        if contact:
            support.append(contact["support_face"])
        if mode == "statics":
            support.extend(version["statics"]["support_faces"])
        raw = {
            "mesh_id": mesh_id,
            "connectors": connectors,
            "support_ids": support,
            "contact_ids": sorted(
                {i for pair in pairs for i in (pair["master_face"], pair["slave_face"])}
            ),
        }
        # 同一快照的支承或接触有变化时也要重查面复用冲突。
        key = json.dumps(raw, sort_keys=True, allow_nan=False)
        if key not in self._checked:
            settings = ConnectorSet.model_validate(raw, strict=True)
            validate_mesh(mesh_id, self.mesh, self.topology, settings)
            self._checked.add(key)

    def _applied(self, mode: str, version: Record) -> None:
        """仅调用白名单模块的只读校验接口，不调用求解或持久化接口。"""
        mesh_id = version["mesh_id"]
        raw = version[mode]
        if not isinstance(raw, dict) or raw.get("mesh_id") != mesh_id:
            raise Invalid("应用的工况与网格版本不符。")
        if mode in {"joint", "statics"} and version.get("support", {}).get("ids"):
            raise Invalid("本工况不能叠加模态固定支承。")
        if mode == "statics":
            _static_materials(raw, version["solids"])
        if mode in _CONNECTED:
            if "connectors" in raw:
                raise Invalid("连接器工况只能引用本版连接器。")
            connectors = version.get("connectors")
            if not isinstance(connectors, list) or not any(
                c.get("enabled") is True for c in connectors
            ):
                raise Invalid("连接器工况缺少本版已启用的连接器。")
            raw = {**raw, "connectors": connectors}
        key = json.dumps([mode, raw], sort_keys=True, allow_nan=False)
        if key in self._checked:
            return
        data = _conditions(raw, validate=True)
        if mode in _PAIRED:
            if not isinstance(data["pairs"], list) or not data["pairs"]:
                raise Invalid("接触工况必须包含本版的全部接触对。")
            data["pairs"] = [_conditions(pair, validate=True) for pair in data["pairs"]]
        # mode 仅来自 check 中 MODES 与 _APPLIED 的白名单交集，按需载入对应模块。
        adapter = import_module("vibe_engineering.solver." + mode)
        adapter.validate_settings(
            mesh_id,
            self.mesh,
            self.topology,
            adapter.Conditions.model_validate(data, strict=True),
        )
        self._checked.add(key)

    def check(self, version: Record) -> None:
        modes = version.keys() & MODES
        if len(modes) > 1:
            raise Invalid("同一版本不能同时应用多种工况。")
        mode = next(iter(modes), "")
        try:
            if mode == "assembly":
                self._assembly(version["mesh_id"], version["assembly"])
            if mode == "friction":
                self._friction(version["mesh_id"], version["friction"])
            if "connectors" in version:
                self._connectors(version, mode)
            if mode in _APPLIED:
                self._applied(mode, version)
        except Invalid:
            raise
        except ImportError as exc:
            raise Invalid("缺少对应版本的离线工况或连接器核验模块。") from exc
        except (
            OSError,
            ValueError,
            KeyError,
            TypeError,
            ArithmeticError,
            IndexError,
            AttributeError,
        ) as exc:
            # 不回显未经信任的输入值或异常里的本机路径。
            raise Invalid("工况或连接器设置与当前网格不符，无法迁移。") from exc
