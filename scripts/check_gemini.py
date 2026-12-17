"""Check installed ADC and adc-gemini processes on loopback with synthetic credentials only."""

import base64
import hashlib
import json
import os
import re
import secrets
import socket
import subprocess
import sys
import tempfile
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import httpx
from smoke import check, wait_for

HOST = "gemini.example.org"
PUBLIC = "https://" + HOST
CALLBACK = "https://vertexaisearch.cloud.google.com/oauth-redirect"


def port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return str(sock.getsockname()[1])


@contextmanager
def service(args, work, env, client, path):
    process = subprocess.Popen(args, cwd=work, env=env)
    try:

        def ready():
            check(process.poll() is None, "Service stopped")
            return client.get(path).is_success

        wait_for(ready, "Service unavailable")
        yield
    finally:
        process.terminate()
        process.wait(timeout=25)


def link(client, cli, registration):
    state = secrets.token_hex(12)
    verifier = secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    params = dict(client_id=registration["client_id"], redirect_uri=CALLBACK, resource=PUBLIC + "/mcp")
    page = client.get(
        "/oauth/authorize",
        params=dict(
            **params,
            response_type="code",
            state=state,
            code_challenge=challenge,
            code_challenge_method="S256",
            scope="read dispatch inbox",
        ),
    )
    check(page.is_success, "Consent failed")
    values = dict(re.findall('name="(ref|proof)" value="([^"]+)"', page.text), choice="allow")
    check(cli("status")["requests"][0]["ref"] == values["ref"], "Consent mismatch")
    cli("approve", values["ref"])
    # Emulate the secure browser cookie on loopback. Never follow the Google redirect.
    response = client.post(
        "/oauth/authorize",
        headers={"Origin": PUBLIC, "Cookie": "__Host-adc-flow=" + page.cookies["__Host-adc-flow"]},
        data=values,
    )
    target = response.headers["location"]
    check(response.status_code == 303 and target.startswith(CALLBACK + "?"), "Redirect failed")
    result = parse_qs(urlsplit(target).query)
    check(result["state"] == [state], "State mismatch")
    body = dict(
        **params,
        client_secret=registration["client_secret"],
        code=result["code"][0],
        code_verifier=verifier,
        grant_type="authorization_code",
    )
    return client.post("/oauth/token", data=body).raise_for_status().json()


