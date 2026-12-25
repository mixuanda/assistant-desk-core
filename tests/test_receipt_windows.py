"""Bounded consent on a dedicated receiver. No external requests."""

import pytest
import test_scoped_receipts as scoped
from test_intake import read

from adc.adapters import interrupt_actions

inbox = scoped.inbox
kinds = pytest.mark.parametrize(("kind", "inbox"), scoped.MINIMAL, indirect=["inbox"])


def allow(f, kind, **fields):
    params = dict(max_receipts=2, seconds=300, confirmation="仅在本时段限量发送固定收件回执")
    return f.consent(kind, **{**params, **fields})


def status(f):
    result = f.c.get(f.url)
    result.raise_for_status()
    return result.json()


def arrival(f, kind, key, **kwargs):
    if kind == "issue.create":
        f.state.issue = key
        kwargs.setdefault("identifier", key)
    else:
        kwargs.setdefault("session", key)
    return f.build(kind, **kwargs)


@kinds
def test_fresh_unique_sources_up_to_the_limit(inbox, kind):
    f = inbox
    assert allow(f, kind).is_success
    # Neither a stale delivery nor an unrelated author spends the budget.
    f.clock.ms += 3000
    for invalid in (dict(age=3001), dict(creator="another")):
        assert not f.get(f.send(arrival(f, kind, str(len(invalid)) + next(iter(invalid)), **invalid)))[
            "first_action"
        ]
    assert status(f)["used"] == 0
    for i in range(2):
        ev = arrival(f, kind, str(i))
        saved = f.send(ev)
        assert not saved["duplicate"] and f.send(ev)["duplicate"]
        assert f.get(saved)["first_action_status"] == "receipt_ready"
        assert f.run() and not f.run()
        assert len(f.calls) == i + 1 and f.get(saved)["first_action_status"] == "succeeded"
        assert "arbitrary text" not in str(f.calls)
        if kind == "session.created":
            t = read(f.c, "/tasks/" + f.get(saved)["task_id"])
            assert t["status"] == "awaiting_approval" and not t["runs"] and not t["writeback"]
        if kind == "issue.create":
            ev["data"]["updatedAt"] = "changed envelope"
            again = f.send(ev)
            assert not again["duplicate"] and not f.get(again)["first_action"]
        assert status(f)["used"] == i + 1
    assert not f.get(f.send(arrival(f, kind, "over")))["first_action"]
    summary = status(f)
    assert summary["max_receipts"] == summary["used"] == summary["succeeded"] == 2
    assert summary["state"] == "exhausted"
    assert not {"login", "actions", "owner"} & summary.keys()
    assert not f.run() and len(f.calls) == 2
    assert allow(f, kind).status_code == 409 and f.consent(kind).status_code == 409
    assert f.c.delete(f.url).is_success and f.consent(kind).is_success


@kinds
def test_window_is_an_explicit_separate_decision(inbox, kind):
    f = inbox
    assert status(f)["window_kind"] == kind
    for kwargs in (
        dict(max_receipts=1),
        dict(max_receipts=21),
        dict(max_receipts=True),
        dict(max_receipts="3"),
        dict(seconds=29),
        dict(seconds=28801),
        dict(seconds="3600"),
        dict(confirmation="仅允许一条固定收件回执"),
        dict(confirmation=""),
        dict(app="org:other"),
        dict(author="app"),
        dict(team="other"),
        dict(issue=None if kind == "session.created" else "work"),
        dict(override=True),
        dict(text="anything"),
    ):
        assert allow(f, kind, **kwargs).status_code in {403, 422}
    assert f.consent(kind, max_receipts=2).status_code == 422
    other = "issue.create" if kind == "session.created" else "session.created"
    assert allow(f, other).status_code == 403
    assert allow(f, kind, max_receipts=20, seconds=28800).is_success
    assert f.consent(kind).status_code == 409
    assert not f.calls


def test_no_window_for_an_app_that_can_post_results(inbox):
    for kind in ("session.created", "issue.create"):
        assert allow(inbox, kind).status_code == 403
    assert not inbox.calls


