import asyncio
import hashlib
import hmac
import json
from urllib.parse import parse_qs, urlsplit

from conftest import external, post

from adc.adapters.collaboration import Linear, Slack
from adc.integrations import execute_one
from adc.protocols.authorization import pkce
from adc.protocols.delivery import deliver_one
from adc.security import now, token


def test_mcp_pkce_consent_scopes_and_refresh(client):
    c = client
    agent, _ = external(c)
    resource = str(c.base_url).rstrip("/") + "/mcp"
    uri = "https://client.example.org/callback"
    assert c.post("/mcp", json={}).status_code == 401
    assert (
        c.post("/oauth/register", json={"redirect_uris": ["https://other.example.org"]}).status_code
        == 400
    )
    app = c.post("/oauth/register", json={"redirect_uris": [uri]}).json()
    verifier = "a" * 48
    req = {
        "client_id": app["client_id"],
        "resource": resource,
        "state": "test",
        "scope": "read inbox",
        "redirect_uri": uri,
        "response_type": "code",
        "code_challenge_method": "S256",
        "code_challenge": pkce(verifier),
    }
    auth = c.get("/oauth/authorize", params=req, follow_redirects=False)
    pending = parse_qs(urlsplit(auth.headers["location"]).query)["consent"][0]
    decision = c.post(
        "/api/v1/consent/" + pending, json={"project_id": c.pid, "agent_id": agent, "allow": True}
    )
    code = parse_qs(urlsplit(decision.json()["redirect"]).query)["code"][0]
    form = {
        "grant_type": "authorization_code",
        "client_id": app["client_id"],
        "resource": resource,
        "code_verifier": verifier,
        "redirect_uri": uri,
        "code": code,
    }
    assert c.post("/oauth/token", data={**form, "code_verifier": "z" * 48}).status_code == 400
    result = c.post("/oauth/token", data=form).json()
    assert c.post("/oauth/token", data=form).status_code == 400
    headers = {"Authorization": "Bearer " + result["access_token"]}
    msg = {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}
    assert c.get(c.p + "/events", headers=headers).status_code == 401
    response = c.post("/mcp", headers=headers, json=msg)
    tools = {t["name"] for t in response.json()["result"]["tools"]}
    assert {"whoami", "get_task", "ack_event"} <= tools and not tools.intersection(
        {"claim_task", "submit_task"}
    )
    assert (
        c.post("/mcp", json=msg, headers={**headers, "Origin": "https://other.example.org"}).status_code
        == 403
    )
    init = c.post(
        "/mcp",
        headers={**headers, "Accept": "application/json, text/event-stream"},
        json={**msg, "method": "initialize", "params": {"protocolVersion": "2025-11-25"}},
    )
    assert init.json()["result"]["capabilities"]["resources"]["subscribe"]
    sid = init.headers["Mcp-Session-Id"]
    stream_headers = {**headers, "Mcp-Session-Id": sid}
    read = {**msg, "method": "resources/read", "params": {"uri": "adc://inbox/pending"}}
    probe = post(c, "/agents/" + agent + "/ping")
    snapshot = c.post("/mcp", headers=stream_headers, json=read).json()["result"]
    assert json.loads(snapshot["contents"][0]["text"])["pending"][0]["id"] == probe["id"]
    assert (
        c.post("/mcp", headers=stream_headers, json={**read, "method": "resources/subscribe"}).json()[
            "result"
        ]
        == {}
    )
    refresh = {
        "client_id": app["client_id"],
        "resource": resource,
        "grant_type": "refresh_token",
        "refresh_token": result["refresh_token"],
    }
    renewed = c.post("/oauth/token", data=refresh).json()
    assert c.post("/mcp", headers=headers, json=msg).status_code == 401
    assert c.delete("/mcp", headers=stream_headers).status_code == 401
    assert (
        c.post(
            "/mcp",
            headers={"Authorization": "Bearer " + renewed["access_token"], "Mcp-Session-Id": sid},
            json=read,
        ).status_code
        == 404
    )
    assert c.post("/oauth/token", data=refresh).status_code == 400
    assert (
        c.post(
            "/mcp", headers={"Authorization": "Bearer " + renewed["access_token"]}, json=msg
        ).status_code
        == 401
    )


