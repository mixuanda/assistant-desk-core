"""Run the same control plane behind local, private and public hostnames."""

import asyncio
import json
import secrets
import sqlite3
from dataclasses import replace
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient

from adc.config import Settings, valid_origin
from adc.db import SCHEMA_VERSION, Store
from adc.main import create_app
from adc.network import EVENTS, ISSUER, RESOURCE, WORKER, probe
from adc.protocols.authorization import pkce
from adc.protocols.delivery import sign
from adc.security import now

ADMIN = "https://studio.example.net"
MCP = "https://agents.example.org"
HOOK = "https://events.example.org"
NODE = "http://127.0.0.1:8787"
REDIRECT = "https://client.example.com/callback"


def hybrid(tmp_path):
    return Settings(
        tmp_path,
        origin=ADMIN,
        mcp_origin=MCP,
        events_origin=HOOK,
        worker_origin=NODE,
        oauth_redirects=(REDIRECT,),
        run_background=False,
        network_mode="hybrid",
    )


def owner(api, app):
    response = api.post(
        "/api/v1/setup",
        json={
            "code": app.state.store.setup_code(),
            "name": "Owner",
            "password": secrets.token_hex(24),
            "project": "Sample",
        },
    )
    assert response.status_code == 201
    return response.json()["project_id"]


@pytest.mark.parametrize(
    "url",
    [
        "http://desk.example.org",
        "https://@desk.example.org",
        "https://desk.example.org:0",
        "https://desk.example.org/dashboard",
        "https://desk.example.org?x=1",
        "https://user:pw@example.org",
        "http://localhost:8787\nEXTRA=1",
        "https://example.org%2f",
        "https://desk.example.org:",
        "https://desk..example.org",
        "https://[::1]bad",
    ],
)
def test_configuration_rejects_ambiguous_origins(url):
    with pytest.raises(ValueError):
        valid_origin(url)


def test_plans_are_validated_and_do_not_mutate_settings(client):
    path = "/api/v1/network"
    config = client.get(path).json()
    assert config["mode"] == "local"
    for mode in ["local", "tailscale", "cloudflare", "hybrid", "reverse-proxy"]:
        body = {
            "network_mode": mode,
            "origin": NODE if mode in ("local", "tailscale", "hybrid") else ADMIN,
        }
        if mode == "hybrid":
            body.update(mcp_origin=MCP, events_origin=HOOK)
        result = client.post(path + "/plan", json=body)
        assert result.status_code == 200
        assert "ADC_NETWORK_MODE=" + mode in result.json()["environment"]
    assert client.get(path).json() == config
    assert (
        client.post(path + "/plan", json={"network_mode": "hybrid", "origin": ADMIN}).status_code == 422
    )
    assert (
        client.post(path + "/plan", json={"network_mode": "local", "origin": ADMIN}).status_code == 422
    )
    assert (
        client.post(
            path + "/plan", json={"network_mode": "local", "origin": NODE + "\nSHELL=x"}
        ).status_code
        == 422
    )
    assert valid_origin("HTTPS://EXAMPLE.ORG:443/") == "https://example.org"
    assert valid_origin("http://[::1]:8787") == "http://[::1]:8787"
    client.cookies.clear()
    assert client.get(path).status_code == 401
    assert client.post(path + "/check").status_code == 401


