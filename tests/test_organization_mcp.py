"""Exercise a separate, contact-only organization MCP resource. Never follow vendor redirects."""

import json
import secrets
from dataclasses import replace
from urllib.parse import parse_qs, urlsplit

import pytest
from conftest import post
from fastapi.testclient import TestClient
from test_personal_mcp import CALLBACK, HOST, PRIVATE, PUBLIC, WHO, begin, callback

from adc import enterprise, transfer
from adc.config import Settings
from adc.main import create_app
from adc.mcp_policy import CONTACT_SCOPE
from adc.network import EVENTS, ISSUER, RESOURCE, WORKER
from adc.security import uid

CLIENTS = {"dot": "chatgpt", "duet": "cowork"}


def provision(tmp_path):
    cfg = Settings(tmp_path, run_background=False)
    init = create_app(cfg)
    headers = {"X-ADC-Client": "tests"}
    with TestClient(init, base_url=PRIVATE, headers=headers) as c:
        store = init.state.store
        base = c.post(
            "/api/v1/setup",
            json={
                "name": "Owner",
                "project": "Standard",
                "code": store.setup_code(),
                "password": secrets.token_hex(24),
            },
        ).json()["project_id"]
        with store.tx() as tx:
            pid = enterprise.sandbox(tx, transfer.host_owner(tx, base), "Empty rehearsal")["project_id"]
        p = "/api/v1/projects/" + pid
        ids = {a["provider"]: a["id"] for a in c.get(p + "/agents").json() if a["provider"] in CLIENTS}
        for agent in ids.values():
            assert c.put(p + "/agents/" + agent + "/enabled", json={"enabled": True}).is_success
        cfg = replace(
            cfg,
            network_mode="hybrid",
            mcp_origin=HOST,
            organization_project=pid,
            organization_dot=ids["dot"],
            organization_duet=ids["duet"],
        )
        cookies = c.cookies
    return cfg, headers, cookies, base


@pytest.fixture
def org(tmp_path):
    cfg, headers, cookies, base = provision(tmp_path)
    app = create_app(cfg)
    with TestClient(
        app, base_url=PRIVATE, headers=headers, cookies=cookies, follow_redirects=False
    ) as c:
        c.pid = cfg.organization_project
        c.p = "/api/v1/projects/" + c.pid
        c.store = app.state.store
        c.standard = base
        c.ids = cfg.organization_contacts
        yield c


def starts(c, k):
    path, form = begin(c, CLIENTS[k], scope=CONTACT_SCOPE)
    data = c.get(path).json()
    assert data["providers"] == [k] and data["provider"] == k
    assert data["contact"] == {"project_id": c.pid, "agent_id": c.ids[k]}
    assert data["scopes"] == [CONTACT_SCOPE]
    choice = {"project_id": c.pid, "agent_id": c.ids[k], "allow": True}
    return path, choice, form


def approved(c, k):
    path, choice, form = starts(c, k)
    r = c.post(path, json=choice)
    assert r.status_code == 200, r.text
    assert c.post(path, json=choice).status_code == 400
    form["code"] = callback(r.json()["redirect"], CLIENTS[k])["code"][0]
    return form


def token(c, form):
    res = c.post(HOST + "/oauth/token", data=form)
    assert res.status_code == 200 and res.headers["cache-control"] == "no-store", res.text
    data = res.json()
    assert data["scope"] == CONTACT_SCOPE and 0 < data["expires_in"] <= 900
    return {"Authorization": "Bearer " + data["access_token"]}, {
        "client_id": form["client_id"],
        "grant_type": "refresh_token",
        "resource": PUBLIC,
        "refresh_token": data["refresh_token"],
    }


def pair(c, k):
    return token(c, approved(c, k))


def rpc(c, auth, method, params=None):
    res = c.post(
        PUBLIC, headers=auth, json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}}
    )
    assert res.status_code == 200, res.text
    return res.json()


def call(c, auth, name, **args):
    data = rpc(c, auth, "tools/call", {"name": name, "arguments": args})["result"]
    assert not data["isError"]
    return json.loads(data["content"][0]["text"])


def status(c, k):
    report = c.get(c.p + "/enterprise").json()
    assert report["contact"]["resource"] == PUBLIC and report["contact"]["scope"] == CONTACT_SCOPE
    return next(a for a in report["contact"]["clients"] if a["provider"] == k)


def change(c, k, action="probe"):
    return post(c, "/enterprise/contact/" + k, {"action": action, "binding": status(c, k)["binding"]})


