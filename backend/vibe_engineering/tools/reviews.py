"""按项目和系统持久化的脚本复盘。只读取索引，不派发建模或求解。"""

import json
import sqlite3
import time
from collections import Counter
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from .script_inventory import CALLS, Fact, checked_directory, scan

Data = dict[str, Any]
TIPS = {
    "SolidCraft": "换版后重新核对实体数、尺寸和 STEP 来源。",
    "Gmsh": "对照网格阶次、单元数和质量；重新划网后重新定位支承及载荷面。",
    "CalculiX": "比较同工况下的位移与反力，检查单位和载荷方向。",
    "Abaqus": "保留输入、求解状态和 ODB；检查警告及反力平衡。学习版先核对 1,000 节点限制。",
    "PyMuPDF": "核对页数、文字层和单位；扫描件需人工核实。",
    "Codex": "对照输入参数、改动范围与建模回读结果，缺失尺寸先确认。",
}


def stamp(epoch: int) -> str:
    return datetime.fromtimestamp(epoch, UTC).isoformat(timespec="seconds")


def highlights(rows: list[sqlite3.Row]) -> list[str]:
    # 先列本批需复核的最新版本，再列脚本和实测结果。旧版始终留在来源记录。
    latest = {(r["kind"], r["key"]): r for r in rows}
    entries = sorted(
        latest.values(),
        key=lambda r: (
            r["status"] not in {"failed", "warning"},
            r["kind"] not in {"script", "snapshot"},
            -r["id"],
        ),
    )
    notes = []
    for row in entries:
        kind = row["kind"]
        if kind not in {"script", "snapshot", "artifact"}:
            continue
        label = (
            "需复核"
            if row["status"] in {"failed", "warning"}
            else ("换版" if row["previous"] else "新增")
        )
        details = row["detail"].splitlines()
        detail = details[0].split(" 文件 SHA-256 ")[0]
        if len(details) > 1 and details[1].startswith("变化"):
            detail += " · " + details[1]
        notes.append(f"{label} · {row['key']} · {detail}")
        if len(notes) == 8:
            break
    return notes


def summarize(rows: list[sqlite3.Row]) -> Data:
    tools = Counter(str(r["tool"]) for r in rows)
    issues = sum(r["status"] in {"warning", "failed"} for r in rows)
    scripts = sum(r["kind"] in ("script", "snapshot") for r in rows)
    versions = sum(
        bool(r["previous"]) and r["kind"] in ("script", "snapshot") for r in rows
    )
    topics = [f"{name} × {n}" for name, n in tools.most_common()]
    suggestions = []
    if issues:
        suggestions.append(
            "优先复核异常记录，修订后重新验证，不将失败版本当作可用方法。"
        )
    if versions:
        suggestions.append("脚本已换版，先用相同输入回归，再比较新旧结果。")
    if any("提交作业" in r["detail"].splitlines()[0] for r in rows):
        suggestions.append(
            "检查提交前是否核对输入和作业名。保留完成状态与结果文件，避免重复提交。"
        )
    if "Abaqus" in tools and "CalculiX" in tools:
        suggestions.append(
            "跨求解器比较时，先对齐载荷、选集和分量。位移模长与轴向位移应分开比较。"
        )
    for name in tools:
        if name in TIPS:
            suggestions.append(TIPS[name])
    if not suggestions:
        suggestions.append(
            "标明脚本适用范围、输入单位、预期输出和验证方法，保存为项目经验。"
        )
    return {
        "count": len(rows),
        "scripts": scripts,
        "changes": versions,
        "issues": issues,
        "highlights": highlights(rows),
        "tools": topics,
        "tips": suggestions,
        "summary": f"共 {len(rows)} 条记录，脚本版本 {scripts} 条（换版 {versions} 次），需复核 {issues} 条。"
        + "、".join(topics),
    }


