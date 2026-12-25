"""Signed synthetic input through result release. The Linear transport is a stub."""

from uuid import uuid4

import pytest
from conftest import post
from test_delivery_reviews import get, identity, vote
from test_enterprise import team
from test_scoped_receipts import inbox as inbox

from adc.security import token

CRITERIA = "核对交付版本、来源、依据和剩余限制。"


def config(crew, writeback=True):
    return dict(
        reviewed_route=dict(agent_id=crew["executor"][0], lead_id=crew["lead"][0], criteria=CRITERIA),
        writeback=writeback,
    )


def route(f, body):
    return f.c.put(f.c.p + "/connections/" + f.key + "/routing", json=body)


def setup(f, *, writeback=True):
    _, crew = team(f.c)
    reply = route(f, config(crew, writeback))
    reply.raise_for_status()
    assert "route_agent" not in reply.json()["config"]
    return crew


def event(f, key="current"):
    f.clock.ms += 2000
    ev = f.build(session=key)
    incoming = f.send(ev)
    assert not incoming["duplicate"] and f.send(ev)["duplicate"]
    return f.get(incoming)


def approval(c, key, task_id):
    return next(a for a in get(c, "/approvals", key) if a["task_id"] == task_id and not a["action_id"])


@pytest.mark.parametrize(
    "inbox,writeback",
    [
        (("session.read", "session.progress", "session.response", "issue.comment", "issue.read"), True),
        (("session.read", "session.progress"), False),
    ],
    indirect=["inbox"],
)
def test_native_to_signed_revision(inbox, writeback):
    f = inbox
    c = f.c
    members = setup(f, writeback=writeback)
    author, worker = members["executor"]
    lead, sign = members["lead"]
    one, two = members["first"][1], members["second"][1]
    f.consent().raise_for_status()
    row = event(f)
    assert row["first_action_status"] == "receipt_ready" and f.run() and not f.run()
    assert len(f.calls) == 1
    tid = row["task_id"]
    url = "/tasks/" + tid
    t = get(c, url)
    assert t["requester"] == f.key and t["agent_id"] == author
    assert t["status"] == "awaiting_approval" and not t["runs"]
    assert t["review_level"] == "large" and t["criteria"] == CRITERIA and t["lead_id"] == lead
    assert t["source_json"]["review_pin"] == row["source_json"]["review_pin"]
    gate = approval(c, None, tid)
    assert gate["kind"] == "founder"
    vote(c, gate, one, expected=403)
    vote(c, gate, sign, expected=403)
    assert not post(c, "/claim", token=worker)["job"]
    vote(c, gate)
    job = post(c, "/claim", token=worker)["job"]
    assert job["task"]["id"] == tid
    path = "/runs/" + job["run"]["id"] + "/events"
    for phase in ("accept", "start", "complete"):
        body = dict(kind=phase, event_id=uuid4().hex)
        if phase == "complete":
            body.update(
                external_session="synthetic",
                message="样本完成",
                artifact="sample-v1",
                evidence=["模拟检查"],
            )
        result = post(c, path, body, worker)
    assert post(c, path, body, worker) == result
    submitted = get(c, url)
    rev = submitted["revision"]
    assert rev and submitted["status"] == "awaiting_review"
    assert not post(c, "/claim", token=worker)["job"]
    assert not f.run() and len(f.calls) == 1
    assert not get(c, "/approvals", sign)
    gate = approval(c, one, tid)
    vote(c, gate, one, expected=409, revision="other")
    vote(c, gate, one)
    assert not get(c, "/approvals", sign) and not get(c, "/approvals", one)
    second = approval(c, two, tid)
    vote(c, second, one, expected=403)
    vote(c, second, two)
    assert get(c, url)["status"] == "awaiting_review" and not f.run()
    final = approval(c, sign, tid)
    assert final["kind"] == "signoff" and final["revision"] == rev
    assert sorted(x["service"] for x in final["reviews"]) == ["anthropic", "google"]
    vote(c, final, two, expected=403)
    vote(c, final, sign)
    vote(c, final, sign, expected=409)
    accepted = get(c, url)
    assert (
        accepted["status"] == "succeeded" and accepted["revision"] == rev and len(accepted["runs"]) == 1
    )
    pending = [a for a in get(c, "/actions") if a["operation"] == "session.response"]
    assert len(pending) == int(writeback)
    if writeback:
        assert pending[0]["status"] == "awaiting_approval"
    assert not f.run() and len(f.calls) == 1


