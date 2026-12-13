"""Signed ordinary messages, reviewed replies and an independently gated first activity."""

import asyncio
import hashlib
import hmac
import json
from datetime import UTC, datetime

import pytest
from conftest import external, post

from adc import intake, integrations
from adc.adapters.base import Incoming
from adc.adapters.collaboration import Linear, Slack
from adc.security import now, token


@pytest.mark.parametrize(
    ("text", "intent"),
    [
        ("Do not assign the integration. No action required.", "context"),
        ("先不要派单，这里只是讨论。", "context"),
        ("請安排經理處理這個工作。", "handoff"),
        ("Please delegate this check to another team.", "handoff"),
        ("Could you assign the task to the writer?", "handoff"),
        ("When is the release?", "question"),
        ("測試做好了嗎？", "question"),
        ("Someone mentioned a possible new feature.", "clarify"),
    ],
)
def test_triage_never_grants_execution(text, intent):
    event = Incoming("sample", "message", text)
    assert intake.classify("slack", event)[0] == intent and not event.dispatch


def setup(c, mp, provider="linear", ops=None, **settings):
    agent, _ = external(c)
    secret = token()
    linear = provider == "linear"

    async def identity(self):
        return "org:app"

    mp.setattr(Linear if linear else Slack, "probe", identity)
    secrets = dict(client_id="client", client_secret=token()) if linear else dict(access_token=token())
    conn = post(
        c,
        "/connections",
        dict(
            provider=provider,
            name="Examples",
            auth="oauth" if linear else "bot",
            boundary="personal",
            secrets=dict(signing_secret=secret, **secrets),
            config=dict(
                route_agent=agent,
                writeback=True,
                operations=ops
                or (
                    [
                        "session.progress",
                        "session.response",
                        "session.read",
                        "issue.comment",
                        "issue.read",
                    ]
                    if linear
                    else ["message.post"]
                ),
                **settings,
            ),
        ),
    )
    post(c, "/connections/" + conn["id"] + "/test")
    c.put(c.p + "/policy", json={"automation": True}).raise_for_status()

    def send(event, expected=200, **extras):
        ts = str(now())
        if linear:
            content = {"organizationId": "org", "webhookTimestamp": now() * 1000, **event, **extras}
        else:
            content = {"type": "event_callback", "team_id": "org", "event": event, **extras}
        body = json.dumps(content).encode()
        msg = body if linear else b"v0:" + ts.encode() + b":" + body
        sig = hmac.new(secret.encode(), msg, hashlib.sha256).hexdigest()
        headers = (
            {"Linear-Signature": sig}
            if linear
            else {"X-Slack-Request-Timestamp": ts, "X-Slack-Signature": "v0=" + sig}
        )
        response = c.post("/hooks/" + conn["id"], content=body, headers=headers)
        assert response.status_code == expected, response.text
        return response.json()

    return send, agent


def read(c, path):
    r = c.get(c.p + path)
    assert r.is_success
    return r.json()


def test_slack_context_and_corrections_preserve_source_without_dispatch(client, monkeypatch):
    c = client
    send, agent = setup(c, monkeypatch, "slack", channel="C")
    event = dict(type="message", channel="C", ts="100", thread_ts="9", user="sender", text="FYI only")
    ctx = send(event)
    assert send(event)["duplicate"]
    assert send(dict(event, user="app")).get("ignored")
    assert send(dict(event, channel="other")).get("ignored")
    path = "/incoming/" + ctx["id"]
    item = read(c, path)
    assert item["decision"] == item["status"] == "context"
    assert item["source_json"]["user"] == "sender" and item["source_json"]["message_ts"] == "100"
    assert c.post(c.p + path + "/route", json={"agent_id": agent}).status_code == 409
    assert send(dict(event, ts="101", text="<@app> No action required"))["id"]
    request = send(dict(event, ts="102", text="Please assign this to the editor"))
    assert read(c, "/incoming/" + request["id"])["decision"] == "handoff"
    assert [i["id"] for i in read(c, "/incoming?status=pending&preview=true")] == [request["id"]]
    change = c.put(c.p + path + "/decision", json=dict(decision="handoff", note="Confirmed separately"))
    assert change.is_success and change.json()["status"] == "pending"
    assert not read(c, "/tasks") and not read(c, "/actions")
    item = post(c, path + "/route", dict(agent_id=agent, writeback=True, acceptance="independent"))
    assert item["status"] == "awaiting_approval" and item["review_level"] == "independent"
    assert (
        c.put(c.p + path + "/decision", json=dict(decision="context", note="Too late")).status_code
        == 409
    )
    assert send(event)["duplicate"] and len(read(c, "/tasks")) == 1


