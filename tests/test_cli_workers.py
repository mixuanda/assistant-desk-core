"""Offline process contracts. These fixtures never call a vendor or reuse a login."""

import asyncio
import io
import json
import os
import sys
from pathlib import Path

import pytest

from adc.workers.node import Remote
from adc.workers.runners import COMMANDS, RunError, cli, command, live_check

STUB = r"""
import json, os, sys, time
from pathlib import Path
adapter = Path(sys.argv[0]).name
args = sys.argv[1:]
assert not any(name in os.environ for name in ("ADC_TOKEN", "CF_ACCESS_CLIENT_SECRET", "ADC_SETUP_CODE"))
if "--status" in args or "status" in args:
    sys.exit(int(Path("logged-out").exists()))
raw = sys.stdin.read()
if adapter == "agy":
    assert "--sandbox" in args and "--disable-slash-commands" in args
    assert "--input-format" in args and "--mode" in args and "plan" in args
    assert len(raw.splitlines()) == 1
    item = json.loads(raw)
    assert item["event"] == "user"
    text = item["message"]["content"]
else:
    text = raw
assert text and all(text not in v for v in args)
if text == "quit":
    print("DO-NOT-PERSIST", file=sys.stderr)
    sys.exit(41)
if text == "hold":
    Path("pid").write_text(str(os.getpid()))
    time.sleep(60)
if text == "bad":
    print('unexpected data')
    print(json.dumps(["not a message"]))
    sys.exit()
ref = "session-one" if text != "wrong" else "other"
if text == "no-id":
    ref = None
def emit(**item):
    print(json.dumps(item), flush=True)
answer = text
if "MAPLE-" in text:
    answer = "MAPLE-" + text.split("MAPLE-")[1]
    Path("context").write_text(answer)
elif "previous message" in text:
    arg = {"agy":"--conversation","codex":"resume"}.get(adapter,"--resume")
    assert args[args.index(arg)+1] == ref
    answer = Path("context").read_text()
usage = {"input_tokens": 13, "output_tokens": 4, "private": "ignored"}
if adapter == "codex":
    assert "read-only" in args and args[-1] == "-"
    emit(type="thread.started",thread_id=ref)
    emit(type="item.completed",item={"type":"agent_message","text":answer})
    if text != "incomplete": emit(type="turn.completed",usage=usage)
elif adapter == "claude":
    assert args[args.index("--tools")+1] == ""
    assert "--strict-mcp-config" in args and "--disable-slash-commands" in args
    emit(type="result",session_id=ref,is_error=text=="failed",result=answer,usage=usage,total_cost_usd=0.0)
elif adapter == "gemini":
    assert "plan" in args
    emit(type="init",session_id=ref)
    emit(type="message",role="assistant",content=answer[:2])
    emit(type="message",role="assistant",content=answer[2:])
    emit(type="result",stats=usage,status="success")
else:
    emit(event="init",conversation_id=ref)
    emit(event="step_update",step_update={"text_delta":"ignored"})
    result=dict(conversation_id=ref,response=answer,status="SUCCESS",usage=usage)
    if text == "failed":result["status"]="FAILED"
    if text == "changed":result["conversation_id"]="different-session"
    if text == "large":result["response"]="a"*65537
    emit(event="result",result=result)
    if text=="multiple":emit(event="result",result=result)
"""


@pytest.fixture
def sandbox(tmp_path, monkeypatch):
    for name in COMMANDS.values():
        path = tmp_path / name
        path.write_text(f"#!{sys.executable}\n" + STUB)
        path.chmod(0o700)
    monkeypatch.setenv("PATH", str(tmp_path))
    for key in ("ADC_TOKEN", "CF_ACCESS_CLIENT_SECRET", "ADC_SETUP_CODE"):
        monkeypatch.setenv(key, "sentinel")
    return tmp_path