def test_origins_restrict_routes_and_have_independent_diagnostics(tmp_path):
    cfg = hybrid(tmp_path)
    app = create_app(cfg)
    with TestClient(app, base_url=ADMIN) as api:
        assert api.get(ADMIN + "/healthz").status_code == 200
        for host in [MCP, HOOK, NODE]:
            for path in [
                "/",
                "/api/v1/setup",
                "/api/v1/me",
                "/oauth/callback",
                "/api/v1/openapi.json",
                "/healthz",
            ]:
                assert (
                    api.get(
                        host + path, headers={"X-Forwarded-Host": urlsplit(ADMIN).hostname}
                    ).status_code
                    == 404
                )
            assert api.post(host + "/api/v1/login", json={}).status_code == 404
        assert api.get("https://unlisted.example.org/").status_code == 400
        assert api.get(HOOK + EVENTS).status_code == 200
        assert api.get(MCP + EVENTS).status_code == 404
        assert api.get(NODE + WORKER).status_code == 200
        assert api.get(MCP + WORKER).status_code == 404
        assert api.post(ADMIN + "/mcp", json={}).status_code == 404
        assert api.post(MCP + "/mcp", headers={"Origin": ADMIN}).status_code == 403
        assert api.get(MCP + ISSUER).json()["issuer"] == MCP
        metadata = api.get(MCP + RESOURCE).json()
        assert metadata["resource"] == MCP + "/mcp" and metadata["authorization_servers"] == [MCP]
        res = api.post(MCP + "/mcp")
        assert res.status_code == 401 and MCP + RESOURCE in res.headers["www-authenticate"]
    report = asyncio.run(probe(cfg, transport=httpx.ASGITransport(app=app)))
    assert report["ok"], report
    assert len(report["checks"]) == 9


def test_probe_never_follows_redirects_or_forwards_credentials(tmp_path):
    def edge(request):
        assert request.url.host in {urlsplit(url).hostname for url in cfg.origins.values()}
        assert "cookie" not in request.headers and "authorization" not in request.headers
        return httpx.Response(
            302, headers={"Location": "https://other.example.net/login", "Set-Cookie": "x=1"}
        )

    cfg = hybrid(tmp_path)
    report = asyncio.run(probe(cfg, transport=httpx.MockTransport(edge)))
    assert not report["ok"]
    assert all(check["status"] == "blocked" for check in report["checks"])


def test_signed_callbacks_and_pairing_use_their_own_hosts(tmp_path):
    cfg = hybrid(tmp_path)
    app = create_app(cfg)
    with TestClient(app, base_url=ADMIN, headers={"X-ADC-Client": "test"}) as c:
        pid = owner(c, app)
        p = "/api/v1/projects/" + pid
        secret = secrets.token_hex(32)
        conn = c.post(
            p + "/connections",
            json={
                "provider": "webhook",
                "name": "Inbound",
                "auth": "hmac",
                "boundary": "personal",
                "secrets": {"signing_secret": secret},
            },
        ).json()
        callback = conn["callback"]
        assert callback == HOOK + "/hooks/" + conn["id"]
        assert c.post(p + "/connections/" + conn["id"] + "/test").json()["status"] == "connected"
        raw = json.dumps(
            {"version": 1, "event": {"id": "test-probe", "type": "connection.probe"}}
        ).encode()
        stamp = now()
        headers = {"X-ADC-Timestamp": str(stamp), "X-ADC-Signature": sign(secret, stamp, raw)}
        assert c.post(callback, content=raw).status_code == 403
        assert c.post(callback.replace(HOOK, MCP), content=raw, headers=headers).status_code == 404
        assert c.post(callback, content=raw, headers=headers).json()["duplicate"] is False
        assert c.post(callback, content=raw, headers=headers).json()["duplicate"] is True
        node = c.post(p + "/workers", json={"name": "Node", "kind": "local"}).json()
        body = {"code": node["code"]}
        assert c.post(ADMIN + "/api/v1/enroll", json=body).status_code == 404
        enrollment = c.post(NODE + "/api/v1/enroll", json=body).json()
        assert enrollment["subject"] == node["id"]
        headers = {"Authorization": "Bearer " + enrollment["token"]}
        resources = {"version": "test", "platform": "Linux", "architecture": "aarch64"}
        assert (
            c.post(
                NODE + p + "/heartbeat",
                json={"resources": resources, "adapters": ["text"]},
                headers=headers,
            ).status_code
            == 200
        )
        assert c.post(NODE + p + "/claim", json={}, headers=headers).json()["job"] is None
        assert c.post(ADMIN + p + "/claim", json={}, headers=headers).status_code == 403
        assert c.get(NODE + p + "/tasks", headers=headers).status_code == 404


