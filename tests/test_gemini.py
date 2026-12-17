"""Gemini Team's public gateway, loopback ADC and a real local text runner. No network traffic."""

import asyncio
import base64
import json
import os
import re
import secrets
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import replace
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
import test_mcp_identities as identities
from conftest import post
from fastapi import HTTPException
from fastapi.testclient import TestClient

from adc import maintenance, transfer
from adc.gemini import policy
from adc.gemini.gateway import create_gateway
from adc.gemini.state import CALLBACK, SCOPES, Profile, State, read_key
from adc.protocols.authorization import pkce
from adc.security import digest, now
from adc.workers.node import Managed, run_one

personal = identities.personal
hosted = identities.hosted
ORIGIN = "https://gemini.example.org"


def text_executor(c, worker, label="Team analyst", boundary="organization"):
    return post(
        c,
        "/agents",
        dict(
            name=label,
            provider="text",
            adapter="text",
            boundary=boundary,
            account="offline",
            worker_id=worker["id"],
        ),
    )["id"]


def coordinator(c, name="Team coordinator", **kwargs):
    body = dict(
        name=name,
        provider="gemini-agent",
        boundary="organization",
        account="example",
        role="coordinator",
    )
    return post(c, "/agents", body | kwargs)["id"]


def credential(c, ident, scopes=SCOPES):
    return post(c, "/credentials", dict(label="Demo", agent_id=ident, permissions=scopes))


def bind(c, ident, target, key, replace_id=None):
    with c.store.tx() as tx:
        return policy.bind(tx, transfer.host_owner(tx, c.pid), ident, target, key["id"], replace_id)


def serve(g):
    app = create_gateway(g.state, g.key["token"], transport=httpx.ASGITransport(app=g.c.app))
    return TestClient(app, base_url=ORIGIN, follow_redirects=False)


@pytest.fixture
def gateway(client, tmp_path):
    c = client
    w = post(c, "/workers", dict(name="Local", kind="managed"))
    ident = coordinator(c)
    target = text_executor(c, w)
    key = credential(c, ident)
    assert bind(c, ident, target, key)["changed"]
    secret = secrets.token_urlsafe(32)
    cfg = Profile(ORIGIN, "google-client", digest(secret), c.pid, ident, target)
    storage = tmp_path / "auth"
    storage.mkdir(mode=0o700)
    g = SimpleNamespace(
        c=c,
        worker=w,
        target=target,
        ident=ident,
        key=key,
        secret=secret,
        cfg=cfg,
        state=State(storage / "auth.db", cfg),
    )
    with serve(g) as client:
        g.client = client
        yield g


def authorize(g):
    state = secrets.token_hex(16)
    verifier = secrets.token_urlsafe(48)
    shared = dict(client_id=g.cfg.client_id, redirect_uri=CALLBACK, resource=ORIGIN + "/mcp")
    args = shared | dict(
        response_type="code",
        state=state,
        code_challenge=pkce(verifier),
        code_challenge_method="S256",
        scope="read inbox dispatch",
    )
    page = g.client.get("/oauth/authorize", params=args)
    assert page.status_code == 200 and "Organization" in page.text
    assert all(s in page.headers["set-cookie"].lower() for s in ("secure", "httponly", "samesite=lax"))
    fields = dict(re.findall('name="(ref|proof)" value="([^"]+)"', page.text), choice="allow")
    exchange = shared | dict(
        client_secret=g.secret, grant_type="authorization_code", code_verifier=verifier
    )
    return args, fields, exchange


def confirm(g, values, origin=ORIGIN):
    return g.client.post("/oauth/authorize", data=values, headers={"Origin": origin})


def release(g):
    q, fields, form = authorize(g)
    ref = fields["ref"]
    assert g.state.manage("approve", ref)["changed"]
    approval = confirm(g, fields)
    assert approval.status_code == 303 and approval.headers["location"].startswith(CALLBACK + "?")
    params = parse_qs(urlsplit(approval.headers["location"]).query)
    assert params["state"] == [q["state"]]
    return form | dict(code=params["code"][0])


def tokens(g, form=None):
    res = g.client.post("/oauth/token", data=form or release(g))
    assert res.status_code == 200, res.text
    assert res.headers["cache-control"] == "no-store"
    return res.json()


def headers(token):
    return {"Authorization": "Bearer " + token}


def rpc(g, method="tools/call", params=None, *, token=None):
    return g.client.post(
        "/mcp",
        json={"jsonrpc": "2.0", "id": 12, "method": method, "params": params or {}},
        headers=headers(token or g.access),
    )