def test_linear_verified_comment_edits_filters_and_threaded_answer(client, monkeypatch):
    c = client
    send, _ = setup(c, monkeypatch, team="A")
    data = dict(
        id="new", issueId="initial", userId="author", body="Is this released?", parentId="parent"
    )
    event = dict(type="Comment", action="create", data=data)
    assert send(event).get("ignored")
    assert send(event, data=dict(data, teamId="B")).get("ignored")
    data["teamId"] = "A"
    assert send(event, data=dict(data, userId="app")).get("ignored")
    assert send(event, actor={"id": "app"}).get("ignored")
    send(event, expected=403, organizationId="other")
    row = send(event)
    assert send(event, webhookTimestamp=now() * 1000 + 1) == dict(id=row["id"], duplicate=True)
    edit = send(event, data=dict(data, body="Is this released yet?"), action="update")
    assert edit["id"] != row["id"]
    assert send(event, data=dict(data, body="Is this released yet?"), action="update")["duplicate"]
    path = "/incoming/" + edit["id"]
    item = read(c, path)
    assert item["decision"] == "question"
    assert item["source_json"]["user"] == "author" and item["source_json"]["comment"] == "new"
    requested = post(c, path + "/reply", dict(text="Release is pending."))
    assert requested["operation"] == "issue.comment" and requested["status"] == "awaiting_approval"
    assert requested["params"] == dict(issue="initial", parent="parent", text="Release is pending.")
    assert not read(c, "/tasks") and not asyncio.run(integrations.execute_one(c.store))
    assert c.post(c.p + path + "/reply", json=dict(text="duplicate")).status_code == 409
    post(c, "/approvals/" + read(c, "/approvals")[0]["id"], dict(approve=False, note="Revise wording"))
    assert read(c, path)["status"] == "pending"
    assert post(c, path + "/reply", dict(text="Release date unknown"))["id"] != requested["id"]


def created():
    return dict(
        type="AgentSessionEvent",
        action="created",
        appUserId="app",
        oauthClientId="client",
        agentSession=dict(id="session", appUserId="app", issueId="target"),
        promptContext="Investigate the report",
    )


@pytest.mark.parametrize("action", ["accept", "reject", "stop", "decline-reply", "missing-scope"])
def test_stale_progress_cannot_post_after_input_decision(client, monkeypatch, action):
    c = client
    send, _ = setup(c, monkeypatch, ops=["session.response"] if action == "missing-scope" else None)
    event = created()
    path = "/incoming/" + send(event)["id"]
    assert send(event)["duplicate"] and read(c, path)["status"] == "routed"
    assert not asyncio.run(integrations.execute_one(c.store))
    if action == "missing-scope":
        assert not read(c, "/actions") and read(c, path)["first_action"] is None
        return
    first = read(c, path)["first_action"]
    gates = read(c, "/approvals")
    assert len(gates) == 2 and len(read(c, "/actions")) == 1
    start = next(g for g in gates if g["kind"] == "review")
    receipt = next(g for g in gates if g["action_id"] == first)
    assert receipt["kind"] == "founder" and receipt["params"]["session"] == "session"
    post(
        c,
        "/approvals/" + receipt["id"],
        dict(approve=action != "decline-reply", note="Initial reply only"),
    )
    if action == "stop":
        send(
            event,
            action="prompted",
            agentActivity=dict(id="stop", agentSessionId="session", signal="stop"),
        )
    elif action != "decline-reply":
        post(
            c, "/approvals/" + start["id"], dict(approve=action == "accept", note="Decision on starting")
        )
    state = read(c, path)["first_action_status"]
    assert state == ("rejected" if action == "decline-reply" else "cancelled")
    assert not asyncio.run(integrations.execute_one(c.store))


