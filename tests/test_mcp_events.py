"""No callback attempts leave the test process."""

import asyncio
import base64
import hashlib
import hmac
import json
from dataclasses import replace
from datetime import datetime

import httpx
import pytest
from conftest import external, post

from adc.db import Store
from adc.events import emit
from adc.execution import reconcile
from adc.identity import issue
from adc.protocols import callbacks, mcp_events
from adc.protocols.delivery import deliver_one
from adc.security import digest, now, uid

HOST = "receiver.example.org"
URL = "https://" + HOST + "/hooks/private-route?token=opaque-callback-handle"
KEY = b"1" * 32
NEXT = b"2" * 32


def encoded(key):
    return "whsec_" + base64.b64encode(key).decode()


def subscription(key=KEY, url=URL, **filters):
    return {
        "name": "adc.inbox",
        "arguments": filters,
        "delivery": {"mode": "webhook", "url": url, "secret": encoded(key)},
        "cursor": None,
    }


def stop(body):
    return {
        "name": body["name"],
        "arguments": body["arguments"],
        "delivery": {"url": body["delivery"]["url"], "mode": "webhook"},
    }


def rpc(c, token, method, params=None):
    response = c.post(
        "/mcp",
        headers={"Authorization": "Bearer " + token},
        json={"jsonrpc": "2.0", "id": 31, "method": method, "params": params or {}},
    )
    assert response.status_code == 200, response.text
    reply = response.json()
    assert reply["id"] == 31
    return reply


def verify_signature(body, headers, keys):
    assert headers["Content-Type"] == "application/json" and headers["X-MCP-Subscription-Id"].startswith(
        "sub_"
    )
    assert abs(int(headers["webhook-timestamp"]) - now()) <= 2
    signed = (headers["webhook-id"] + "." + headers["webhook-timestamp"] + ".").encode() + body
    expected = [
        "v1," + base64.b64encode(hmac.new(k, signed, hashlib.sha256).digest()).decode() for k in keys
    ]
    assert headers["webhook-signature"].split(" ") == expected


@pytest.fixture
def receiver(client, monkeypatch):
    client.store.settings = replace(client.store.settings, mcp_event_hosts=(HOST,))
    attempts = {"verification": [], "events": [], "status": 204, "keys": [KEY]}

    async def send(url, hosts, body, headers, *, verify=False, query=False, guard=None):
        assert url == URL and hosts == (HOST,) and query
        parsed = json.loads(body)
        verify_signature(body, headers, attempts["keys"])
        # A verification request never holds a SQLite write lock.
        with client.store.tx() as tx:
            tx.set_meta("callback_observed", True)
        if verify:
            attempts["verification"].append((parsed, headers))
            assert set(parsed) == {"type", "challenge"} and parsed["type"] == "verification"
            assert len(parsed["challenge"]) >= 32
            return attempts.get("verify_status", 200), json.dumps(
                {"challenge": attempts.get("challenge", parsed["challenge"])}
            ).encode()
        assert guard()
        assert len(body) <= 262144
        attempts["events"].append((parsed, headers, body))
        return attempts["status"], b""

    monkeypatch.setattr(callbacks, "post", send)
    return attempts


def test_mcp_events_disabled_by_default(client):
    agent, token = external(client)
    assert "events" not in rpc(client, token, "initialize")["result"]["capabilities"]
    for method in mcp_events.METHODS:
        assert rpc(client, token, method)["error"]["code"] == -32601