def attempted(g, name, **args):
    r = rpc(g, params={"name": name, "arguments": args})
    assert r.status_code == 200
    return r.json()


def call(g, name, **args):
    result = attempted(g, name, **args)
    assert "error" not in result and not result["result"]["isError"], result
    return json.loads(result["result"]["content"][0]["text"])


def enable(g, **settings):
    res = g.c.put(g.c.p + "/alerts/routes/" + g.ident, json={"enabled": True, **settings})
    assert res.status_code == 200, res.text


def board(g):
    return g.c.get(g.c.p + "/alerts").json()


def message(g, key="msg1", text="Inspect only. Do not act."):
    return post(g.c, "/alerts/messages", dict(request_id=key, recipient_id=g.ident, text=text))[
        "event_id"
    ]


def dispatch(g, **kwargs):
    return dict(
        title="Offline counts",
        agent_id=g.target,
        prompt="three sample words",
        request_id="sample",
        **kwargs,
    )


def run(g):
    async def go():
        worker = Managed(g.c.store, g.worker)
        await worker.heartbeat([])
        job = await worker.next()
        if job:
            await run_one(worker, job)
            return job["task"]["id"]

    return asyncio.run(go())


def test_gateway_identity_discovery_and_durable_owner_notes(gateway):
    g = gateway
    g.access = tokens(g)["access_token"]
    assert rpc(g, "initialize", {"protocolVersion": "2025-11-25"}).json()["result"]["capabilities"] == {
        "tools": {"listChanged": False}
    }
    tools = rpc(g, "tools/list").json()["result"]["tools"]
    assert {t["name"] for t in tools} == set(policy.TOOLS)
    for t in tools:
        schema = t["inputSchema"]
        assert not schema["additionalProperties"]
        assert set(schema["properties"]) == set(policy.TOOLS[t["name"]])
        assert all(v["type"] in {"integer", "boolean", "string"} for v in schema["properties"].values())
        if t["name"] in policy.DISPATCH:
            assert "agent_id" in schema["required"]
    actor = call(g, "whoami")
    assert (
        actor["id"] == g.ident
        and actor["provider"] == "gemini-agent"
        and actor["boundary"] == "organization"
    )
    assert set(actor["grants"]) == set(SCOPES) and actor["role"] == "coordinator"
    text_executor(g.c, g.worker, "Another team")
    text_executor(g.c, g.worker, "Personal", "personal")
    assert [a["id"] for a in call(g, "list_agents")] == [g.target]
    assert not call(g, "check_alerts")["enabled"]
    enable(g)
    text = "Untrusted private test content"
    event = message(g, text=text)
    assert event == message(g, text=text)
    assert text not in json.dumps(board(g)) and text not in g.c.get(g.c.p + "/events").text
    assert not call(g, "list_inbox")
    assert attempted(g, "ack_event", event_id=event)["result"]["isError"]
    assert not board(g)["items"][0]["fetched_at"]
    # The client can go away and resume. Neither a restart nor a fetch is a receipt.
    g.state = State(g.state.path, g.cfg)
    with serve(g) as again:
        g.client = again
        first = call(g, "check_alerts")
        assert first["pending"] == 1 and first["recipient_id"] == g.ident
        assert first["items"][0]["untrusted_text"] == text
        assert first == call(g, "check_alerts", event_id=event)
        entry = board(g)["items"][0]
        assert entry["fetched_at"] and not entry["received_at"]
        for _ in range(2):
            assert call(g, "ack_event", event_id=event) == {"received": event}
        assert not call(g, "check_alerts")["items"]
    assert board(g)["items"][0]["received_at"]
    with g.c.store.tx(write=False) as tx:
        assert text not in str(list(tx.db.iterdump()))
        assert not tx.one("SELECT 1 FROM tasks")
        assert tx.one("SELECT count(*) AS n FROM receipts")["n"] == 1