@pytest.mark.parametrize("clock", ["precise", "missing", "invalid", "reversed", "timezone"])
def test_first_receipt_does_not_authorize_execution_or_claim_live_latency(client, monkeypatch, clock):
    c = client
    send, _ = setup(c, monkeypatch)
    sent = []
    stamp = now() - 20

    def timestamp(delta):
        return datetime.fromtimestamp(stamp + delta, UTC).isoformat(timespec="milliseconds")

    start = timestamp(-2)
    recorded = timestamp(8.001)
    if clock == "missing":
        start = recorded = None
    if clock == "invalid":
        start = "invalid"
        recorded = "2026-01-01T00:00:01"
    if clock == "reversed":
        recorded = timestamp(-3)
    if clock == "timezone":
        recorded = timestamp(8).replace("+00:00", "Z")

    async def call(self, query, variables=None):
        session = {"id": "session", "appUser": {"id": "app"}}
        if "agentSession(id:" in query:
            return session
        if "agentActivityCreate(" in query:
            assert "createdAt" in query
            sent.append(variables["input"])
            return {
                "success": True,
                "agentActivity": {
                    "id": "one",
                    "user": {"id": "app"},
                    "agentSession": session,
                    "createdAt": recorded,
                },
            }
        assert "agentActivity(id:" in query
        return {
            "id": "one",
            "agentSession": session,
            "user": {"id": "app"},
            "content": {"__typename": "AgentActivityThoughtContent", "body": sent[0]["content"]["body"]},
        }

    monkeypatch.setattr(Linear, "gql", call)
    body = created()
    body["agentSession"]["createdAt"] = start
    path = "/incoming/" + send(body, webhookTimestamp=stamp * 1000)["id"]
    ref = read(c, path)["first_action"]
    gate = next(g for g in read(c, "/approvals") if g["action_id"] == ref)
    post(c, "/approvals/" + gate["id"], dict(approve=True, note="Confirm receipt only"))
    assert asyncio.run(integrations.execute_one(c.store))
    assert len(sent) == 1 and sent[0]["agentSessionId"] == "session"
    assert not asyncio.run(integrations.execute_one(c.store))
    task = read(c, "/tasks/" + read(c, path)["task_id"])
    assert task["status"] == "awaiting_approval" and task["runs"] == []
    check = post(c, "/actions/" + ref + "/verify-reply")
    assert check["state"] == "matched" and check["first_activity"]["elapsed_to_check_ms"] >= 0
    assert read(c, path)["first_action_check"] == check
    timing = check["first_activity"]
    assert timing["approval_wait_seconds"] >= 0 and timing["elapsed_to_check_ms"] >= 20000
    assert timing["session_to_activity_ms"] == {"precise": 10001, "timezone": 10000}.get(clock)
    assert timing["webhook_to_activity_ms"] == {"precise": 8001, "timezone": 8000}.get(clock)
    assert "visible" not in timing


@pytest.mark.parametrize(
    ("text", "intent"),
    [
        ("What did the test cover?", "question"),
        ("Thanks for the notes", "clarify"),
        ("Please do not save this.", "context"),
    ],
)
def test_mentions_without_an_assignment_do_not_auto_route(client, monkeypatch, text, intent):
    c = client
    send, agent = setup(c, monkeypatch, "slack", channel="C")
    msg = {"type": "app_mention", "channel": "C", "ts": "22", "user": "member", "text": "<@app> " + text}
    event = send(msg)
    path = "/incoming/" + event["id"]
    assert read(c, path)["decision"] == intent
    assert send(dict(msg, type="message"))["duplicate"]
    assert not read(c, "/tasks") and not read(c, "/approvals")
    assert c.post(c.p + path + "/route", json={"agent_id": agent}).status_code == 409
    c.put(
        c.p + path + "/decision", json=dict(decision="handoff", note="Assignee confirmed")
    ).raise_for_status()
    assert post(c, path + "/route", {"agent_id": agent})["status"] == "awaiting_approval"