@kinds
@pytest.mark.parametrize(
    "reason",
    [
        "withdraw",
        "restore",
        "automation",
        "logout",
        "expiry",
        "stale",
        "role",
        "configuration",
        "downgrade_marker",
        "queue_change",
    ],
)
def test_all_reservations_fail_closed(inbox, kind, reason, monkeypatch):
    # Keep the signed webhook clock and consent clock synchronized during time jumps.
    monkeypatch.setattr("adc.adapters.collaboration.now", lambda: inbox.clock.ms // 1000)
    f = inbox
    assert allow(f, kind, max_receipts=4).is_success
    f.clock.ms += 2000
    items = [f.send(arrival(f, kind, str(i))) for i in range(2)]
    assert status(f)["used"] == 2
    assert all(f.get(s)["first_action_status"] == "receipt_ready" for s in items)
    if reason == "withdraw":
        assert f.c.delete(f.url).is_success
    elif reason == "automation":
        for flag in (False, True):
            f.c.put(f.c.p + "/policy", json={"automation": flag}).raise_for_status()
    elif reason == "role":
        for flag in (False, True):
            f.c.put(
                f.c.p + "/agents/" + f.worker + "/enabled", json={"enabled": flag}
            ).raise_for_status()
    elif reason == "configuration":
        target = f.c.p + "/connections/" + f.key + "/routing"
        f.c.put(target, json={}).raise_for_status()
        f.c.put(target, json={"route_agent": f.worker}).raise_for_status()
    elif reason == "stale":
        f.clock.ms += 10000 if kind == "session.created" else 60000
    elif reason == "expiry":
        f.clock.ms += 300000
    else:
        with f.c.store.tx() as tx:
            if reason == "restore":
                interrupt_actions(tx, restore=True)
            elif reason == "logout":
                tx.sql("UPDATE credentials SET revoked_at=1 WHERE kind='session'")
            elif reason == "downgrade_marker":
                ref = "linear.receipt.v1." + f.key
                tx.set_meta(ref, {**tx.meta(ref), "receipt_only": kind})
            else:
                tx.sql("UPDATE actions SET status='queued' WHERE status='receipt_ready'")
    for _ in range(3):
        f.run()
    assert not f.run() and not f.calls
    with f.c.store.tx(write=False) as tx:
        assert all(
            x["status"] in {"cancelled", "uncertain"} for x in tx.all("SELECT status FROM actions")
        )
    if reason not in {"logout", "downgrade_marker", "queue_change"}:
        assert not f.get(f.send(arrival(f, kind, "later")))["first_action"]


@kinds
def test_ambiguous_first_effect_blocks_other_slots_and_replacement(inbox, kind):
    f = inbox
    assert allow(f, kind, max_receipts=4).is_success
    f.clock.ms += 2000
    first = f.send(arrival(f, kind, "first"))
    second = f.send(arrival(f, kind, "second"))
    if kind == "issue.create":
        f.state.issue = "first"
    f.state.fail_after = True
    assert f.run() and f.get(first)["first_action_status"] == "uncertain"
    assert status(f)["state"] == "paused"
    assert not f.get(f.send(arrival(f, kind, "third")))["first_action"]
    assert allow(f, kind).status_code == 409
    assert f.c.delete(f.url).is_success
    assert f.get(second)["first_action_status"] == "cancelled"
    assert status(f)["state"] == "reconcile"
    assert f.consent(kind).status_code == 409 and allow(f, kind).status_code == 409
    assert not f.run() and len(f.calls) == 1


@kinds
def test_withdrawing_during_preflight_suppresses_the_network_write(inbox, kind):
    f = inbox
    assert allow(f, kind).is_success
    f.clock.ms += 2000
    first = f.send(arrival(f, kind, "first"))
    second = f.send(arrival(f, kind, "second"))
    if kind == "issue.create":
        f.state.issue = "first"
    hit = []

    def withdraw():
        hit.append(f.c.delete(f.url).status_code)

    f.state.before = withdraw
    assert f.run() and hit == [200]
    assert f.get(first)["first_action_status"] == "failed"
    assert f.get(second)["first_action_status"] == "cancelled"
    assert not f.run() and not f.calls
    assert not f.get(f.send(arrival(f, kind, "third")))["first_action"]


@kinds
def test_concurrent_arrivals_cannot_overdraw(inbox, kind):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    f = inbox
    assert allow(f, kind).is_success
    f.clock.ms += 2000
    events = [arrival(f, kind, "source" + str(n)) for n in range(5)]
    barrier = Barrier(len(events) + 1)

    def send(event):
        barrier.wait(timeout=10)
        return f.send(event)

    with ThreadPoolExecutor(max_workers=6) as work:
        results = list(work.map(send, [*events, events[0]]))
    assert sum(item["duplicate"] for item in results) == 1
    unique = {v["id"]: v for v in results}
    assert len(unique) == 5
    ready = [f.get(v)["first_action"] for v in unique.values() if f.get(v)["first_action"]]
    assert len(ready) == len(set(ready)) == status(f)["used"] == 2
    assert f.c.delete(f.url).is_success and not f.run() and not f.calls


@kinds
def test_restore_and_reconciliation_cannot_refill(inbox, kind):
    f = inbox
    assert allow(f, kind, max_receipts=5).is_success
    f.clock.ms += 2000
    first = f.send(arrival(f, kind, "initial"))
    f.state.fail_after = True
    assert f.run() and len(f.calls) == 1
    key = f.get(first)["first_action"]
    assert f.c.delete(f.url).json()["reconcile"]
    assert f.c.delete(f.url).json()["reconcile"]
    assert f.consent(kind).status_code == 409
    f.c.post(
        f.c.p + "/actions/" + key + "/reconcile",
        json={
            "outcome": "not_applied",
            "evidence": "Controlled test double reports no external mutation.",
        },
    ).raise_for_status()
    assert status(f)["state"] == "withdrawn"
    assert not f.get(f.send(arrival(f, kind, "later")))["first_action"]
    assert not f.run() and len(f.calls) == 1
    assert not f.c.delete(f.url).json()["reconcile"]
    assert f.consent(kind).is_success
    assert not f.run() and len(f.calls) == 1


@kinds
def test_failed_effect_suspends_later_slots_even_when_app_recovers(inbox, kind):
    f = inbox
    assert allow(f, kind, max_receipts=4).is_success
    f.clock.ms += 2000
    first, second = (f.send(arrival(f, kind, k)) for k in ("one", "two"))
    f.state.identity = "other:app"
    assert f.run() and f.get(first)["first_action_status"] == "failed"
    f.state.identity = "org:app"
    assert status(f)["state"] == "paused"
    assert f.run() and f.get(second)["first_action_status"] == "cancelled"
    assert not f.get(f.send(arrival(f, kind, "third")))["first_action"]
    assert not f.run() and not f.calls


@pytest.mark.parametrize("inbox", [("issue.read", "issue.comment")], indirect=True)
def test_issue_receipt_only_does_not_dispatch_native_input(inbox):
    f = inbox
    assert f.consent("issue.create").is_success
    f.clock.ms += 2000
    response = f.send(f.build("session.created"))
    with f.c.store.tx(write=False) as tx:
        assert not tx.one("SELECT id FROM tasks")
        assert not tx.one("SELECT id FROM incoming WHERE kind='session.created'")
    assert response == {"ignored": True}
    assert f.get(f.send(f.build("issue.create")))["first_action_status"] == "receipt_ready"
    assert not f.calls


@pytest.mark.parametrize("inbox", [("session.read", "session.progress")], indirect=True)
def test_two_verified_channels_same_app_same_native_event(inbox):
    import hashlib
    import hmac
    import json

    from conftest import post

    from adc.security import token

    f = inbox
    c = f.c
    secret = token()
    other = post(
        c,
        "/connections",
        dict(
            name="Second receiver",
            provider="linear",
            auth="oauth",
            boundary="organization",
            config=dict(
                team="TEAM",
                route_agent=f.worker,
                writeback=False,
                expected_identity="org:app",
                operations=["session.read", "session.progress"],
            ),
            secrets=dict(client_id="lab", client_secret=token(), signing_secret=secret),
        ),
    )["id"]
    post(c, "/connections/" + other + "/test")
    assert f.consent().is_success
    other_url = c.p + "/connections/" + other + "/receipt-permission"
    assert c.put(
        other_url,
        json=dict(
            kind="session.created",
            team="TEAM",
            app="org:app",
            author="creator",
            issue="work",
            seconds=60,
            confirmation="仅允许一条固定收件回执",
        ),
    ).is_success
    f.clock.ms += 2000
    packet = f.build()
    first = f.send(packet)
    assert not first["duplicate"]

    def second(payload):
        raw = json.dumps(dict(organizationId="org", webhookTimestamp=f.clock.ms, **payload)).encode()
        signature = hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest()
        result = c.post("/hooks/" + other, content=raw, headers={"Linear-Signature": signature})
        result.raise_for_status()
        return result.json()

    duplicate = second(packet)
    with c.store.tx(write=False) as tx:
        counts = [len(tx.all("SELECT id FROM " + t)) for t in ("incoming", "tasks", "actions")]
        assert counts == [1, 1, 1]
    assert duplicate == {"duplicate": True}
    assert f.run() and not f.run() and len(f.calls) == 1
    assert not second(f.build(session="different"))["duplicate"]
    assert f.run() and not f.run() and len(f.calls) == 2
    with c.store.tx(write=False) as tx:
        assert len(tx.all("SELECT id FROM tasks")) == 2 and not tx.one("SELECT id FROM runs")
