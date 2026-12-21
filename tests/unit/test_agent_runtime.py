"""第 07 章 AC-063、069。显式配置的离线样例与隔离的合成子进程。"""

import json
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any
from unittest.mock import Mock

import pytest
from vibe_engineering.agent.process import Channel, decode
from vibe_engineering.agent.runtime import Runtime

type Data = dict[str, Any]
ROOT = Path(__file__).resolve().parents[2] / "examples/agent"
CLI = decode((ROOT / "cli/manifest.json").read_text("utf-8"))
MCP = decode((ROOT / "mcp/manifest.json").read_text("utf-8"))
QUESTION = {
    "question": "改为 8 阶",
    "node_id": "modal",
    "case_id": "bare",
    "context": {
        "kind": "模态分析",
        "type": "analysis",
        "rev": "T1",
        "modes": "6",
        "evidence": "1" * 64,
    },
}
QUERY = {"query": "支承"}
PROPOSAL: Data = {
    "tool": "setup.apply",
    "node_id": "modal",
    "case_id": "bare",
    "modes": 8,
}
BAD_PROPOSALS: list[Data] = [
    {"modes": True},
    {"modes": 0},
    {"modes": 25},
    {"tool": "run"},
    {"case_id": "other"},
    {"node_id": "foreign"},
    {"command": "private"},
]


def _script(manifest: Data, script: str, *args: str) -> Runtime:
    return Runtime({manifest["id"]: [sys.executable, "-I", "-c", script, *args]})


def test_examples_probe_consult_and_query_are_separate_read_only_processes() -> None:
    runtime = Runtime(
        {
            m["id"]: [sys.executable, "-I", str(ROOT / m["kind"] / "main.py")]
            for m in (CLI, MCP)
        }
    )
    for manifest in (CLI, MCP):
        assert runtime.probe(manifest) == {
            "version": "1.0.0",
            "logged_in": True,
            "cancellable": True,
            "capabilities": manifest["capabilities"],
        }
        with pytest.raises(ValueError, match="版本"):
            runtime.probe(manifest | {"version": "2.0.0"})
    assert runtime.ask(CLI, QUESTION, "m1")["proposal"] == PROPOSAL
    answer = runtime.ask(CLI, QUESTION | {"context": {"type": "CAD"}}, "m2")
    assert answer.keys() == {"text"} and "离线" in answer["text"]
    lookup = runtime.call(MCP, "lookup", QUERY, "m3")
    assert lookup["unit"] == "1" and "支承" in lookup["value"]
    assert not runtime.cancel("m1")


