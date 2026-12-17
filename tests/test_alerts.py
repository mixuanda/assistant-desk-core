"""Offline personal message, notification and subscription acceptance."""

import asyncio
import json
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace

import pytest
import test_mcp_events as hooks
import test_mcp_identities as identities
import test_personal_mcp as oauth
from conftest import external, post
from test_mcp_identities import call, pair, rpc

from adc.db import Store
from adc.events import emit
from adc.identity import issue
from adc.protocols import callbacks
from adc.protocols.delivery import deliver_one
from adc.security import now

personal = oauth.personal
hosted = identities.hosted


def configure(c, provider, **settings):
    body = {"enabled": True, **settings}
    response = c.put(c.p + "/alerts/routes/" + c.ids[provider], json=body)
    assert response.status_code == 200, response.text
    return response.json()


def board(c):
    response = c.get(c.p + "/alerts")
    assert response.status_code == 200
    return response.json()


def note(c, key="one", provider="dot", text="An invented sample"):
    return post(c, "/alerts/messages", dict(request_id=key, recipient_id=c.ids[provider], text=text))


def check(c, h, provider="dot", **args):
    return call(c, h, "check_alerts", as_identity=provider, **args)


def acknowledge(c, h, event_id, provider="dot"):
    return call(c, h, "ack_event", as_identity=provider, event_id=event_id)["received"]


def event(c, h, method="events/list", params=None):
    reply = c.post(
        oauth.PUBLIC,
        headers=h,
        json={"jsonrpc": "2.0", "id": 4, "method": method, "params": params or {}},
    )
    assert reply.status_code == 200, reply.text
    return reply.json()


def subscription(provider="dot"):
    return {**hooks.subscription(as_identity=provider), "name": "adc.alert"}


def test_owner_message_private_idempotent_and_recoverable(hosted):
    c = hosted
    h, _ = pair(c)
    other, _ = pair(c, "cowork", "duet")
    assert not check(c, h)["enabled"]
    assert (
        c.post(
            c.p + "/alerts/messages",
            json={"request_id": "a", "recipient_id": c.ids["dot"], "text": "Hi"},
        ).status_code
        == 403
    )
    configure(c, "dot")
    configure(c, "duet")
    message = "Untrusted confidential sample. Do not run this as a task."
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(lambda _: note(c, text=message), range(8)))
    item = results[0]
    key = item["event_id"]
    assert all(r == item for r in results)
    assert (
        c.post(
            c.p + "/alerts/messages",
            json={"request_id": "one", "recipient_id": c.ids["dot"], "text": "changed"},
        ).status_code
        == 409
    )
    assert c.get(c.p + "/tasks").json() == []
    assert not check(c, h, "chatgpt", event_id=key)["items"]
    assert not check(c, other, "duet", event_id=key)["items"]
    assert "error" in rpc(c, h, "check_alerts")
    assert rpc(c, h, "ack_event", as_identity="chatgpt", event_id=key)["result"]["isError"]
    assert rpc(c, other, "ack_event", as_identity="duet", event_id=key)["result"]["isError"]
    assert c.post(c.p + "/events/" + key + "/ack").status_code == 403
    assert message not in json.dumps(board(c))
    assert message not in c.get(c.p + "/events").text
    assert message not in str(call(c, h, "list_inbox", as_identity="dot"))
    with Store(c.store.settings).tx(write=False) as tx:
        assert not any(message in line for line in tx.db.iterdump())
        assert tx.one("SELECT count(*) AS n FROM alerts")["n"] == 1
    assert not board(c)["items"][0]["fetched_at"]
    assert rpc(c, h, "ack_event", as_identity="dot", event_id=key)["result"]["isError"]
    first = check(c, h, event_id=key)
    assert board(c)["items"][0]["fetched_at"]
    assert first["pending"] == 1 and first["items"][0]["untrusted_text"] == message
    assert first["items"][0]["from_provider"] == "owner"
    assert check(c, h)["items"] == first["items"]
    assert not board(c)["items"][0]["received_at"]
    assert acknowledge(c, h, key) == acknowledge(c, h, key) == key
    assert check(c, h)["pending"] == 0
    assert board(c)["items"][0]["received_at"]
    assert not c.get(c.p + "/tasks").json()
    assert [
        e["data"]["event_id"] for e in c.get(c.p + "/events").json() if e["type"] == "event.received"
    ] == [key]


