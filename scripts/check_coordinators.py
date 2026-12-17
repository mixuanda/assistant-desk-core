"""Exercise four isolated coordinator identities with the optional MCP Python SDK."""

import argparse
import asyncio
import json
import os
import secrets
import socket
import subprocess
import tempfile
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path

import httpx
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.client.streamable_http import streamable_http_client
from mcp.shared.exceptions import McpError
from mcp_oauth import HOSTED, LocalOrigin, hosted
from smoke import check, wait_for


async def call(session, name, **arguments):
    result = await session.call_tool(name, arguments)
    check(not result.isError, f"Unexpected tool error in {name}")
    return json.loads(result.content[0].text)


@dataclass
class AsIdentity:
    """Always send an explicit selector, even when two roles share a transport."""

    session: ClientSession
    provider: str

    async def call_tool(self, name, arguments):
        return await self.session.call_tool(name, {**arguments, "as_identity": self.provider})

    async def list_tools(self):
        return await self.session.list_tools()


@asynccontextmanager
async def connect(transport, origin, exe, key):
    @asynccontextmanager
    async def http():
        headers = {"Authorization": "Bearer " + key.read_text().strip()}
        async with httpx.AsyncClient(headers=headers, trust_env=False) as client:
            async with streamable_http_client(origin + "/mcp", http_client=client) as streams:
                yield streams

    params = StdioServerParameters(
        command=str(exe), args=["mcp", "--origin", origin], env={"ADC_TOKEN_FILE": str(key)}
    )
    async with http() if transport == "HTTP" else stdio_client(params) as streams:
        async with ClientSession(*streams[:2]) as session:
            info = await session.initialize()
            check(info.serverInfo.name == "assistant-desk-core", "Unexpected server")
            yield session


async def round_trip(owner, pid, ident, provider, analyst, session, peer):
    prefix = "/api/v1/projects/" + pid

    def read(path):
        return owner.get(prefix + path).raise_for_status().json()

    def post(path, **body):
        return owner.post(prefix + path, json=body).raise_for_status().json()

    who = await call(session, "whoami")
    check(
        (who["id"], who["project_id"], who["provider"], who["role"], who["boundary"])
        == (ident, pid, provider, "coordinator", "personal")
        and who["grants"] == ["dispatch", "inbox", "read"],
        "Unexpected coordinator or scope",
    )
    tools = {item.name for item in (await session.list_tools()).tools}
    check(not tools.intersection({"claim_task", "decide_approval", "request_operation"}), "Extra tools")
    check([a["id"] for a in await call(session, "list_agents")] == [analyst], "Unexpected executor")
    path = "/agents/" + ident
    probe = post(path + "/ping")["id"]
    info = read(path + "/diagnostics?probe_id=" + probe)["probe"]
    events = await call(session, "list_inbox", after=info["seq"] - 1, limit=1, pending=False)
    check(
        len(events) == 1
        and events[0]["type"] == "connection.probe"
        and events[0]["id"] == probe
        and events[0]["recipients"] == [ident],
        "Unexpected probe",
    )
    denied = await peer.call_tool("ack_event", {"event_id": probe})
    check(denied.isError, "Other identity acknowledged the probe")
    await call(session, "ack_event", event_id=probe)
    check(read(path + "/diagnostics")["probe"]["received_at"], "Missing probe receipt")

    request = dict(
        request_id="synthetic-" + provider + "-" + secrets.token_hex(4),
        title="Count words",
        prompt="blue blue sky",
        agent_id=analyst,
        approval="founder",
    )
    task = await call(session, "submit_task", **request)
    check(task["status"] == "awaiting_approval", "Missing approval gate")
    check((await call(session, "submit_task", **request))["id"] == task["id"], "Duplicate task")
    denied = await peer.call_tool("get_task", {"task_id": task["id"]})
    check(denied.isError, "Other identity read the task")
    gate = next(x for x in read("/approvals") if x["task_id"] == task["id"])
    post("/approvals/" + gate["id"], approve=True, note="Synthetic text on the disposable worker")
    async with asyncio.timeout(30):
        while True:
            result = await call(session, "get_task", task_id=task["id"])
            if result["status"] == "succeeded":
                break
            await asyncio.sleep(0.2)
    check("3 words" in result["result"]["text"], "Incorrect local result")
    evidence = read(path + "/diagnostics")["last_delegation"]
    check(
        evidence["task_id"] == task["id"]
        and evidence["executor_id"] == analyst
        and evidence["run_id"] == result["result"]["run_id"]
        and not evidence["received_at"],
        "Unrelated handoff or premature receipt",
    )
    done = next(e for e in await call(session, "list_inbox") if e["type"] == "task.succeeded")
    check(done["id"] == evidence["completion_event_id"], "Unexpected completion event")
    await call(session, "ack_event", event_id=done["id"])
    check(read(path + "/diagnostics")["last_delegation"]["received_at"], "Missing completion receipt")
    if isinstance(session, AsIdentity):
        turn = {
            **request,
            "session_id": task["session_id"],
            "request_id": request["request_id"] + "-turn",
        }
        denied = await peer.call_tool("continue_session", turn)
        check(denied.isError, "Continuation crossed coordinators")
        receipt = denied.meta["adc/receipt"]
        rows = read("/mcp/continuations?receipt=" + receipt)
        check(
            len(rows) == 1
            and rows[0]["arguments_valid"]
            and rows[0]["outcome"] == "coordinator_mismatch",
            "Missing refusal evidence",
        )
        try:
            await peer.call_tool("continue_session", {"title": "Missing references"})
        except McpError as exc:
            check(exc.error.code == -32602, "Expected argument rejection")
            rows = read("/mcp/continuations?receipt=" + exc.error.data["receipt"])
            check(
                len(rows) == 1
                and rows[0]["arguments_valid"] is False
                and rows[0]["outcome"] == "invalid_arguments",
                "Missing validation evidence",
            )
        else:
            raise RuntimeError("Invalid continuation accepted")
        follow = await call(session, "continue_session", **turn)
        check(
            follow["status"] == "awaiting_approval"
            and follow["requester"] == ident
            and follow["session_id"] == task["session_id"],
            "Incorrect original continuation",
        )
        check(
            (await call(session, "continue_session", **turn))["id"] == follow["id"],
            "Repeated continuation created work",
        )
        await call(session, "cancel_task", task_id=follow["id"])