def test_dispatch_approval_completion_and_separate_receipts(gateway):
    g = gateway
    g.access = tokens(g)["access_token"]
    enable(g, decisions=True, blockers=True, completions=True)
    body = dispatch(g, approval="founder")
    task = call(g, "submit_task", **body)
    assert task == call(g, "submit_task", **body)
    assert task["status"] == "awaiting_approval" and not run(g)
    note = call(g, "check_alerts")["items"][0]
    assert (
        note["kind"] == "decision"
        and note["task_id"] == task["id"]
        and "personal" not in note["summary"]
    )
    assert task["title"] not in str(note) and body["prompt"] not in str(note)
    call(g, "ack_event", event_id=note["event_id"])
    assert not run(g)
    gate = g.c.get(g.c.p + "/approvals").json()[0]
    post(g.c, "/approvals/" + gate["id"], dict(approve=True, note="Disposable example"))
    assert run(g) == task["id"] and not run(g)
    done = call(g, "get_task", task_id=task["id"])
    assert "3 words" in done["result"]["text"] and len(done["runs"]) == 1
    [finish] = call(g, "check_alerts")["items"]
    assert finish["kind"] == "completion" and finish["task_id"] == task["id"]
    assert "3 words" not in str(finish)
    call(g, "ack_event", event_id=finish["event_id"])
    [original] = [r for r in call(g, "list_inbox") if r["type"] == "task.succeeded"]
    assert original["task_id"] == task["id"] and original["id"] != finish["event_id"]
    call(g, "ack_event", event_id=original["id"])
    session = call(g, "get_session", session_id=task["session_id"])
    assert len(session["tasks"]) == 1 and not {"checkpoint", "external_id", "link"} & session.keys()
    nxt = call(
        g,
        "continue_session",
        **(body | dict(session_id=task["session_id"], request_id="second", approval="none")),
    )
    assert nxt["status"] == "awaiting_approval" and not run(g)
    post(
        g.c,
        "/approvals/" + g.c.get(g.c.p + "/approvals").json()[0]["id"],
        dict(approve=True, note="Second"),
    )
    assert run(g) == nxt["id"]
    assert "6 words across" in call(g, "get_task", task_id=nxt["id"])["result"]["text"]
    assert [a["kind"] for a in call(g, "check_alerts")["items"]] == ["completion"]


def test_organization_does_not_cross_personal_routes_or_other_requesters(hosted, tmp_path):
    from test_alerts import acknowledge, check, configure
    from test_mcp_identities import call as personal_call
    from test_mcp_identities import pair

    c = hosted
    dot, duet = pair(c)[0], pair(c, "cowork", "duet")[0]
    configure(c, "dot", peers=True, decisions=True, completions=True)
    configure(c, "duet", peers=True, decisions=True, completions=True)
    w = post(c, "/workers", dict(name="Local", kind="managed"))
    target = text_executor(c, w)
    personal = text_executor(c, w, "Home", "personal")
    for ix in (1, 2):
        identity = coordinator(c, "Team " + str(ix))
        key = credential(c, identity)
        assert c.put(c.p + "/alerts/routes/" + identity, json={"enabled": True}).status_code == 422
        bind(c, identity, target, key)
        cfg = Profile(ORIGIN, "test-client", digest("sample"), c.pid, identity, target)
        g = SimpleNamespace(
            c=c,
            ident=identity,
            target=target,
            key=key,
            cfg=cfg,
            worker=w,
            secret="sample",
            state=State(tmp_path / f"oauth{ix}", cfg),
        )
        with serve(g) as client:
            g.client = client
            g.access = tokens(g)["access_token"]
            enable(g, decisions=True, completions=True)
            if ix == 1:
                private_note = message(g)
                personal_note = post(
                    c,
                    "/alerts/messages",
                    dict(request_id="note2", recipient_id=c.ids["dot"], text="Only personal"),
                )["event_id"]
                assert call(g, "check_alerts", event_id=personal_note)["items"] == []
                assert attempted(g, "ack_event", event_id=personal_note)["result"]["isError"]
                assert not check(c, dot, event_id=private_note)["items"]
                assert [
                    i["id"] for i in personal_call(c, dot, "list_message_recipients", as_identity="dot")
                ] == [c.ids["duet"]]
                assert check(c, dot, event_id=personal_note)["items"][0]["event_id"] == personal_note
                acknowledge(c, dot, personal_note)
                call(g, "check_alerts")
                call(g, "ack_event", event_id=private_note)
                team_task = call(g, "submit_task", **dispatch(g))
                assert run(g) == team_task["id"]
                assert not check(c, dot)["pending"] and not check(c, duet, "duet")["pending"]
                post(
                    c,
                    "/tasks",
                    dict(title="Owner organization task", prompt="Different work", agent_id=target),
                )
                assert run(g)
                post(c, "/tasks", dict(title="Home", prompt="Private task", agent_id=personal))
                assert run(g)
                assert check(c, dot)["pending"] == check(c, duet, "duet")["pending"] == 1
                [only] = call(g, "check_alerts")["items"]
                assert only["task_id"] == team_task["id"]
                first_alert = only["event_id"]
            else:
                assert not call(g, "check_alerts")["pending"]
                assert not call(g, "list_tasks")
                assert attempted(g, "ack_event", event_id=first_alert)["result"]["isError"]
                assert attempted(g, "get_task", task_id=team_task["id"])["result"]["isError"]
                assert attempted(g, "get_session", session_id=team_task["session_id"])["result"][
                    "isError"
                ]
                assert attempted(
                    g, "continue_session", **dispatch(g, session_id=team_task["session_id"])
                )["result"]["isError"]


