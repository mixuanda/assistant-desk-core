"""Original-thread coordination uses separate write approvals and actual readbacks."""

import asyncio

from conftest import post
from test_delivery_reviews import get, identity, vote
from test_followup import CASE, change, report
from test_intake import created, setup

from adc import integrations
from adc.adapters.collaboration import Slack

PLAN = dict(
    phase="plan",
    responsibilities="The editor will check the sample.",
    dependencies="We have the sample.",
    next_step="Run the verification.",
)
RECEIPT = dict(phase="understanding", understanding="You want the report checked.")


def thread(c, mp, ops=None):
    send, agent = setup(c, mp, "slack", channel="C", ops=ops or ["message.post", "thread.read"])
    event = dict(
        type="message",
        channel="C",
        ts="27",
        thread_ts="9",
        user="sender",
        text="Please assign this to the editor",
    )
    item = send(event)
    assert send(event)["duplicate"]
    key = post(c, "/credentials", dict(label="Exec", agent_id=agent, permissions=["read", "execute"]))[
        "token"
    ]
    return item, agent, key


def gate(c, aid):
    return next(g for g in get(c, "/approvals") if g.get("action_id") == aid)


def approve(c, aid):
    assert not asyncio.run(integrations.execute_one(c.store))
    vote(c, gate(c, aid))
    assert asyncio.run(integrations.execute_one(c.store))
    assert not asyncio.run(integrations.execute_one(c.store))


def mock(mp):
    messages = []

    async def call(self, method, data=None, post=False):
        if method == "chat.postMessage":
            assert post and data["channel"] == "C" and data["thread_ts"] == "9"
            message = {**data, "ts": str(len(messages) + 53), "team": "org", "user": "app"}
            messages.append(message)
            return {**message, "message": message}
        assert method == "conversations.replies"
        assert data["ts"] == "9" and data["channel"] == "C"
        return {"messages": [m for m in messages if m["ts"] == data["oldest"]]}

    mp.setattr(Slack, "call", call)
    return messages


def route(c, item, a):
    return post(
        c,
        "/incoming/" + item["id"] + "/route",
        dict(agent_id=a, writeback=True, understanding=RECEIPT["understanding"], approval="founder"),
    )


def test_three_readbacks_match_original_thread_and_only_final_clears_followup(client, monkeypatch):
    c = client
    item, a, key = thread(c, monkeypatch)
    messages = mock(monkeypatch)
    lead, _ = identity(c, "dot", "coordinator")
    t = route(c, item, a)
    path = "/tasks/" + t["id"]
    api = path + "/thread"
    first = get(c, api)["steps"][0]["id"]
    assert c.post(c.p + api, json=RECEIPT).status_code == 409
    assert c.post(c.p + api, json=PLAN).status_code == 409
    vote(c, gate(c, None))
    assert not post(c, "/claim", token=key)["job"]
    approve(c, first)
    assert c.post(c.p + api, json=PLAN).status_code == 409

    def verify(aid):
        return post(c, "/actions/" + aid + "/verify-reply")["state"]

    assert verify(first) == "matched" and len(messages) == 1
    assert c.post(c.p + api, json=dict(PLAN, channel="elsewhere")).status_code == 422
    assert c.post(c.p + api, json=PLAN, headers={"Authorization": "Bearer " + key}).status_code == 403
    plan = post(c, api, PLAN)
    approve(c, plan["id"])
    assert not post(c, "/claim", token=key)["job"]
    messages[-1]["user"] = "other"
    assert verify(plan["id"]) == "different"
    assert not post(c, "/claim", token=key)["job"]
    messages[-1]["user"] = "app"
    assert verify(plan["id"]) == "matched"
    assert get(c, api)["ready"]
    run = report(c, key, t["id"])
    assert not post(c, "/claim", token=key)["job"]
    assert len(get(c, "/actions")) == 2 and get(c, api)["next_phase"] == "delivery"
    b = post(c, path + "/followups", dict(kind="internal", lead_id=lead, **CASE))
    edit = "/desk/followups/" + b["id"]
    b = post(c, edit, change(b, "evidence"))
    b = post(c, edit, change(b, "verify", owner_override=True))
    assert c.post(c.p + edit, json=change(b, "close", owner_override=True)).status_code == 409

    def unconfirmed():
        return get(c, "/desk/daily?view=unconfirmed")["counts"]["unconfirmed"]

    assert unconfirmed() == 1
    delivery = dict(
        phase="delivery", review="Result sampled", remaining="No open issues", run_id=run["id"]
    )
    assert c.post(c.p + api, json=dict(delivery, run_id="wrong")).status_code == 409
    final = post(c, api, delivery)
    assert c.post(c.p + api, json=delivery).status_code == 409
    approve(c, final["id"])
    assert unconfirmed() == 1 and get(c, "/desk?view=all")["items"][0]["receipt"]["state"] == "unchecked"
    assert verify(final["id"]) == "matched" and unconfirmed() == 0
    b = get(c, "/desk/followups")["items"][0]
    assert post(c, edit, change(b, "close", owner_override=True))["status"] == "closed"
    assert not get(c, api)["next_phase"] and c.post(c.p + api, json=delivery).status_code == 409
    assert len(messages) == len(get(c, path)["writebacks"]) == 3
    assert all(r["check"] == "matched" for r in get(c, api)["steps"])
    assert "understanding" in messages[0]["text"] and "Responsibilities" in messages[1]["text"]
    assert "Example complete" in messages[2]["text"] and "No open issues" in messages[2]["text"]


