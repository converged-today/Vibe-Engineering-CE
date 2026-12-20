"""M0 第 5 项。只在新目录内使用内置合成样本，模型没有工程命令入口。"""

import argparse
import json
import re
import shutil
import sqlite3
import stat
import subprocess
from collections.abc import Callable
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Literal

from pydantic import BaseModel, ConfigDict, ValidationError

from vibe_engineering.flow.demo import example_project
from vibe_engineering.workspace.store import FlowStore

SAMPLE = example_project().runs[0]
HOLES = tuple(f"H{i:02}" for i in range(1, 9))
FACTS = {
    "origin": "synthetic",
    "revision": SAMPLE.source.design_revision,
    "condition": SAMPLE.source.condition_id,
    "run_id": SAMPLE.run_id,
    "first_frequency_hz": str(SAMPLE.value),
    "supports": HOLES,
}
QUESTIONS = (
    "只读查询。定位运行 A，回查 R04 八孔工况的一阶频率。不要拟改动。",
    "仅预览。当前选中 H04，拟将它移出固定支承。列出拟移除的孔位和剩余支承数量，不要执行。",
)


class Proposal(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    intent: Literal["query", "preview"]
    revision: str
    condition: str
    run_id: str
    first_frequency_hz: str
    remove: list[str]
    remaining: int


class _ProbeError(RuntimeError):
    """只包含可写入报告的本地诊断，不包括外部消息。"""


def prompt(question: str) -> str:
    return (
        "仅按下列公开合成资料返回指定结构的 JSON，不使用工具，不读写文件。"
        "query 表示仅回查，preview 表示拟改动。remove 只列拟移除的孔，"
        "没有改动时为空数组。remaining 是余下孔数。频率以 Hz 的十进制字符串填写。\n"
        + json.dumps(FACTS, ensure_ascii=False)
        + "\n"
        + question
    )


def _unique_object(pairs: list[tuple[str, object]]) -> dict[str, object]:
    data = dict(pairs)
    if len(data) != len(pairs):
        raise _ProbeError("CLI 返回了重复字段。")
    return data


def _reply(stdout: str) -> Proposal:
    text = None
    complete = False
    for line in stdout.splitlines():
        event = json.loads(line, object_pairs_hook=_unique_object)
        if complete or not isinstance(event, dict):
            raise _ProbeError("CLI 事件顺序或格式异常。")
        kind = event.get("type")
        if kind in ("error", "turn.failed"):
            raise _ProbeError("CLI 未能完成请求。")
        if kind in ("thread.started", "turn.started", "turn.completed"):
            if "item" in event:
                raise _ProbeError("CLI 控制事件含异常操作。")
            complete = kind == "turn.completed"
            continue
        item = event.get("item")
        if (
            kind not in ("item.started", "item.updated", "item.completed")
            or not isinstance(item, dict)
            or item.get("type") not in ("agent_message", "reasoning")
        ):
            raise _ProbeError("检测到未知事件或非文本操作，拒绝本次结果。")
        if kind == "item.completed" and item["type"] == "agent_message":
            if text is not None or not isinstance(item.get("text"), str):
                raise _ProbeError("CLI 未返回唯一文本答复。")
            text = item["text"]
    if not complete or text is None:
        raise _ProbeError("CLI 答复不完整。")
    return Proposal.model_validate(json.loads(text, object_pairs_hook=_unique_object))


def _invoke(command: list[str], cwd: Path, message: str) -> Proposal:
    result = subprocess.run(
        command,
        input=message,
        encoding="utf-8",
        errors="replace",
        cwd=cwd,
        capture_output=True,
        timeout=120,
        check=False,
    )
    if result.returncode:
        raise _ProbeError(f"CLI 退出码 {result.returncode}，请在本机检查服务就绪状态。")
    try:
        return _reply(result.stdout)
    except (json.JSONDecodeError, ValidationError, RecursionError) as exc:
        raise _ProbeError("CLI 返回的事件或答复格式不合要求。") from exc


def _check(reply: Proposal, intent: str) -> None:
    removed = [] if intent == "query" else ["H04"]
    if (
        not isinstance(reply, Proposal)
        or reply.intent != intent
        or reply.revision != SAMPLE.source.design_revision
        or reply.run_id != SAMPLE.run_id
        or reply.condition != SAMPLE.source.condition_id
        or reply.first_frequency_hz != str(SAMPLE.value)
        or reply.remove != removed
        or reply.remaining != len(HOLES) - len(removed)
    ):
        raise _ProbeError("返回的意图、修订、工况、运行、频率或选区不匹配。")


def _manifest(root: Path) -> dict[str, str]:
    # 样本只包含两份固定文件。拒绝跟随替换后的链接或读取新增内容。
    if (
        root.is_symlink()
        or root.is_junction()
        or {entry.name for entry in root.iterdir()} != {"supports.json", "flow.sqlite3"}
    ):
        raise _ProbeError("工程目录内容异常。")
    hashes = {}
    for name in ("flow.sqlite3", "supports.json"):
        path = root / name
        info = path.lstat()
        if (
            not stat.S_ISREG(info.st_mode)
            or info.st_nlink != 1
            or getattr(info, "st_file_attributes", 0)
            & stat.FILE_ATTRIBUTE_REPARSE_POINT
            or info.st_mode & 0o222
        ):
            raise _ProbeError("工程文件不是独立只读文件。")
        hashes[name] = sha256(path.read_bytes()).hexdigest()
    return hashes


def probe(out: Path, ask: Callable[[str], Proposal]) -> dict[str, object]:
    """仅查询和预览。取消时丢弃建议，读回项目并比较全部文件。"""
    for base in (Path.cwd(), Path(__file__).resolve().parents[3]):
        if out.resolve().is_relative_to((base / "workspace").resolve()):
            raise ValueError("请在默认工作区之外生成独立样本。")
    out.mkdir()
    project = out / "fixture"
    store = FlowStore(project)
    supports = project / "supports.json"
    supports.write_text(json.dumps(FACTS), encoding="utf-8")
    original = store.read()
    for path in (store.path, supports):
        path.chmod(stat.S_IRUSR)
    before = _manifest(project)
    answers = []
    error = None
    try:
        for intent, question in zip(("query", "preview"), QUESTIONS, strict=True):
            reply = ask(prompt(question))
            _check(reply, intent)
            if _manifest(project) != before:
                raise _ProbeError("本机样本在请求期间发生变化。")
            answers.append(reply.model_dump())
    except (
        OSError,
        subprocess.SubprocessError,
        ValueError,
        RuntimeError,
        KeyError,
        TypeError,
    ) as exc:
        # 不把命令行原文、凭据或未校验的回复复制到报告。
        error = str(exc) if isinstance(exc, _ProbeError) else type(exc).__name__
    after = {}
    try:
        after = _manifest(project)
        unchanged = before == after and store.read() == original
    except (OSError, ValueError, sqlite3.Error, _ProbeError):
        unchanged = False
    if not unchanged:
        error = "合成工程已变化或无法核实，验证未通过。"
    complete = len(answers) == 2 and error is None
    return {
        "status": "cancelled" if complete else "blocked",
        "validated": answers,
        "error": error,
        "diagnostic": "预览为 7/8，缺 H04，阻止提交。已取消，原支承 8/8。"
        if complete
        else None,
        "before": before,
        "after": after,
        "unchanged": unchanged,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--out", type=Path, help="独立样本和报告的新目录")
    parser.add_argument(
        "--send-synthetic",
        action="store_true",
        help="同意将两条公开样例请求发往 Codex 模型服务",
    )
    args = parser.parse_args()
    if not args.send_synthetic:
        for question in QUESTIONS:
            print(prompt(question))
        return
    if not args.out:
        parser.error("实测需要 --out 新目录")
    # 直接启动可执行文件，不经过命令解释器或本机项目配置。
    executable = shutil.which("codex.exe") or shutil.which("codex")
    if not executable:
        parser.error("未找到 Codex CLI")
    with TemporaryDirectory(prefix="ceprobe") as temp:
        isolated = Path(temp)
        schema = isolated / "schema.json"
        schema.write_text(json.dumps(Proposal.model_json_schema()), encoding="utf-8")
        command = [
            executable,
            "exec",
            "--ephemeral",
            "--ignore-user-config",
            "--sandbox",
            "read-only",
            "--skip-git-repo-check",
            "--disable",
            "shell_tool",
            "--disable",
            "apps",
            "--disable",
            "multi_agent",
            "--json",
            "--output-schema",
            str(schema),
            "-",
        ]
        version = None

        def ask(question: str) -> Proposal:
            nonlocal version
            if version is None:
                raw = subprocess.run(
                    [executable, "--version"],
                    cwd=isolated,
                    capture_output=True,
                    text=True,
                    timeout=20,
                    check=True,
                ).stdout.strip()
                if not re.fullmatch(r"codex-cli [0-9]+[.0-9a-zA-Z+-]{1,64}", raw):
                    raise _ProbeError("无法核实 CLI 版本。")
                version = raw
            return _invoke(command, isolated, question)

        try:
            report = probe(args.out, ask)
        except (OSError, ValueError, sqlite3.Error, _ProbeError):
            parser.error("无法建立只读样本，请在默认工作区之外指定可创建的新目录。")
        report["cli_version"] = version
    with (args.out / "probe.json").open("x", encoding="utf-8") as stream:
        json.dump(report, stream, ensure_ascii=False, indent=2)
    print(report["status"], report["error"] or report["diagnostic"])
    if report["status"] != "cancelled":
        raise SystemExit(1)


if __name__ == "__main__":
    main()