def test_no_configuration_or_invalid_scope_never_starts_a_process(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    start = Mock(side_effect=AssertionError("禁止向未声明的工具派发"))
    monkeypatch.setattr("subprocess.Popen", start)
    for command in ([], ["python"], ["./tool"], [sys.executable, "bad\x00argument"]):
        with pytest.raises(ValueError):
            Runtime({CLI["id"]: command})
    with pytest.raises(ValueError):
        Runtime({}).probe(CLI | {"command": [sys.executable]})
    runtime = Runtime({CLI["id"]: [sys.executable], MCP["id"]: [sys.executable]})
    for data in (
        {"query": True},
        {},
        {"query": ""},
        {"query": "x" * 1025},
        QUERY | {"path": "/tmp"},
        QUERY | {"command": "run"},
    ):
        with pytest.raises(ValueError):
            runtime.call(MCP, "lookup", data, "m")
    with pytest.raises(ValueError):
        runtime.call(MCP, "write", QUERY, "m")
    patches: list[Data] = [
        {"context": {"path": "secret"}},
        {"question": "token=private"},
        {"argv": []},
        {"question": "x" * 4097},
    ]
    for patch in patches:
        with pytest.raises(ValueError):
            runtime.ask(CLI, QUESTION | patch, "m")
    for manifest in (
        CLI | {"kind": "skill"},
        CLI | {"timeout_ms": True},
        MCP | {"capabilities": ["write"]},
    ):
        with pytest.raises(ValueError):
            runtime.probe(manifest)
    start.assert_not_called()


def test_fixed_argv_and_clean_environment(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("VE_PRIVATE_FIXTURE", "not forwarded")
    proof = tmp_path / "cwd"
    command = [
        sys.executable,
        "-I",
        "-c",
        """
import json,sys,os,pathlib
assert len(sys.argv)==2 and 'VE_PRIVATE_FIXTURE' not in os.environ
folder=pathlib.Path.cwd()
assert all(pathlib.Path(os.environ[k]).resolve()==folder for k in ('HOME','USERPROFILE','TMP','TEMP','TMPDIR'))
pathlib.Path(sys.argv[1]).write_text(str(folder),encoding='utf8')
msg=json.load(sys.stdin.buffer)
assert msg['payload']['question']=='--not-an-option'
print('private path /tmp/private',file=sys.stderr)
print(json.dumps({'schema':1,'request_id':msg['request_id'],'result':{'text':'ok'}}))
""",
        str(proof),
    ]
    runtime = Runtime({CLI["id"]: command})
    command.clear()
    assert runtime.ask(CLI, QUESTION | {"question": "--not-an-option"}, "q") == {
        "text": "ok"
    }
    assert not Path(proof.read_text("utf-8")).exists()


@pytest.mark.parametrize(
    "result",
    [
        {"text": "reply", "apply": True},
        {"text": "password=private"},
        {"text": "/Users/private/documents"},
        {"text": "repeat"},
        *({"text": "reply", "proposal": PROPOSAL | patch} for patch in BAD_PROPOSALS),
    ],
)
def test_cli_rejects_extra_authority_or_sensitive_output(result: Data) -> None:
    script = """
import sys,json
request=json.load(sys.stdin.buffer)
result=json.loads(sys.argv[1])
if result['text']=='repeat':result['text']='x'*8193
print(json.dumps(dict(schema=1,request_id=request['request_id'],result=result)))
"""
    runtime = _script(CLI, script, json.dumps(result))
    with pytest.raises(ValueError) as exc:
        runtime.ask(CLI, QUESTION, "q")
    assert "private" not in str(exc.value)


@pytest.mark.parametrize(
    "script",
    [
        "print('private response')",
        "print('x'*65536)",
        'print(\'{"schema":1,"request_id":"old","result":{"text":"private"}}\')',
        'print(\'{"schema":1,"request_id":"q","result":{"text":"ok","text":"private"}}\')',
        'print(\'{"schema":1,"request_id":"q","result":{"text":"ok"}}\');print(\'private\')',
        'print(\'{"schema":1,"request_id":"q","result":{"text":"ok"}}\');exit(9)',
        "import sys;sys.stdout.buffer.write(b'\\xff\\n')",
    ],
)
def test_broken_transcripts_never_leak_data(script: str) -> None:
    with pytest.raises(ValueError) as exc:
        _script(CLI, script).ask(CLI, QUESTION, "q")
    assert "private" not in str(exc.value)


@pytest.mark.parametrize(
    "raw",
    [
        '{"x":NaN}',
        '{"x":1e999}',
        '{"x":"\\ud800"}',
        '{"x":1,"x":2}',
        '{"x":' + "[" * 17 + "]" * 17 + "}",
    ],
)
def test_json_decode_rejects_ambiguous_values(raw: str) -> None:
    with pytest.raises(ValueError):
        decode(raw)


_SERVER = """
import json,sys,pathlib
mode=sys.argv[1]
def expect(method):
    data=json.loads(sys.stdin.buffer.readline())
    assert data['method']==method and data['jsonrpc']=='2.0'
    return data
def reply(req,result):
    print(json.dumps(dict(jsonrpc='2.0',id=req['id'],result=result)),flush=True)
start=expect('initialize')
assert start['params']['capabilities']=={}
reply(start,dict(protocolVersion='bad' if mode=='version' else start['params']['protocolVersion'],
    capabilities={'tools':{}},serverInfo=dict(name='test',version='1.0.0')))
assert 'id' not in expect('notifications/initialized')
listing=expect('tools/list')
tool=dict(name='lookup',annotations=dict(readOnlyHint=mode!='write'),
    inputSchema={'type':'object','required':['query'],'properties':{'query':{'type':'string','maxLength':1 if mode=='length' else 100}}})
other=tool if mode=='duplicate' else dict(name='extra')
reply(listing,{'tools':[tool,other]})
call=expect('tools/call')
assert call['params']=={'name':'lookup','arguments':{'query':'支承'}}
pathlib.Path(sys.argv[2]).write_text('called')
value={'value':12.5,'unit':'kN' if mode=='wrong-unit' else 'N'}
if mode=='boolean':value['value']=True
if mode=='extra':value['bind']=True
if mode=='text':reply(call,dict(content=[dict(type='text',text=json.dumps(value))]))
elif mode=='conflict':
    note={'type':'text','text':json.dumps({'value':12.5,'unit':'kN'})}
    reply(call,dict(content=[note],structuredContent=value))
else:reply(call,dict(isError=mode=='failure',structuredContent=value))
"""


@pytest.mark.parametrize(
    "mode",
    [
        "version",
        "write",
        "duplicate",
        "length",
        "wrong-unit",
        "conflict",
        "boolean",
        "extra",
        "failure",
        "structured",
        "text",
    ],
)
def test_mcp_handshake_tool_filter_argument_and_unit(mode: str, tmp_path: Path) -> None:
    marker = tmp_path / "called"
    runtime = _script(MCP, _SERVER, mode, str(marker))
    manifest = MCP | {"tools": [{"name": "lookup", "unit": "N"}]}
    if mode in {"structured", "text"}:
        assert runtime.call(manifest, "lookup", QUERY, "q") == {
            "value": 12.5,
            "unit": "N",
        }
    else:
        with pytest.raises(ValueError):
            runtime.call(manifest, "lookup", QUERY, "q")
    assert marker.exists() == (mode not in {"version", "write", "duplicate", "length"})


def test_cancel_between_mcp_discovery_and_call(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    marker = tmp_path / "called"
    runtime = _script(MCP, _SERVER, "structured", str(marker))
    send = Channel.send

    def interrupt(channel: Channel, message: Data, *, last: bool = False) -> None:
        if message["method"] == "tools/call":
            assert runtime.cancel("q")
        send(channel, message, last=last)

    monkeypatch.setattr(Channel, "send", interrupt)
    with pytest.raises(ValueError, match="取消"):
        runtime.call(MCP, "lookup", QUERY, "q")
    assert not marker.exists()


def test_timeout_and_cancel_are_scoped_to_the_active_request(tmp_path: Path) -> None:
    marker = tmp_path / "active"
    script = """
import pathlib,sys,time
sys.stdin.buffer.readline()
pathlib.Path(sys.argv[1]).write_text('active')
time.sleep(10)
"""
    with pytest.raises(ValueError, match="超时"):
        _script(MCP, script, str(tmp_path / "timed-out")).call(
            MCP | {"timeout_ms": 100}, "lookup", QUERY, "slow"
        )
    runtime = _script(CLI, script, str(marker))
    with ThreadPoolExecutor(1) as pool:
        pending = pool.submit(runtime.ask, CLI, QUESTION, "q")
        deadline = time.monotonic() + 3
        while not marker.exists() and time.monotonic() < deadline:
            time.sleep(0.01)
        assert marker.exists() and not runtime.cancel("other")
        with pytest.raises(ValueError, match="执行"):
            runtime.ask(CLI, QUESTION, "q")
        assert runtime.cancel("q") and not runtime.cancel("q")
        with pytest.raises(ValueError, match="取消"):
            pending.result(timeout=2)
    assert not runtime.cancel("q")