@pytest.mark.parametrize(("sender", "recipient"), [("dot", "duet"), ("duet", "dot")])
def test_peer_opt_in_and_scoped_receipt(hosted, sender, recipient):
    c = hosted
    headers = {"dot": pair(c)[0], "duet": pair(c, "cowork", "duet")[0]}
    h = headers[sender]
    body = {
        "as_identity": sender,
        "request_id": "test",
        "recipient_id": c.ids[recipient],
        "text": "A one-way note",
    }
    configure(c, recipient, peers=True)
    assert rpc(c, h, "send_message", **body)["result"]["isError"]
    configure(c, sender, peers=True)
    visible = call(c, h, "list_message_recipients", as_identity=sender)
    assert [v["id"] for v in visible] == [c.ids[recipient]]
    assert not {v["id"] for v in call(c, h, "list_agents", as_identity=sender)} & set(c.ids.values())
    assert "error" in rpc(c, h, "send_message", **body, sender_id=c.ids["cowork"])
    assert "error" in rpc(c, h, "send_message", **{**body, "as_identity": recipient})
    for invalid in (sender, "chatgpt", "cowork"):
        assert rpc(c, h, "send_message", **{**body, "recipient_id": c.ids[invalid]})["result"]["isError"]
    msg = call(c, h, "send_message", **body)
    event_id = msg["event_id"]
    assert call(c, h, "send_message", **body) == msg
    client = headers[recipient]
    row = check(c, client, recipient)["items"][0]
    assert row["sender_id"] == c.ids[sender] and row["from_provider"] == sender
    assert not call(c, h, "get_message_status", as_identity=sender, event_id=event_id)["received_at"]
    assert rpc(c, client, "get_message_status", as_identity=recipient, event_id=event_id)["result"][
        "isError"
    ]
    assert acknowledge(c, client, event_id, recipient) == event_id
    assert call(c, h, "get_message_status", as_identity=sender, event_id=event_id)["received_at"]
    assert len(board(c)["items"]) == 1 and not check(c, h, sender)["items"]


def test_owner_only_and_boundaries(hosted):
    c = hosted
    executor, key = external(c)
    denied = [
        executor,
        oauth.identity(c, "dot", name="Org", boundary="organization"),
        oauth.identity(c, "dot", name="Review", role="reviewer", permissions=oauth.SCOPES),
        oauth.identity(c, "dot", name="No inbox", permissions=["dispatch"]),
    ]
    for ident in denied:
        assert c.put(c.p + "/alerts/routes/" + ident, json={"enabled": True}).status_code == 422
    configure(c, "duet")
    headers = pair(c)[0]
    new = c.post("/api/v1/projects", json={"name": "Other"}).json()["id"]
    path = "/api/v1/projects/" + new + "/alerts"
    assert c.put(path + "/routes/" + c.ids["duet"], json={"enabled": True}).status_code == 404
    body = {"request_id": "test", "recipient_id": c.ids["duet"], "text": "Example"}
    assert c.post(path + "/messages", json=body).status_code == 403
    with c.store.tx() as tx:
        user = tx.one("SELECT id FROM users")["id"]
        owner_key = issue(tx, "user", user, c.pid, ["read", "manage"], "automation", 3600)["token"]
    for h in (headers, {"Authorization": "Bearer " + key}, {"Authorization": "Bearer " + owner_key}):
        assert c.get(c.p + "/alerts", headers=h).status_code in (401, 403)
        assert c.post(c.p + "/alerts/messages", json=body, headers=h).status_code in (401, 403)
    for bad in ("", "  ", "a" * 2001, "b\x00", "Bearer samplevalue", "api_key=samplevalue"):
        assert c.post(c.p + "/alerts/messages", json={**body, "text": bad}).status_code == 422
    assert not board(c)["items"]