def test_vacant_review_seat_cannot_downgrade_to_default(inbox):
    f = inbox
    crew = setup(f)
    f.consent().raise_for_status()
    with f.c.store.tx() as tx:
        tx.sql("UPDATE credentials SET revoked_at=1 WHERE subject=?", crew["second"][0])
    row = event(f)
    assert row["status"] == "pending" and not row["task_id"] and not row["first_action"]
    assert not f.run() and not f.calls
    failed = f.c.post(
        f.c.p + "/incoming/" + row["id"] + "/route",
        json=dict(agent_id=crew["executor"][0], approval="founder"),
    )
    assert failed.status_code in (403, 409)
    assert not get(f.c, "/tasks")
    assert route(f, config(crew)).status_code == 403


def test_reject_missing_family_and_duplicate_roles(inbox):
    f = inbox
    _, crew = team(f.c)
    wrong = config(crew)
    wrong["reviewed_route"]["lead_id"] = crew["executor"][0]
    assert route(f, wrong).status_code == 403
    with f.c.store.tx() as tx:
        tx.sql("UPDATE credentials SET revoked_at=1 WHERE subject=?", crew["second"][0])
    identity(f.c, "claude-code", "reviewer", boundary="organization")
    identity(f.c, "chatgpt", "reviewer", boundary="organization")
    identity(f.c, "gemini", "reviewer", boundary="personal")
    assert route(f, config(crew)).status_code == 403


def test_disable_is_explicit_and_never_reinterprets_pending_requests(inbox):
    f = inbox
    c = f.c
    crew = setup(f)
    f.consent().raise_for_status()
    c.put(c.p + "/policy", json=dict(approve_all=True, automation=False)).raise_for_status()
    held = event(f)
    assert held["status"] == "pending"
    assert route(f, dict(route_agent=crew["executor"][0])).status_code == 409
    assert route(f, dict(writeback=False)).status_code == 409
    assert route(f, dict(close_reviewed_route=True, route_agent=crew["executor"][0])).status_code == 422
    off = route(f, dict(close_reviewed_route=True))
    off.raise_for_status()
    assert not off.json()["config"].get("reviewed_route")
    assert not off.json()["config"].get("route_agent")
    assert (
        c.post(
            c.p + "/incoming/" + held["id"] + "/route",
            json=dict(agent_id=crew["executor"][0], approval="founder"),
        ).status_code
        == 409
    )
    assert not get(c, "/tasks") and not f.calls


def test_authentication_and_manual_policy_cannot_be_skipped(inbox):
    f = inbox
    crew = setup(f)
    c = f.c
    c.put(c.p + "/policy", json=dict(approve_all=True, automation=True)).raise_for_status()
    assert f.consent().status_code == 403
    row = event(f)
    assert row["first_action_status"] == "awaiting_approval"
    assert not f.run() and not f.calls
    assert approval(c, None, row["task_id"])["kind"] == "founder"
    assert not post(c, "/claim", token=crew["executor"][1])["job"]
    assert (
        c.put(
            c.p + "/connections/" + f.key + "/routing",
            json=config(crew),
            headers={"Authorization": "Bearer " + crew["lead"][1]},
        ).status_code
        == 403
    )


def test_invalid_criteria_or_injected_initial_config(inbox):
    f = inbox
    _, crew = team(f.c)
    invalid = config(crew)
    invalid["reviewed_route"]["criteria"] = " "
    assert route(f, invalid).status_code == 422
    invalid["reviewed_route"]["criteria"] = "a" * 513
    assert route(f, invalid).status_code == 422
    reply = f.c.post(
        f.c.p + "/connections",
        json=dict(
            provider="linear",
            name="Sample",
            auth="oauth",
            boundary="organization",
            config=config(crew),
            secrets=dict(client_id="lab", client_secret=token(), signing_secret=token()),
        ),
    )
    assert reply.status_code in (400, 422)


