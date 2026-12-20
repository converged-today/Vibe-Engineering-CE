"""本机公开样件的验证空间。提案、批准快照和演练主线在同一次替换中发布。"""

import getpass
import json
import logging
import os
import re
from datetime import UTC, datetime
from pathlib import Path
from secrets import token_hex
from typing import Any

from vibe_engineering.cad.four import HOLES, FourSolver
from vibe_engineering.cad.iteration import Iterations, _require, _review
from vibe_engineering.cad.solver import SolverFailure
from vibe_engineering.core.errors import Refused
from vibe_engineering.flow.decision import _hash, decide, evaluate

type Record = dict[str, Any]
_LOG = logging.getLogger(__name__)
_ACTIVE = {"preparing", "running", "confirming"}


def _activity(version: int, action: str) -> Record:
    # 操作来源只取自本机进程。复核人和本机账户不等同，自动化不冒用操作系统账户。
    replay = os.environ.get("VE_CE_UI_REPLAY") == "1"
    row: Record = {
        "actor": "Playwright" if replay else getpass.getuser(),
        "source": "automation" if replay else "local_account",
        "before": version,
        "after": version + 1,
    }
    if action in ("accept", "return_metric"):
        row.update(metric="first_frequency", unit="Hz")
    return row


def check_activity(events: list[Record]) -> None:
    """保留未附操作来源的老记录。校验新记录的版本、来源及内容摘要。"""
    last = -1
    for i, event in enumerate(events, 1):
        _require(
            type(event["seq"]) is int
            and event["seq"] == i
            and datetime.fromisoformat(event["time"]).tzinfo is not None,
            "评审事件序号或时间不符",
        )
        if "activity" not in event and "receipt" not in event:
            _require(last < 0, "新评审记录缺失操作来源")
            continue
        activity = event.get("activity", {})
        _require(
            isinstance(activity, dict)
            and isinstance(activity.get("actor"), str)
            and activity["actor"].strip()
            and activity["actor"].isprintable()
            and activity.get("source") in ("local_account", "automation")
            and (
                activity["source"] != "automation" or activity["actor"] == "Playwright"
            )
            and type(activity.get("before")) is int
            and activity["before"] >= max(0, last)
            and type(activity.get("after")) is int
            and activity["after"] == activity["before"] + 1,
            "评审操作来源或版本不符",
        )
        if event["action"] in ("accept", "return_metric"):
            _require(
                activity.get("metric") == "first_frequency"
                and activity.get("unit") == "Hz",
                "采信指标或单位不符",
            )
        _require(
            event.get("receipt")
            == _hash({k: v for k, v in event.items() if k != "receipt"}),
            "评审操作记录摘要不符",
        )
        last = activity["after"]


def _empty() -> Record:
    return {
        "phase": "idle",
        "review": None,
        "reviewer": None,
        "result": None,
        "error": None,
        "attempt": None,
    }


def _read(root: Path) -> Record:
    file = root / "validation.json"
    _require(file.resolve() == file, "验证空间重定向")
    if not file.exists():
        return {
            "schema": 1,
            "serial": 0,
            "head": "R04",
            "mainline": None,
            "entries": {},
        }
    book: Record = json.loads(file.read_bytes())
    _require(
        isinstance(book, dict) and book["schema"] == 1 and type(book["serial"]) is int,
        "验证记录格式不符",
    )
    main = book["mainline"]
    for row in book["entries"].values():
        check_activity(row["events"])
    merged = [
        (key, i)
        for key, row in book["entries"].items()
        for i, event in enumerate(row["events"])
        if event["action"] == "merge"
    ]
    if main is None:
        _require(book["head"] == "R04" and not merged, "主线与合入历史不一致")
    else:
        entry = book["entries"][main["proposal_id"]]
        _require(
            merged == [(main["proposal_id"], len(entry["events"]) - 1)],
            "主线必须绑定唯一的合入记录",
        )
        event = entry["events"][-1]
        _require(
            event["action"] == "merge"
            and event["sources"]["proposal_id"] == main["proposal_id"]
            and book["head"] == event["sources"]["release_id"]
            and main == _snapshot(event)
            and evaluate(entry["events"], event["sources"], book["head"])
            == event["decision"],
            "主线与批准对象不符",
        )
    return book