def test_cloudflare_mode_requires_real_configuration_and_denies_key_outage(tmp_path, monkeypatch):
    cfg = hybrid(tmp_path)
    with pytest.raises(ValueError):
        replace(cfg, network_mode="cloudflare")
    with pytest.raises(ValueError):
        replace(cfg, network_mode="cloudflare", access_team="replace-with-team-slug", access_aud="app")
    app = create_app(replace(cfg, network_mode="cloudflare", access_team="my-team", access_aud="app"))
    requests = []

    async def offline():
        requests.append(1)
        raise httpx.ConnectError("offline")

    monkeypatch.setattr(app.state.access, "fetch", offline)
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    with TestClient(app, base_url=ADMIN) as c:
        for kid in ["one", "two"]:
            assertion = jwt.encode({}, key, algorithm="RS256", headers={"kid": kid})
            assert (
                c.get("/api/v1/setup", headers={"Cf-Access-Jwt-Assertion": assertion}).status_code == 403
            )
        assert len(requests) == 1


def test_private_consent_and_public_oauth_are_bound_to_the_mcp_resource(tmp_path):
    cfg = hybrid(tmp_path)
    app = create_app(cfg)
    with TestClient(app, base_url=ADMIN, headers={"X-ADC-Client": "tests"}) as c:
        pid = owner(c, app)
        agent = c.post(
            "/api/v1/projects/" + pid + "/agents",
            json={
                "name": "Writer",
                "provider": "custom",
                "account": "test",
                "adapter": "external",
                "permissions": ["read", "inbox"],
            },
        ).json()
        registered = c.post(MCP + "/oauth/register", json={"redirect_uris": [REDIRECT]}).json()
        verifier = secrets.token_hex(32)
        params = {
            "client_id": registered["client_id"],
            "resource": MCP + "/mcp",
            "redirect_uri": REDIRECT,
            "response_type": "code",
            "code_challenge": pkce(verifier),
            "code_challenge_method": "S256",
            "state": "test-state",
        }
        response = c.get(MCP + "/oauth/authorize", params=params, follow_redirects=False)
        location = response.headers["location"]
        assert location.startswith(ADMIN + "/?consent=")
        pending = parse_qs(urlsplit(location).query)["consent"][0]
        result = c.post(
            "/api/v1/consent/" + pending,
            json={"project_id": pid, "agent_id": agent["id"], "allow": True},
        )
        code = parse_qs(urlsplit(result.json()["redirect"]).query)["code"][0]
        form = {
            "grant_type": "authorization_code",
            "code": code,
            "client_id": params["client_id"],
            "resource": MCP + "/mcp",
            "code_verifier": verifier,
            "redirect_uri": REDIRECT,
        }
        result = c.post(MCP + "/oauth/token", data=form).json()
        headers = {"Authorization": "Bearer " + result["access_token"]}
        msg = {"jsonrpc": "2.0", "method": "tools/list", "id": 1}
        assert c.post(MCP + "/mcp", headers=headers, json=msg).status_code == 200
    other = "https://new.example.org"
    with TestClient(create_app(replace(cfg, mcp_origin=other)), base_url=other) as c:
        assert c.post("/mcp", headers=headers, json=msg).status_code == 401
        assert (
            c.post(
                "/oauth/token",
                data={
                    "grant_type": "refresh_token",
                    "client_id": params["client_id"],
                    "resource": other + "/mcp",
                    "refresh_token": result["refresh_token"],
                },
            ).status_code
            == 400
        )