async def reverse_trip(owner, pid, ids, analyst, port):
    prefix = "/api/v1/projects/" + pid
    for name in ("dot", "duet"):
        owner.put(
            prefix + "/alerts/routes/" + ids[name],
            json={
                "enabled": True,
                "peers": True,
                "decisions": True,
                "completions": True,
                "push": name == "dot",
            },
        ).raise_for_status()
    async with (
        hosted(owner, pid, ids, "chatgpt", HOSTED, LocalOrigin(port), share="dot") as openai,
        hosted(owner, pid, ids, "cowork", HOSTED, LocalOrigin(port), share="duet") as claude,
    ):
        dot, duet = AsIdentity(openai, "dot"), AsIdentity(claude, "duet")
        for sender, target in ((dot, duet), (duet, dot)):
            recipients = await call(sender, "list_message_recipients")
            check([r["id"] for r in recipients] == [ids[target.provider]], "Wrong peer")
            args = dict(request_id="one", recipient_id=recipients[0]["id"], text="Synthetic note")
            note = await call(sender, "send_message", **args)
            check(await call(sender, "send_message", **args) == note, "Duplicate note")
            key = note["event_id"]
            check(
                not (await call(sender, "check_alerts", event_id=key))["items"],
                "Sender read an inbox copy",
            )
            denied = await sender.call_tool("ack_event", {"event_id": key})
            check(denied.isError, "Wrong agent acknowledged a note")
            row = (await call(target, "check_alerts", event_id=key))["items"][0]
            check(
                row["untrusted_text"] == args["text"] and row["sender_id"] == ids[sender.provider],
                "Note changed",
            )
            await call(target, "ack_event", event_id=key)
            status = await call(sender, "get_message_status", event_id=key)
            check(status["received_at"] and status["fetched_at"], "Missing message receipt")

        async def take(kind):
            for session in (dot, duet):
                inbox = await call(session, "check_alerts")
                check(inbox["pending"] == 1, "Missing or extra reminder")
                row = inbox["items"][0]
                check(
                    row["kind"] == kind and row["task_ref"] == task["id"][-8:] and "task_id" not in row,
                    "Wrong reminder or task reference",
                )
                await call(session, "ack_event", event_id=row["event_id"])

        task = (
            owner.post(
                prefix + "/tasks",
                json=dict(
                    title="Synthetic task", prompt="blue blue sky", agent_id=analyst, approval="founder"
                ),
            )
            .raise_for_status()
            .json()
        )
        await take("decision")
        current = owner.get(prefix + "/tasks/" + task["id"]).raise_for_status().json()
        check(
            current["status"] == "awaiting_approval" and not current["current_run"],
            "Receipt started a task",
        )
        gate = owner.get(prefix + "/approvals").raise_for_status().json()[0]
        check(gate["task_id"] == task["id"], "Unexpected approval")
        owner.post(
            prefix + "/approvals/" + gate["id"], json={"approve": True, "note": "Disposable test"}
        ).raise_for_status()
        wait_for(
            lambda: owner.get(prefix + "/tasks/" + task["id"]).json()["status"] == "succeeded",
            "Local completion",
        )
        await take("completion")
        rows = owner.get(prefix + "/alerts").raise_for_status().json()["items"]
        check(len(rows) == 6 and all(r["received_at"] for r in rows), "Missing personal receipt")
        print(
            "Two SDK connections passed reverse messages, private decision and completion alerts, and six receipts."
        )