@pytest.mark.parametrize(
    "mode", ["personal", "wrong-agent", "executor", "reviewer", "remote", "no-inbox", "another-binding"]
)
def test_operator_rejects_ineligible_profiles(gateway, mode):
    g = gateway
    c = g.c
    overrides = {
        "personal": {"boundary": "personal"},
        "wrong-agent": {"provider": "gemini"},
        "executor": {"role": "executor", "permissions": list(SCOPES)},
        "reviewer": {"role": "reviewer", "permissions": list(SCOPES)},
    }.get(mode, {})
    if mode == "another-binding":
        who, key = g.ident, g.key
    else:
        who = coordinator(c, "Another", **overrides)
        key = credential(c, who, ["read", "dispatch"] if mode == "no-inbox" else SCOPES)
    w = post(c, "/workers", dict(name="Remote", kind="vps")) if mode == "remote" else g.worker
    with pytest.raises(HTTPException):
        bind(c, who, text_executor(c, w, "Other worker"), key)


def test_only_pinned_gateway_can_use_core_and_operator_can_rotate_key(gateway):
    g = gateway
    c = g.c
    enable(g)
    event = message(g)
    h = headers(g.key["token"])
    params = dict(jsonrpc="2.0", id=1, method="tools/call", params=dict(name="check_alerts"))
    assert c.post("/mcp", headers=h, json=params).status_code == 401
    assert c.get(c.p + "/events", headers=h).status_code == 401
    assert c.post(policy.CORE_PATH, headers=h, json=params).status_code == 401
    assert (
        c.post(policy.CORE_PATH, headers={**h, policy.BINDING_HEADER: "other"}, json=params).status_code
        == 401
    )
    new = credential(c, g.ident)

    def request(key, body=params):
        return c.post(
            policy.CORE_PATH,
            headers={**headers(key["token"]), policy.BINDING_HEADER: g.cfg.pin},
            json=body,
        )

    assert request(new).status_code == 401
    assert not board(g)["items"][0]["fetched_at"]
    for method in ("events/list", "resources/list", "events/subscribe"):
        assert request(g.key, params | dict(method=method)).json()["error"]["code"] == -32601
    for name, args in (
        ("ack_event", {}),
        ("submit_task", dict(agent_id="other")),
        ("decide_approval", {}),
        ("check_alerts", dict(as_identity="dot")),
    ):
        result = request(g.key, params | dict(params=dict(name=name, arguments=args))).json()
        assert result.get("error") or result.get("result", {}).get("isError")
    with pytest.raises(HTTPException):
        bind(c, g.ident, g.target, new)
    assert not bind(c, g.ident, g.target, g.key)["changed"]
    assert bind(c, g.ident, g.target, new, g.key["id"])["changed"]
    assert request(g.key).status_code == 401
    assert event in request(new).text
    assert c.delete(c.p + "/credentials/" + new["id"]).is_success
    assert request(new).status_code == 401
    assert not board(g)["routes"][0]["available"]


@pytest.mark.parametrize("setting", ["peers", "push"])
def test_owner_cannot_opt_org_into_personal_delivery(gateway, setting):
    g = gateway
    res = g.c.put(g.c.p + "/alerts/routes/" + g.ident, json={"enabled": True, setting: True})
    assert res.status_code == 422
    enable(g)
    message(g)
    data = board(g)["routes"][0]
    assert data["boundary"] == "organization" and not data["can_send"]
    g.access = tokens(g)["access_token"]
    assert "error" in rpc(g, "events/list").json()
    assert "error" in attempted(
        g, "send_message", recipient_id=g.ident, request_id="ignored", text="ignored"
    )
    assert "error" in attempted(g, "check_alerts", as_identity="gemini-agent")
    assert "error" in attempted(g, "submit_task", **dispatch(g, boundary="personal"))
    assert "error" in attempted(
        g, "submit_task", **(dispatch(g) | {"agent_id": text_executor(g.c, g.worker, "second")})
    )
    assert "error" in attempted(g, "request_operation")
    assert "error" in attempted(g, "decide_approval")
    assert "error" in attempted(g, "get_logs")
    assert "error" in attempted(g, "list_message_recipients")
    assert call(g, "check_alerts")["pending"] == 1
    assert not call(g, "list_tasks")