def test_scoped_agent_inbox_approval_and_delivery(client, monkeypatch):
    c = client
    agent, key = external(c)
    other = post(
        c,
        "/agents",
        {"name": "Work", "provider": "work", "account": "studio", "boundary": "organization"},
    )
    second = c.post("/api/v1/projects", json={"name": "Other"}).json()["id"]
    headers = {"Authorization": "Bearer " + key}
    assert c.get("/api/v1/projects/" + second + "/tasks", headers=headers).status_code == 403
    t = post(c, "/tasks", {"title": "Private", "prompt": "Hello", "agent_id": agent})
    monitor = post(c, "/credentials", {"label": "Status", "permissions": ["monitor"]})
    monitor_auth = {"Authorization": "Bearer " + monitor["token"]}
    summary = c.get(c.p + "/monitor", headers=monitor_auth)
    assert (
        summary.is_success and "Private" not in summary.text and summary.json()["tasks"]["queued"] == 1
    )
    assert c.get(c.p + "/tasks", headers=monitor_auth).status_code == 403
    assert (
        c.post(
            c.p + "/tasks",
            json={
                "title": "Team",
                "prompt": "No transfer",
                "agent_id": other["id"],
                "depends_on": [t["id"]],
            },
        ).status_code
        == 403
    )
    sub = post(c, "/subscriptions", {"url": "https://events.example.org/adc", "agent_id": agent})
    assert "secret" not in c.get(c.p + "/subscriptions").json()[0]

    async def offline(*args):
        return "HTTP 503"

    monkeypatch.setattr("adc.protocols.delivery.send", offline)
    for _ in range(6):
        with c.store.tx() as tx:
            tx.sql("UPDATE deliveries SET next_at=0")
        assert asyncio.run(deliver_one(c.store))
    delivery = c.get(c.p + "/deliveries").json()[0]
    assert delivery["status"] == "dead" and c.get(c.p + "/tasks/" + t["id"]).json()["status"] == "queued"
    with c.store.tx() as tx:
        tx.edit("subscriptions", sub["id"], expires_at=now() - 10)
        from adc.execution import reconcile

        reconcile(tx)
    assert c.get(c.p + "/subscriptions").json()[0]["status"] == "expired"
    assert post(c, "/subscriptions/" + sub["id"] + "/renew")["expires_at"] > now()


