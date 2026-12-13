"""Personal cloud coordinators use separate consent, exact callbacks and a limited public route."""

import json
import secrets
from dataclasses import replace
from urllib.parse import parse_qs, urlsplit

import pytest
from conftest import post
from fastapi.testclient import TestClient

from adc.config import Settings
from adc.main import create_app
from adc.network import EVENTS, ISSUER, RESOURCE, WORKER
from adc.protocols.authorization import pkce

HOST = "https://mcp.example.org"
PUBLIC = HOST + "/mcp"
PRIVATE = "http://127.0.0.1:8787"
CALLBACK = {
    "chatgpt": "https://chatgpt.com/connector_platform_oauth_redirect",
    "cowork": "https://claude.ai/api/mcp/auth_callback",
}
SCOPES = ["dispatch", "inbox", "read"]
LIST = {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}
WHO = {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "whoami"}}


@pytest.fixture
def personal(tmp_path):
    cfg = Settings(
        tmp_path,
        network_mode="hybrid",
        mcp_origin=HOST,
        personal_clients=tuple(CALLBACK),
        run_background=False,
    )
    app = create_app(cfg)
    with TestClient(
        app, base_url=PRIVATE, headers={"X-ADC-Client": "tests"}, follow_redirects=False
    ) as api:
        api.store = app.state.store
        api.pid = api.post(
            "/api/v1/setup",
            json={
                "name": "Owner",
                "password": secrets.token_hex(24),
                "project": "Demo",
                "code": api.store.setup_code(),
            },
        ).json()["project_id"]
        api.p = "/api/v1/projects/" + api.pid
        yield api


def identity(c, provider, **overrides):
    body = {"name": provider.title(), "provider": provider, "role": "coordinator", "account": "demo"}
    return post(c, "/agents", {**body, **overrides})["id"]


def registration(c, provider):
    # The submitted name is untrusted. Only the registered redirect selects a policy.
    body = {
        "client_name": "Other vendor",
        "redirect_uris": [CALLBACK[provider]],
        "token_endpoint_auth_method": "none",
        "response_types": ["code"],
        "grant_types": ["authorization_code", "refresh_token"],
    }
    output = c.post(HOST + "/oauth/register", json=body)
    assert output.status_code == 201
    return output.json()["client_id"]


def begin(c, provider, **changes):
    verifier = secrets.token_urlsafe(48)
    shared = {
        "client_id": registration(c, provider),
        "redirect_uri": CALLBACK[provider],
        "resource": PUBLIC,
    }
    params = {
        **shared,
        "scope": " ".join(SCOPES),
        "code_challenge": pkce(verifier),
        "code_challenge_method": "S256",
        "response_type": "code",
        "state": "opaque + & state",
        **changes,
    }
    response = c.get(HOST + "/oauth/authorize", params=params)
    assert response.status_code == 303
    url = response.headers["location"]
    if url.startswith(PRIVATE + "/?consent="):
        pending = parse_qs(urlsplit(url).query)["consent"][0]
        return "/api/v1/consent/" + pending, {
            **shared,
            "grant_type": "authorization_code",
            "code_verifier": verifier,
        }
    return url, None


def callback(url, provider):
    assert url.partition("?")[0] == CALLBACK[provider]
    query = parse_qs(urlsplit(url).query)
    assert query["iss"] == [HOST] and query["state"] == ["opaque + & state"]
    return query


def approve(c, path, agent):
    return c.post(path, json={"agent_id": agent, "project_id": c.pid, "allow": True})


def get_pair(c, provider, agent):
    path, form = begin(c, provider)
    data = callback(approve(c, path, agent).json()["redirect"], provider)
    form["code"] = data["code"][0]
    response = c.post(HOST + "/oauth/token", data=form)
    assert response.status_code == 200 and response.headers["cache-control"] == "no-store"
    assert c.post(HOST + "/oauth/token", data=form).status_code == 400
    pair = response.json()
    assert pair["scope"].split() == SCOPES
    return {"Authorization": "Bearer " + pair["access_token"]}, {
        "grant_type": "refresh_token",
        "resource": PUBLIC,
        "client_id": form["client_id"],
        "refresh_token": pair["refresh_token"],
    }


