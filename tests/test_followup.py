"""Local data exercises recovery without impersonating a coordinator or an owner."""

from uuid import uuid4

from conftest import external, post
from test_delivery_reviews import complete, get, identity, rpc, task, team, vote
from test_workbench import put

from adc.security import now

CASE = dict(
    reason="Slot unavailable",
    impact="Integration is delayed",
    attempted="Checked capacity",
    resolver="Scheduler",
    entry="Worker status",
    clear_when="Available slot and live worker",
)


def report(c, worker, task_id, finish="complete"):
    job = post(c, "/claim", token=worker)["job"]
    assert job and job["task"]["id"] == task_id
    path = "/runs/" + job["run"]["id"] + "/events"
    for k in ("accept", "start", finish):
        post(
            c,
            path,
            dict(
                kind=k,
                event_id=uuid4().hex,
                message="Example " + k,
                external_session="same-session" if k == "start" else None,
            ),
            worker,
        )
    return job["run"]


def change(item, action, **args):
    return {
        "step": action,
        "note": "Inspected the execution record",
        "version": item["version"],
        "observation": item["observation"],
        **args,
    }


def test_hold_requires_evidence_and_designated_lead_does_not_restart_running_work(client):
    c = client
    a, k = external(c)
    lead, selected = identity(c, "dot", "coordinator")
    _, other = identity(c, "duet", "coordinator")
    t = post(c, "/tasks", task(a), selected)
    path = "/tasks/" + t["id"] + "/followups"
    b = post(c, path, dict(kind="internal", lead_id=lead, **CASE))
    assert not post(c, "/claim", token=k)["job"]
    assert get(c, "/desk")["items"][0]["held"]
    assert c.post(c.p + path, json=dict(kind="internal", lead_id=lead, **CASE)).status_code == 409
    assert not get(c, "/desk/followups", other)["items"]
    assert c.get(c.p + "/desk/followups", headers={"Authorization": "Bearer " + k}).status_code == 403
    edit = "/desk/followups/" + b["id"]
    note = change(b, "verify")
    assert (
        c.post(c.p + edit, json=note, headers={"Authorization": "Bearer " + selected}).status_code == 409
    )
    b = post(c, edit, change(b, "evidence"))
    note = change(b, "verify")
    assert c.post(c.p + edit, json=note).status_code == 403
    assert c.post(c.p + edit, json=note, headers={"Authorization": "Bearer " + other}).status_code == 403
    assert (
        c.post(
            c.p + edit,
            json={**note, "observation": "stale"},
            headers={"Authorization": "Bearer " + selected},
        ).status_code
        == 409
    )
    cleared = post(c, edit, note, selected)
    assert cleared["status"] == "verified" and not get(c, "/desk")["items"][0]["held"]
    report(c, k, t["id"])
    assert (
        c.post(
            c.p + edit, json=change(cleared, "close"), headers={"Authorization": "Bearer " + selected}
        ).status_code
        == 409
    )
    assert not post(c, "/claim", token=k)["job"]
    assert get(c, "/desk/followups")["items"][0]["current"]["has_result"]


def test_lead_recovers_once_through_founder_and_only_closes_after_requester_ack(client):
    c = client
    a, k = external(c)
    lead, selected = identity(c, "dot", "coordinator")
    t = post(c, "/tasks", task(a), selected)
    first = report(c, k, t["id"], "fail")
    path = "/tasks/" + t["id"] + "/recover"
    payload = {"mode": "resume", "reason": "Checkpoint verified"}
    entry = dict(request_id="case-1", task_id=t["id"], **CASE)
    b = rpc(c, selected, "report_blocker", **entry)
    assert rpc(c, selected, "report_blocker", **entry) == b and b["lead_id"] == lead
    assert b["original_run"] == first["id"] and b["current"]["checkpoint"]
    assert c.post(c.p + path, json=payload).status_code == 409
    edit = "/desk/followups/" + b["id"]
    b = post(c, edit, change(b, "evidence", note="Verified slot freed"))

    def latest():
        return rpc(c, selected, "list_blockers")["items"][0]

    def resolve(action):
        return rpc(c, selected, "update_blocker", item_id=b["id"], **change(latest(), action))

    assert resolve("verify")["status"] == "verified"
    assert post(c, path, payload)["status"] == "awaiting_approval"
    assert c.post(c.p + path, json=payload).status_code == 409
    assert not post(c, "/claim", token=k)["job"]
    gate = get(c, "/approvals")[0]
    assert gate["kind"] == "founder"
    vote(c, gate)
    again = report(c, k, t["id"])
    assert again["attempt"] == 2 and again["session_id"] == first["session_id"]
    result = latest()
    assert result["status"] == "recovery_requested"
    ref = result["current"]["receipt"]["event_id"]
    post(c, "/events/" + ref + "/ack", token=k)
    assert not latest()["current"]["receipt"]["received"]
    page = get(c, "/desk/daily?view=unconfirmed")
    assert page["counts"]["unconfirmed"] == page["counts"]["blockers"] == 1
    assert page["items"][0]["open_blocker"]["id"] == b["id"]
    assert page["items"][0]["receipt"]["event_id"] == ref
    assert (
        c.post(
            c.p + edit, json=change(latest(), "close"), headers={"Authorization": "Bearer " + selected}
        ).status_code
        == 409
    )
    rpc(c, selected, "ack_event", event_id=ref)
    assert resolve("close")["status"] == "closed"
    counts = get(c, "/desk/daily")["counts"]
    assert counts["unconfirmed"] == counts["blockers"] == counts["checks"] == 0
    assert not rpc(c, selected, "list_blockers")["items"]
    assert len(get(c, "/tasks/" + t["id"])["runs"]) == 2
    history = get(c, "/desk/followups?view=history")["items"][0]["history"]
    assert [x["kind"] for x in history] == [
        "opened",
        "evidence",
        "verify",
        "recovery_requested",
        "close",
    ]
    assert history[-1]["snapshot"]["receipt"]["received"]