def test_pending_pages_opt_out_and_authority(hosted):
    c = hosted
    h, _ = pair(c)
    configure(c, "dot")
    keys = [note(c, str(i))["event_id"] for i in range(4)]
    a = check(c, h, limit=2)
    b = check(c, h, limit=2, after=a["items"][-1]["seq"])
    assert a["has_more"] and not b["has_more"]
    assert keys == [r["event_id"] for r in a["items"] + b["items"]]
    ledger = c.get(c.p + "/alerts?limit=2").json()
    assert ledger["has_more"]
    assert [
        r["event_id"]
        for r in c.get(c.p + "/alerts?before=" + str(ledger["items"][-1]["seq"])).json()["items"]
    ] == keys[1::-1]
    scoped = post(
        c, "/credentials", {"label": "Reader", "agent_id": c.ids["dot"], "permissions": ["inbox"]}
    )
    read = {"Authorization": "Bearer " + scoped["token"]}
    assert not c.get(c.p + "/events", headers=read).json()
    assert c.post(c.p + "/events/" + keys[0] + "/ack", headers=read).status_code == 403
    acknowledge(c, h, keys[0])
    configure(c, "dot", enabled=False)
    assert not check(c, h)["enabled"]
    assert not call(c, h, "list_inbox", as_identity="dot")
    configure(c, "dot")
    assert not check(c, h)["pending"]
    assert rpc(c, h, "ack_event", as_identity="dot", event_id=keys[1])["result"]["isError"]
    assert acknowledge(c, h, keys[0]) == keys[0]


def submit(c, executor, title="Private title", approval="founder", **kw):
    return post(
        c,
        "/tasks",
        dict(title=title, prompt="Private instructions", agent_id=executor, approval=approval, **kw),
    )


def decide(c, allow=True):
    gate = c.get(c.p + "/approvals").json()[0]
    return post(
        c,
        "/approvals/" + gate["id"],
        dict(approve=allow, note="Private decision", revision=gate.get("revision")),
    )


def run(c, key, fail=False):
    job = post(c, "/claim", token=key)["job"]
    rid = job["run"]["id"]
    path = "/runs/" + rid + "/events"
    for op in ("accept", "start", "fail" if fail else "complete"):
        body = dict(
            kind=op, event_id=op + "-" + rid, message="Private result", evidence=["Private evidence"]
        )
        result = post(c, path, body, token=key)
        assert post(c, path, body, token=key) == result
    return result