def test_discovery_challenge_rotation_restart_filter_and_receipt(client, receiver):
    c = client
    agent, token = external(c)
    other, no_inbox = external(c, "Other", ["execute", "read"])
    assert "events" not in rpc(c, no_inbox, "initialize")["result"]["capabilities"]
    assert rpc(c, no_inbox, "events/list")["error"]["code"] == -32601
    assert (
        rpc(c, token, "initialize", {"protocolVersion": "2025-03-26"})["result"]["capabilities"][
            "events"
        ]
        == {}
    )
    catalog = rpc(c, token, "events/list")["result"]["events"]
    assert catalog[0]["name"] == "adc.inbox" and catalog[0]["delivery"] == ["webhook"]
    first = subscription(event_type="connection.probe")
    reply = rpc(c, token, "events/subscribe", {**first, "ttlMs": 123456})["result"]
    assert reply["cursor"] is None and not reply["truncated"]
    assert 120 <= datetime.fromisoformat(reply["refreshBefore"]).timestamp() - now() <= 123
    assert len(receiver["verification"]) == 1
    sub_id = reply["id"]
    assert receiver["verification"][0][1]["X-MCP-Subscription-Id"] == sub_id
    again = rpc(c, token, "events/subscribe", {**first, "ttlMs": None})["result"]
    assert again["id"] == sub_id and again["refreshBefore"]
    assert len(receiver["verification"]) == 1
    visible = c.get(c.p + "/subscriptions").json()
    assert len(visible) == 1 and visible[0]["url"] == "https://" + HOST
    assert visible[0]["protocol"] == "mcp-events" and visible[0]["verified_at"]
    assert c.post(c.p + "/subscriptions/" + sub_id + "/renew", json={"days": 30}).status_code == 409
    with c.store.tx() as tx:
        sub = tx.get("subscriptions", c.pid, sub_id)
        for text in ("private-route", "opaque-callback-handle", "whsec_"):
            assert text not in str(visible) and text not in str(sub)
        emit(tx, c.pid, "system", "connection.probe", recipients=[other], summary="hidden")
    post(c, "/tasks", {"title": "Skip this", "prompt": "Hidden input", "agent_id": agent})
    assert not asyncio.run(deliver_one(c.store))
    probe = post(c, "/agents/" + agent + "/ping")
    rotated = subscription(NEXT, event_type="connection.probe")
    assert rpc(c, token, "events/subscribe", rotated)["result"]["id"] == sub_id
    assert len(receiver["verification"]) == 1
    receiver["status"] = 503
    receiver["keys"] = [NEXT, KEY]
    restarted = Store(c.store.settings)
    assert asyncio.run(deliver_one(restarted))
    delivery = c.get(c.p + "/deliveries").json()[0]
    assert delivery["status"] == "retry"
    with c.store.tx() as tx:
        tx.edit("deliveries", delivery["id"], next_at=0)
        tx.edit("subscriptions", sub_id, rotate_until=now() - 1)
    receiver["keys"] = [NEXT]
    receiver["status"] = 202
    assert asyncio.run(deliver_one(restarted))
    assert not asyncio.run(deliver_one(restarted))
    assert len(receiver["events"]) == 2
    payload, headers, body = receiver["events"][1]
    assert body == receiver["events"][0][2]
    assert headers["webhook-id"] == payload["eventId"] == delivery["id"]
    assert headers["X-MCP-Subscription-Id"] == sub_id
    assert "type" not in payload and payload["name"] == "adc.inbox" and payload["cursor"] is None
    assert datetime.fromisoformat(payload["timestamp"]).timestamp() == probe["at"]
    assert payload["data"] == {"event_id": probe["id"], "event_type": "connection.probe"}
    proof = c.get(c.p + f"/agents/{agent}/diagnostics?probe_id=" + probe["id"]).json()
    assert proof["delivery"]["status"] == "delivered" and proof["probe"]["received_at"] is None
    result = rpc(c, token, "tools/call", {"name": "ack_event", "arguments": {"event_id": probe["id"]}})[
        "result"
    ]
    assert not result.get("isError")
    assert c.get(c.p + f"/agents/{agent}/diagnostics?probe_id=" + probe["id"]).json()["probe"][
        "received_at"
    ]
    post(c, "/agents/" + agent + "/ping")
    for _ in range(2):
        assert rpc(c, token, "events/unsubscribe", stop(rotated))["result"] == {}
    assert not asyncio.run(deliver_one(restarted))
    with c.store.tx() as tx:
        sub = tx.get("subscriptions", c.pid, sub_id)
        assert not sub["encrypted"] and not sub["previous_encrypted"] and not sub["verified_at"]
    receiver["keys"] = [KEY]
    assert rpc(c, token, "events/subscribe", first)["result"]["id"] == sub_id
    assert not asyncio.run(deliver_one(restarted))
    assert len(receiver["verification"]) == 2
    challenges = [item[0]["challenge"] for item in receiver["verification"]]
    assert challenges[0] != challenges[1]