def test_personal_config_is_opt_in_and_separate(tmp_path, monkeypatch):
    cfg = Settings(tmp_path, personal_clients=("chatgpt",), mcp_origin=HOST, network_mode="hybrid")
    assert cfg.events_base == cfg.worker_base == cfg.origin == PRIVATE
    assert cfg.mcp_redirects == (CALLBACK["chatgpt"],) and cfg.private_mcp
    for extra in [
        {"personal_clients": ("dot",)},
        {"personal_clients": ("cowork", "cowork")},
        {"mcp_origin": ""},
        {"mcp_origin": "https://localhost"},
        {"oauth_redirects": (CALLBACK["cowork"],)},
        {"events_origin": HOST},
        {"events_origin": "http://127.0.0.1:9400"},
        {"worker_origin": HOST},
    ]:
        with pytest.raises(ValueError):
            replace(cfg, **extra)
    other = replace(cfg, origin="https://admin.example.org")
    assert not other.private_mcp
    for key, value in {
        "ADC_NETWORK_MODE": "hybrid",
        "ADC_MCP_ORIGIN": HOST,
        "ADC_MCP_PERSONAL_CLIENTS": "chatgpt, cowork",
        "ADC_MCP_REDIRECTS": "",
    }.items():
        monkeypatch.setenv(key, value)
    assert Settings.load().mcp_redirects == tuple(CALLBACK.values())


def test_cloud_discovery_and_private_bearer_are_separate(personal):
    c = personal
    account = c.get("/api/v1/me").json()
    assert account["private_mcp"] and account["personal_clients"] == list(CALLBACK)
    for url in [
        "/",
        "/healthz",
        "/readyz",
        WORKER,
        EVENTS,
        "/api/v1/me",
        "/oauth/callback",
        "/api/v1/login",
    ]:
        assert c.get(HOST + url).status_code == 404
    for url in [ISSUER, RESOURCE, "/oauth/authorize"]:
        assert c.get(url).status_code == 404
    assert c.get(EVENTS).is_success and c.get(WORKER).is_success
    assert c.post("/mcp", json=LIST).headers["www-authenticate"] == "Bearer"
    challenge = c.post(PUBLIC, json=LIST)
    assert challenge.status_code == 401
    assert HOST + RESOURCE in challenge.headers["www-authenticate"]
    assert 'scope="dispatch inbox read"' in challenge.headers["www-authenticate"]
    metadata = c.get(HOST + RESOURCE).json()
    assert metadata == c.get(HOST + "/.well-known/oauth-protected-resource").json()
    assert metadata["resource"] == PUBLIC and metadata["authorization_servers"] == [HOST]
    server = c.get(HOST + ISSUER).json()
    assert server["issuer"] == HOST and server["authorization_response_iss_parameter_supported"]
    assert server["scopes_supported"] == metadata["scopes_supported"] == SCOPES
    assert server["token_endpoint_auth_methods_supported"] == ["none"]
    assert server["code_challenge_methods_supported"] == ["S256"]
    dot = identity(c, "dot")
    key = post(c, "/credentials", {"agent_id": dot, "permissions": SCOPES, "label": "private"})["token"]
    headers = {"Authorization": "Bearer " + key}
    for method in ["GET", "POST", "DELETE"]:
        assert c.request(method, PUBLIC, headers=headers, json=WHO).status_code == 401
    assert not c.get(c.p + "/agents").json()[0]["last_seen"]
    local = c.post("/mcp", json=WHO, headers=headers).json()["result"]
    assert json.loads(local["content"][0]["text"])["provider"] == "dot"