def test_signed_slack_event_to_single_approved_thread_reply(client, monkeypatch):
    c = client
    agent, key = external(c)
    secret = token("test")

    async def identity(self):
        return "TEAM:BOT"

    sent = []

    async def call(self, method, data=None, post=False):
        sent.append((method, data))
        return {
            "ok": True,
            "channel": "CHAN",
            "ts": "12345",
            "message": {"user": "BOT", "thread_ts": "90"},
        }

    monkeypatch.setattr(Slack, "probe", identity)
    monkeypatch.setattr(Slack, "call", call)
    conn = post(
        c,
        "/connections",
        {
            "name": "Team chat",
            "provider": "slack",
            "auth": "bot",
            "boundary": "personal",
            "config": {
                "operations": ["message.post"],
                "route_agent": agent,
                "writeback": True,
                "channel": "CHAN",
            },
            "secrets": {"access_token": token(), "signing_secret": secret},
        },
    )
    assert secret not in str(conn)
    post(c, "/connections/" + conn["id"] + "/test")
    c.put(c.p + "/policy", json={"automation": True})
    path = "/hooks/" + conn["id"]
    data = json.dumps(
        {
            "type": "event_callback",
            "team_id": "TEAM",
            "event": {
                "type": "app_mention",
                "channel": "CHAN",
                "user": "U",
                "text": "Review this",
                "ts": "99",
                "thread_ts": "90",
            },
        }
    ).encode()
    stamp = str(now())
    sig = hmac.new(secret.encode(), b"v0:" + stamp.encode() + b":" + data, hashlib.sha256).hexdigest()
    headers = {"X-Slack-Request-Timestamp": stamp, "X-Slack-Signature": "v0=" + sig}
    assert c.post(path, content=data + b" ", headers=headers).status_code == 403
    assert c.post(path, content=data, headers=headers).json()["duplicate"] is False
    assert c.post(path, content=data, headers=headers).json()["duplicate"] is True

    def approve():
        gates = c.get(c.p + "/approvals").json()
        assert len(gates) == 1
        post(c, "/approvals/" + gates[0]["id"], {"approve": True, "note": "Reviewed"})

    approve()
    job = post(c, "/claim", token=key)["job"]
    for kind in ("accept", "start", "complete"):
        post(
            c,
            "/runs/" + job["run"]["id"] + "/events",
            {"kind": kind, "event_id": kind, "message": "Complete"},
            key,
        )
    assert not asyncio.run(execute_one(c.store))
    approve()
    assert asyncio.run(execute_one(c.store))
    assert not asyncio.run(execute_one(c.store))
    assert len(sent) == 1 and sent[0][1]["thread_ts"] == "90" and sent[0][1]["channel"] == "CHAN"
    task = c.get(c.p + "/tasks/" + job["task"]["id"]).json()
    assert task["writebacks"][0]["result"]["author"] == "TEAM:BOT"
    summary = c.get(c.p + "/connections/" + conn["id"] + "/diagnostics").json()
    assert summary["last_signed_event"]["task_id"] == job["task"]["id"]
    assert summary["last_writeback"]["status"] == "succeeded"
    # A lost provider acknowledgment is quarantined and only an owner can reconcile it.
    params = {"operation": "message.post", "params": {"channel": "CHAN", "text": "Example"}}
    extra = post(
        c, "/connections/" + conn["id"] + "/actions", params, **{"Idempotency-Key": "independent"}
    )
    approve()
    from adc.execution import reconcile

    with c.store.tx() as tx:
        tx.edit("actions", extra["id"], status="sending", updated_at=now() - 301)
        reconcile(tx)
    assert not asyncio.run(execute_one(c.store))
    route = "/actions/" + extra["id"] + "/reconcile"
    outcome = {"outcome": "confirmed", "evidence": "verified delivery reference"}
    assert (
        c.post(c.p + route, json=outcome, headers={"Authorization": "Bearer " + key}).status_code == 403
    )
    assert post(c, route, outcome)["status"] == "confirmed" and len(sent) == 1
    assert c.post(c.p + route, json=outcome).status_code == 409
    c.delete(c.p + "/connections/" + conn["id"])
    assert c.post(path, content=data, headers=headers).status_code == 404


def test_delegated_tool_requires_scopes_boundary_owner_and_live_grant(client, monkeypatch):
    c = client
    agent, key = external(c, "Research", ["tools", "inbox"])
    other, foreign_key = external(c, "Personal", ["tools"], boundary="organization")
    calls = []

    async def api(self, method, data=None, post=False):
        if method == "auth.test":
            return {"team_id": "TEST", "user_id": "APP", "bot_id": "TEST_APP"}
        calls.append(method)
        return {"channels": [{"id": "SANDBOX", "name": "example"}], "access_token": token()}

    monkeypatch.setattr(Slack, "call", api)
    con = post(
        c,
        "/connections",
        {
            "name": "Lab",
            "provider": "slack",
            "auth": "bot",
            "boundary": "personal",
            "config": {"operations": ["channels.list", "message.post"]},
            "secrets": {"access_token": token(), "signing_secret": token()},
        },
    )
    conn = con["id"]
    post(c, f"/connections/{conn}/test")
    ops = {"operations": ["channels.list"]}
    grant_path = c.p + f"/agents/{agent}/tools/{conn}"
    assert c.put(c.p + f"/agents/{other}/tools/{conn}", json=ops).status_code == 403
    assert c.put(grant_path, json=ops).is_success

    def tool(name, **arguments):
        return c.post(
            "/mcp",
            json={
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/call",
                "params": {"name": name, "arguments": arguments},
            },
            headers={"Authorization": "Bearer " + key},
        ).json()["result"]

    def decode(data):
        assert not data["isError"]
        return json.loads(data["content"][0]["text"])

    allowed = decode(tool("list_integrations"))
    assert list(allowed[0]["operations"]) == ops["operations"]
    assert tool(
        "request_operation", connection_id=conn, operation="message.post", params={}, request_id="no"
    )["isError"]
    req = {"connection_id": conn, "operation": "channels.list", "params": {}, "request_id": "read-1"}
    item = decode(tool("request_operation", **req))
    assert item == decode(tool("request_operation", **req)) and item["status"] == "awaiting_approval"
    assert not asyncio.run(execute_one(c.store))
    gate = c.get(c.p + "/approvals").json()[0]
    assert gate["kind"] == "founder"
    post(c, "/approvals/" + gate["id"], {"approve": True, "note": "Authorized synthetic read"})
    assert asyncio.run(execute_one(c.store)) and calls == ["conversations.list"]
    result = decode(tool("get_operation", action_id=item["id"]))
    assert (
        result["result"]["access_token"] == "[redacted]"
        and result["result"]["channels"][0]["id"] == "SANDBOX"
    )
    path = c.p + "/tools/actions/" + item["id"]
    assert c.get(path, headers={"Authorization": "Bearer " + foreign_key}).status_code == 403
    pending = decode(tool("request_operation", **{**req, "request_id": "read-2"}))
    assert c.put(grant_path, json={"operations": []}).is_success
    assert c.get(c.p + "/actions/" + pending["id"]).json()["status"] == "cancelled"
    assert c.put(grant_path, json=ops).is_success
    assert tool("get_operation", action_id=item["id"])["isError"]


