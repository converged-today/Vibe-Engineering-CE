"""公开端盖的提案状态机。写操作跨进程互斥，读者随时可看上一次完整快照。"""

import json
import logging
import re
import sqlite3
from collections.abc import Iterator
from contextlib import closing, contextmanager
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path
from secrets import token_hex
from tempfile import TemporaryDirectory
from typing import Any

from vibe_engineering.cad import release, trace
from vibe_engineering.cad.bridge import Bridge
from vibe_engineering.cad.solver import Solver, SolverFailure
from vibe_engineering.core.errors import Refused

type Record = dict[str, Any]

_ACTIVE = {"editing", "preparing", "running"}
_STEPS = {
    "edit": ("base", {"rib_mm"}),
    "discard": ("draft", {"draft_id"}),
    "publish": ("draft", {"draft_id"}),
    "adopt": ("published", {"release_id"}),
    "prepare": ("adopted", {"release_id", "supports"}),
    "confirm": ("prepared", {"sha256", "reviewer", "checklist"}),
    "run": ("confirmed", {"sha256"}),
    "retry": ("failed", set()),
}
_HOLES = [f"H0{i}" for i in range(1, 9)]
_CHECKS = ["units", "materials", "loads", "constraints", "mesh_quality", "conversion"]
_LOG = logging.getLogger(__name__)


def _require(test: object, reason: str) -> None:
    if not test:
        raise ValueError(reason)


def _digest(path: Path) -> str:
    _require(path.resolve(strict=True) == path, "不接受文件重定向")
    return sha256(path.read_bytes()).hexdigest()


def _event(data: Record, phase: str, message: str) -> None:
    data.update(phase=phase, version=data["version"] + 1)
    data["events"].append(
        {"action": phase, "time": datetime.now(UTC).isoformat(), "message": message}
    )


def _write(folder: Path, data: Record) -> None:
    temp = folder / ("state-" + token_hex(8) + ".tmp")
    with temp.open("x", encoding="utf-8") as stream:
        json.dump(data, stream, ensure_ascii=False, allow_nan=False, indent=2)
    temp.replace(folder / "state.json")


def _review(folder: Path, state: Record) -> Path:
    key = state["attempt"]
    _require(isinstance(key, str) and re.fullmatch("[a-f0-9]{16}", key), "复核目录无效")
    root = folder / "jobs" / str(key) / "review"
    _require(_digest(root / "review.json") == state["review"]["sha256"], "复核包已变化")
    return root


def _evidence(folder: Path, s: Record) -> Record:
    design = s["release"] or s["draft"]
    if design:
        release.native_dir(folder, design)
    if s["phase"] not in ("prepared", "confirmed", "completed"):
        return {}
    proof = trace.verify(_review(folder, s), s)
    bundle = {
        "trace": {
            **proof,
            "proposal_id": s["id"],
            "version": s["version"],
            "release_id": design["id"],
            "draft_id": design["draft_id"],
            "material_revision": design["material_revision"],
            "native_sha256": design["native_sha256"],
            "step_sha256": design["step_sha256"],
            "review_sha256": s["review"]["sha256"],
            "attempt": s["attempt"],
        }
    }
    provenance = folder / "jobs" / s["attempt"] / "provenance.json"
    if s["phase"] == "completed" and provenance.exists():
        _require(
            provenance.resolve(strict=True) == provenance
            and json.loads(provenance.read_bytes()) == bundle["trace"],
            "运行来源清单与设计或本次证据不符",
        )
    return bundle


def _check(state: Record, action: str, args: Record) -> None:
    _require(action in _STEPS, "操作不存在")
    phase, fields = _STEPS[action]
    _require(
        set(args) == fields and state["phase"] == phase,
        "当前阶段不支持该操作或参数不完整",
    )
    if "draft_id" in fields:
        _require(args["draft_id"] == state["draft"]["id"], "草稿已变化")
    if "release_id" in fields:
        _require(args["release_id"] == state["release"]["id"], "发布件已变化")
    if "sha256" in fields:
        _require(args["sha256"] == state["review"]["sha256"], "复核摘要已变化")
    if action == "edit":
        _require(
            type(args["rib_mm"]) is int and args["rib_mm"] == 5,
            "本次公开样例仅支持筋宽 4 → 5 mm",
        )
    if action == "prepare":
        _require(args["supports"] == _HOLES, "请逐孔复查 H01–H08")
    if action == "confirm":
        name, items = args["reviewer"], args["checklist"]
        _require(
            isinstance(name, str)
            and name.isprintable()
            and 0 < len(name.strip()) <= 80,
            "请输入复核人",
        )
        _require(
            isinstance(items, list)
            and len(items) == len(_CHECKS)
            and all(k in items for k in _CHECKS),
            "请逐项确认六项清单",
        )