def rejected(c, auth, event):
    res = rpc(c, auth, "tools/call", {"name": "ack_event", "arguments": {"event_id": event}})
    assert res["result"]["isError"]


def test_separate_config(tmp_path, monkeypatch):
    cfg, _, _, _ = provision(tmp_path)
    assert cfg.private_mcp and cfg.mcp_redirects == tuple(CALLBACK.values())
    assert not Settings(tmp_path).organization_project
    for values in (
        {"organization_dot": ""},
        {"organization_duet": cfg.organization_dot},
        {"organization_project": "unbound"},
        {"organization_project": ""},
        {"personal_clients": ("chatgpt",)},
        {"oauth_redirects": tuple(CALLBACK.values())},
        {"mcp_event_hosts": ("receiver.example.org",)},
        {"origin": "https://panel.example.org"},
        {"mcp_origin": PRIVATE},
        {"mcp_origin": "https://localhost:8080"},
        {"events_origin": "https://separate.example.org"},
        {"worker_origin": "https://worker.example.org"},
        {"network_mode": "auto"},
    ):
        with pytest.raises(ValueError):
            replace(cfg, **values)
    for k, v in {
        "MCP_ORGANIZATION_DOT": cfg.organization_dot,
        "MCP_ORGANIZATION_DUET": cfg.organization_duet,
        "MCP_ORGANIZATION_PROJECT": cfg.organization_project,
        "NETWORK_MODE": "hybrid",
        "MCP_ORIGIN": HOST,
    }.items():
        monkeypatch.setenv("ADC_" + k, v)
    assert Settings.load().organization_contacts == cfg.organization_contacts


def test_registration_resource_and_no_control_routes(org):
    c = org
    for p in (RESOURCE, ISSUER):
        assert c.get(HOST + p).json()["scopes_supported"] == [CONTACT_SCOPE]
        assert c.get(p).status_code == 404
    for path in ("/", "/healthz", c.p + "/agents", c.p + "/enterprise", "/api/v1/me", EVENTS, WORKER):
        assert c.get(HOST + path).status_code == 404
    for uris in ([*CALLBACK.values()], ["https://claude.ai/other"], [CALLBACK["chatgpt"] + "?query"]):
        assert c.post(HOST + "/oauth/register", json={"redirect_uris": uris}).status_code == 400
    assert c.post(PUBLIC, json=WHO).status_code == 401
    assert CONTACT_SCOPE in c.post(PUBLIC, json=WHO).headers["www-authenticate"]
    for change_, error in [
        ({"scope": "read inbox"}, "invalid_scope"),
        ({"scope": "org.contact approve"}, "invalid_scope"),
        ({"scope": "dispatch"}, "invalid_scope"),
        ({"scope": ""}, "invalid_scope"),
        ({"scope": CONTACT_SCOPE, "resource": PRIVATE + "/mcp"}, "invalid_target"),
        ({"scope": CONTACT_SCOPE, "code_challenge_method": "plain"}, "invalid_request"),
    ]:
        url, form = begin(c, "chatgpt", **change_)
        assert not form and parse_qs(urlsplit(url).query)["error"] == [error]


@pytest.mark.parametrize("k", CLIENTS)
def test_pin_and_exchange(org, k):
    c = org
    path, choice, form = starts(c, k)
    other = c.ids["dot" if k == "duet" else "duet"]
    for bad in [{"agent_id": other}, {"alternate_agent_id": other}, {"project_id": c.standard}]:
        assert c.post(path, json=choice | bad).status_code in (403, 404)
    duplicate = post(
        c,
        "/agents",
        {
            "name": "Other",
            "provider": k,
            "role": "coordinator",
            "account": "fresh",
            "boundary": "organization",
            "permissions": ["read", "inbox"],
        },
    )
    assert c.post(path, json=choice | {"agent_id": duplicate["id"]}).status_code == 403
    form["code"] = callback(c.post(path, json=choice).json()["redirect"], CLIENTS[k])["code"][0]
    for bad in (
        {"code_verifier": "x" * 60},
        {"scope": "org.contact dispatch"},
        {"client_id": uid("client")},
        {"resource": PRIVATE + "/mcp"},
        {"redirect_uri": CALLBACK["chatgpt" if k == "duet" else "cowork"]},
    ):
        assert c.post(HOST + "/oauth/token", data=form | bad).status_code == 400
    auth, _ = token(c, form)
    assert c.post(HOST + "/oauth/token", data=form).status_code == 400
    new_path, new_choice, _ = starts(c, k)
    assert c.post(new_path, json=new_choice).status_code == 409
    assert set(rpc(c, auth, "initialize")["result"]["capabilities"]) == {"tools"}
    assert rpc(c, auth, "ping")["result"] == {}
    assert call(c, auth, "whoami") == {
        "id": c.ids[k],
        "provider": k,
        "project_id": c.pid,
        "role": "coordinator",
        "kind": "agent",
        "pilots_only": True,
        "boundary": "organization",
        "grants": [CONTACT_SCOPE],
        "connection_mode": "organization_contact",
    }
    tools = rpc(c, auth, "tools/list")["result"]["tools"]
    assert {t["name"] for t in tools} == {"list_inbox", "ack_event", "whoami"}
    assert all(t["securitySchemes"] == [{"type": "oauth2", "scopes": [CONTACT_SCOPE]}] for t in tools)
    assert all("as_identity" not in t["inputSchema"]["properties"] for t in tools)
    assert not any(a["eligible"] for a in c.get(c.p + "/enterprise").json()["team"])
    assert not c.get("/api/v1/projects/" + c.standard + "/enterprise").json()["contact"]