async def exercise(work, exe):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = str(sock.getsockname()[1])
    origin = "http://127.0.0.1:" + port
    env = {
        "ADC_HOME": str(work / "state"),
        "ADC_ORIGIN": origin,
        "ADC_MCP_ORIGIN": HOSTED,
        "ADC_NETWORK_MODE": "hybrid",
        "ADC_MCP_PERSONAL_CLIENTS": "chatgpt,cowork,dot,duet",
        "HOME": str(work),
        "PATH": os.environ["PATH"],
    }
    examples = Path(__file__).resolve().parents[1] / "examples"

    def run(*args):
        return json.loads(subprocess.check_output([exe, *args], cwd=work, env=env, timeout=25))

    password = work / "password"
    password.write_text(secrets.token_urlsafe(32))
    password.chmod(0o600)
    pid = run("init", "--name", "Operator", "--project", "Test", "--password-file", password)[
        "project_id"
    ]

    def configure(name):
        mapping = work / (name + ".json")
        run("configure", pid, examples / (name + ".json"), "--output", mapping)
        return json.loads(mapping.read_text())["agents"]

    analyst = configure("local")["Text analyst"]
    agents = configure("coordinators")
    personal = configure("personal-clients")
    for name, ident in agents.items():
        run(
            "token",
            pid,
            "--subject",
            ident,
            "--scopes",
            "read",
            "inbox",
            "dispatch",
            "--days",
            "1",
            "--output",
            work / name,
        )
    server = subprocess.Popen([exe, "serve", "--port", port], cwd=work, env=env)
    try:
        with httpx.Client(
            base_url=origin, headers={"X-ADC-Client": "release"}, trust_env=False
        ) as owner:

            def ready():
                check(server.poll() is None, "Disposable server stopped")
                return owner.get("/readyz").is_success

            wait_for(ready, "Disposable server startup")
            owner.post(
                "/api/v1/login", json={"name": "Operator", "password": password.read_text()}
            ).raise_for_status()
            async with (
                connect("HTTP", origin, exe, work / "Dot") as first,
                connect("stdio", origin, exe, work / "Duet") as second,
            ):
                await round_trip(owner, pid, agents["Dot"], "dot", analyst, first, second)
                await round_trip(owner, pid, agents["Duet"], "duet", analyst, second, first)
            print(
                "Private HTTP and stdio passed for two synthetic identities, independent tasks and receipts."
            )
            ids = {
                "chatgpt": personal["ChatGPT chat"],
                "cowork": personal["Claude Cowork"],
                "dot": agents["Dot"],
                "duet": agents["Duet"],
            }
            async with (
                hosted(owner, pid, ids, "chatgpt", HOSTED, LocalOrigin(int(port))) as chat,
                hosted(owner, pid, ids, "cowork", HOSTED, LocalOrigin(int(port))) as cowork,
            ):
                await round_trip(owner, pid, ids["chatgpt"], "chatgpt", analyst, chat, cowork)
                await round_trip(owner, pid, ids["cowork"], "cowork", analyst, cowork, chat)
            print(
                "Two simulated remote clients passed SDK discovery, consent, PKCE, task receipts and rotation."
            )
            for base, extra in (("chatgpt", "dot"), ("cowork", "duet")):
                async with hosted(
                    owner, pid, ids, base, HOSTED, LocalOrigin(int(port)), choose=extra
                ) as dedicated:
                    who = await call(dedicated, "whoami")
                    check(
                        who["id"] == ids[extra] and who["connection_mode"] == "dedicated",
                        "Incorrect dedicated consent",
                    )
                async with hosted(
                    owner, pid, ids, base, HOSTED, LocalOrigin(int(port)), share=extra
                ) as shared:
                    options = await call(shared, "whoami")
                    check(
                        options["selection_required"]
                        and set(options["available_identities"]) == {base, extra},
                        "Unexpected identities",
                    )
                    first, second = AsIdentity(shared, base), AsIdentity(shared, extra)
                    for args in ({}, {"as_identity": "other"}):
                        try:
                            await shared.call_tool("list_inbox", args)
                        except McpError as exc:
                            check(exc.error.code == -32602, "Expected identity selection refusal")
                        else:
                            raise RuntimeError("Read an inbox without an approved selection")
                    await round_trip(owner, pid, ids[base], base, analyst, first, second)
                    await round_trip(owner, pid, ids[extra], extra, analyst, second, first)
                    check((await call(shared, "whoami"))["selection_required"], "Selection leaked")
                print(
                    f"{base} and {extra} passed dedicated and shared OAuth, scoped tasks, receipts and continuation checks."
                )
            await reverse_trip(owner, pid, ids, analyst, int(port))
    finally:
        server.terminate()
        try:
            server.wait(timeout=15)
        except subprocess.TimeoutExpired:
            server.kill()
            server.wait()
            raise


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--adc", type=Path, required=True, help="Absolute or relative installed ADC executable"
    )
    with tempfile.TemporaryDirectory() as tmp:
        asyncio.run(exercise(Path(tmp), parser.parse_args().adc.absolute()))