class Reviews:
    def __init__(self, folder: Path):
        self.folder = checked_directory(folder)
        self.scripts = checked_directory(self.folder / "scripts")
        self.path = self.folder / "reviews.sqlite3"
        if self.path.is_symlink() or (
            self.path.exists()
            and (not self.path.is_file() or self.path.stat().st_nlink != 1)
        ):
            raise ValueError("复盘数据库路径无效。")
        with closing(self.connect()) as db:
            db.executescript("""
            CREATE TABLE IF NOT EXISTS settings(id INTEGER PRIMARY KEY, batch INTEGER, days INTEGER, enabled INTEGER);
            INSERT OR IGNORE INTO settings VALUES(1,5,7,1);
            CREATE TABLE IF NOT EXISTS events(
             id INTEGER PRIMARY KEY, ts INTEGER, tool TEXT, kind TEXT, key TEXT,
             version TEXT, previous TEXT, status TEXT, detail TEXT, report INTEGER);
            CREATE INDEX IF NOT EXISTS version_key ON events(kind,key,id);
            CREATE INDEX IF NOT EXISTS inbox ON events(report,id);
            CREATE TABLE IF NOT EXISTS reports(id INTEGER PRIMARY KEY, ts INTEGER, reason TEXT, data TEXT);
            """)

    def connect(self) -> sqlite3.Connection:
        db = sqlite3.connect(self.path, timeout=5)
        db.row_factory = sqlite3.Row
        return db

    @staticmethod
    def add(db: sqlite3.Connection, fact: Fact, now: int) -> None:
        prior = db.execute(
            "SELECT version,detail FROM events WHERE kind=? AND key=? ORDER BY id DESC LIMIT 1",
            (fact.kind, fact.key),
        ).fetchone()
        if prior and prior["version"] == fact.version:
            return
        previous = prior["version"] if prior else ""
        detail = fact.detail
        if prior and fact.kind in ("script", "snapshot"):
            old = prior["detail"].splitlines()[0]
            added = [v for v in CALLS.values() if v in detail and v not in old]
            removed = [v for v in CALLS.values() if v in old and v not in detail]
            changes = []
            if added:
                changes.append("新识别 " + "、".join(added))
            if removed:
                changes.append("本版未识别 " + "、".join(removed))
            if old == detail:
                detail += "\n内容已变更，静态摘要未变。"
            else:
                if changes:
                    detail += "\n变化 · " + "，".join(changes)
                detail += "\n前版摘要 · " + old
        db.execute(
            "INSERT INTO events(ts,tool,kind,key,version,previous,status,detail) VALUES(?,?,?,?,?,?,?,?)",
            (
                now,
                fact.tool,
                fact.kind,
                fact.key,
                fact.version,
                previous,
                fact.status,
                detail,
            ),
        )

    @staticmethod
    def close_batch(db: sqlite3.Connection, now: int, force: bool) -> None:
        cfg = db.execute("SELECT * FROM settings").fetchone()
        pending = db.execute(
            "SELECT count(*) AS n,min(ts) AS first FROM events WHERE report IS NULL"
        ).fetchone()
        if not pending["n"]:
            return
        if force:
            reason = "手动"
        elif not cfg["enabled"]:
            return
        elif pending["n"] >= cfg["batch"]:
            reason = "达到条数"
        elif now - pending["first"] >= cfg["days"] * 86400:
            reason = "到达周期"
        else:
            return
        rows = db.execute(
            "SELECT * FROM events WHERE report IS NULL ORDER BY id"
        ).fetchall()
        data = summarize(rows)
        rid = db.execute(
            "INSERT INTO reports(ts,reason,data) VALUES(?,?,?)",
            (now, reason, json.dumps(data, ensure_ascii=False)),
        ).lastrowid
        db.execute("UPDATE events SET report=? WHERE report IS NULL", (rid,))

    def update(
        self,
        facts: list[Fact],
        *,
        force: bool = False,
        settings: Data | None = None,
        collect: bool = True,
        now: int | None = None,
    ) -> list[str]:
        if settings is not None and (
            set(settings) != {"enabled", "batch", "days"}
            or type(settings["enabled"]) is not bool
            or type(settings["batch"]) is not int
            or type(settings["days"]) is not int
            or not 1 <= settings["batch"] <= 100
            or not 1 <= settings["days"] <= 90
        ):
            raise ValueError("请设置 1–100 条和 1–90 天的复盘周期。")
        alerts: list[str] = []
        when = int(time.time()) if now is None else now
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            if settings is not None:
                db.execute(
                    "UPDATE settings SET enabled=?,batch=?,days=? WHERE id=1",
                    (settings["enabled"], settings["batch"], settings["days"]),
                )
            if collect:
                known = dict(
                    db.execute(
                        "SELECT key,version FROM events WHERE id IN "
                        "(SELECT MAX(id) FROM events WHERE kind='script' GROUP BY key)"
                    )
                )
                items, alerts = scan(self.scripts, known)
                facts = [*items, *facts]
            for fact in facts:
                self.add(db, fact, when)
            self.close_batch(db, when, force)
        return alerts

    def progress(self) -> Data:
        with closing(self.connect()) as db:
            row = db.execute(
                "SELECT count(*), (SELECT max(id) FROM reports) FROM events WHERE report IS NULL"
            ).fetchone()
            return {"pending": row[0], "latest": row[1] or 0}

    def read(self, report: int | None = None) -> Data:
        with closing(self.connect()) as db, db:
            db.execute("BEGIN")
            settings = dict(
                db.execute("SELECT batch,days,enabled FROM settings").fetchone()
            )
            settings["enabled"] = bool(settings["enabled"])
            reports = [
                dict(
                    id=r["id"],
                    date=stamp(r["ts"]),
                    reason=r["reason"],
                    **json.loads(r["data"]),
                )
                for r in db.execute("SELECT * FROM reports ORDER BY id DESC LIMIT 30")
            ]
            n, oldest = db.execute(
                "SELECT count(*),min(ts) FROM events WHERE report IS NULL"
            ).fetchone()
            if report is None:
                report = reports[0]["id"] if reports else 0
            if type(report) is not int or not 0 <= report < 2**63:
                raise ValueError("请核对复盘编号。")
            if (
                report
                and not db.execute(
                    "SELECT 1 FROM reports WHERE id=?", (report,)
                ).fetchone()
            ):
                raise ValueError("本系统没有这份复盘。")

            def entries(rid: int) -> list[Data]:
                rows = db.execute(
                    "SELECT * FROM events WHERE report IS ? ORDER BY id DESC LIMIT 100",
                    (rid or None,),
                )
                return [dict(dict(row), date=stamp(row["ts"])) for row in rows]

            return {
                "settings": settings,
                "folder": str(self.folder),
                "pending": n,
                "due": stamp(oldest + settings["days"] * 86400)
                if n and settings["enabled"]
                else None,
                "inbox": entries(0),
                "reports": reports,
                "selected": report,
                "events": entries(report) if report else [],
            }

    def markdown(self, report: int) -> str:
        with closing(self.connect()) as db:
            r = db.execute("SELECT * FROM reports WHERE id=?", (report,)).fetchone()
            if not r:
                raise ValueError("请指定已生成的复盘编号。")
            info = json.loads(r["data"])
            lines = [
                f"# 脚本复盘 #{report}",
                stamp(r["ts"]) + " · " + r["reason"],
                info["summary"],
                *(
                    ["## 本批要点", *["- " + x for x in info["highlights"]]]
                    if info.get("highlights")
                    else []
                ),
                "## 下次检查",
                *["- " + x for x in info["tips"]],
                "## 来源记录",
            ]
            for row in db.execute(
                "SELECT * FROM events WHERE report=? ORDER BY id", (report,)
            ):
                lines += [
                    f"- {row['tool']} · {row['kind']} · {row['status']} · {row['key']}",
                    "  " + row["detail"].replace("\n", "\n  "),
                    "  记录摘要 " + row["version"],
                ]
                if row["previous"]:
                    lines += ["  前版摘要 " + row["previous"]]
            return "\n\n".join(lines) + "\n"
