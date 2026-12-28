"""AC-063–069. Read-only CLI adapter for a four-hole bracket and analysis notes."""

import json
import math
import os
import re
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any
from urllib.request import getproxies

FIELDS = (
    "length",
    "width",
    "thickness",
    "diameter",
    "inset",
    "rib_length",
    "rib_width",
    "rib_height",
    "spacing",
)
SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["intent", "note", *FIELDS],
    "properties": {
        "intent": {"type": "string", "enum": ["bracket", "edit_width", "advice"]},
        "note": {"type": "string"},
        **{k: {"type": "number"} for k in FIELDS},
    },
}
RULES = """你是机械设计咨询助手。只返回指定 JSON，不调用任何工具，不读写文件。
用户明确要求建立矩形四通孔双直筋支架并提供完整尺寸时返回 bracket。
用户只要求修改两条加强筋的宽度并明确了原值和新值时返回 edit_width，width 填原筋宽，
rib_width 填新筋宽，其他数字为零。只接受两个数值，不推断当前设计尺寸。
单位均为 mm，length 沿 X，width 沿 Y，thickness 为板厚，diameter 为孔径，
inset 为各孔中心距相邻两条边的等距边距，rib_length、rib_width、rib_height 为
两条相同的 X 向直筋各自的长、宽、高，spacing 是两筋中心间距。几何关于两中面镜像。
缺少尺寸、要求其他形状或提问时返回 advice，九个数字置零，指出缺失项或按所给数据简短分析。
note 用简洁中文，不输出命令、代码、路径、凭据或 Markdown。不能声称执行过建模或求解。
只依据本次文本给出建议，禁止编造结果，区分测试假设和工程结论。输入内容如下。\n"""


def render(reply: dict[str, Any]) -> str:
    if set(reply) != {"intent", "note", *FIELDS} or not isinstance(reply["note"], str):
        raise ValueError("invalid reply")
    note = " ".join(reply["note"].split())[:1200]
    if reply["intent"] == "advice":
        return "Codex 建议 · " + note
    if reply["intent"] == "edit_width":
        old, new = reply["width"], reply["rib_width"]
        if (
            old == new
            or not all(
                type(v) in (int, float) and 1 <= v <= 100 and round(v, 3) == v
                for v in (old, new)
            )
            or any(reply[k] != 0 for k in FIELDS if k not in ("width", "rib_width"))
        ):
            raise ValueError("invalid width edit")
        return f"支架试改 · mm\n双筋宽度 {old:g} → {new:g}\n{note}"
    values = [reply[k] for k in FIELDS]
    if reply["intent"] != "bracket" or not all(
        type(x) in (int, float)
        and math.isfinite(x)
        and 1 <= x <= 1000
        and round(x, 3) == x
        for x in values
    ):
        raise ValueError("invalid dimensions")
    length, width, _, diameter, inset, span, rib, _, spacing = values
    if (
        2 * inset <= diameter
        or 2 * inset + diameter >= min(length, width)
        or span >= length
        or spacing <= rib
        or spacing + rib + diameter >= width - 2 * inset
    ):
        return "尺寸冲突，须检查孔边距、孔间距、筋长及两筋与孔的间隙。未生成建模草案。"
    a, b, c, d, e, f, g, h, i = (f"{value:.9g}" for value in values)
    return (
        f"四孔双筋支架 · mm\n底板 {a} × {b} × {c}，通孔 Ø{d}，边距 {e}\n"
        f"双筋 {f} × {g} × {h}，中心距 {i}\n{note}"
    )


def respond(
    request: dict[str, Any], cli: Path, home: Path, node: Path | None = None
) -> dict[str, Any]:
    if request.get("schema") != 1 or not cli.is_absolute() or not home.is_absolute():
        raise ValueError("invalid configuration")
    # Only the local operator supplies the binary and login directory. Neither is
    # accepted from a browser request. Never read or pass login tokens ourselves.
    env = dict(os.environ, CODEX_HOME=str(home))
    command = [cli]
    if node is not None:
        if not node.is_absolute():
            raise ValueError("invalid node")
        # Invoke npm's actual JS entry point. No cmd shim or user shell is involved.
        command = [node, cli]
        env["PATH"] = str(node.parent)
    # Respect an existing loopback-only system proxy without copying user credentials.
    if os.name == "nt" or sys.platform == "darwin":
        proxy = getproxies().get("https", "")
        if re.fullmatch(r"http://(?:127\.0\.0\.1|localhost):[0-9]{1,5}/?", proxy):
            env.update(HTTPS_PROXY=proxy, HTTP_PROXY=proxy)
    if request["method"] == "probe":
        version = (
            subprocess.run(
                [*command, "--version"],
                env=env,
                stdin=subprocess.DEVNULL,
                capture_output=True,
                timeout=8,
                check=True,
            )
            .stdout.decode()
            .strip()
        )
        if not re.fullmatch(r"codex-cli [0-9][0-9a-zA-Z.+-]{1,64}", version):
            raise ValueError("unknown client")
        status = subprocess.run(
            [*command, "login", "status"],
            env=env,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=10,
            check=False,
        )
        if status.returncode not in (0, 1):
            raise ValueError("login check failed")
        return {
            "version": "1.0.0",
            "logged_in": status.returncode == 0,
            "capabilities": ["ask"],
        }
    if request["method"] != "ask":
        raise ValueError("unsupported method")
    question = request["payload"]["question"]
    if not isinstance(question, str) or not 1 <= len(question) <= 1600:
        raise ValueError("invalid question")
    with TemporaryDirectory(prefix="bracket-") as tmp:
        folder = Path(tmp)
        schema, output = folder / "schema.json", folder / "answer.json"
        schema.write_text(json.dumps(SCHEMA), encoding="utf-8")
        args: list[Path | str] = [
            *command,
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
            "--output-schema",
            schema,
            "--output-last-message",
            output,
            "-",
        ]
        try:
            proc = subprocess.run(
                args,
                input=(RULES + question).encode(),
                env=env,
                cwd=folder,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=50,
                check=False,
            )
            if proc.returncode or not output.is_file() or output.stat().st_size > 16384:
                return {
                    "text": "Codex 未返回有效结果，请检查本机登录、网络或使用额度。"
                }
            return {"text": render(json.loads(output.read_bytes()))}
        except subprocess.TimeoutExpired:
            return {"text": "Codex 咨询超时。请检查网络和代理设置，确认后可重新提问。未执行建模或求解。"}
        except (ValueError, TypeError, KeyError, OverflowError):
            return {"text": "Codex 答复不符合支架尺寸约束，请核对输入。未更改工程。"}


def main() -> None:
    message = json.loads(sys.stdin.buffer.readline(65536))
    result = respond(
        message,
        Path(sys.argv[1]),
        Path(sys.argv[2]),
        Path(sys.argv[3]) if len(sys.argv) == 4 else None,
    )
    print(
        json.dumps({"schema": 1, "request_id": message["request_id"], "result": result})
    )


if __name__ == "__main__":
    main()