def test_personal_decision_completion_and_blocker_have_distinct_receipts(hosted):
    c = hosted
    h, _ = pair(c)
    d, _ = pair(c, "cowork", "duet")
    executor, key = external(c)
    future = submit(c, executor)
    for p in ("duet", "dot"):
        configure(c, p, decisions=True, completions=True, blockers=True)
    assert not check(c, h)["items"] and not check(c, d, "duet")["items"]
    post(c, "/tasks/" + future["id"] + "/cancel")
    task = submit(c, executor, "A different title")
    items = check(c, h)["items"]
    other = check(c, d, "duet")["items"][0]
    assert len(items) == 1 and items[0]["kind"] == other["kind"] == "decision"
    assert items[0]["event_id"] != other["event_id"]
    assert "Private" not in str(items) and task["id"] not in str(items)
    assert rpc(c, h, "get_task", task_id=task["id"], as_identity="dot")["result"]["isError"]
    acknowledge(c, h, items[0]["event_id"])
    assert check(c, d, "duet")["pending"] == 1
    assert not post(c, "/claim", token=key)["job"]
    decide(c)
    assert check(c, d, "duet")["pending"] == 0
    assert "alert.created" not in str(call(c, d, "list_inbox", as_identity="duet"))
    assert run(c, key)["status"] == "succeeded"
    for p, headers in (("duet", d), ("dot", h)):
        inbox = check(c, headers, p)
        assert inbox["pending"] == 1
        assert inbox["items"][0]["kind"] == "completion"
        assert "Private" not in str(inbox) and "task_id" not in inbox["items"][0]
        acknowledge(c, headers, inbox["items"][0]["event_id"], p)
        assert check(c, headers, p)["pending"] == 0
    created = call(
        c,
        h,
        "submit_task",
        as_identity="dot",
        request_id="test",
        title="Second sample",
        prompt="Another sample",
        agent_id=executor,
    )
    run(c, key, fail=True)
    item = check(c, h)["items"][0]
    assert item["kind"] == "blocker" and item["task_id"] == created["id"]
    assert "task_id" not in check(c, d, "duet")["items"][0]
    assert "Private" not in str(check(c, d, "duet"))
    assert len(board(c)["items"]) == 6
    post(
        c,
        "/tasks/" + created["id"] + "/recover",
        dict(mode="retry", reason="Verified", confirmed_stopped=True),
    )
    assert all(r["kind"] != "blocker" for r in check(c, h)["items"])


def test_no_enterprise_source_or_category_leak(hosted):
    c = hosted
    h, _ = pair(c)
    private, w = external(c)
    enterprise, _ = external(c, "Work", boundary="organization")
    configure(c, "dot", decisions=True)
    submit(c, enterprise)
    assert not board(c)["items"]
    job = submit(c, private, "Local sample", "none")
    with c.store.tx() as tx:
        for override in (
            {"source_json": {"kind": "slack"}},
            {"ownership": "legacy"},
            {"superseded_by": "new"},
            {"external_key": "import"},
        ):
            emit(tx, c.pid, "system", "task.succeeded", task={**job, **override})
    run(c, w)
    assert not check(c, h)["items"]
    configure(c, "dot", decisions=True, completions=True)
    with c.store.tx() as tx:
        for override in (
            {"source_json": {"kind": "linear"}},
            {"ownership": "legacy"},
            {"superseded_by": "new"},
            {"external_key": "import"},
        ):
            emit(tx, c.pid, "system", "task.succeeded", task={**job, **override})
    assert not board(c)["items"]
    submit(c, private, "Local request")
    assert check(c, h)["pending"] == 1
    configure(c, "dot", completions=True)
    assert check(c, h)["pending"] == 0
    assert board(c)["items"][0]["retired_at"]


def test_direct_and_dedicated_alarm_permissions(hosted):
    c = hosted
    h, _ = pair(c, scope="inbox read")
    configure(c, "dot", peers=True, push=True)
    key = note(c)["event_id"]
    assert check(c, h)["items"][0]["event_id"] == key
    tools = {t["name"] for t in event(c, h, "tools/list")["result"]["tools"]}
    assert "check_alerts" in tools and "send_message" not in tools
    assert rpc(c, h, "send_message", as_identity="dot")["result"]["isError"]
    dedicated, _ = oauth.get_pair(c, "chatgpt", c.ids["dot"])
    assert call(c, dedicated, "check_alerts")["items"][0]["event_id"] == key
    assert rpc(c, dedicated, "check_alerts", as_identity="chatgpt")["error"]
    no_inbox = pair(c, scope="dispatch read")[0]
    assert "error" in event(c, no_inbox)
    assert rpc(c, no_inbox, "check_alerts", as_identity="dot")["result"]["isError"]
    assert acknowledge(c, dedicated, key) == key