def test_no_subscription_until_challenge_succeeds(client, receiver):
    _, token = external(client)
    for status, echo in [(200, "mismatch"), (302, None), (500, None)]:
        receiver["verify_status"] = status
        if echo is not None:
            receiver["challenge"] = echo
        else:
            receiver.pop("challenge", None)
        error = rpc(client, token, "events/subscribe", subscription())["error"]
        assert error == {
            "code": -32015,
            "message": "CallbackEndpointError",
            "data": {"reason": "challenge_failed"},
        }
        assert client.get(client.p + "/subscriptions").json() == []
    assert not receiver["events"]


def test_invalid_requests_never_reach_receiver(client, receiver):
    _, token = external(client)
    for body in [
        subscription(b"1" * 23),
        subscription(b"2" * 65),
        subscription(event_type="*"),
        subscription(extra="unsupported"),
        {**subscription(), "name": "unknown"},
        {**subscription(), "cursor": "past"},
        {**subscription(), "ttlMs": True},
        {**subscription(), "ttlMs": -5},
        {**subscription(), "arguments": []},
        {**subscription(), "delivery": {"mode": "stream"}},
        {**subscription(), "delivery": {"mode": "webhook", "url": URL, "secret": "whsec_" + ("?" * 32)}},
    ]:
        assert rpc(client, token, "events/subscribe", body)["error"]["code"] == -32602
    for url in [
        "http://" + HOST,
        "https://user@" + HOST,
        "https://" + HOST + "/#fragment",
        "https://" + HOST + ":9090",
        "https://" + HOST + ".other.example.org",
        "https://" + HOST + "/\tquery",
        "https://127.0.0.1/private",
        "https://" + HOST + "/%z",
        "https://" + HOST + "\\wrong",
    ]:
        assert (
            rpc(client, token, "events/subscribe", subscription(url=url))["error"]["data"]["reason"]
            == "invalid_url"
        )
    assert not receiver["verification"]


def test_filter_identity_and_expiration(client, receiver):
    c = client
    agent, token = external(c)
    other, key = external(c, "Second")
    task = post(c, "/tasks", {"agent_id": agent, "title": "Synthetic", "prompt": "Private text"})
    args = subscription(task_id=task["id"], event_type="task.queued")
    assert rpc(c, key, "events/subscribe", args)["error"]["code"] == -32602
    assert not receiver["verification"]
    sub = rpc(c, token, "events/subscribe", args)["result"]
    reverse = subscription(event_type="task.queued", task_id=task["id"])
    assert rpc(c, token, "events/subscribe", reverse)["result"]["id"] == sub["id"]
    assert rpc(c, key, "events/unsubscribe", stop(reverse))["result"] == {}
    post(c, "/tasks", {"agent_id": agent, "title": "Skip", "prompt": "Private text"})
    assert not asyncio.run(deliver_one(c.store))
    with c.store.tx() as tx:
        emit(tx, c.pid, "system", "task.queued", task=task, summary="Private text")
    assert asyncio.run(deliver_one(c.store))
    data = receiver["events"][0][0]["data"]
    assert data["task_id"] == task["id"] and "Private text" not in str(data)
    with c.store.tx() as tx:
        tx.edit("subscriptions", sub["id"], expires_at=now() - 1)
        reconcile(tx)
        previous = tx.get("subscriptions", c.pid, sub["id"])
        assert previous["status"] == "expired" and previous["encrypted"] is None
    assert rpc(c, token, "events/subscribe", args)["result"]["id"] == sub["id"]
    assert len(receiver["verification"]) == 2


@pytest.mark.parametrize("code", [410, 413])
def test_terminal_delivery_status(client, receiver, code):
    c = client
    agent, token = external(c)
    sub = rpc(c, token, "events/subscribe", subscription())["result"]
    receiver["status"] = code
    post(c, "/agents/" + agent + "/ping")
    assert asyncio.run(deliver_one(c.store))
    row = c.get(c.p + "/deliveries").json()[0]
    assert row["status"] == "dead" and row["last_error"] == f"HTTP {code}"
    assert c.post(c.p + "/deliveries/" + row["id"] + "/retry", json={}).status_code == 409
    assert not asyncio.run(deliver_one(c.store))
    if code == 410:
        with c.store.tx() as tx:
            assert tx.get("subscriptions", c.pid, sub["id"])["status"] == "expired"


