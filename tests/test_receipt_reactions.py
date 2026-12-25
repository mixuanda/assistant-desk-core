"""Synthetic Slack context, authenticated ADC inbox and a transport with no network."""

import asyncio
import hashlib
import hmac
import json
from types import SimpleNamespace

import pytest
from conftest import external, post
from test_intake import read

from adc import integrations
from adc.adapters.collaboration import Slack
from adc.receipt_reactions import EVENT, OP
from adc.security import now, token


@pytest.fixture
def channel(client, monkeypatch):
    c = client
    agent, key = external(c, "Observer", ["execute", "read", "tools", "inbox"], "organization")
    second, alt = external(c, "Other", ["execute", "read", "tools", "inbox"], "organization")
    secret = token()
    state = SimpleNamespace(
        bot="app",
        channel="C01",
        user="author",
        parent="98.10",
        text="仅供参考。",
        ts="99.01",
        prior=False,
        incomplete=False,
        writes=[],
        queries=[],
        hide=False,
        after_read=lambda: None,
    )

    async def transport(self, method, data=None, post=False):
        if method == "auth.test":
            return {"team_id": "org", "user_id": state.bot, "bot_id": "bot"}
        if method == "reactions.add":
            assert post
            state.writes.append(data)
            return {"ok": True}
        assert method == "reactions.get" and not post
        state.queries.append(data)
        reactions = []
        if state.prior or (state.writes and not state.hide):
            reactions = [dict(name="eyes", users=["app"], count=1)]
        if state.incomplete:
            reactions = [dict(name="eyes", users=[], count=2)]
        state.after_read()
        return dict(
            type="message",
            channel=state.channel,
            message=dict(
                user=state.user,
                ts=state.ts,
                thread_ts=state.parent,
                text=state.text,
                reactions=reactions,
            ),
        )

    monkeypatch.setattr(Slack, "call", transport)
    conn = post(
        c,
        "/connections",
        dict(
            provider="slack",
            boundary="organization",
            auth="bot",
            name="Context app",
            secrets=dict(access_token=token(), signing_secret=secret),
            config=dict(
                expected_identity="org:app", receipt_agent=agent, channel="C01", operations=[OP]
            ),
        ),
    )
    cid = conn["id"]
    post(c, "/connections/" + cid + "/test")

    def grant(user=agent, allow=True):
        return c.put(
            c.p + "/agents/" + user + "/tools/" + cid, json={"operations": [OP] if allow else []}
        )

    assert grant().is_success

    def send(**changes):
        packet = dict(
            type="message",
            user="author",
            channel="C01",
            ts="99.01",
            thread_ts="98.10",
            text="仅供参考。",
        )
        raw = json.dumps(
            dict(team_id="org", type="event_callback", event={**packet, **changes})
        ).encode()
        stamp = str(now())
        sig = hmac.new(secret.encode(), b"v0:" + stamp.encode() + b":" + raw, hashlib.sha256).hexdigest()
        resp = c.post(
            "/hooks/" + cid,
            content=raw,
            headers={"X-Slack-Signature": "v0=" + sig, "X-Slack-Request-Timestamp": stamp},
        )
        assert resp.status_code == 200, resp.text
        return resp.json()

    def events(who=key):
        raw = c.get(c.p + "/events", headers={"Authorization": "Bearer " + who})
        assert raw.is_success
        return [x for x in raw.json() if x["type"] == EVENT]

    def ack(event, who=key):
        return c.post(c.p + "/events/" + event + "/ack", headers={"Authorization": "Bearer " + who})

    def request(event, request_id="a", who=key, **other):
        headers = {"Idempotency-Key": request_id}
        if who:
            headers.update(Authorization="Bearer " + who)
        path = "/tools/" if who else "/connections/"
        return c.post(
            c.p + path + cid + "/actions",
            headers=headers,
            json={"operation": OP, "params": {"event": event, **other}},
        )

    def approve(event):
        r = request(event)
        assert r.is_success, r.text
        assert r.json()["status"] == "awaiting_approval"
        assert not asyncio.run(integrations.execute_one(c.store)) and not state.writes
        g = next(x for x in read(c, "/approvals") if x["action_id"] == r.json()["id"])
        assert g["params"]["ts"] == "99.01" and g["params"]["channel"] == "C01"
        post(c, "/approvals/" + g["id"], dict(approve=True, note="One contextual receipt only"))
        return r.json()

    return SimpleNamespace(
        c=c,
        events=events,
        send=send,
        ack=ack,
        grant=grant,
        request=request,
        approve=approve,
        alt=alt,
        second=second,
        state=state,
        run=lambda: asyncio.run(integrations.execute_one(c.store)),
    )


def test_reaction_needs_recipient_ack_approval_same_bot_and_original_message(channel):
    f = channel
    f.send()
    assert f.send()["duplicate"]
    assert not f.events(f.alt)
    (event,) = f.events()
    assert "仅供参考" not in str(event)
    key = event["id"]
    assert f.ack(key, f.alt).status_code == 403 and f.grant(f.second).status_code == 403
    assert f.request(key, who=None).status_code == 403
    assert f.request(key, who=f.alt).status_code == 403
    assert f.request(key).status_code == 403 and not f.run()
    assert f.ack(key).is_success
    assert f.request(key, channel="C02").status_code == 403
    item = f.approve(key)
    assert f.request(key).json() == item and f.request(key, "b").status_code == 409
    assert f.run() and not f.run()
    assert (
        f.state.writes == [dict(channel="C01", timestamp="99.01", name="eyes")]
        and len(f.state.queries) == 2
    )
    result = read(f.c, "/actions/" + item["id"])
    assert result["status"] == "succeeded" and result["result"]["verified"]
    assert result["result"]["author"] == "org:app"


@pytest.mark.parametrize(
    "why",
    [
        "bot",
        "channel",
        "parent",
        "user",
        "text",
        "prior",
        "incomplete",
        "timestamp",
        "revoked",
        "hide",
        "during",
    ],
)
def test_wrong_scope_ambiguous_outcome_or_loss_of_authority_never_retries(channel, why):
    f = channel
    f.send()
    e = f.events()[0]["id"]
    assert f.ack(e).is_success
    item = f.approve(e)
    if why in {"prior", "incomplete", "hide"}:
        setattr(f.state, why, True)
    elif why == "revoked":
        f.grant(allow=False).raise_for_status()
    elif why == "during":
        f.state.after_read = lambda: f.grant(allow=False).raise_for_status()
    elif why == "timestamp":
        f.state.ts = "88.01"
    else:
        setattr(f.state, why, "different")
    f.run()
    assert not f.run()
    assert len(f.state.writes) == int(why == "hide")
    state = read(f.c, "/actions/" + item["id"])["status"]
    assert state in ("failed", "cancelled", "uncertain")
    if why in {"hide", "prior"}:
        assert state == "uncertain"


def test_context_only_no_assignment_files_or_unconfirmed_events(channel):
    f = channel
    f.send(ts="1", text="请检查报告")
    f.send(ts="2", text="进度如何？")
    f.send(ts="3", type="app_mention")
    f.send(ts="4", files=[{"id": "file"}])
    f.send(ts="5", user="app")
    f.send(ts="6", edited={"ts": "7"})
    f.send(ts="7", channel="other")
    f.grant(allow=False).raise_for_status()
    f.send(ts="8")
    assert not f.events() and not f.run() and not f.state.writes