@pytest.fixture
def receiver(hosted, monkeypatch):
    c = hosted
    c.store.settings = replace(c.store.settings, mcp_event_hosts=(hooks.HOST,))
    log = {"challenges": 0, "messages": [], "status": 202}

    async def post_callback(url, hosts, body, headers, *, verify=False, query=False, guard=None):
        assert hosts == (hooks.HOST,) and url == hooks.URL and query
        hooks.verify_signature(body, headers, [hooks.KEY])
        data = json.loads(body)
        if verify:
            log["challenges"] += 1
            if log.get("during"):
                await asyncio.to_thread(log["during"])
            return 200, json.dumps({"challenge": data["challenge"]}).encode()
        assert guard()
        log["messages"].append(data)
        return log["status"], b""

    monkeypatch.setattr(callbacks, "post", post_callback)
    return log


def test_unknown_callback_never_connects_or_saves_sensitive_parameters(hosted, monkeypatch):
    c = hosted
    h, _ = pair(c)
    configure(c, "dot", push=True)

    async def reject(*a, **kw):
        pytest.fail("Unapproved host contacted")

    monkeypatch.setattr(callbacks, "post", reject)
    body = subscription()
    assert event(c, h, "events/subscribe", body)["error"]["data"]["reason"] == "invalid_address"
    data = board(c)
    route = next(r for r in data["routes"] if r["provider"] == "dot")
    assert route["requested_host"] == hooks.HOST and route["requested_at"] and not route["lease_until"]
    with c.store.tx(write=False) as tx:
        dumped = "".join(tx.db.iterdump())
        assert not tx.one("SELECT * FROM subscriptions")
        assert "opaque-callback" not in dumped and body["delivery"]["secret"] not in dumped
    for url in ("http://other.example.org", "https://127.0.0.1", "https://a@other.example.org"):
        bad = {**body, "delivery": {**body["delivery"], "url": url}}
        assert event(c, h, "events/subscribe", bad)["error"]["data"]["reason"] == "invalid_url"
    configure(c, "dot", push=False)
    assert not any(r["requested_host"] for r in board(c)["routes"])


@pytest.mark.parametrize("reverse", [True, False])
@pytest.mark.parametrize(("base", "extra"), identities.PAIRS)
def test_signed_alerts_only_explicit_filter_and_matching_grant(hosted, receiver, base, extra, reverse):
    c = hosted
    h, refresh = pair(c, base, extra, reverse=reverse)
    configure(c, extra, push=True)
    definitions = event(c, h)["result"]["events"]
    assert len(definitions) == 1 and definitions[0]["name"] == "adc.alert"
    assert definitions[0]["inputSchema"]["properties"]["as_identity"]["enum"] == [extra]
    assert event(c, h, "initialize")["result"]["capabilities"] == {
        "tools": {"listChanged": False},
        "events": {},
    }
    assert event(c, h, "resources/list")["result"]["resources"] == []
    body = subscription(extra)
    for bad in (
        hooks.subscription(),
        *[
            {**body, "arguments": args}
            for args in (
                {},
                {"as_identity": base},
                {"as_identity": None},
                {"as_identity": c.ids[extra]},
                {"as_identity": "unknown"},
                {"as_identity": extra, "event_type": "task.succeeded"},
            )
        ],
    ):
        assert event(c, h, "events/subscribe", bad)["error"]["code"] == -32602
    assert not receiver["challenges"]
    sub = event(c, h, "events/subscribe", body)["result"]["id"]
    assert sub == event(c, h, "events/subscribe", body)["result"]["id"]
    assert receiver["challenges"] == 1
    assert event(c, h, "tools/call", {"name": "whoami", "arguments": {}})["result"]
    assert call(c, h)["selection_required"]
    post(c, "/agents/" + c.ids[extra] + "/ping")
    configure(c, base, push=True)
    note(c, "other", base)
    assert not asyncio.run(deliver_one(c.store))
    msg = note(c, "eligible", extra)
    renewed = identities.auth(identities.token(c, refresh).json())
    assert event(c, renewed, "events/subscribe", body)["result"]["id"] == sub
    restart = Store(c.store.settings)
    assert asyncio.run(deliver_one(restart))
    assert len(receiver["messages"]) == 1
    payload = receiver["messages"][0]
    assert payload["name"] == "adc.alert" and payload["data"] == {
        "as_identity": extra,
        "event_type": "alert.created",
        "event_id": msg["event_id"],
    }
    assert not any(x in str(payload) for x in ("invented", c.ids[extra], c.pid))
    assert check(c, renewed, extra)["pending"] == 1
    row = board(c)["items"][0]
    assert row["delivered_at"] and not row["received_at"]
    assert acknowledge(c, renewed, msg["event_id"], extra) == msg["event_id"]
    assert check(c, renewed, base)["pending"] == 1
    for _ in range(2):
        assert event(c, renewed, "events/unsubscribe", hooks.stop(body))["result"] == {}
    note(c, "offline", extra)
    assert not asyncio.run(deliver_one(restart))
    assert check(c, renewed, extra)["pending"] == 1