def test_separate_inboxes_and_exact_receipt(org):
    c = org
    dot, _ = pair(c, "dot")
    duet, _ = pair(c, "duet")
    generic = post(c, "/agents/" + c.ids["dot"] + "/ping")["id"]
    assert call(c, dot, "list_inbox") == call(c, duet, "list_inbox") == []
    rejected(c, dot, generic)
    ids = {k: change(c, k)["probe"]["id"] for k in CLIENTS}
    assert ids["duet"] != ids["dot"] and change(c, "dot")["probe"]["id"] == ids["dot"]
    rejected(c, duet, ids["dot"])
    rejected(c, dot, ids["duet"])
    for auth, k in ((dot, "dot"), (duet, "duet")):
        [msg] = call(c, auth, "list_inbox")
        assert (
            msg["id"] == ids[k] and msg["type"] == "organization.probe" and msg["agent_id"] == c.ids[k]
        )
        assert msg["received_at"] is None and msg["project_id"] == c.pid
        assert set(msg) == {"id", "at", "expires_at", "type", "agent_id", "project_id", "received_at"}
        for _ in range(2):
            assert call(c, auth, "ack_event", event_id=ids[k]) == {"received": ids[k]}
        assert call(c, auth, "list_inbox") == []
        assert status(c, k)["probe"]["received_at"]
    with c.store.tx(write=False) as tx:
        assert tx.one("SELECT COUNT(*) AS n FROM receipts")["n"] == 2
        assert tx.one("SELECT COUNT(*) AS n FROM events WHERE type='organization.received'")["n"] == 2
        for table in (
            "tasks",
            "approvals",
            "connections",
            "actions",
            "deliveries",
            "subscriptions",
            "tool_grants",
        ):
            assert not tx.one("SELECT 1 FROM " + table)
    assert change(c, "dot")["probe"]["id"] != ids["dot"]
    rejected(c, dot, ids["dot"])


def test_surface_is_stateless_and_separate(org):
    c = org
    auth, _ = pair(c, "dot")
    for name in (
        "submit_task",
        "start_pilot",
        "get_task",
        "decide_approval",
        "pending_approvals",
        "request_operation",
        "list_agents",
        "continue_session",
        "check_alerts",
        "list_assigned_pilots",
        "claim_task",
        "send_message",
    ):
        assert rpc(c, auth, "tools/call", {"name": name})["error"]["code"] == -32602
    for method in (
        "resources/list",
        "resources/read",
        "resources/subscribe",
        "events/list",
        "events/subscribe",
        "sampling/createMessage",
    ):
        assert rpc(c, auth, method)["error"]["code"] == -32601
    for args in ({"as_identity": "dot"}, {"as_identity": "duet"}, {"alternate_agent_id": c.ids["dot"]}):
        assert "error" in rpc(c, auth, "tools/call", {"name": "whoami", "arguments": args})
    for method in ("GET", "DELETE"):
        assert c.request(method, PUBLIC, headers=auth).status_code == 405
    assert c.post(PUBLIC, json=WHO, headers=auth | {"Origin": PRIVATE}).status_code == 403
    assert c.post(PUBLIC, json=WHO, headers=auth | {"Host": "foreign.example.org"}).status_code == 400
    assert c.post("/mcp", json=WHO, headers=auth).status_code == 401
    assert c.get(c.p + "/agents", headers=auth).status_code in (401, 403)
    local = post(
        c,
        "/credentials",
        {"label": "private", "agent_id": c.ids["dot"], "permissions": ["read", "inbox"]},
    )
    header = {"Authorization": "Bearer " + local["token"]}
    assert c.post(PUBLIC, json=WHO, headers=header).status_code == 401
    assert c.post("/mcp", json=WHO, headers=header).is_success
    expected = status(c, "dot")["binding"]
    path = c.p + "/enterprise/contact/dot"
    assert c.post(path, json={"action": "probe", "binding": expected}, headers=header).status_code in (
        401,
        403,
    )
    assert c.post(path, json={"action": "probe", "binding": expected}, headers=auth).status_code in (
        401,
        403,
    )
    challenge = change(c, "dot")["probe"]["id"]
    normal = c.post(
        "/mcp",
        json=WHO | {"params": {"name": "ack_event", "arguments": {"event_id": challenge}}},
        headers=header,
    )
    assert normal.json()["result"]["isError"]
    assert not status(c, "dot")["probe"]["received_at"]
    assert not c.post(
        c.p + "/enterprise/contact/dot", json={"action": "probe", "binding": "other"}
    ).is_success