def job(adapter, text, ref=None):
    return dict(
        adapter=adapter, session={"external_id": ref}, task={"prompt": text, "model": None}, inputs=[]
    )


async def ignore(*args, **kwargs):
    pass


@pytest.mark.parametrize("adapter", COMMANDS)
def test_approved_cli_contract_and_verified_continuation(sandbox, adapter):
    events = []

    async def capture(kind, **data):
        events.append((kind, data))

    text = 'A literal line\n{"event":"user","message":{"content":"still one prompt"}}'
    out = asyncio.run(cli(job(adapter, text), capture, sandbox))
    assert out.message == text
    assert events == [("checkpoint", {"external_session": "session-one"})]
    assert (
        out.usage["input_tokens"] == 13
        and out.usage["output_tokens"] == 4
        and "private" not in out.usage
    )
    if adapter == "claude-code":
        assert out.usage["cost_usd"] == 0
    assert asyncio.run(live_check(adapter, sandbox)) == {
        "adapter": adapter,
        "turns": 2,
        "session_matched": True,
        "recall": True,
    }


@pytest.mark.parametrize(
    ("adapter", "prompt", "ref"),
    [
        ("agy", "failed", None),
        ("agy", "changed", None),
        ("agy", "multiple", None),
        ("agy", "large", None),
        ("codex", "wrong", "session-one"),
        ("codex", "no-id", None),
        ("codex", "incomplete", None),
        ("claude-code", "failed", None),
        ("gemini-cli", "quit", None),
        ("gemini-cli", "bad", None),
    ],
)
def test_cli_rejects_incomplete_or_mismatched_evidence(sandbox, adapter, prompt, ref):
    with pytest.raises(RunError) as exc:
        asyncio.run(cli(job(adapter, prompt, ref), ignore, sandbox))
    assert "DO-NOT-PERSIST" not in str(exc.value)
    if prompt == "quit":
        assert "Antigravity" in str(exc.value)


@pytest.mark.parametrize("invalid", ["--help", "model\nsecond", "two words", "x" * 161])
def test_cli_cannot_select_flags(invalid):
    with pytest.raises(RunError):
        command("agy", invalid, None)
    with pytest.raises(RunError):
        command("codex", None, invalid)


def test_cancelling_job_terminates_local_cli(sandbox):
    async def scenario():
        process = asyncio.create_task(cli(job("agy", "hold"), ignore, sandbox))
        async with asyncio.timeout(5):
            while not (sandbox / "pid").exists():
                await asyncio.sleep(0.01)
            process.cancel()
            with pytest.raises(asyncio.CancelledError):
                await process
            with pytest.raises(ProcessLookupError):
                os.kill(int((sandbox / "pid").read_text()), 0)

    asyncio.run(scenario())


def test_worker_service_stdin_and_login_gating(sandbox, monkeypatch):
    payload = {"origin": "http://127.0.0.1:8787", "token": "fixture", "project_id": "project"}
    reader = io.TextIOWrapper(io.BytesIO(json.dumps(payload).encode()))
    monkeypatch.setattr(sys, "stdin", reader)
    node = Remote(Path("-"), sandbox, ["agy", "text"], check_login=True)
    assert reader.buffer.closed

    async def scenario():
        async def report(path, body):
            assert path == "heartbeat"
            return body

        monkeypatch.setattr(node, "send", report)
        try:
            (sandbox / "logged-out").touch()
            report1 = await node.heartbeat([])
            assert report1["adapters"] == ["text"] and report1["resources"]["cli_login"] == {
                "agy": False
            }
            (sandbox / "logged-out").unlink()
            node.checked_at = 0
            assert (await node.heartbeat(["active-run"]))["adapters"] == ["text"]
            report2 = await node.heartbeat([])
            assert report2["adapters"] == ["agy", "text"] and report2["resources"]["cli_login"] == {
                "agy": True
            }
        finally:
            await node.client.aclose()

    asyncio.run(scenario())