def test_access_assertions_require_signature_issuer_expiry_and_audience(tmp_path, monkeypatch):
    app = create_app(
        replace(
            hybrid(tmp_path), access_team="test-team", access_aud="dashboard-app", mcp_aud="agent-app"
        )
    )
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    public = jwt.algorithms.RSAAlgorithm.to_jwk(key.public_key(), as_dict=True)
    requests = []

    async def certs():
        requests.append(1)
        return [{**public, "kid": "active"}]

    monkeypatch.setattr(app.state.access, "fetch", certs)

    def header(**extra):
        data = {
            "aud": ["dashboard-app"],
            "iss": "https://test-team.cloudflareaccess.com",
            "iat": now() - 120,
            "exp": now() + 180,
            **extra,
        }
        return {
            "Cf-Access-Jwt-Assertion": jwt.encode(
                data, key, algorithm="RS256", headers={"kid": "active"}
            )
        }

    with TestClient(app, base_url=ADMIN) as client:
        assert client.get("/api/v1/setup").status_code == 403
        assert (
            client.get("/api/v1/setup", headers={"Cf-Access-Jwt-Assertion": "invalid"}).status_code
            == 403
        )
        assert client.get("/api/v1/setup", headers=header()).status_code == 200
        for bad in [
            header(iss="https://other.example.org"),
            header(aud=["agent-app"]),
            header(exp=now() - 80),
        ]:
            assert client.get("/api/v1/setup", headers=bad).status_code == 403
        assert client.get("/api/v1/me", headers=header()).status_code == 401
        assert client.post(MCP + "/mcp", headers=header()).status_code == 403
        assert client.post(MCP + "/mcp", headers=header(aud=["agent-app"])).status_code == 401
        assert len(requests) == 1


def test_schema_four_upgrade_preserves_non_oauth_grants(tmp_path):
    cfg = Settings(tmp_path)
    cfg.prepare()
    migrations = Path(__file__).parents[1] / "adc" / "migrations"
    with sqlite3.connect(cfg.database) as db:
        for i in range(1, 5):
            db.executescript((migrations / f"{i:03}.sql").read_text())
        for kind in ("refresh", "mcp", "worker", "agent"):
            db.execute(
                "INSERT INTO credentials(hash,id,kind,subject,label,scopes,created_at,expires_at) VALUES(?,?,?,?,?,?,?,?)",
                (kind, kind, kind, "test", "sample", "[]", now(), now() + 600),
            )
    store = Store(cfg)
    with store.tx(write=False) as tx:
        assert tx.one("PRAGMA user_version")["user_version"] == SCHEMA_VERSION
        assert {r["kind"] for r in tx.all("SELECT kind FROM credentials WHERE revoked_at IS NULL")} == {
            "agent",
            "worker",
        }


def test_readiness_monitors_background_jobs_and_fencing(tmp_path, monkeypatch):
    import time

    from adc import main

    settings = Settings(tmp_path)
    blocked = True

    async def delivery_test(store):
        if blocked:
            raise RuntimeError("test cause")

    monkeypatch.setattr(main.delivery, "deliver_one", delivery_test)
    app = main.create_app(settings)
    with TestClient(app, base_url=settings.origin) as c:
        assert c.get("/healthz").status_code == 200
        response = c.get("/readyz")
        assert response.status_code == 503 and response.json() == {"status": "unavailable"}
        blocked = False
        limit = time.monotonic() + 5
        while time.monotonic() < limit:
            if c.get("/readyz").status_code == 200:
                break
            time.sleep(0.1)
        assert c.get("/readyz").json() == {"status": "ready"}
        with app.state.store.tx() as tx:
            tx.set_meta("fenced", True)
        assert c.get("/readyz").status_code == 503


def test_readiness_catches_stopped_worker_supervisor(tmp_path, monkeypatch):
    from adc import main

    async def exited(store):
        return

    monkeypatch.setattr(main, "supervise", exited)
    settings = Settings(tmp_path)
    with TestClient(main.create_app(settings), base_url=settings.origin) as c:
        assert c.get("/readyz").status_code == 503
