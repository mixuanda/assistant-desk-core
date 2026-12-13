"""Run completion and revision-bound delivery acceptance are different facts."""

import json
from uuid import uuid4

import pytest
from conftest import post


def identity(c, provider, role="reviewer", **fields):
    who = post(
        c,
        "/agents",
        dict(
            name=provider + " " + uuid4().hex[:6],
            account="Test account",
            role=role,
            provider=provider,
            **fields,
        ),
    )
    key = post(
        c, "/credentials", dict(label="Review test", agent_id=who["id"], permissions=who["permissions"])
    )["token"]
    return who["id"], key


def get(c, path, key=None):
    r = c.get(c.p + path, headers={"Authorization": "Bearer " + key} if key else {})
    assert r.is_success, r.text
    return r.json()


def rpc(c, key, tool, **args):
    r = c.post(
        "/mcp",
        headers={"Authorization": "Bearer " + key},
        json={
            "jsonrpc": "2.0",
            "id": 3,
            "method": "tools/call",
            "params": {"name": tool, "arguments": args},
        },
    ).json()["result"]
    assert not r["isError"], r
    return json.loads(r["content"][0]["text"])


def task(agent, **kw):
    return dict(agent_id=agent, title="Check service", prompt="Return the build.", **kw)


def complete(c, worker, expected, *, artifact="sample-v1", evidence=True):
    job = post(c, "/claim", token=worker)["job"]
    assert job["task"]["id"] == expected["id"]
    path = "/runs/" + job["run"]["id"] + "/events"
    for kind in ("accept", "start"):
        post(c, path, dict(kind=kind, event_id=uuid4().hex), worker)
    payload = dict(
        kind="complete",
        event_id=uuid4().hex,
        external_session="build-" + expected["session_id"],
        message="Build is ready",
        artifact=artifact,
        evidence=["Integration tests passed"] if evidence else [],
    )
    result = post(c, path, payload, worker)
    assert post(c, path, payload, worker) == result
    assert result["status"] == "succeeded"
    assert result["task_status"] == "awaiting_review"
    data = get(c, "/tasks/" + expected["id"])
    assert data["status"] == "awaiting_review"
    assert data["revision"] == result["revision"] == data["submissions"][-1]["id"]
    assert not data["writebacks"]
    return data


def vote(c, gate, key=None, allow=True, expected=200, **values):
    body = {"approve": allow, "note": "Checked the sample", "revision": gate.get("revision"), **values}
    res = c.post(
        c.p + "/approvals/" + gate["id"],
        headers={"Authorization": "Bearer " + key} if key else {},
        json=body,
    )
    assert res.status_code == expected, res.text
    return res.json()


def team(c):
    author, worker = identity(c, "codex", "executor")
    lead, sign = identity(c, "dot", "coordinator", permissions=["read", "approve", "dispatch"])
    _, first = identity(c, "claude-code")
    _, second = identity(c, "gemini")
    return author, worker, dict(lead_id=lead, criteria="Integration tests pass"), sign, first, second


def test_large_delivery_plan_two_services_and_designated_coordinator(client):
    c = client
    a, worker, review, sign, one, two = team(c)
    _, same = identity(c, "cowork")
    _, alias = identity(c, "custom", service_id="CLAUDE_CODE")
    _, source = identity(c, "chatgpt")
    _, org = identity(c, "custom", boundary="organization", service_id="other")
    _, unknown = identity(c, "custom")
    t = post(c, "/tasks", task(a, acceptance="large", **review))
    dep = post(c, "/tasks", task(a, depends_on=[t["id"]]))
    assert t["status"] == "awaiting_approval" and dep["status"] == "blocked"
    assert not post(c, "/claim", token=worker)["job"]
    plan = get(c, "/approvals", one)[0]
    assert plan["kind"] == "review"
    vote(c, plan, one)
    delivery = complete(c, worker, t)
    rev = delivery["revision"]
    gate = rpc(c, one, "pending_approvals")[0]
    assert gate["kind"] == "delivery" and gate["revision"] == rev
    assert gate["submission"]["result"]["text"] == "Build is ready"
    assert gate["submission"]["criteria"] == review["criteria"]
    assert "submission" not in get(c, "/approvals")[0]
    for denied in (sign, source, org, unknown):
        assert not get(c, "/approvals", denied)
        vote(c, gate, denied, expected=403)
    vote(c, gate, one, expected=409, revision=None)
    vote(c, gate, one, expected=409, revision="previous")
    args = dict(
        approval_id=gate["id"], revision=rev, approve=True, note="Build confirmed", request_id="check1"
    )
    v = rpc(c, one, "decide_approval", **args)
    assert rpc(c, one, "decide_approval", **args) == v
    assert v["service"] == "anthropic"
    gate = get(c, "/approvals", two)[0]
    assert gate["revision"] == rev and len(gate["reviews"]) == 1
    for duplicate in (one, same, alias):
        assert get(c, "/approvals", duplicate) == []
        vote(c, gate, duplicate, expected=403)
    vote(c, gate, two)
    gate = get(c, "/approvals", sign)[0]
    assert gate["kind"] == "signoff" and gate["revision"] == rev and len(gate["reviews"]) == 2
    assert not any(e["type"] == "task.succeeded" for e in get(c, "/events?task_id=" + t["id"]))
    assert get(c, "/tasks/" + dep["id"])["status"] == "blocked"
    vote(c, gate, two, expected=403)
    vote(c, gate, sign)
    vote(c, gate, sign, expected=409)
    assert get(c, "/tasks/" + t["id"])["status"] == "succeeded"
    assert get(c, "/tasks/" + dep["id"])["status"] == "queued"
    assert [
        e["data"]["revision"]
        for e in get(c, "/events?task_id=" + t["id"])
        if e["type"] == "task.succeeded"
    ] == [rev]