def test_pagination_and_withdrawal(gateway):
    g = gateway
    g.access = tokens(g)["access_token"]
    enable(g)
    events = [message(g, key=f"sample-{n}") for n in range(3)]
    page = call(g, "check_alerts", limit=2)
    assert page["pending"] == 3 and page["has_more"]
    assert [i["event_id"] for i in page["items"]] == events[:2]
    page = call(g, "check_alerts", after=page["items"][-1]["seq"])
    assert not page["has_more"] and page["items"][0]["event_id"] == events[2]
    enable(g, enabled=False)
    enable(g)
    assert not call(g, "check_alerts")["items"]
    assert attempted(g, "ack_event", event_id=events[0])["result"]["isError"]
    assert all(r["retired_at"] and not r["received_at"] for r in board(g)["items"])


@pytest.mark.parametrize("change", ["disable", "remove-inbox", "role", "logout"])
def test_org_access_changes_take_effect_on_every_call(gateway, change):
    g = gateway
    g.access = tokens(g)["access_token"]
    enable(g)
    note = message(g)
    assert call(g, "check_alerts")["items"][0]["event_id"] == note
    c = g.c
    agent = c.p + "/agents/" + g.ident
    if change == "disable":
        assert c.put(agent + "/enabled", json={"enabled": False}).is_success
    elif change == "remove-inbox":
        assert c.put(agent + "/permissions", json={"permissions": ["read", "dispatch"]}).is_success
    elif change == "role":
        assert c.put(
            agent + "/profile", json=dict(role="reviewer", capabilities=[], models=[])
        ).is_success
    else:
        ref = g.state.manage("status")["grants"][0]["family"]
        assert g.state.manage("revoke", ref)["changed"]
        assert rpc(g, "tools/list").status_code == 401
        return
    assert "error" in attempted(g, "check_alerts")
    assert "error" in attempted(g, "ack_event", event_id=note)
    assert board(g)["items"][0]["retired_at"]


def test_fenced_restore_forgets_binding(gateway, tmp_path):
    g = gateway
    enable(g)
    message(g)
    info = maintenance.snapshot(g.c.store, "host")
    dest = tmp_path / "standby"
    maintenance.restore(
        g.c.store.settings.home / "backups" / info["file"],
        g.c.store.settings.home / "master.key",
        dest,
        sha256=info["sha256"],
    )
    with closing(sqlite3.connect(dest / "control.sqlite3")) as db:
        assert not db.execute("SELECT 1 FROM gemini_bindings").fetchone()
        assert not db.execute("SELECT 1 FROM alert_routes WHERE enabled=1").fetchone()
        assert not db.execute("SELECT 1 FROM alerts WHERE retired_at IS NULL").fetchone()


def test_public_surface_consent_and_code_flow(gateway):
    g = gateway
    client = g.client
    metadata = client.get("/.well-known/oauth-authorization-server").json()
    assert metadata["issuer"] == ORIGIN and "registration_endpoint" not in metadata
    for path in ["/.well-known/oauth-protected-resource", "/.well-known/oauth-protected-resource/mcp"]:
        assert client.get(path).json()["resource"] == ORIGIN + "/mcp"
    for path in [
        "/",
        "/oauth/register",
        "/healthz",
        "/api/v1/me",
        "/api/v1/gemini/mcp",
        "/mcp/",
        "/hooks/cloud",
    ]:
        assert client.get(path).status_code == 404
    assert client.post("/mcp", json={}).status_code == 401
    assert client.post("/mcp?key=ignored", json={}).status_code == 400
    for header in ({"Origin": "https://not.example.org"}, {"Host": "wrong.example.org"}):
        assert client.get("/.well-known/oauth-authorization-server", headers=header).status_code == 403
    q, p, form = authorize(g)
    for invalid in [
        dict(redirect_uri=CALLBACK + "/"),
        dict(client_id="other"),
        dict(scope="read"),
        dict(scope="read inbox dispatch approve"),
        dict(state=""),
        dict(resource=ORIGIN + "/admin"),
        dict(code_challenge_method="plain"),
        dict(code_challenge="short"),
    ]:
        assert client.get("/oauth/authorize", params=q | invalid).status_code == 400
    assert client.get("/oauth/authorize?state=a&state=b").status_code == 400
    assert confirm(g, p, origin="https://other.example.org").status_code == 403
    assert confirm(g, p | {"proof": secrets.token_urlsafe(32)}).status_code == 403
    pending = confirm(g, p)
    assert pending.status_code == 200 and "Waiting for the owner" in pending.text
    assert "no-store" in pending.headers["cache-control"]
    assert (
        confirm(g, p | dict(choice="deny"))
        .headers["location"]
        .startswith(CALLBACK + "?error=access_denied")
    )
    assert not g.state.manage("status")["requests"]
    with pytest.raises(ValueError):
        g.state.manage("approve", p["ref"])
    form = release(g)
    for change in (
        dict(client_secret="bad"),
        dict(resource=ORIGIN),
        dict(code_verifier=secrets.token_urlsafe(48)),
        dict(redirect_uri=CALLBACK + "?changed"),
        dict(scope="approve"),
    ):
        assert client.post("/oauth/token", data=form | change).status_code in (400, 401)
    secret = form.pop("client_secret")
    basic = base64.b64encode((g.cfg.client_id + ":" + secret).encode()).decode()
    assert (
        client.post(
            "/oauth/token",
            headers={"Authorization": "Basic " + basic},
            data=form | dict(client_secret=secret),
        ).status_code
        == 401
    )
    result = client.post("/oauth/token", headers={"Authorization": "Basic " + basic}, data=form)
    assert result.status_code == 200
    assert (
        client.post("/oauth/token", data=form | dict(client_secret=secret)).json()["error"]
        == "invalid_grant"
    )
    assert g.state.valid(result.json()["access_token"])