def test_rotation_replay_and_owner_revoke(org, monkeypatch):
    import adc.organization as contacts

    c = org
    dot, frm = pair(c, "dot")
    duet, second = pair(c, "duet")
    probe = change(c, "dot")["probe"]["id"]
    before = status(c, "dot")
    assert (
        c.post(HOST + "/oauth/token", data=frm | {"client_id": second["client_id"]}).status_code == 400
    )
    renewed, frm2 = token(c, frm)
    assert c.post(PUBLIC, json=WHO, headers=dot).status_code == 401
    assert call(c, renewed, "list_inbox")[0]["id"] == probe
    assert status(c, "dot")["binding"] == before["binding"]
    assert status(c, "dot")["expires_at"] <= before["expires_at"] + 1
    assert c.post(HOST + "/oauth/token", data=frm).status_code == 400
    assert c.post(PUBLIC, json=WHO, headers=renewed).status_code == 401
    assert c.post(HOST + "/oauth/token", data=frm2).status_code == 400
    assert not status(c, "dot")["paired"] and call(c, duet, "whoami")["provider"] == "duet"
    new, _ = pair(c, "dot")
    assert call(c, new, "list_inbox") == []
    rejected(c, new, probe)
    assert (
        c.post(
            c.p + "/enterprise/contact/dot", json={"binding": before["binding"], "action": "disconnect"}
        ).status_code
        == 409
    )
    expiring = change(c, "dot")["probe"]
    with monkeypatch.context() as m:
        m.setattr(contacts, "now", lambda: expiring["expires_at"])
        rejected(c, new, expiring["id"])
        assert call(c, new, "list_inbox") == []
    assert not change(c, "duet", "disconnect")["paired"]
    assert c.post(PUBLIC, json=WHO, headers=duet).status_code == 401
    assert c.post(HOST + "/oauth/token", data=second).status_code == 400
    assert call(c, new, "whoami")["provider"] == "dot"


def test_recheck_identity_and_project_before_use(org):
    from adc.mcp_policy import grant_allowed

    c = org
    auth, frm = pair(c, "duet")
    cfg = c.store.settings
    with c.store.tx() as tx:
        agent = tx.get("agents", c.pid, c.ids["duet"])
    for bad in (
        {"id": uid("agt")},
        {"project_id": uid("prj")},
        {"role": "reviewer"},
        {"provider": "dot"},
        {"enabled": False},
        {"adapter": "text"},
        {"boundary": "personal"},
        {"permissions": ["approve"]},
        {"connection_id": "link"},
        {"worker_id": "worker"},
    ):
        assert not grant_allowed(cfg, [CALLBACK["cowork"]], agent | bad, [CONTACT_SCOPE])
    generic = replace(
        cfg,
        organization_project="",
        organization_dot="",
        organization_duet="",
        oauth_redirects=tuple(CALLBACK.values()),
    )
    assert not grant_allowed(generic, [CALLBACK["cowork"]], agent, [CONTACT_SCOPE])
    assert not grant_allowed(cfg, [CALLBACK["cowork"]], agent, ["read", "inbox"])
    with c.store.tx() as tx:
        tx.set_meta("enterprise.pilots_only." + c.pid, False)
    assert c.post(PUBLIC, json=WHO, headers=auth).status_code == 403
    assert c.post(HOST + "/oauth/token", data=frm).status_code == 400
    with c.store.tx() as tx:
        tx.set_meta("enterprise.pilots_only." + c.pid, True)
    assert c.put(c.p + "/agents/" + c.ids["duet"] + "/enabled", json={"enabled": False}).is_success
    assert c.post(PUBLIC, json=WHO, headers=auth).status_code == 401
    assert c.post(HOST + "/oauth/token", data=frm).status_code == 400