@pytest.mark.parametrize("provider", CALLBACK)
def test_callback_selects_only_matching_personal_coordinator(personal, provider):
    c = personal
    path, form = begin(c, provider)
    assert c.get(HOST + path).status_code == 404
    info = c.get(path).json()
    assert info["provider"] == provider and info["redirect_uri"] == CALLBACK[provider]
    assert info["scopes"] == SCOPES and "challenge" not in info
    other = next(p for p in CALLBACK if p != provider)
    wrong = [identity(c, p) for p in (other, "dot", "duet")]
    wrong.append(identity(c, provider, name="Office", boundary="organization"))
    wrong.append(identity(c, provider, name="Executor", role="executor", permissions=SCOPES))
    wrong.append(identity(c, provider, name="Reader", permissions=["read"]))
    for agent in wrong:
        assert approve(c, path, agent).status_code == 403
    assert approve(c, path, None).status_code == 422
    agent = identity(c, provider)
    result = callback(approve(c, path, agent).json()["redirect"], provider)
    assert set(result) == {"state", "iss", "code"}
    assert approve(c, path, agent).status_code == 400
    form["code"] = result["code"][0]
    for bad in [
        {"resource": PRIVATE + "/mcp"},
        {"redirect_uri": CALLBACK[other]},
        {"client_id": registration(c, other)},
        {"code_verifier": "x" * 48},
    ]:
        assert c.post(HOST + "/oauth/token", data={**form, **bad}).status_code == 400
    pair = c.post(HOST + "/oauth/token", data=form).json()
    headers = {"Authorization": "Bearer " + pair["access_token"]}
    who = c.post(PUBLIC, json=WHO, headers=headers).json()["result"]
    actual = json.loads(who["content"][0]["text"])
    assert actual["id"] == agent and actual["provider"] == provider and actual["grants"] == SCOPES
    assert c.post("/mcp", json=WHO, headers=headers).status_code == 401
    assert c.get(c.p + "/agents", headers=headers).status_code == 401
    tools = c.post(PUBLIC, json=LIST, headers=headers).json()["result"]["tools"]
    visible = {t["name"] for t in tools}
    assert {"submit_task", "list_agents", "ack_event", "get_task"} <= visible
    assert visible.isdisjoint(
        {
            "report_blocker",
            "update_blocker",
            "list_blockers",
            "get_plan",
            "launch_plan",
            "propose_plan",
            "rebuild_plan",
            "withdraw_plan",
        }
    )
    assert not visible.intersection(
        {"claim_task", "report_run", "decide_approval", "list_integrations", "request_operation"}
    )


@pytest.mark.parametrize("provider", CALLBACK)
def test_denial_is_explicit_and_binds_the_issuer_without_an_agent(personal, provider):
    c = personal
    path, _ = begin(c, provider)
    redirect = c.post(path, json={"allow": False, "project_id": c.pid}).json()["redirect"]
    result = callback(redirect, provider)
    assert result["error"] == ["access_denied"] and "code" not in result
    assert c.get(path).status_code == 400
    with c.store.tx(write=False) as tx:
        assert not tx.one("SELECT 1 FROM oauth_states WHERE purpose='code'")


def test_registration_is_exact_and_never_combines_profiles(personal):
    c = personal
    uri = CALLBACK["chatgpt"]
    for redirects in [
        [uri + "?iss=bad"],
        [uri + "/"],
        [uri + "#"],
        [uri, uri],
        list(CALLBACK.values()),
        ["http://localhost:9999/callback"],
        [uri.replace("chatgpt.com", "other.example.org")],
    ]:
        assert c.post(HOST + "/oauth/register", json={"redirect_uris": redirects}).status_code == 400
    cid = registration(c, "chatgpt")
    params = {
        "client_id": cid,
        "resource": PUBLIC,
        "redirect_uri": CALLBACK["cowork"],
        "state": "sample",
        "response_type": "code",
        "code_challenge_method": "S256",
        "code_challenge": pkce("z" * 44),
    }
    denied = c.get(HOST + "/oauth/authorize", params=params)
    assert denied.status_code == 400 and "location" not in denied.headers


