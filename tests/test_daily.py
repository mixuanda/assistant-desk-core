"""All dates refer to local synthetic evidence. No provider is contacted."""

import asyncio
from datetime import UTC, date, datetime

import pytest
from conftest import external, post
from test_delivery_reviews import complete, get, task, team, vote
from test_followup import CASE, report
from test_intake import setup

from adc import desk, integrations
from adc.adapters.collaboration import Slack
from adc.security import now


def test_different_day_lengths_are_calendar_boundaries():
    for d, hours in [(date(2025, 3, 9), 23), (date(2025, 11, 2), 25)]:
        _, start, end, _ = desk.timing(d, "America/New_York")
        assert end - start == hours * 3600
    _, start, end, _ = desk.timing(date(2026, 12, 14), "Asia/Taipei")
    assert datetime.fromtimestamp(start, UTC).isoformat() == "2026-12-13T16:00:00+00:00"
    assert end - start == 86400


def test_daily_preview_separates_current_plan_runs_delivery_and_risk(client, monkeypatch):
    c = client
    a, k, review, sign, *_ = team(c)
    at = now()
    zone = "Asia%2FTaipei"
    _, start, end, after = desk.timing(None, "Asia/Taipei")
    base = "/desk/daily?zone=" + zone
    t = post(c, "/tasks", task(a, acceptance="small", due_at=start + 300, eta_at=start + 400, **review))
    ready = complete(c, k, t)
    post(
        c,
        "/tasks/" + t["id"] + "/followups",
        dict(kind="owner_review", revision=ready["revision"], **CASE),
    )
    u = post(c, "/tasks", task(a, due_at=end + 500))
    post(c, "/tasks", task(a, eta_at=after + 1))
    with c.store.tx() as tx:
        tx.edit("runs", ready["current_run"], started_at=start + 100, ended_at=start + 200)
    monkeypatch.setattr(desk, "now", lambda: at)
    first = get(c, base + "&view=completed")
    assert (
        first["local_only"]
        and first["day"] == datetime.fromtimestamp(start + 40000, UTC).date().isoformat()
    )
    assert first["items"][0]["day_runs"][0]["id"] == ready["current_run"]
    counts = first["counts"]
    assert (
        counts["planned"]
        == counts["started"]
        == counts["completed"]
        == counts["review"]
        == counts["risk"]
        == 1
    )
    assert counts["delivered"] == counts["unconfirmed"] == 0
    assert "Slot unavailable" not in str(first)
    vote(c, get(c, "/approvals", sign)[0], sign)
    after_review = get(c, base + "&view=tomorrow")
    assert [r["id"] for r in after_review["items"]] == [u["id"]]
    assert after_review["counts"]["risk"] == 0 and after_review["counts"]["review"] == 0
    assert after_review["counts"]["unconfirmed"] == 1
    assert not get(c, "/actions")
    assert c.get(c.p + base + "&view=invalid").status_code == 422


def test_recovery_history_keeps_every_attempt_for_the_day(client):
    c = client
    a, k = external(c)
    t = post(c, "/tasks", task(a))
    fail = report(c, k, t["id"], "fail")
    post(c, "/tasks/" + t["id"] + "/recover", {"mode": "resume", "reason": "Continue once"})
    vote(c, get(c, "/approvals")[0])
    done = report(c, k, t["id"])
    _, today, _, _ = desk.timing(None, "UTC")
    with c.store.tx() as tx:
        for r in [done, fail]:
            tx.edit("runs", r["id"], started_at=today + 100, ended_at=today + 200)
    page = get(c, "/desk/daily?view=started")
    assert page["counts"]["started"] == 1
    assert [r["status"] for r in page["items"][0]["day_runs"]] == ["succeeded", "failed"]


def target(c, mp, channel, ops=None):
    _, a = setup(c, mp, "slack", ops=ops or ["message.post", "messages.list"], channel=channel)
    cid = get(c, "/connections")[0]["id"]
    return a, cid, "/desk/daily/channel?zone=UTC&connection_id=" + cid


@pytest.mark.parametrize(("channel", "ops"), [("D00999111", None), ("C00999111", ["message.post"])])
def test_private_or_unreadable_destinations_never_get_daily_requests(client, monkeypatch, channel, ops):
    _, _, path = target(client, monkeypatch, channel, ops)
    assert client.get(client.p + path).status_code == 403
    assert not get(client, "/actions")


def test_daily_channel_is_scoped_count_only_preview_then_separate_owner_gate(client, monkeypatch):
    c = client
    a, cid, path = target(c, monkeypatch, "C123456")
    write = "/desk/daily/channel"
    preview = get(c, path)
    request = dict(zone="UTC", connection_id=cid, fingerprint=preview["fingerprint"])
    other, _ = external(c, "Other", boundary="organization")
    post(c, "/tasks", task(other, priority=10))
    assert get(c, path)["fingerprint"] == preview["fingerprint"]
    t = post(c, "/tasks", dict(task(a, priority=10), title="Private case title"))
    post(c, "/tasks/" + t["id"] + "/followups", dict(kind="owner_action", **CASE))
    assert c.post(c.p + write, json=request).status_code == 409
    review = get(c, path)
    assert "Tomorrow and carryover 1" in review["text"]
    assert (
        t["id"] not in str(review)
        and t["title"] not in str(review)
        and CASE["reason"] not in str(review)
    )
    request["fingerprint"] = review["fingerprint"]
    assert c.post(c.p + write, json=dict(request, channel="D1111")).status_code == 422
    ack = post(c, write, request)
    assert ack["status"] == "awaiting_approval" and c.post(c.p + write, json=request).status_code == 409
    assert not asyncio.run(integrations.execute_one(c.store))
    gate = get(c, "/approvals")[0]
    assert gate["kind"] == "founder" and gate["action_id"] == ack["action_id"]
    vote(c, gate)
    sent = []

    async def slack(self, method, data, post):
        sent.append((method, data))
        return {"channel": "C123456", "ts": "1234.01", "message": {"user": "app"}}

    monkeypatch.setattr(Slack, "call", slack)
    assert asyncio.run(integrations.execute_one(c.store)) and not asyncio.run(
        integrations.execute_one(c.store)
    )
    assert len(sent) == 1 and sent[0][1]["channel"] == "C123456" and sent[0][1]["text"] == review["text"]
    assert get(c, path)["previous"]["status"] == "succeeded"
    assert c.post(c.p + write, json=request).status_code == 409


def test_queued_digest_is_cancelled_if_identity_changes(client, monkeypatch):
    c = client
    _, cid, path = target(c, monkeypatch, "C11222333")
    check = get(c, path)
    post(c, "/desk/daily/channel", dict(zone="UTC", connection_id=cid, fingerprint=check["fingerprint"]))
    vote(c, get(c, "/approvals")[0])
    with c.store.tx() as tx:
        tx.edit("connections", cid, identity="org:otherbot")
    assert asyncio.run(integrations.execute_one(c.store))
    assert get(c, "/actions")[0]["status"] == "cancelled"