def test_veto_recovery_resets_votes_and_only_releases_the_new_revision(client):
    c = client
    a, worker, review, sign, one, _ = team(c)
    t = post(c, "/tasks", task(a, acceptance="medium", **review))
    dep = post(c, "/tasks", task(a, depends_on=[t["id"]]))
    done = complete(c, worker, t)
    vote(c, get(c, "/approvals", one)[0], one)
    vote(c, get(c, "/approvals", sign)[0], sign, allow=False)
    assert get(c, "/tasks/" + t["id"])["status"] == "changes_requested"
    assert get(c, "/tasks/" + dep["id"])["status"] == "blocked"
    path = "/tasks/" + t["id"] + "/recover"
    item = post(c, path, dict(mode="resume", reason="Please fix the rejected revision"))
    assert item["session_id"] == t["session_id"] and not item["result"] and not item["revision"]
    assert not post(c, "/claim", token=worker)["job"]
    vote(c, get(c, "/approvals")[0])
    again = complete(c, worker, item, artifact="sample-v2")
    assert len(again["submissions"]) == 2 and again["revision"] != done["revision"]
    assert not get(c, "/approvals", sign)
    gate = get(c, "/approvals", one)[0]
    assert not gate["reviews"]
    vote(c, gate, one, revision=done["revision"], expected=409)
    vote(c, gate, one)
    vote(c, get(c, "/approvals", sign)[0], sign)
    assert get(c, "/tasks/" + dep["id"])["status"] == "queued"


@pytest.mark.parametrize("invalid", ["missing-evidence", "changed", "revoked"])
def test_insufficient_or_changed_proof_cannot_release(client, invalid):
    c = client
    a, worker, review, sign, one, two = team(c)
    t = post(c, "/tasks", task(a, acceptance="medium", **review))
    done = complete(c, worker, t, evidence=invalid != "missing-evidence")
    gate = get(c, "/approvals", one)[0]
    if invalid == "changed":
        with c.store.tx() as tx:
            tx.edit("tasks", done["id"], result={"text": "Different result"})
    if invalid == "revoked":
        prev = vote(c, gate, one)
        with c.store.tx() as tx:
            tx.edit("agents", prev["decided_by"], permissions=["read"])
        gate = get(c, "/approvals", sign)[0]
        one = sign
    vote(c, gate, one, expected=409)
    if invalid != "changed":
        vote(c, gate, one, allow=False)
    else:
        post(c, "/tasks/" + t["id"] + "/cancel")
    assert get(c, "/tasks/" + t["id"])["status"] in {"cancelled", "changes_requested"}
    assert not get(c, "/approvals")


def test_composite_requires_each_review_and_merged_artifact(client):
    c = client
    a, worker, review, sign, one, two = team(c)
    b, integrator = identity(c, "claude", "executor")
    t = post(c, "/tasks", task(a, acceptance="small", **review))
    parent = post(
        c, "/tasks", task(b, acceptance="medium", depends_on=[t["id"]], composite=True, **review)
    )
    item = complete(c, worker, t)
    assert not post(c, "/claim", token=integrator)["job"]
    vote(c, get(c, "/approvals", sign)[0], sign)
    complete(c, integrator, parent, artifact=None)
    gate = get(c, "/approvals", two)[0]
    assert gate["submission"]["inputs"][0]["revision"] == item["revision"]
    assert not get(c, "/approvals", one)
    _, source = identity(c, "codex-cloud")
    assert not get(c, "/approvals", source)
    vote(c, gate, two, expected=409)
    vote(c, gate, two, allow=False)
    assert get(c, "/tasks/" + t["id"])["status"] == "succeeded"
    item = post(
        c, "/tasks/" + parent["id"] + "/recover", dict(mode="retry", reason="Publish merged test proof")
    )
    vote(c, get(c, "/approvals")[0])
    complete(c, integrator, item, artifact="merged-build")
    vote(c, get(c, "/approvals", two)[0], two)
    vote(c, get(c, "/approvals", sign)[0], sign)
    assert get(c, "/tasks/" + parent["id"])["status"] == "succeeded"
    assert len(get(c, "/tasks/" + t["id"])["runs"]) == 1