@pytest.mark.parametrize(
    ("change", "error"),
    [
        ({"scope": "approve read"}, "invalid_scope"),
        ({"scope": "execute"}, "invalid_scope"),
        ({"scope": "tools"}, "invalid_scope"),
        ({"code_challenge_method": "plain"}, "invalid_request"),
        ({"resource": PRIVATE + "/mcp"}, "invalid_target"),
        ({"response_type": "token"}, "unsupported_response_type"),
    ],
)
def test_authorization_errors_have_iss_without_consent(personal, change, error):
    redirect, form = begin(personal, "cowork", **change)
    assert form is None and callback(redirect, "cowork")["error"] == [error]


@pytest.mark.parametrize("change", ["role", "client", "disabled"])
def test_policy_checked_on_refresh_and_use(personal, change):
    c = personal
    agent = identity(c, "cowork")
    headers, refresh = get_pair(c, "cowork", agent)
    assert c.post(PUBLIC, headers=headers, json=WHO).is_success
    if change == "client":
        c.store.settings = replace(c.store.settings, personal_clients=("chatgpt",))
    elif change == "role":
        assert c.put(
            c.p + "/agents/" + agent + "/profile",
            json={"role": "executor", "models": [], "capabilities": []},
        ).is_success
    else:
        assert c.put(c.p + "/agents/" + agent + "/enabled", json={"enabled": False}).is_success
    assert c.post(PUBLIC, headers=headers, json=WHO).status_code == 401
    assert c.post(HOST + "/oauth/token", data=refresh).json() == {"error": "invalid_grant"}
    assert not c.get(c.p + "/agents").json()[0]["client_access"]["can_coordinate"]


def test_personal_refresh_rotates_and_reuse_ends_the_correct_family(personal):
    c = personal
    headers, refresh = get_pair(c, "chatgpt", identity(c, "chatgpt"))
    peer, _ = get_pair(c, "cowork", identity(c, "cowork"))
    url = HOST + "/oauth/token"
    result = c.post(url, data=refresh).json()
    assert result["refresh_token"] != refresh["refresh_token"]
    renewed = {"Authorization": "Bearer " + result["access_token"]}
    assert c.post(PUBLIC, json=WHO, headers=headers).status_code == 401
    assert c.post(PUBLIC, json=WHO, headers=renewed).is_success
    assert c.post(url, data=refresh).status_code == 400
    assert c.post(PUBLIC, json=WHO, headers=renewed).status_code == 401
    assert c.post(PUBLIC, json=WHO, headers=peer).is_success


def test_pending_request_revalidated_before_consent_and_exchange(personal):
    c = personal
    agent = identity(c, "chatgpt")
    pending, _ = begin(c, "chatgpt")
    other, form = begin(c, "chatgpt")
    form["code"] = callback(approve(c, other, agent).json()["redirect"], "chatgpt")["code"][0]
    c.store.settings = replace(c.store.settings, personal_clients=("cowork",))
    assert c.get(pending).status_code == 400
    assert approve(c, pending, agent).status_code == 400
    assert c.post(HOST + "/oauth/token", data=form).status_code == 400


def test_generic_callback_cannot_override_response_fields(client):
    c = client
    for query in (
        "code=",
        "state=existing",
        "%69ss=other",
        "error",
        "error_description=",
        "error_uri=example",
    ):
        uri = "https://client.example.org/callback?" + query
        c.store.settings = replace(c.store.settings, oauth_redirects=(uri,))
        assert c.post("/oauth/register", json={"redirect_uris": [uri]}).status_code == 400