def exercise(work):
    exe = Path(sys.executable).parent
    config = work / "profile"
    config.mkdir(mode=0o700)
    (config / "private").mkdir(mode=0o700)
    private = "http://127.0.0.1:" + port()
    core = [exe / "adc"]
    gateway = [exe / "adc-gemini", "--config", config, "--state", work / "authorization.db"]
    env = {
        "PATH": os.environ["PATH"],
        "HOME": str(work),
        "ADC_HOME": str(work / "home"),
        "ADC_ORIGIN": private,
    }

    def run(args):
        return json.loads(subprocess.check_output(args, cwd=work, env=env, timeout=25))

    def cli(*args):
        return run([*gateway, *args])

    with (
        httpx.Client(base_url=private, trust_env=False, headers={"X-ADC-Client": "demo"}) as user,
        service([*core, "serve", "--port", str(urlsplit(private).port)], work, env, user, "/readyz"),
    ):
        pid = (
            user.post(
                "/api/v1/setup",
                json=dict(
                    code=(work / "home/setup-code").read_text().strip(),
                    name="Owner",
                    password=secrets.token_hex(24),
                    project="Demo",
                ),
            )
            .raise_for_status()
            .json()["project_id"]
        )
        prefix = "/api/v1/projects/" + pid

        def add(path, **data):
            return user.post(prefix + path, json=data).raise_for_status().json()

        worker = add("/workers", name="Offline", kind="managed")["id"]
        ident = add(
            "/agents",
            name="Gemini Agent",
            provider="gemini-agent",
            role="coordinator",
            account="Demo",
            boundary="organization",
        )["id"]
        target = add(
            "/agents",
            name="Team analyst",
            provider="text",
            adapter="text",
            account="Offline",
            boundary="organization",
            worker_id=worker,
        )["id"]
        add(
            "/agents",
            name="Private analyst",
            provider="text",
            adapter="text",
            account="Offline",
            boundary="personal",
            worker_id=worker,
        )
        key = run(
            [
                *core,
                "token",
                pid,
                "--subject",
                ident,
                "--scopes",
                "read",
                "inbox",
                "dispatch",
                "--output",
                config / "core.key",
            ]
        )
        run([*core, "bind-gemini", pid, ident, target, "--credential-id", key["id"]])
        rotation = work / "rotation.json"
        rotation.write_text(json.dumps(dict(project=pid, coordinator=ident, executor=target)))
        renew = [*core, "renew-gemini", "--key-dir", config, "--profile", rotation]
        check(not run(renew)["rotated"], "Unexpected renewal")
        user.put(
            prefix + "/alerts/routes/" + ident,
            json=dict(enabled=True, decisions=True, blockers=True, completions=True),
        ).raise_for_status()
        file = work / "demo-client.json"
        cli(
            "init",
            "--client-file",
            file,
            "--project",
            pid,
            "--coordinator",
            ident,
            "--executor",
            target,
            "--origin",
            PUBLIC,
        )
        registration = json.loads(file.read_text())
        listen = port()

        def process():
            return service(
                [*gateway, "serve", "--port", listen, "--core-origin", private],
                work,
                env,
                client,
                "/.well-known/oauth-authorization-server",
            )

        def rpc(method, **params):
            payload = dict(jsonrpc="2.0", id=1, method=method, params=params)
            return client.post(
                "/mcp", json=payload, headers={"Authorization": "Bearer " + tokens["access_token"]}
            )

        def call(name, **arguments):
            result = rpc("tools/call", name=name, arguments=arguments).raise_for_status().json()
            check("result" in result and not result["result"]["isError"], name + " failed")
            return json.loads(result["result"]["content"][0]["text"])

        with httpx.Client(
            base_url="http://127.0.0.1:" + listen,
            headers={"Host": HOST},
            trust_env=False,
            follow_redirects=False,
        ) as client:
            with process():
                tokens = link(client, cli, registration)
                check(
                    rpc("initialize", protocolVersion="2025-11-25").json()["result"]["serverInfo"][
                        "name"
                    ]
                    == "ADC Gemini Workspace",
                    "Wrong server",
                )
                tools = {t["name"] for t in rpc("tools/list").json()["result"]["tools"]}
                check(
                    "check_alerts" in tools
                    and not {"decide_approval", "send_message", "request_operation"} & tools,
                    "Wrong tools",
                )
                check(
                    call("whoami")["id"] == ident and [a["id"] for a in call("list_agents")] == [target],
                    "Wrong identity",
                )
            note = add(
                "/alerts/messages",
                request_id="offline",
                recipient_id=ident,
                text="Sample for offline delivery",
            )
            with process():
                [item] = call("check_alerts")["items"]
                check(
                    item["event_id"] == note["event_id"]
                    and item["untrusted_text"] == "Sample for offline delivery",
                    "Offline note lost",
                )
                tokens = (
                    client.post(
                        "/oauth/token",
                        data=dict(
                            **registration,
                            grant_type="refresh_token",
                            refresh_token=tokens["refresh_token"],
                        ),
                    )
                    .raise_for_status()
                    .json()
                )
                call("ack_event", event_id=item["event_id"])
                check(run([*renew, "--now"])["rotated"], "Key renewal failed")
                check(call("whoami")["id"] == ident, "Key rotation interrupted the gateway")
                task = call(
                    "submit_task",
                    title="Count",
                    agent_id=target,
                    prompt="one two three",
                    request_id="sample",
                    approval="founder",
                )
                [decision] = call("check_alerts")["items"]
                check(decision["kind"] == "decision", "Missing approval")
                call("ack_event", event_id=decision["event_id"])
                held = call("get_task", task_id=task["id"])
                check(held["status"] == "awaiting_approval" and not held["runs"], "Premature execution")
                add("/approvals/" + held["approvals"][0]["id"], approve=True, note="Disposable example")
                [done] = wait_for(lambda: call("check_alerts")["items"], "No completion")
                check(
                    done["kind"] == "completion" and done["task_id"] == task["id"], "Completion mismatch"
                )
                result = call("get_task", task_id=task["id"])
                check(
                    len(result["runs"]) == 1 and "3 words" in result["result"]["text"],
                    "Expected one run",
                )
                call("ack_event", event_id=done["event_id"])
                [original] = [e for e in call("list_inbox") if e["type"] == "task.succeeded"]
                check(original["task_id"] == task["id"], "Original receipt lost")
                call("ack_event", event_id=original["id"])
                check(call("check_alerts")["pending"] == 0, "Unexpected reminders")
                cli("revoke", cli("status")["grants"][0]["family"])
                check(rpc("tools/list").status_code == 401, "Revocation failed")
    print(
        "Gemini gateway passed OAuth, tool discovery, offline note, restart, refresh and core key rotation, approval, text result, three alert receipts, one task receipt and revocation."
    )


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as directory:
        exercise(Path(directory))