class Iterations:
    def __init__(self, workspace: Path, base: Path, baseline: Record) -> None:
        base = base.resolve(strict=True)
        self.root = workspace.resolve() / "proposals"
        self.bridge = Bridge(base)
        self.tools = base
        self.solver = Solver(base)
        self.source = base / "outputs/Vibe-Engineering-CE/M0-20261219-Rztnykz9i/native"
        self.base = {
            key: baseline[key]
            for key in (
                "revision",
                "run_id",
                "design_mass_kg",
                "volume_mm3",
                "frequencies_hz",
                "review_sha256",
            )
        }
        self.base.update(baseline["native_pair"]["R04"])
        _require(
            self.base["revision"] == "R04"
            and self.base["run_id"] == "Rztnykz9i"
            and self.base["step_sha256"] == baseline["source_sha256"]["R04.step"],
            "需要公开端盖 R04 基线",
        )
        self._baseline()
        _require(
            self.root.is_relative_to(base)
            and self.root.resolve() == self.root
            and not any(
                self.root.is_relative_to(base / p)
                for p in (
                    "Vibe-CAE/workspace",
                    "Vibe-Engineering-CE/workspace",
                    "Vibe-Engineering-CE/frontend/dist",
                )
            )
            and not any(
                re.match(r"M0-\d{8}-R", part, re.IGNORECASE) for part in self.root.parts
            ),
            "请使用独立的本机提案工作区",
        )
        self.root.mkdir(parents=True, exist_ok=True)
        if not self._ids():
            with self._writer():
                if not self._ids():
                    self._new()

    def _baseline(self) -> None:
        for name, key in (
            ("R04.native.json", "native_sha256"),
            ("R04.step", "step_sha256"),
        ):
            _require(
                _digest(self.source / name) == self.base[key],
                "R04 原生件或 STEP 与归档不符",
            )

    @contextmanager
    def _writer(self) -> Iterator[None]:
        # SQLite 的保留锁在进程退出时自动释放。长任务期间仍原子发布只读状态。
        with closing(sqlite3.connect(self.root / "writer.sqlite3", timeout=0)) as lock:
            try:
                lock.execute("BEGIN IMMEDIATE")
            except sqlite3.OperationalError as exc:
                if exc.sqlite_errorcode == sqlite3.SQLITE_BUSY:
                    raise Refused(
                        "BUSY", "已有操作进行中，请稍后刷新。", "等待本次操作完成。"
                    ) from exc
                raise
            yield

    def _ids(self) -> list[str]:
        return sorted(
            (
                p.name
                for p in self.root.iterdir()
                if re.fullmatch("P[0-9]{4,8}", p.name) and (p / "state.json").is_file()
            ),
            key=lambda name: int(name[1:]),
            reverse=True,
        )

    def _folder(self, key: str) -> Path:
        _require(re.fullmatch("P[0-9]{4,8}", key), "提案编号无效")
        folder = self.root / key
        _require(folder.resolve() == folder, "提案目录已重定向")
        return folder

    def _new(self) -> Record:
        ids = self._ids()
        i = int(ids[0][1:]) + 1 if ids else 1
        while self._folder(f"P{i:04d}").exists():
            i += 1
        folder = self._folder(f"P{i:04d}")
        folder.mkdir()
        state: Record = {
            "id": folder.name,
            "version": 0,
            "base": self.base,
            "draft": None,
            "release": None,
            "adopted": False,
            "review": None,
            "attempt": None,
            "reviewer": None,
            "result": None,
            "error": None,
            "events": [],
        }
        _event(state, "base", "从主线 R04 建立提案，引用八孔固定分析。")
        _write(folder, state)
        return state

    def _read(self, folder: Path) -> Record:
        file = folder / "state.json"
        _require(file.is_file() and file.resolve() == file, "未找到提案")
        state = json.loads(file.read_bytes())
        _require(
            isinstance(state, dict)
            and state["id"] == folder.name
            and state["base"] == self.base,
            "提案基线不符",
        )
        if not isinstance(state, dict) or not isinstance(state.get("events"), list):
            raise TypeError("无效的提案快照")
        _require(
            state["version"] == len(state["events"]) > 0
            and state["events"][-1]["action"] == state["phase"]
            and (state["phase"] == "completed") == bool(state["result"])
            and not (state["release"] and state["draft"])
            and (not state["adopted"] or state["release"]),
            "提案快照与操作记录不一致",
        )
        return state

    def _view(self, state: Record) -> Record:
        data = {**state, "proposals": self._ids()}
        try:
            data.update(_evidence(self._folder(state["id"]), state))
        except (ValueError, TypeError, OSError, KeyError) as exc:
            _LOG.warning("提案 %s 证据待核验 %s", state["id"], exc)
            data.update(
                result=None,
                unverified=True,
                error="无法核实当前设计、冻结输入或运行证据。已停用本次结果与提交，请核对原文件。",
            )
        return data

    def read(self, key: str | None = None) -> Record:
        folder = self._folder(key if key is not None else self._ids()[0])
        state = self._read(folder)
        if state["phase"] in _ACTIVE:
            try:
                with self._writer():
                    state = self._read(folder)
                    if state["phase"] in _ACTIVE:
                        self._fail(
                            folder,
                            state,
                            "上次进程已中断，请检查保留的记录。不会自动提交作业。",
                        )
            except Refused as exc:
                if exc.code != "BUSY":
                    raise
        return self._view(state)

    def _fail(self, folder: Path, state: Record, reason: str) -> None:
        state["error"] = reason
        _event(state, "failed", reason)
        _write(folder, state)

    def apply(self, action: str, key: str, version: int, args: Record) -> Record:
        with self._writer():
            folder = self._folder(key)
            state = self._read(folder)
            _require(state["version"] == version, "此页内容已过期，请刷新提案")
            if (self.root.parent / "validation.json").exists():
                from vibe_engineering.flow.validation import _read as read_validation

                book = read_validation(self.root.parent)
                _require(
                    book["head"] == "R04",
                    "演练主线已推进。请核对合入记录，原 R04 工作空间已只读。",
                )
            if action == "new":
                _require(not args and state["phase"] not in _ACTIVE, "请先完成当前操作")
                return self._view(self._new())
            _check(state, action, args)
            self._baseline()
            try:
                self._advance(folder, state, action, args)
            except (OSError, ValueError, KeyError, TypeError, RuntimeError) as exc:
                _LOG.exception("提案 %s 操作 %s 未完成", key, action)
                reason = (
                    str(exc)
                    if isinstance(exc, (Refused, SolverFailure))
                    else {
                        "prepare": "网格或预检未完成，请核查发布几何、依赖与本机日志。",
                        "confirm": "复核回执未通过校验，请核查输入记录。",
                        "run": "本次运行或回读未完成。请先核对作业记录，系统不会自动重提。",
                        "edit": "SolidCraft 改型或回读未完成，请核查本机环境与基线。",
                    }.get(action, "无法验证该提案的设计记录，请检查本机文件。")
                )
                if state["phase"] in _ACTIVE or action in ("confirm", "run"):
                    state["failure_stage"] = (
                        exc.stage if isinstance(exc, SolverFailure) else action
                    )
                    self._fail(folder, state, reason)
                    return self._view(state)
                raise ValueError(reason) from exc
            _write(folder, state)
            return self._view(state)

    def _advance(self, folder: Path, s: Record, action: str, args: Record) -> None:
        expected = self.base["native_sha256"]
        if action == "edit":
            _event(s, "editing", "正在用 SolidCraft 重建并独立回读 STEP。")
            _write(folder, s)
            raw = folder / ("edit-" + token_hex(8))
            self.bridge.edit(self.source / "R04.native.json", raw, args["rib_mm"])
            _require(
                _digest(raw / "R04.step") == self.base["step_sha256"], "基线几何不符"
            )
            s["draft"] = release.stage(folder, raw, expected)
            _event(s, "draft", "加强筋 4 → 5 mm，已保存草稿。")
        elif action == "discard":
            s["draft"] = None
            _event(s, "base", "已放弃草稿，恢复 R04。")
        elif action == "publish":
            s["release"] = release.publish(folder, args["draft_id"], expected)
            s["draft"] = None
            _event(s, "published", "设计 R05 已发布，八孔固定仍引用 R04。")
        elif action == "adopt":
            release.native_dir(folder, s["release"])
            s.update(adopted=True)
            _event(s, "adopted", "八孔固定已采用 R05，请复查 H01–H08。")
        elif action == "prepare":
            s["attempt"] = token_hex(8)
            _event(s, "preparing", "已复查 H01–H08，正在重新划网和预检。")
            _write(folder, s)
            native = release.native_dir(folder, s["release"])
            out = folder / "jobs" / s["attempt"]
            _require(out.resolve() == out, "作业路径已变化")
            out.mkdir(parents=True)
            review = self.solver.prepare(native, out)
            _require(
                review["step_sha256"] == s["release"]["step_sha256"]
                and review["revision"] == "R05",
                "预检几何不符",
            )
            release.native_dir(folder, s["release"])
            s["review"] = review
            _event(s, "prepared", "预检完成，等待逐项复核。")
        elif action == "confirm":
            _evidence(folder, s)
            name = args["reviewer"].strip()
            self.solver.confirm(
                _review(folder, s), args["sha256"], name, args["checklist"]
            )
            s["reviewer"] = name
            _event(s, "confirmed", "已记录复核清单，等待单独提交。")
        elif action == "run":
            _evidence(folder, s)
            _event(s, "running", "正在提交本机 CalculiX，并回读六阶结果。")
            _write(folder, s)
            result = self.solver.run(_review(folder, s), args["sha256"])
            _require(
                result["revision"] == "R05"
                and all(result[k] == s["review"][k] for k in ("nodes", "elements"))
                and result["run_id"] != self.base["run_id"],
                "本次结果归属不符",
            )
            completed = {**s, "events": list(s["events"]), "result": result}
            _event(completed, "completed", f"六阶回读完成，运行 {result['run_id']}。")
            proof = _evidence(folder, completed)
            target = folder / "jobs" / s["attempt"] / "provenance.json"
            with target.open("x", encoding="utf-8") as stream:
                json.dump(
                    proof["trace"],
                    stream,
                    ensure_ascii=False,
                    indent=2,
                    allow_nan=False,
                )
            s.update(completed)
        elif action == "retry":
            s.update(
                error=None,
                failure_stage=None,
                review=None,
                reviewer=None,
                result=None,
                attempt=None,
            )
            _event(
                s,
                "adopted" if s["adopted"] else "base",
                "已恢复编辑入口，原操作记录保留。",
            )

    def matching(self, key: str, version: int) -> Record:
        from vibe_engineering.cad.matching import compare

        s = self.read(key)
        _require(
            not s.get("unverified")
            and s["version"] == version
            and s["phase"] == "completed"
            and s["adopted"],
            "该提案尚无本次运行",
        )
        folder = self._folder(key)
        release.native_dir(folder, s["release"])
        report = compare(
            self.tools, _review(folder, s), s["review"]["sha256"], s["result"]["run_id"]
        )
        for rev, expected, design in (
            ("r04", self.base, self.base),
            ("r05", s["result"], s["release"]),
        ):
            run = report[rev]
            _require(
                run["run_id"] == expected["run_id"]
                and run["frequencies_hz"] == expected["frequencies_hz"]
                and run["source_sha256"][rev.upper() + ".step"]
                == design["step_sha256"],
                "提案与对比输入不一致",
            )
        return {**report, "proposal_id": key, "version": version}

    def model(self, kind: str, key: str, version: int) -> Record:
        _require(kind in ("cad", "cae"), "页面类型无效")
        folder = self._folder(key)
        snapshot = self._read(folder)
        _require(snapshot["version"] == version, "提案已更新")
        s = self._view(snapshot)
        _require(
            version == s["version"] and not s.get("unverified"),
            "提案已更新或资料待核验",
        )
        design = (
            (s["release"] or s["draft"])
            if kind == "cad"
            else (s["release"] if s["adopted"] else None)
        )
        native = release.native_dir(folder, design) if design else self.source
        if (
            kind == "cae"
            and design
            and s["review"]
            and s["phase"] in ("prepared", "confirmed", "completed")
        ):
            review = _review(folder, s)
            sha = s["review"]["sha256"]
            if s["result"]:
                run = s["result"]
                model = self.solver.result(review, sha, run["run_id"])
                _require(
                    model["run"] == run["run_id"]
                    and [float(f["dat_hz"]) for f in model["fields"]]
                    == run["frequencies_hz"],
                    "结果与本次运行不符",
                )
            else:
                model = self.solver.preview(review, sha)
            _require(
                model["revision"] == "R05"
                and model["hashes"]["R05.step"] == design["step_sha256"]
                and model["hashes"]["review.json"] == sha,
                "网格与发布件不符",
            )
            return model
        record = design or self.base
        rev = record["revision"]
        with TemporaryDirectory(dir=folder) as temp:
            target = Path(temp) / "surface.json"
            self.bridge.surface(
                native / f"{rev}.step", record["step_sha256"], rev, target
            )
            data = json.loads(target.read_bytes())
            if not isinstance(data, dict):
                raise TypeError("无效的表面")
            return data