def test_personal_actions_require_explicit_owner_and_do_not_become_team_data(client):
    c = client
    a, k = external(c)
    t = post(c, "/tasks", task(a, priority=10, due_at=now() - 80))
    mine = "/desk/followups?view=mine"
    path = "/tasks/" + t["id"] + "/followups"
    assert not get(c, mine)["items"]
    personal = {**CASE, "kind": "owner_action", "reason": "Private item for provider access"}
    b = post(c, path, personal)
    assert get(c, mine)["items"][0]["id"] == b["id"]
    assert not get(c, "/desk/followups")["items"]
    for resource in ("/events", "/tasks/" + t["id"], "/desk", "/desk?view=attention"):
        assert personal["reason"] not in str(get(c, resource))
    assert (
        c.post(c.p + path, json=dict(CASE, kind="owner_review", revision="unknown")).status_code == 409
    )
    put(c, "/members", {"name": "other", "password": "test another passphrase", "role": "owner"})
    c.post(
        "/api/v1/login", json={"name": "other", "password": "test another passphrase"}
    ).raise_for_status()
    assert not get(c, mine)["items"]
    edit = "/desk/followups/" + b["id"]
    assert c.post(c.p + edit, json=change(b, "withdraw")).status_code == 404
    report(c, k, t["id"])
    c.post(
        "/api/v1/login", json={"name": "owner", "password": "sample local passphrase"}
    ).raise_for_status()
    assert post(c, edit, change(b, "withdraw"))["status"] == "withdrawn"
    assert not get(c, mine)["items"]
    assert get(c, "/desk/followups?view=history")["items"][0]["status"] == "withdrawn"


def test_distinct_approval_purposes_require_current_signed_revision_and_exact_target(client):
    c = client
    a, k, review, sign, *_ = team(c)
    t = post(c, "/tasks", task(a, acceptance="small", **review))
    path = "/tasks/" + t["id"]
    choice = path + "/decisions"
    ready = complete(c, k, t)
    body = dict(
        purpose="merge",
        decision="allow",
        target="sample branch",
        revision=ready["revision"],
        note="Checked exact revision",
    )
    owner = post(c, path + "/followups", dict(kind="owner_review", revision=ready["revision"], **CASE))
    post(c, "/desk/followups/" + owner["id"], change(owner, "close"))
    assert get(c, path)["status"] == "awaiting_review"
    assert c.post(c.p + choice, json=body).status_code == 409
    vote(c, get(c, "/approvals", sign)[0], sign)
    assert get(c, choice) == []
    assert c.post(c.p + choice, json=dict(body, revision="stale")).status_code == 409
    assert (
        c.post(c.p + choice, json=body, headers={"Authorization": "Bearer " + sign}).status_code == 403
    )
    decision = post(c, choice, body)
    assert decision["purpose"] == "merge" and decision["decided_by"]
    assert c.post(c.p + choice, json=body).status_code == 409
    assert (
        c.post(
            c.p + choice, json=dict(body, purpose="send", decision="revoke", previous=decision["id"])
        ).status_code
        == 409
    )
    post(c, choice, dict(body, decision="revoke", previous=decision["id"]))
    post(c, choice, dict(body, decision="deny", purpose="publish", target="Example version"))
    post(c, choice, dict(body, decision="deny", purpose="send", target="Project thread"))
    assert len(get(c, choice)) == 4 and get(c, "/actions") == []