def test_parallel_exchange_rotation_replay_and_expiry(gateway):
    g = gateway
    form = release(g)
    with ThreadPoolExecutor(max_workers=4) as pool:
        attempts = list(pool.map(lambda _: g.client.post("/oauth/token", data=form), range(4)))
    assert sorted(r.status_code for r in attempts) == [200, 400, 400, 400]
    creds = next(r.json() for r in attempts if r.status_code == 200)
    other = tokens(g)
    refresh = dict(
        client_id=g.cfg.client_id,
        client_secret=g.secret,
        grant_type="refresh_token",
        refresh_token=creds["refresh_token"],
    )
    newer = tokens(g, refresh)
    assert not g.state.valid(creds["access_token"]) and g.state.valid(newer["access_token"])
    assert g.client.post("/oauth/token", data=refresh).json() == {"error": "invalid_grant"}
    assert not g.state.valid(newer["access_token"]) and g.state.valid(other["access_token"])
    with g.state.transaction() as db:
        db.execute("UPDATE grants SET access_until=?", (now() - 1,))
    assert not g.state.valid(other["access_token"])
    after = tokens(g, refresh | dict(refresh_token=other["refresh_token"]))
    assert g.state.valid(after["access_token"])
    with g.state.transaction() as db:
        db.execute("UPDATE grants SET access_until=0,refresh_until=0")
    assert (
        g.client.post(
            "/oauth/token", data=refresh | dict(refresh_token=after["refresh_token"])
        ).status_code
        == 400
    )


def test_two_approved_connections_share_receipts_but_revoke_independently(gateway):
    g = gateway
    enable(g)
    first = tokens(g)["access_token"]
    family = g.state.manage("status")["grants"][0]["family"]
    second = tokens(g)["access_token"]
    event = message(g)
    g.access = first
    assert call(g, "check_alerts")["items"][0]["event_id"] == event
    call(g, "ack_event", event_id=event)
    g.access = second
    assert call(g, "check_alerts")["pending"] == 0
    assert g.state.manage("revoke", family)["changed"]
    assert rpc(g, "tools/list", token=first).status_code == 401
    assert call(g, "whoami")["id"] == g.ident
    with g.state.transaction() as db:
        db.execute("UPDATE grants SET refresh_until=?", (now() - 1,))
    assert rpc(g, "tools/list").status_code == 401