def test_tool_schemes_and_limited_reauthorization(personal):
    c = personal
    identity_id = identity(c, "chatgpt")
    path, form = begin(c, "chatgpt", scope="read inbox")
    form["code"] = callback(approve(c, path, identity_id).json()["redirect"], "chatgpt")["code"][0]
    token = c.post(HOST + "/oauth/token", data=form).json()
    headers = {"Authorization": "Bearer " + token["access_token"]}
    tools = c.post(PUBLIC, json=LIST, headers=headers).json()["result"]["tools"]
    items = {item["name"]: item for item in tools}
    assert "submit_task" not in items
    for name, scopes in (("get_task", ["read"]), ("ack_event", ["inbox"]), ("whoami", [])):
        tool = items[name]
        assert (
            tool["securitySchemes"]
            == tool["_meta"]["securitySchemes"]
            == [{"type": "oauth2", "scopes": scopes}]
        )
    msg = {**WHO, "params": {"name": "submit_task", "arguments": {}}}
    response = c.post(PUBLIC, json=msg, headers=headers).json()["result"]
    assert response["isError"]
    challenge = response["_meta"]["mcp/www_authenticate"][0]
    assert (
        HOST + RESOURCE in challenge
        and 'scope="dispatch"' in challenge
        and "insufficient_scope" in challenge
    )
    for name in ("request_operation", "decide_approval", "claim_task", "bad_name"):
        denied = c.post(PUBLIC, json={**WHO, "params": {"name": name}}, headers=headers).json()
        assert denied["error"]["code"] == -32602 and "result" not in denied
    assert c.get(c.p + "/tasks").json() == []


def test_private_bridge_rejects_a_remote_address_in_personal_mode(monkeypatch):
    from argparse import Namespace

    from adc import cli
    from adc.protocols import mcp

    monkeypatch.setenv("ADC_MCP_PERSONAL_CLIENTS", "chatgpt,cowork")
    monkeypatch.setenv("ADC_MCP_ORIGIN", HOST)
    monkeypatch.setenv("ADC_ORIGIN", PRIVATE)
    with pytest.raises(ValueError, match="private loopback"):
        mcp.stdio(HOST)
    monkeypatch.setattr(cli, "stdio", lambda url: url)
    assert cli.run(Namespace(cmd="mcp", origin=None)) == PRIVATE
    monkeypatch.delenv("ADC_MCP_PERSONAL_CLIENTS")
    assert cli.run(Namespace(cmd="mcp", origin=None)) == HOST
    assert cli.run(Namespace(cmd="mcp", origin=PRIVATE)) == PRIVATE


def test_personal_requires_one_enabled_exact_callback_per_client(tmp_path):
    cfg = Settings(
        tmp_path,
        network_mode="hybrid",
        mcp_origin=HOST,
        personal_clients=("chatgpt",),
        run_background=False,
    )
    with TestClient(create_app(cfg), base_url=PRIVATE) as c:
        assert (
            c.post(HOST + "/oauth/register", json={"redirect_uris": [CALLBACK["cowork"]]}).status_code
            == 400
        )
        assert registration(c, "chatgpt")
        assert c.post(PUBLIC, headers={"Authorization": "Bearer invalid"}, json={}).status_code == 401


def test_preserve_non_reserved_query_in_generic_callback(client):
    c = client
    cfg = c.store.settings
    uri = "https://client.example.org/connect?source=adc"
    c.store.settings = replace(cfg, oauth_redirects=(uri,))
    cid = c.post("/oauth/register", json={"redirect_uris": [uri]}).json()["client_id"]
    auth = c.get(
        "/oauth/authorize",
        params={
            "client_id": cid,
            "resource": cfg.mcp_base + "/mcp",
            "redirect_uri": uri,
            "state": "test",
            "response_type": "code",
            "code_challenge_method": "S256",
            "code_challenge": pkce("v" * 46),
        },
        follow_redirects=False,
    )
    pending = parse_qs(urlsplit(auth.headers["location"]).query)["consent"][0]
    redirect = c.post("/api/v1/consent/" + pending, json={"project_id": c.pid, "allow": False}).json()[
        "redirect"
    ]
    assert parse_qs(urlsplit(redirect).query) == {
        "source": ["adc"],
        "state": ["test"],
        "error": ["access_denied"],
        "iss": [cfg.mcp_base],
    }