def test_cancelling_thread_withdraws_unsent_approved_step(client, monkeypatch):
    c = client
    item, a, _ = thread(c, monkeypatch)
    t = route(c, item, a)
    path = "/tasks/" + t["id"]
    first = get(c, path + "/thread")["steps"][0]["id"]
    vote(c, gate(c, first))
    post(c, path + "/cancel")
    assert get(c, path + "/thread")["stopped"]
    assert not asyncio.run(integrations.execute_one(c.store))
    assert get(c, "/actions/" + first)["status"] == "cancelled"
    assert c.post(c.p + path + "/thread", json=RECEIPT).status_code == 409


def test_missing_thread_read_grant_rolls_back_manual_route(client, monkeypatch):
    c = client
    item, a, _ = thread(c, monkeypatch, ops=["message.post"])
    res = c.post(
        c.p + "/incoming/" + item["id"] + "/route",
        json=dict(agent_id=a, writeback=True, understanding="Confirm"),
    )
    assert res.status_code == 403 and not get(c, "/tasks") and not get(c, "/actions")
    assert get(c, "/incoming/" + item["id"])["status"] == "pending"


def test_linear_replaces_unsent_generic_progress_then_respects_stop(client, monkeypatch):
    c = client
    send, _ = setup(c, monkeypatch)
    event = created()
    path = "/incoming/" + send(event)["id"]
    item = get(c, path)
    update = "/tasks/" + item["task_id"] + "/thread"
    first = post(c, update, RECEIPT)
    assert get(c, "/actions/" + item["first_action"])["status"] == "cancelled"
    assert get(c, path)["first_action"] == first["id"]
    gate1 = gate(c, first["id"])
    assert gate1["operation"] == "session.progress" and gate1["params"]["session"] == "session"
    vote(c, gate1)
    send(
        event, action="prompted", agentActivity=dict(id="stop", agentSessionId="session", signal="stop")
    )
    assert get(c, update)["stopped"] and get(c, path)["first_action_status"] == "cancelled"
    assert not asyncio.run(integrations.execute_one(c.store))


def test_recheck_before_plan_send_detects_new_mismatch(client, monkeypatch):
    c = client
    item, a, _ = thread(c, monkeypatch)
    messages = mock(monkeypatch)
    t = route(c, item, a)
    api = "/tasks/" + t["id"] + "/thread"
    ref = get(c, api)["steps"][0]["id"]
    approve(c, ref)
    verify = "/actions/" + ref + "/verify-reply"
    assert post(c, verify)["state"] == "matched"
    second = post(c, api, PLAN)
    vote(c, gate(c, second["id"]))
    messages[0]["text"] = "different"
    assert post(c, verify)["state"] == "different"
    assert asyncio.run(integrations.execute_one(c.store))
    assert len(messages) == 1 and get(c, "/actions/" + second["id"])["status"] == "cancelled"
    assert not get(c, api)["next_phase"]