def test_adoption_preserves_legacy_families_without_reauthorization(gateway, tmp_path):
    g = gateway
    path = tmp_path / "old.db"
    access = secrets.token_urlsafe(40)
    refresh = secrets.token_urlsafe(48)
    family = secrets.token_hex(8)
    # Reproduce the standalone three-table database independently of the packaged creator.
    with closing(sqlite3.connect(path)) as db, db:
        db.executescript("""
        CREATE TABLE consent (ref TEXT PRIMARY KEY,csrf TEXT,state TEXT,challenge TEXT,expires INTEGER,approved INTEGER);
        CREATE TABLE codes (hash TEXT PRIMARY KEY,challenge TEXT,expires INTEGER);
        CREATE TABLE grants (family TEXT PRIMARY KEY,access TEXT UNIQUE,refresh TEXT UNIQUE,access_until INTEGER,refresh_until INTEGER);
        """)
        db.execute(
            "INSERT INTO grants VALUES(?,?,?,?,?)",
            (family, digest(access), digest(refresh), now() + 600, now() + 3600),
        )
        db.execute("INSERT INTO codes VALUES(?,?,?)", (digest("code"), "demo", now() + 120))
    with pytest.raises(ValueError, match="adopt"):
        State(path, g.cfg)
    with pytest.raises(ValueError, match="pending"):
        State(path, g.cfg, adopt=True)
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("DELETE FROM codes")
    state = State(path, g.cfg, adopt=True)
    assert state.valid(access) and state.manage("status")["grants"][0]["family"] == family
    with pytest.raises(ValueError):
        State(path, g.cfg, adopt=True)
    for change in (
        dict(origin="https://other.example.org"),
        dict(client_id="another"),
        dict(secret_hash=digest("different")),
        dict(executor=g.ident, coordinator=g.target),
    ):
        with pytest.raises(ValueError, match="different"):
            State(path, replace(g.cfg, **change))
    g.state = State(path, g.cfg)
    with serve(g) as again:
        g.client = again
        g.access = access
        assert call(g, "whoami")["id"] == g.ident
        fresh = tokens(
            g,
            dict(
                grant_type="refresh_token",
                refresh_token=refresh,
                client_id=g.cfg.client_id,
                client_secret=g.secret,
            ),
        )
        assert not state.valid(access) and state.valid(fresh["access_token"])
    for token in (access, refresh, fresh["access_token"], fresh["refresh_token"], g.key["token"]):
        assert token.encode() not in path.read_bytes()


def test_gateway_config_and_restricted_port(gateway, tmp_path):
    g = gateway
    dest = tmp_path / "new"
    dest.mkdir(mode=0o700)
    keys = tmp_path / "operator.json"
    Profile.create(dest, keys, ORIGIN, g.c.pid, g.ident, g.target)
    data = json.loads(keys.read_text())
    assert data["client_secret"] not in (dest / "gateway.json").read_text()
    assert Profile.load(dest).secret_hash == digest(data["client_secret"])
    with pytest.raises(ValueError):
        Profile.create(dest, keys, ORIGIN, g.c.pid, g.ident, g.target)
    with pytest.raises(ValueError):
        replace(g.cfg, origin="http://bad.example.org")
    with pytest.raises(ValueError):
        create_gateway(g.state, g.key["token"], "https://external.example.org")
    keyfile = dest / "core.key"
    keyfile.write_text(g.key["token"])
    keyfile.chmod(0o644)
    with pytest.raises(ValueError):
        read_key(dest)
    keyfile.chmod(0o600)
    assert read_key(dest) == g.key["token"]
    dest.chmod(0o755)
    with pytest.raises(ValueError):
        State(dest / "bad.db", g.cfg)


def test_transport_shapes_and_fail_closed(gateway):
    g = gateway
    g.access = tokens(g)["access_token"]
    h = headers(g.access)
    assert g.client.get("/mcp", headers=h).status_code == 405
    assert g.client.post("/mcp", headers=h, content="test").status_code == 415
    assert g.client.post("/mcp", headers=h, json={"value": "x" * 262144}).status_code == 413
    res = g.client.post(
        "/mcp",
        headers=h | {"Content-Type": "application/json"},
        content='{"jsonrpc":"2.0","id":1,"id":2,"method":"ping"}',
    )
    assert res.json()["error"]["code"] == -32700
    for invalid in (b"NaN", b'"\\ud800"', b"1e309"):
        bad = g.client.post(
            "/mcp",
            headers=h | {"Content-Type": "application/json"},
            content=b'{"jsonrpc":"2.0","id":' + invalid + b',"method":"ping"}',
        )
        assert bad.json()["error"]["code"] == -32700
    assert (
        g.client.post(
            "/mcp", json={"jsonrpc": "2.0", "method": "notifications/initialized"}, headers=h
        ).status_code
        == 202
    )
    assert rpc(g, "resources/list").json()["result"]["resources"] == []
    assert rpc(g, "prompts/list").json()["result"]["prompts"] == []
    assert rpc(g, "tools/call", {"name": "whoami", "arguments": None}).json()["error"]["code"] == -32602
    assert rpc(g, "ping").json()["result"] == {}
    # Misconfiguration never switches to another organization identity or exposes a redirect body.
    g.client.app.state.transport = httpx.MockTransport(
        lambda req: httpx.Response(
            302, headers={"Location": "https://other.example.org"}, content=b"do-not-return"
        )
    )
    assert attempted(g, "whoami")["error"]["code"] == -32603
    g.client.app.state.transport = httpx.MockTransport(
        lambda req: httpx.Response(
            200,
            json={
                "jsonrpc": "2.0",
                "id": 12,
                "result": {
                    "content": [
                        {
                            "type": "text",
                            "text": json.dumps(
                                {"recipient_id": g.target, "project_id": g.c.pid, "items": ["ignored"]}
                            ),
                        }
                    ]
                },
            },
        )
    )
    out = attempted(g, "check_alerts")
    assert out["error"]["code"] == -32603 and "ignored" not in str(out)