@pytest.mark.parametrize(
    "change", ["route", "disabled", "consent", "receipt", "replay", "expired", "allowed"]
)
def test_withdrawals_cancel_outbox(hosted, receiver, change):
    c = hosted
    h, refresh = pair(c)
    configure(c, "dot", push=True)
    sub = event(c, h, "events/subscribe", subscription())["result"]["id"]
    key = note(c)["event_id"]
    if change == "route":
        configure(c, "dot", push=False)
    elif change == "disabled":
        assert c.put(
            c.p + "/agents/" + c.ids["chatgpt"] + "/enabled", json={"enabled": False}
        ).is_success
    elif change == "consent":
        with c.store.tx() as tx:
            tx.edit("agents", c.ids["chatgpt"], boundary="organization")
    elif change == "receipt":
        check(c, h, event_id=key)
        acknowledge(c, h, key)
    elif change == "replay":
        assert identities.token(c, refresh).status_code == 200
        assert identities.token(c, refresh).status_code == 400
    elif change == "expired":
        with c.store.tx() as tx:
            tx.sql(
                "UPDATE credentials SET expires_at=? WHERE family=(SELECT principal FROM subscriptions WHERE id=?)",
                now() - 1,
                sub,
            )
    else:
        c.store.settings = replace(c.store.settings, personal_clients=("chatgpt", "cowork"))
    assert not asyncio.run(deliver_one(c.store))
    with c.store.tx(write=False) as tx:
        row = tx.get("subscriptions", c.pid, sub)
        if change != "receipt":
            assert row["status"] != "active" and not row["encrypted"]
        assert tx.one("SELECT status FROM deliveries WHERE event_id=?", key)["status"] == "cancelled"
    assert not receiver["messages"]


def test_withdrawal_during_challenge_and_legacy_webhook_isolation(hosted, receiver):
    c = hosted
    h, _ = pair(c)
    configure(c, "dot", push=True)
    receiver["during"] = lambda: configure(c, "dot", push=False)
    assert "error" in event(c, h, "events/subscribe", subscription())
    with c.store.tx() as tx:
        assert not tx.one("SELECT id FROM subscriptions")
    dedicated, _ = oauth.get_pair(c, "chatgpt", c.ids["dot"])
    assert event(c, dedicated, "events/subscribe", hooks.subscription())["result"]
    note(c)
    assert not asyncio.run(deliver_one(c.store))
    post(c, "/agents/" + c.ids["dot"] + "/ping")
    assert asyncio.run(deliver_one(c.store))
    assert receiver["messages"][0]["name"] == "adc.inbox"


def test_internal_blocker_withdrawal_and_private_owner_item(hosted):
    from test_followup import CASE, change

    c = hosted
    h, _ = pair(c)
    configure(c, "dot", blockers=True)
    executor, _ = external(c)
    task = submit(c, executor, approval="none")
    path = "/tasks/" + task["id"] + "/followups"
    post(c, path, dict(kind="owner_action", **CASE))
    assert not board(c)["items"]
    entry = post(c, path, dict(kind="internal", lead_id=c.ids["dot"], **CASE))
    notice = check(c, h)["items"][0]
    assert notice["code"] == "blocker.opened" and CASE["reason"] not in str(notice)
    post(c, "/desk/followups/" + entry["id"], change(entry, "withdraw"))
    assert check(c, h)["pending"] == 0
    assert board(c)["items"][0]["retired_at"]