def test_linear_signed_stop_is_scoped_to_the_connected_session(client, monkeypatch):
    c = client
    agent, key = external(c)
    secret = token()

    async def identity(self):
        return "workspace:app"

    monkeypatch.setattr(Linear, "probe", identity)
    conn = post(
        c,
        "/connections",
        {
            "name": "Team issues",
            "provider": "linear",
            "auth": "oauth",
            "boundary": "personal",
            "config": {"operations": ["session.progress"], "route_agent": agent},
            "secrets": {"client_id": "client", "client_secret": token(), "signing_secret": secret},
        },
    )
    path = "/connections/" + conn["id"]
    post(c, path + "/test")

    def signal(session, event=None, stop=False, app="app"):
        data = {
            "type": "AgentSessionEvent",
            "webhookTimestamp": now() * 1000,
            "organizationId": "workspace",
            "appUserId": app,
            "oauthClientId": "client",
            "action": "prompted" if event else "created",
            "agentSession": {"id": session, "issueId": "issue", "appUserId": app},
            "promptContext": "Review this request",
        }
        if event:
            data["agentActivity"] = {
                "id": event,
                "agentSessionId": session,
                "signal": "stop" if stop else None,
            }
        raw = json.dumps(data).encode()
        signature = hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest()
        return c.post("/hooks/" + conn["id"], content=raw, headers={"Linear-Signature": signature})

    incoming = signal("one").json()["id"]
    task = post(c, "/incoming/" + incoming + "/route", {"agent_id": agent, "approval": "none"})
    job = post(c, "/claim", token=key)["job"]
    run = "/runs/" + job["run"]["id"] + "/events"
    for kind in ("accept", "start"):
        post(c, run, {"kind": kind, "event_id": kind}, key)

    c.put(c.p + "/policy", json={"automation": True}).raise_for_status()
    follow = signal("one", "next").json()["id"]
    independent = signal("two").json()["id"]
    post(
        c,
        path + "/actions",
        {"operation": "session.progress", "params": {"session": "one", "text": "Review underway"}},
        **{"Idempotency-Key": "progress"},
    )
    assert signal("one", "halt", True, app="other").status_code == 403
    assert signal("one", "halt", True).json()["duplicate"] is False
    assert signal("one", "halt", True).json()["duplicate"] is True

    def routed_status(entry):
        ident = c.get(c.p + "/incoming/" + entry).json()["task_id"]
        return c.get(c.p + "/tasks/" + ident).json()["status"]

    assert routed_status(incoming) == "cancelling"
    assert routed_status(follow) == "cancelled"
    assert routed_status(independent) == "awaiting_approval"
    assert c.get(c.p + "/actions").json()[0]["status"] == "cancelled"
    assert len(c.get(c.p + "/approvals").json()) == 1
    post(c, run, {"kind": "cancel", "event_id": "halted"}, key)
    assert c.get(c.p + "/tasks/" + task["id"]).json()["status"] == "cancelled"