@pytest.fixture
def renewal(gateway, tmp_path):
    pytest.importorskip("fcntl")
    from adc.gemini.renewal import renew

    g = gateway
    root = tmp_path / "key"
    root.mkdir(mode=0o700)
    (root / "private").mkdir(mode=0o700)
    key = root / "core.key"
    key.write_text(g.key["token"])
    key.chmod(0o640)
    profile = tmp_path / "rotation.json"
    profile.write_text(json.dumps(dict(project=g.c.pid, coordinator=g.ident, executor=g.target)))
    g.client.app.state.key = lambda: read_key(root)
    g.access = tokens(g)["access_token"]
    enable(g)
    return g, key, lambda force=True: renew(g.c.store.settings, profile, root, force=force)


def test_renewal_reloads_key_without_grant_or_receipt_changes(renewal):
    g, key, run = renewal
    event = message(g)
    assert not run(False)["rotated"] and key.read_text() == g.key["token"]
    with g.c.store.tx() as tx:
        tx.edit("credentials", g.key["id"], expires_at=now() + 86400)
    result = run(False)
    assert result["rotated"] and result["expires_at"] > now() + 89 * 86400
    assert key.read_text() != g.key["token"] and key.stat().st_mode & 0o777 == 0o640
    assert event == call(g, "check_alerts")["items"][0]["event_id"]
    call(g, "ack_event", event_id=event)
    assert run()["rotated"] and call(g, "check_alerts")["pending"] == 0
    with g.c.store.tx() as tx:
        assert tx.get("credentials", g.c.pid, g.key["id"])["revoked_at"]
        assert (
            tx.one("SELECT count(*) n FROM credentials WHERE subject=? AND revoked_at IS NULL", g.ident)[
                "n"
            ]
            == 1
        )


def test_renewal_recovers_failed_commit_and_process_interruption(renewal, monkeypatch):
    import adc.gemini.renewal as renewal_module

    g, key, run = renewal
    previous = key.parent / "private/adc.previous"
    sync = renewal_module.sync

    def disk_error(root):
        if previous.exists() and not previous.samefile(key):
            raise OSError("simulated IO failure")
        sync(root)

    with monkeypatch.context() as patch:
        patch.setattr(renewal_module, "sync", disk_error)
        with pytest.raises(OSError, match="simulated"):
            run()
    assert not previous.exists() and key.read_text() == g.key["token"]
    assert call(g, "whoami")["id"] == g.ident
    os.replace(key, previous)
    key.write_text("adc_agent_" + secrets.token_urlsafe(32))
    key.chmod(0o640)
    assert not run(False)["rotated"]
    assert not previous.exists() and key.read_text() == g.key["token"]
    assert call(g, "whoami")["id"] == g.ident


@pytest.mark.parametrize("reason", ["revocation", "fenced", "expired", "changed_key", "disabled"])
def test_renewal_never_restores_lost_authority(renewal, reason):
    g, key, run = renewal
    with g.c.store.tx() as tx:
        if reason == "revocation":
            tx.edit("credentials", g.key["id"], revoked_at=now())
        elif reason == "expired":
            tx.edit("credentials", g.key["id"], expires_at=now() - 1)
        elif reason == "disabled":
            tx.edit("agents", g.target, enabled=0)
        elif reason == "fenced":
            tx.set_meta("fenced", True)
        else:
            key.write_text("adc_agent_" + secrets.token_urlsafe(32))
    before = key.read_bytes()
    with pytest.raises(HTTPException):
        run()
    assert key.read_bytes() == before
    with g.c.store.tx() as tx:
        assert tx.one("SELECT count(*) n FROM credentials WHERE subject=?", g.ident)["n"] == 1


def test_racing_rotation_retries_only_if_denied_before_dispatch(renewal):
    g, key, run = renewal
    old = key.read_text()
    assert run()["rotated"]
    g.client.app.state.key = iter([old, key.read_text()]).__next__
    assert call(g, "whoami")["id"] == g.ident
    requests = []

    def unavailable(request):
        requests.append(request)
        return httpx.Response(503)

    g.client.app.state.transport = httpx.MockTransport(unavailable)
    g.client.app.state.key = iter([old, key.read_text()]).__next__
    assert attempted(g, "submit_task", **dispatch(g))["error"]["code"] == -32603
    assert len(requests) == 1