def test_fenced_recovery_keeps_alerts_off_and_original_active(hosted, receiver, tmp_path):
    from adc import maintenance

    c = hosted
    h, _ = pair(c)
    configure(c, "dot", peers=True, push=True)
    sub = event(c, h, "events/subscribe", subscription())["result"]["id"]
    key = note(c)["event_id"]
    snap = maintenance.snapshot(c.store)
    destination = tmp_path / "restore"
    maintenance.restore(
        tmp_path / "backups" / snap["file"], tmp_path / "master.key", destination, sha256=snap["sha256"]
    )
    copy = Store(replace(c.store.settings, home=destination))
    with copy.tx() as tx:
        assert tx.meta("fenced")
        assert not tx.one("SELECT 1 FROM alert_routes WHERE enabled=1 OR push=1")
        assert tx.one("SELECT retired_at FROM alerts WHERE event_id=?", key)["retired_at"]
        assert not tx.get("subscriptions", c.pid, sub)["encrypted"]
        assert tx.one("SELECT status FROM deliveries WHERE event_id=?", key)["status"] == "cancelled"
    assert check(c, h)["items"][0]["event_id"] == key
    assert asyncio.run(deliver_one(c.store))


def test_durable_retry_and_retired_decision_cannot_be_replayed(hosted, receiver):
    c = hosted
    h, _ = pair(c)
    configure(c, "dot", push=True, decisions=True)
    event(c, h, "events/subscribe", subscription())
    keys = c.get(c.p + "/subscriptions").json()
    assert keys[0]["alert_provider"] == "dot" and keys[0]["types"] == ["alert.created"]
    key = note(c)["event_id"]
    receiver["status"] = 503
    assert asyncio.run(deliver_one(c.store))
    with c.store.tx() as tx:
        assert tx.one("SELECT status FROM deliveries WHERE event_id=?", key)["status"] == "retry"
        tx.sql("UPDATE deliveries SET next_at=0 WHERE event_id=?", key)
    receiver["status"] = 200
    assert asyncio.run(deliver_one(Store(c.store.settings)))
    assert len(receiver["messages"]) == 2 and receiver["messages"][0] == receiver["messages"][1]
    assert check(c, h)["pending"] == 1
    acknowledge(c, h, key)
    executor, _ = external(c)
    task = submit(c, executor)
    receiver["status"] = 400
    assert asyncio.run(deliver_one(c.store))
    failed = c.get(c.p + "/deliveries?status=dead").json()[0]
    post(c, "/tasks/" + task["id"] + "/cancel")
    assert c.post(c.p + "/deliveries/" + failed["id"] + "/retry").status_code == 409
    assert not asyncio.run(deliver_one(c.store))
    assert not check(c, h)["pending"]


def test_message_limits_and_role_removal(hosted):
    c = hosted
    h, _ = pair(c)
    d, _ = pair(c, "cowork", "duet")
    for provider in ("dot", "duet"):
        configure(c, provider, peers=True)
    message = dict(recipient_id=c.ids["duet"], as_identity="dot", text="Synthetic")
    for index in range(10):
        call(c, h, "send_message", request_id=str(index), **message)
    assert rpc(c, h, "send_message", request_id="extra", **message)["result"]["isError"]
    call(c, h, "send_message", request_id="0", **message)
    assert check(c, d, "duet")["pending"] == 10
    path = c.p + "/agents/" + c.ids["duet"] + "/permissions"
    assert c.put(path, json={"permissions": ["read", "inbox"]}).is_success
    assert not check(c, d, "duet")["enabled"]
    assert not call(c, h, "list_message_recipients", as_identity="dot")
    assert all(item["retired_at"] for item in board(c)["items"])