def _snapshot(event: Record) -> Record:
    return {
        "proposal_id": event["sources"]["proposal_id"],
        "merged_at": event["time"],
        "sources": event["sources"],
        "decision": event["decision"],
        "scope": "本机公开样件演练",
    }


def _source(s: Record) -> Record | None:
    if s["phase"] != "completed":
        return None
    item, trace, review = s["result"], s["trace"], s["review"]
    _require(
        item["run_id"] == trace["run_id"] and len(item["frequencies_hz"]) == 6,
        "运行与证据不符",
    )
    return {
        "run_id": item["run_id"],
        "review_sha256": review["sha256"],
        "inp_sha256": review["inp_sha256"],
        "hz": item["frequencies_hz"][0],
        "simulated": trace["simulated"],
    }


class Validation:
    def __init__(self, iterations: Iterations) -> None:
        self.it = iterations
        self.solver = FourSolver(iterations.tools)
        self.root = iterations.root.parent

    def _save(self, book: Record) -> None:
        # 与工程写操作共享跨进程锁，写入只在 _writer 内进行。
        book["serial"] += 1
        tmp = self.root / ("validation-" + token_hex(8) + ".tmp")
        with tmp.open("x", encoding="utf-8") as f:
            json.dump(book, f, ensure_ascii=False, indent=2, allow_nan=False)
        tmp.replace(self.root / "validation.json")

    def _folder(self, key: str, attempt: str) -> Path:
        _require(
            re.fullmatch("P[0-9]{4,8}", key) and re.fullmatch("[0-9a-f]{16}", attempt),
            "无效的工况目录",
        )
        folder = self.root / "validation" / key / attempt
        _require(folder.resolve() == folder, "工况路径已重定向")
        return folder

    def _four(self, key: str, s: Record, eight: Record) -> Record:
        from vibe_engineering.cad.four_trace import verify_four

        if s["phase"] not in ("prepared", "confirmed", "completed"):
            return dict(s)
        path = self._folder(key, s["attempt"]) / "review"
        proof = verify_four(path, s)
        a, b = eight["review"], s["review"]
        release = eight["release"]
        _require(
            eight["phase"] == "completed"
            and b["step_sha256"] == release["step_sha256"]
            and b["geometry_sha256"] == release["geometry_sha256"]
            and b["design_mass_kg"] == release["design_mass_kg"]
            and b["material"] == a["material"]
            and all(
                a[k] == b[k]
                for k in (
                    "step_sha256",
                    "mesh_sha256",
                    "nodes",
                    "elements",
                    "units",
                    "request",
                    "loads",
                )
            )
            and a["inp_sha256"] != b["inp_sha256"]
            and a["sha256"] != b["sha256"],
            "两工况的设计、网格或输入来源不符",
        )
        proof.update(
            proposal_id=key,
            release_id=release["id"],
            draft_id=release["draft_id"],
            version=eight["version"],
            material_revision=release["material_revision"],
            native_sha256=release["native_sha256"],
            step_sha256=release["step_sha256"],
            review_sha256=b["sha256"],
            attempt=s["attempt"],
        )
        return {**s, "trace": proof}

    def _view(self, book: Record, key: str, eight: Record) -> Record:
        _require(
            eight["id"] == key and eight["release"] and not eight.get("unverified"),
            "请先发布并核对提案 R05。",
        )
        item = book["entries"].get(key, {"events": [], "four": _empty()})
        events = item["events"]
        four = self._four(key, item["four"], eight)
        d = eight["release"]
        sources = {
            "proposal_id": key,
            "release_id": d["id"],
            "base_id": "R04",
            "base_mass_kg": eight["base"]["design_mass_kg"],
            "mass_kg": d["design_mass_kg"],
            "material_revision": d["material_revision"],
            "step_sha256": d["step_sha256"],
            "native_sha256": d["native_sha256"],
            "eight": _source(eight),
            "four": _source(four),
        }
        for i, event in enumerate(events, 1):
            _require(
                event["seq"] == i and event["sources"]["release_id"] == d["id"],
                "评审历史与发布版本不符",
            )
        decision = evaluate(events, sources, book["head"])
        if four["phase"] in _ACTIVE | {"prepared", "confirmed"}:
            decision["blockers"].append("四孔预检、复核或求解尚未结束")
            decision.update(can_merge=False, can_approve=False)
        return {
            "id": key,
            "version": book["serial"] + eight["version"],
            "head": book["head"],
            "mainline": book["mainline"],
            "sources": sources,
            "eight": eight,
            "four": four,
            "events": events,
            "decision": decision,
        }

    def read(self, key: str) -> Record:
        eight = self.it.read(key)
        book = _read(self.root)
        entry = book["entries"].get(key)
        if entry and entry["four"]["phase"] in _ACTIVE:
            try:
                with self.it._writer():
                    book = _read(self.root)
                    four = book["entries"][key]["four"]
                    if four["phase"] in _ACTIVE:
                        four.update(
                            phase="failed",
                            error="上次操作意外中断。请核对原作业，未自动重提。",
                        )
                        self._save(book)
            except Refused as exc:
                if exc.code != "BUSY":
                    raise
        return self._view(book, key, eight)

    def _advance(
        self, book: Record, view: Record, four: Record, action: str, args: Record
    ) -> None:
        key, eight = view["id"], view["eight"]
        want = {
            "prepare": "idle",
            "confirm": "prepared",
            "run": "confirmed",
            "retry": "failed",
        }
        _require(
            eight["phase"] == "completed" and four["phase"] == want[action],
            "请核对八孔运行和四孔步骤。",
        )
        _require(view["decision"]["stage"] != "merged", "已合入的提案只读。")
        if action == "retry":
            _require(not args, "重试不接受附加参数")
            four.update(_empty())
            return
        if action == "prepare":
            _require(
                args == {"supports": HOLES}, "请复查 H01、H03、H05、H07 四个完整孔壁。"
            )
            four.update(phase="preparing", attempt=token_hex(8))
        else:
            sha = four["review"]["sha256"]
            _require(args.pop("sha256", None) == sha, "请按当前的四孔输入复核或提交。")
            if action == "confirm":
                who = args.get("reviewer")
                items = args.get("checklist")
                _require(
                    set(args) == {"reviewer", "checklist"}
                    and isinstance(who, str)
                    and who.isprintable()
                    and 0 < len(who.strip()) <= 80
                    and isinstance(items, list)
                    and all(isinstance(k, str) for k in items)
                    and sorted(items) == sorted(four["review"]["checklist"]),
                    "请填写复核人并逐项完成六项复核。",
                )
                four["phase"] = "confirming"
            else:
                _require(not args, "提交不可更改冻结的求解输入")
                four["phase"] = "running"
        target = self._folder(key, four["attempt"])
        review = target / "review"
        self._save(book)
        try:
            if action == "prepare":
                frozen = _review(self.it._folder(key), eight)
                prepared = self.solver.reuse(frozen, target, eight["review"])
                four.update(phase="prepared", review=prepared)
            elif action == "confirm":
                reviewer = args["reviewer"].strip()
                self.solver.confirm(review, sha, reviewer, args["checklist"])
                four.update(phase="confirmed", reviewer=reviewer)
            else:
                result = self.solver.run(review, sha)
                four.update(phase="completed", result=result)
            self._four(key, four, eight)
        except (OSError, ValueError, KeyError, TypeError, RuntimeError) as exc:
            _LOG.exception("四孔操作 %s 未完成", action)
            msg = (
                str(exc)
                if isinstance(exc, SolverFailure)
                else "四孔作业或证据核对失败，请保留原文件并核对日志。"
            )
            four.update(phase="failed", error=msg, result=None)

    def apply(
        self, key: str, version: int, release_id: str, action: str, args: Record
    ) -> Record:
        with self.it._writer():
            self.it._baseline()
            eight = self.it._view(self.it._read(self.it._folder(key)))
            book = _read(self.root)
            view = self._view(book, key, eight)
            _require(
                type(version) is int
                and view["version"] == version
                and release_id == view["sources"]["release_id"],
                "验证记录或发布件已更新，请刷新后重试。",
            )
            _require(
                eight["phase"] not in {"editing", "preparing", "running"},
                "请先核对中断的八孔作业。",
            )
            item = book["entries"].setdefault(key, {"events": [], "four": _empty()})
            if action in {"prepare", "confirm", "run", "retry"}:
                self._advance(book, view, item["four"], action, dict(args))
            else:
                events = item["events"]
                _require(
                    action
                    in {
                        "accept",
                        "return_metric",
                        "policy",
                        "approve",
                        "return_review",
                        "merge",
                    },
                    "不支持的评审操作",
                )
                _require(
                    not (
                        "reason" in args
                        and (
                            not isinstance(args["reason"], str)
                            or len(args["reason"]) > 2000
                        )
                    ),
                    "理由不应超过 2000 字。",
                )
                if action in ("approve", "merge"):
                    _require(
                        view["decision"]["can_" + action],
                        "请核对未解决项、当前基线和有效批准。",
                    )
                if action in ("accept", "approve", "merge"):
                    # 采信和评审转换前重新回读指定运行，不能只相信界面上的数字。
                    for name in ("eight", "four"):
                        src = view["sources"][name]
                        if src and (
                            action != "accept" or name == args.get("condition")
                        ):
                            self._model(view, name)
                event = decide(events, view["sources"], book["head"], action, args)
                event.update(
                    seq=len(events) + 1,
                    time=datetime.now(UTC).isoformat(timespec="seconds"),
                    activity=_activity(version, action),
                )
                event["receipt"] = _hash(event)
                events.append(event)
                check_activity(events)
                if action == "merge":
                    book.update(head=release_id, mainline=_snapshot(event))
            fresh = self.it._view(self.it._read(self.it._folder(key)))
            verified = self._view(book, key, fresh)
            _require(
                fresh["version"] == eight["version"]
                and fresh["release"] == eight["release"],
                "保存前发布件已变化",
            )
            if action not in {"prepare", "confirm", "run", "retry"}:
                _require(view["sources"] == verified["sources"], "采信前证据已变化")
            self._save(book)
            verified["version"] += 1
            return verified

    def _model(self, view: Record, name: str) -> Record:
        key = view["id"]
        eight = view["eight"]
        _require(
            name in ("eight", "four")
            and view[name]["phase"] in ("prepared", "confirmed", "completed"),
            "尚无该工况输入",
        )
        if name == "eight":
            return self.it.model("cae", key, eight["version"])
        four = view["four"]
        review = self._folder(key, four["attempt"]) / "review"
        sha = four["review"]["sha256"]
        result = four["result"]
        if result:
            model = self.solver.result(review, sha, result["run_id"])
            _require(
                model["run"] == result["run_id"]
                and [float(f["dat_hz"]) for f in model["fields"]]
                == result["frequencies_hz"],
                "四孔场与指定运行不符",
            )
        else:
            model = self.solver.preview(review, sha)
        _require(
            sorted(model["supports"]) == HOLES
            and model["hashes"]["review.json"] == sha
            and model["hashes"]["R05.inp"] == four["review"]["inp_sha256"]
            and model["hashes"]["R05.step"] == eight["release"]["step_sha256"],
            "四孔模型与本版输入不符",
        )
        return model

    def asset(self, key: str, version: int, name: str) -> Record:
        view = self.read(key)
        _require(view["version"] == version, "提案已更新。")
        if name == "pairing":
            _require(view["sources"]["four"], "四孔运行尚未完成")
            model = self.solver.pair(
                _review(self.it._folder(key), view["eight"]),
                self._folder(key, view["four"]["attempt"]) / "review",
                view["sources"],
            )
        else:
            model = self._model(view, name)
        _require(self.read(key)["version"] == version, "读取期间提案已更新")
        return model