def test_manual_route_must_keep_exact_signed_delivery_requirements(inbox):
    f = inbox
    crew = setup(f)
    c = f.c
    c.put(c.p + "/policy", json=dict(automation=False)).raise_for_status()
    held = event(f)
    assert held["status"] == "pending" and held["source_json"]["review_pin"]
    path = "/incoming/" + held["id"] + "/route"
    exact = dict(
        agent_id=crew["executor"][0],
        approval="founder",
        lead_id=crew["lead"][0],
        acceptance="large",
        writeback=True,
        criteria=CRITERIA,
    )
    for delta in [
        dict(approval="review"),
        dict(lead_id=f.worker),
        dict(acceptance="medium"),
        dict(criteria="changed"),
        dict(writeback=False),
        dict(agent_id=f.worker),
    ]:
        assert c.post(c.p + path, json={**exact, **delta}).status_code in (409, 403)
    task = post(c, path, exact)
    assert task["status"] == "awaiting_approval" and task["review_level"] == "large"
    assert approval(c, None, task["id"])["kind"] == "founder"
    assert not f.run()


def test_prompt_stays_with_original_sender_and_pinned_review(inbox):
    f = inbox
    c = f.c
    crew = setup(f)
    row = event(f)
    assert row["task_id"]

    def reply(user, key, session="current"):
        msg = f.build(session=session)
        msg.update(
            action="prompted",
            agentActivity={
                "id": key,
                "userId": user,
                "agentSessionId": session,
                "content": {"body": "提交补充依据。"},
            },
        )
        return f.get(f.send(msg))

    assert not reply("creator", "other-session", "not-started")["task_id"]
    assert not reply("different", "mismatch")["task_id"]
    good = reply("creator", "matching")
    assert good["task_id"] and good["task_id"] != row["task_id"]
    t = get(c, "/tasks/" + good["task_id"])
    assert t["review_level"] == "large" and t["lead_id"] == crew["lead"][0]
    assert t["status"] == "awaiting_approval"
    assert route(f, dict(close_reviewed_route=True)).is_success
    assert route(f, dict(route_agent=crew["executor"][0], writeback=True)).is_success
    assert not reply("creator", "after-close")["task_id"]
    assert not f.run() and not f.calls


def test_new_review_setting_withdraws_unsent_receipt_and_keeps_task(inbox):
    f = inbox
    crew = setup(f)
    f.consent().raise_for_status()
    row = event(f)
    assert row["first_action_status"] == "receipt_ready"
    changed = config(crew)
    changed["reviewed_route"]["criteria"] = "版本和来源必须可追溯。"
    route(f, changed).raise_for_status()
    assert f.get(row)["first_action_status"] == "cancelled"
    assert not f.run() and not f.calls
    assert get(f.c, "/tasks/" + row["task_id"])["criteria"] == CRITERIA
    next_row = event(f, "next-session")
    assert next_row["first_action_status"] == "awaiting_approval"
    assert get(f.c, "/tasks/" + next_row["task_id"])["criteria"] == changed["reviewed_route"]["criteria"]


def test_wrong_or_unverified_app_cannot_use_review_route(inbox):
    f = inbox
    _, crew = team(f.c)
    with f.c.store.tx() as tx:
        tx.sql("UPDATE connections SET identity='org:other' WHERE id=?", f.key)
    assert route(f, config(crew)).status_code == 403
    assert not f.calls


def test_full_reply_route_does_not_grant_a_receipt_window(inbox):
    f = inbox
    crew = setup(f)
    assert f.consent("issue.create").status_code == 403
    assert (
        f.consent(seconds=90, max_receipts=2, confirmation="仅在本时段限量发送固定收件回执").status_code
        == 403
    )
    assert route(f, dict(route_agent=crew["executor"][0], **config(crew))).status_code == 422
    assert not f.calls


@pytest.mark.parametrize("inbox", [("session.read", "session.progress")], indirect=True)
def test_scoped_window_on_two_distinct_reviewed_tasks(inbox):
    f = inbox
    setup(f, writeback=False)
    f.consent(
        seconds=100, max_receipts=2, confirmation="仅在本时段限量发送固定收件回执"
    ).raise_for_status()
    for n in range(3):
        row = event(f, "sample" + str(n))
        assert f.run() == (n < 2)
        assert len(f.calls) == min(n + 1, 2)
        assert approval(f.c, None, row["task_id"])["kind"] == "founder"
        task = get(f.c, "/tasks/" + row["task_id"])
        assert task["review_level"] == "large" and not task["runs"]
    assert not f.run()