@pytest.mark.parametrize("action", ["credential", "permissions", "disabled", "expired", "admin"])
def test_revocation_cancels_in_flight_events(client, receiver, action):
    c = client
    agent, token = external(c)
    sub = rpc(c, token, "events/subscribe", subscription())["result"]
    post(c, "/agents/" + agent + "/ping")
    with c.store.tx(write=False) as tx:
        credential = tx.one("SELECT id FROM credentials WHERE hash=?", digest(token))["id"]
    if action == "credential":
        assert c.delete(c.p + "/credentials/" + credential).is_success
    elif action == "permissions":
        assert c.put(c.p + f"/agents/{agent}/permissions", json={"permissions": ["read"]}).is_success
    elif action == "admin":
        assert c.delete(c.p + "/subscriptions/" + sub["id"]).is_success
        assert rpc(c, token, "events/subscribe", subscription())["error"]["code"] == -32602
    else:
        with c.store.tx() as tx:
            if action == "disabled":
                tx.edit("agents", agent, enabled=0)
            else:
                tx.edit("credentials", credential, expires_at=now() - 1)
    assert not asyncio.run(deliver_one(c.store))
    assert receiver["events"] == []
    with c.store.tx() as tx:
        previous = tx.get("subscriptions", c.pid, sub["id"])
        assert previous["status"] == "revoked" and not previous["encrypted"]


def test_oauth_family_survives_rotation_but_not_refresh_reuse(client, receiver):
    c = client
    agent, _ = external(c)
    uri = "https://client.example.org/callback"
    registration = c.post("/oauth/register", json={"redirect_uris": [uri]}).json()
    with c.store.tx() as tx:
        family = uid("family")
        access = issue(tx, "mcp", agent, c.pid, ["inbox"], "Sample", 3600, family)
        refresh = issue(tx, "refresh", agent, c.pid, ["inbox"], "Sample", 86400, family)
        tx.sql(
            "UPDATE credentials SET client_id=?,resource=? WHERE family=?",
            registration["client_id"],
            tx.mcp_resource,
            family,
        )
    sub = rpc(c, access["token"], "events/subscribe", subscription())["result"]
    form = {
        "client_id": registration["client_id"],
        "resource": tx.mcp_resource,
        "grant_type": "refresh_token",
        "refresh_token": refresh["token"],
    }
    renewed = c.post("/oauth/token", data=form).json()
    assert (
        rpc(c, renewed["access_token"], "events/subscribe", subscription())["result"]["id"] == sub["id"]
    )
    assert len(receiver["verification"]) == 1
    post(c, "/agents/" + agent + "/ping")
    assert asyncio.run(deliver_one(c.store))
    post(c, "/agents/" + agent + "/ping")
    assert c.post("/oauth/token", data=form).status_code == 400
    assert not asyncio.run(deliver_one(c.store))
    assert len(receiver["events"]) == 1
    assert c.get(c.p + "/subscriptions").json()[0]["status"] == "revoked"


def test_challenge_cache_belongs_to_grant_and_expires(client, receiver):
    c = client
    agent, token = external(c)
    new = post(c, "/credentials", {"agent_id": agent, "label": "Additional", "permissions": ["inbox"]})[
        "token"
    ]
    first = rpc(c, token, "events/subscribe", subscription())["result"]
    another = rpc(c, new, "events/subscribe", subscription())["result"]
    assert len(receiver["verification"]) == 2 and first["id"] != another["id"]
    with c.store.tx() as tx:
        tx.edit("subscriptions", first["id"], verified_at=now() - mcp_events.CACHE_SECONDS - 5)
    assert rpc(c, token, "events/subscribe", subscription())["result"]["id"] == first["id"]
    assert len(receiver["verification"]) == 3
    assert rpc(c, token, "events/unsubscribe", stop(subscription()))["result"] == {}
    post(c, "/agents/" + agent + "/ping")
    assert asyncio.run(deliver_one(c.store))
    assert receiver["events"][0][1]["X-MCP-Subscription-Id"] == another["id"]