@pytest.mark.parametrize("field", ["role", "inbox"])
def test_reverting_a_profile_change_never_restores_pairing(org, field):
    c = org
    auth, refresh = pair(c, "dot")
    path = c.p + "/agents/" + c.ids["dot"]
    if field == "role":
        for role in ("reviewer", "coordinator"):
            assert c.put(
                path + "/profile", json={"role": role, "capabilities": [], "models": []}
            ).is_success
    else:
        for grants in (["read", "approve"], ["read", "approve", "inbox"]):
            assert c.put(path + "/permissions", json={"permissions": grants}).is_success
    assert c.post(PUBLIC, json=WHO, headers=auth).status_code == 401
    assert not status(c, "dot")["paired"]
    assert c.post(HOST + "/oauth/token", data=refresh).status_code == 400


def test_only_latest_consent_code_and_owner_denial(org):
    c = org
    before = approved(c, "dot")
    current = approved(c, "dot")
    assert c.post(HOST + "/oauth/token", data=before).status_code == 400
    auth, _ = token(c, current)
    assert call(c, auth, "whoami")["provider"] == "dot"
    a = next(a for a in c.get(c.p + "/agents").json() if a["id"] == c.ids["dot"])
    evidence = a["client_access"]
    assert evidence["state"] == "seen" and evidence["oauth_modes"] == ["contact"]
    assert not any(v for key, v in evidence.items() if key.startswith("can_"))
    path, choice, _ = starts(c, "duet")
    reject = c.post(path, json=choice | {"allow": False})
    assert callback(reject.json()["redirect"], "cowork")["error"] == ["access_denied"]
    assert not status(c, "duet")["paired"]


def test_no_client_scope_defaults_to_only_contact(org):
    from test_personal_mcp import registration

    from adc.protocols.authorization import pkce

    c = org
    client = registration(c, "cowork")
    start = c.get(
        HOST + "/oauth/authorize",
        params={
            "client_id": client,
            "redirect_uri": CALLBACK["cowork"],
            "response_type": "code",
            "state": "a",
            "code_challenge_method": "S256",
            "code_challenge": pkce(secrets.token_urlsafe(48)),
            "resource": PUBLIC,
        },
    )
    consent = parse_qs(urlsplit(start.headers["location"]).query)["consent"][0]
    path = "/api/v1/consent/" + consent
    assert c.get(path).json()["scopes"] == [CONTACT_SCOPE]
    api_key = post(
        c,
        "/credentials",
        {"label": "agent test", "agent_id": c.ids["duet"], "permissions": ["read", "inbox"]},
    )["token"]
    assert c.get(path, headers={"Authorization": "Bearer " + api_key}).status_code in (401, 403)


def test_refresh_never_extends_pairing(org, monkeypatch):
    import adc.security as sec

    c = org
    auth, frm = pair(c, "duet")
    before = status(c, "duet")["expires_at"]
    with monkeypatch.context() as m:
        m.setattr(sec.time, "time", lambda: before - 20)
        assert c.post(PUBLIC, json=WHO, headers=auth).status_code == 401
        renewed, next_frm = token(c, frm)
        assert call(c, renewed, "whoami")["provider"] == "duet"
        with c.store.tx(write=False) as tx:
            assert (
                tx.one(
                    "SELECT MAX(expires_at) AS deadline FROM credentials WHERE kind IN ('mcp','refresh')"
                )["deadline"]
                == before
            )
        m.setattr(sec.time, "time", lambda: before)
        assert c.post(PUBLIC, json=WHO, headers=renewed).status_code == 401
        assert c.post(HOST + "/oauth/token", data=next_frm).status_code == 400


@pytest.mark.parametrize("key", ["PROJECT", "DOT", "DUET"])
def test_stdio_stays_private_even_with_partial_settings(key, monkeypatch):
    from argparse import Namespace

    from adc import cli
    from adc.protocols import mcp

    monkeypatch.setenv("ADC_MCP_ORGANIZATION_" + key, "incomplete")
    monkeypatch.setenv("ADC_MCP_ORIGIN", HOST)
    monkeypatch.setenv("ADC_ORIGIN", PRIVATE)
    with pytest.raises(ValueError, match="private loopback"):
        mcp.stdio(HOST)
    monkeypatch.setattr(cli, "stdio", lambda u: u)
    assert cli.run(Namespace(cmd="mcp", origin=None)) == PRIVATE