@pytest.mark.parametrize(
    "ip",
    [
        "127.0.0.1",
        "192.168.0.10",
        "169.254.169.254",
        "100.64.0.1",
        "224.0.0.1",
        "0.0.0.0",
        "::1",
        "fc00::10",
        "fe80::9",
        "ff02::1",
        "::ffff:192.168.10.1",
        "64:ff9b::a00:1",
    ],
)
def test_callbacks_reject_mixed_or_non_public_addresses(ip, monkeypatch):
    async def run():
        async def dns(host, port, **kw):
            return [(None, None, None, None, (addr, 443)) for addr in ["1.1.1.1", ip]]

        monkeypatch.setattr(asyncio.get_running_loop(), "getaddrinfo", dns)
        with pytest.raises(callbacks.CallbackError, match="invalid_address"):
            await callbacks.resolve(HOST)

    asyncio.run(run())


def test_pin_address_preserve_tls_hostname_and_never_redirect(monkeypatch):
    attempts = []

    async def fake_resolve(host):
        assert host == HOST
        return ["1.1.1.1"]

    class Body(httpx.AsyncByteStream):
        async def __aiter__(self):
            yield b'{"challenge":"ok"}'

    def endpoint(request):
        attempts.append(request)
        assert request.url.host == "1.1.1.1" and request.headers["Host"] == HOST
        assert request.extensions["sni_hostname"] == HOST and request.content == b"sample"
        assert request.url.raw_path == b"/hooks/private-route?token=opaque-callback-handle"
        if len(attempts) == 1:
            return httpx.Response(302, headers={"Location": "https://other.example.org"})
        return httpx.Response(200, stream=Body())

    original = httpx.AsyncClient

    def create(**kw):
        assert not kw["trust_env"] and not kw["follow_redirects"]
        return original(transport=httpx.MockTransport(endpoint), **kw)

    monkeypatch.setattr(callbacks, "resolve", fake_resolve)
    monkeypatch.setattr(callbacks.httpx, "AsyncClient", create)

    def post_once():
        return asyncio.run(callbacks.post(URL, [HOST], b"sample", {}, query=True, verify=True))

    assert post_once() == (302, b"") and len(attempts) == 1
    assert post_once() == (200, b'{"challenge":"ok"}') and len(attempts) == 2


def test_verification_timeout_and_interrupted_consent(client, monkeypatch):
    c = client
    c.store.settings = replace(c.store.settings, mcp_event_hosts=(HOST,))
    agent, token = external(c)

    async def timeout(*a, **kw):
        raise callbacks.CallbackError("timeout")

    monkeypatch.setattr(callbacks, "post", timeout)
    assert rpc(c, token, "events/subscribe", subscription())["error"]["data"] == {"reason": "timeout"}

    async def revoke(*a, **kw):
        with c.store.tx() as tx:
            tx.sql("UPDATE credentials SET revoked_at=? WHERE hash=?", now(), digest(token))
        return 200, a[2]

    monkeypatch.setattr(callbacks, "post", revoke)
    response = c.post(
        "/mcp",
        headers={"Authorization": "Bearer " + token},
        json={"jsonrpc": "2.0", "id": 1, "method": "events/subscribe", "params": subscription()},
    )
    assert response.status_code == 401
    assert c.get(c.p + "/subscriptions").json() == []


def test_policy_removal_retires_encrypted_endpoint(client, receiver):
    c = client
    agent, token = external(c)
    key = rpc(c, token, "events/subscribe", subscription())["result"]["id"]
    post(c, "/agents/" + agent + "/ping")
    for bad in ["*.example.org", "https://example.org", "localhost", "a.example.org:443", "127.0.0.1"]:
        with pytest.raises(ValueError, match="ADC_MCP_EVENT_HOSTS"):
            replace(c.store.settings, mcp_event_hosts=(bad,))
    c.store.settings = replace(c.store.settings, mcp_event_hosts=())
    mcp_events.apply_policy(c.store)
    with c.store.tx() as tx:
        sub = tx.get("subscriptions", c.pid, key)
        assert sub["status"] == "expired" and not sub["encrypted"]
    assert not asyncio.run(deliver_one(c.store))
    assert receiver["events"] == []
