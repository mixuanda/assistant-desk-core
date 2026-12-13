"""One signed assignment, one integration task and one original thread across reviews."""

from uuid import uuid4

import pytest
from conftest import post
from test_coordinated_replies import PLAN, approve, gate, mock, route, thread
from test_delivery_reviews import get, identity, vote
from test_plans import check, proposal, proposal_gate, ref
from test_workbench import put


def verify(c, aid):
    return post(c, "/actions/" + aid + "/verify-reply")["state"]


def setup(c, mp, confirmed=True):
    item, aid, worker = thread(c, mp)
    messages = mock(mp)
    lead, sign = identity(c, "dot", "coordinator", permissions=["read", "dispatch", "approve"])
    task = route(c, item, aid)
    path = "/tasks/" + task["id"]
    first = get(c, path + "/thread")["steps"][0]["id"]
    spec = dict(proposal(aid, lead), reply=PLAN)
    if confirmed:
        approve(c, first)
        assert verify(c, first) == "matched"
    return task, path, spec, worker, sign, messages


def launch(c, path, spec, sign):
    result = post(c, path + "/plans", spec)
    assert post(c, path + "/plans", spec) == result
    assert c.post(c.p + path + "/thread", json=PLAN).status_code == 409
    assert c.post(c.p + path + "/plans", json=dict(spec, request_id="second")).status_code == 409
    assert len(get(c, "/tasks")) == 1
    g = proposal_gate(c, sign, result)
    assert g["submission"]["thread"]["reply"] == PLAN
    assert g["submission"]["spec"]["parts"][0]["approval"] == "founder"
    vote(c, g, sign)
    assert len(get(c, "/tasks")) == 1
    opened = post(c, "/plans/launch", ref(result))
    assert post(c, "/plans/launch", ref(result)) == opened
    assert len(get(c, "/tasks")) == 4
    return opened


def accept_gates(c, path, worker):
    root = get(c, path)
    info = get(c, path + "/thread")
    plan = info["steps"][1]["id"]
    pending = get(c, "/approvals")
    assert all(g["kind"] == "founder" for g in pending)
    for g in pending:
        if g["task_id"] != root["id"]:
            vote(c, g)
    assert not post(c, "/claim", token=worker)["job"]
    approve(c, plan)
    assert not post(c, "/claim", token=worker)["job"]
    assert verify(c, plan) == "matched"
    assert not post(c, "/claim", token=worker)["job"]
    vote(c, gate(c, None))
    return info["steps"][0]["id"], plan


def finish(c, worker, sign, opened, passed=True):
    nodes = {n["ref"]: n for n in opened["steps"]}
    for name in ("store", "screen", "notes"):
        if not nodes[name]["retained"]:
            check(c, worker, sign, nodes[name])
    job = post(c, "/claim", token=worker)["job"]
    root = nodes["integration"]["id"]
    assert job["task"]["id"] == root and len(job["inputs"]) == 3
    path = "/runs/" + job["run"]["id"] + "/events"
    for state in ("accept", "start", "complete"):
        fields = (
            dict(
                message="Merged artifact is ready",
                artifact="complete-build",
                evidence=["All original inputs checked"],
            )
            if state == "complete"
            else {}
        )
        post(c, path, dict(kind=state, event_id=uuid4().hex, **fields), worker)
    waiting = get(c, "/tasks/" + root)
    assert waiting["status"] == "awaiting_review"
    assert {r["phase"] for r in waiting["writebacks"]} <= {"understanding", "plan"}
    assert not post(c, "/claim", token=worker)["job"]
    review = next(g for g in get(c, "/approvals", sign) if g["task_id"] == root)
    assert review["submission"]["work_plan"]["complete"]
    vote(c, review, sign, passed)
    return get(c, "/tasks/" + root)


def confirm(c, task):
    path = "/tasks/" + task["id"] + "/thread"
    assert get(c, path)["next_phase"] == "delivery"
    reply = dict(
        phase="delivery",
        review="Checked on two clients",
        remaining="None",
        run_id=task["current_run"],
        revision=task["revision"],
    )
    assert c.post(c.p + path, json=dict(reply, revision="other")).status_code == 409
    final = post(c, path, reply)
    approve(c, final["id"])
    assert verify(c, final["id"]) == "matched"
    assert c.post(c.p + path, json=reply).status_code == 409
    assert all(s["check"] == "matched" for s in get(c, path)["steps"])
    assert get(c, "/desk?view=all&task_id=" + task["id"])["items"][0]["receipt"]["received"]


def test_reviewed_request_keeps_identity_and_uses_three_original_readbacks(client, monkeypatch):
    c = client
    t, path, spec, worker, sign, messages = setup(c, monkeypatch)
    original = gate(c, None)
    opened = launch(c, path, spec, sign)
    assert opened["steps"][-1]["id"] == t["id"] == opened["thread_task"]
    assert get(c, path)["session_id"] == t["session_id"]
    assert len(get(c, "/approvals")) == 5
    vote(c, original, expected=409)
    first, plan = accept_gates(c, path, worker)
    messages[0]["user"] = "other"
    assert verify(c, first) == "different"
    assert not post(c, "/claim", token=worker)["job"]
    messages[0]["user"] = "app"
    assert verify(c, first) == "matched"
    task = finish(c, worker, sign, opened)
    assert task["status"] == "succeeded" and task["id"] == t["id"] and len(task["runs"]) == 1
    assert task["submissions"][0]["material"]["work_plan"]["complete"]
    confirm(c, task)
    assert len(messages) == 3 and PLAN["responsibilities"] in messages[1]["text"]
    assert all(m["thread_ts"] == "9" and m["channel"] == "C" for m in messages)
    assert len(get(c, "/tasks")) == 4 and len(get(c, "/actions")) == 3


def test_returned_integration_rechecks_plan_without_replaying_first_message(client, monkeypatch):
    c = client
    t, path, spec, worker, sign, messages = setup(c, monkeypatch)
    opened = launch(c, path, spec, sign)
    first, _ = accept_gates(c, path, worker)
    old = finish(c, worker, sign, opened, False)
    assert old["status"] == "changes_requested"
    rebuild = dict(ref(opened), request_id="repeat", ref="store", note="Fix persistence")
    assert c.post(c.p + "/plans/rebuild", json=rebuild).status_code == 422
    new = post(
        c, "/plans/rebuild", dict(rebuild, reply=dict(PLAN, next_step="Recheck the storage change"))
    )
    vote(c, proposal_gate(c, sign, new), sign)
    again = post(c, "/plans/launch", ref(new))
    root = again["steps"][-1]["id"]
    assert root != t["id"] and get(c, path)["superseded_by"] == root
    assert get(c, "/incoming/" + old["source_json"]["incoming"])["task_id"] == root
    assert not get(c, path + "/thread")["next_phase"]
    assert accept_gates(c, "/tasks/" + root, worker)[0] == first
    messages[0]["user"] = "other"
    assert verify(c, first) == "different" and not post(c, "/claim", token=worker)["job"]
    messages[0]["user"] = "app"
    assert verify(c, first) == "matched"
    ready = finish(c, worker, sign, again)
    assert ready["revision"] != old["revision"]
    confirm(c, ready)
    assert len(messages) == 4 and "Recheck the storage change" in messages[2]["text"]
    assert len(get(c, "/tasks")) == 7 and get(c, "/overview")["tasks"] == {"succeeded": 4}


@pytest.mark.parametrize(
    "problem",
    ["unconfirmed", "other_actor", "wrong_executor", "wrong_thread", "rescheduled", "cancelled"],
)
def test_stale_or_unrelated_proposal_cannot_release_parts(client, monkeypatch, problem):
    c = client
    t, path, spec, worker, sign, messages = setup(c, monkeypatch, confirmed=problem != "unconfirmed")

    def submit(body, headers=None):
        return c.post(c.p + path + "/plans", json=body, headers=headers or {})

    if problem == "unconfirmed":
        assert submit(spec).status_code == 409
    elif problem == "other_actor":
        assert submit(spec, {"Authorization": "Bearer " + sign}).status_code == 403
    elif problem == "wrong_executor":
        other, _ = identity(c, "codex", "executor")
        spec["integration"]["agent_id"] = other
        assert submit(spec).status_code == 409
    else:
        candidate = post(c, path + "/plans", spec)
        vote(c, proposal_gate(c, sign, candidate), sign)
        if problem == "wrong_thread":
            with c.store.tx() as tx:
                tx.edit("tasks", t["id"], source_json={**t["source_json"], "thread_ts": "other"})
        elif problem == "rescheduled":
            put(c, path + "/plan", dict(plan_version=1, due_at=1000, note="Review the new date"))
        else:
            post(c, path + "/cancel")
            assert get(c, "/plans/" + candidate["id"])["status"] == "withdrawn"
        assert c.post(c.p + "/plans/launch", json=ref(candidate)).status_code == 409
    assert len(get(c, "/tasks")) == len(get(c, "/actions")) == 1
    assert not post(c, "/claim", token=worker)["job"]


def linear_request(c, mp):
    from test_intake import created
    from test_intake import setup as connector

    from adc.adapters.collaboration import Linear

    send, agent = connector(c, mp)
    put(c, "/policy", {"automation": False})
    session = {"id": "session", "appUser": {"id": "app"}}
    activity = {}

    async def request(self, query, variables=None):
        if "agentSession(id:" in query:
            return session
        if "agentActivityCreate(" in query:
            item = variables["input"]
            assert item["agentSessionId"] == "session"
            key = "activity" + str(len(activity) + 1)
            activity[key] = item["content"]
            return {
                "success": True,
                "agentActivity": {"id": key, "user": {"id": "app"}, "agentSession": session},
            }
        assert "agentActivity(id:" in query
        key = variables["id"]
        saved = activity[key]
        return {
            "id": key,
            "agentSession": session,
            "user": {"id": "app"},
            "content": {
                "__typename": "AgentActivity" + saved["type"].title() + "Content",
                "body": saved["body"],
            },
        }

    mp.setattr(Linear, "gql", request)
    event = created()
    entry = send(event)
    assert send(event)["duplicate"]
    worker = post(
        c, "/credentials", dict(label="External", agent_id=agent, permissions=["read", "execute"])
    )["token"]
    lead, sign = identity(c, "dot", "coordinator", permissions=["read", "dispatch", "approve"])
    t = route(c, entry, agent)
    path = "/tasks/" + t["id"]
    first = get(c, path + "/thread")["steps"][0]["id"]
    approve(c, first)
    assert verify(c, first) == "matched"
    assert get(c, "/incoming/" + entry["id"])["first_action_check"]["state"] == "matched"
    opened = launch(c, path, dict(proposal(agent, lead), reply=PLAN), sign)
    accept_gates(c, path, worker)

    def stop():
        return send(
            event,
            action="prompted",
            agentActivity=dict(id="stop", agentSessionId="session", signal="stop"),
        )

    return t, path, worker, sign, activity, opened, stop


def test_native_session_returns_approved_result_and_checks_the_exact_three_activities(
    client, monkeypatch
):
    c = client
    _, _, worker, sign, activity, opened, _ = linear_request(c, monkeypatch)
    ready = finish(c, worker, sign, opened)
    confirm(c, ready)
    assert [v["type"] for v in activity.values()] == ["thought", "thought", "response"]
    assert len(get(c, "/actions")) == 3 and len(get(c, "/tasks")) == 4


def test_native_stop_cancels_waiting_parts_and_requests_confirmation_from_active_executor(
    client, monkeypatch
):
    c = client
    t, path, worker, _, activity, opened, stop = linear_request(c, monkeypatch)
    job = post(c, "/claim", token=worker)["job"]
    endpoint = "/runs/" + job["run"]["id"] + "/events"
    for phase in ("accept", "start"):
        post(c, endpoint, dict(kind=phase, event_id=uuid4().hex), worker)
    stop()
    assert stop()["duplicate"]
    assert get(c, path + "/thread")["stopped"] and get(c, path)["status"] == "cancelled"
    states = [x["status"] for x in get(c, "/plans/" + opened["id"])["steps"]]
    assert states.count("cancelled") == 3 and states.count("cancelling") == 1
    post(c, endpoint, dict(kind="cancel", event_id=uuid4().hex), worker)
    for item in opened["steps"]:
        assert get(c, "/tasks/" + item["id"])["status"] == "cancelled"
        assert (
            c.post(
                c.p + "/tasks/" + item["id"] + "/recover", json=dict(mode="retry", reason="Stopped")
            ).status_code
            == 409
        )
    assert not post(c, "/claim", token=worker)["job"]
    assert len(activity) == 2 and not get(c, "/approvals")


def test_native_stop_closes_proposal_for_returned_integration(client, monkeypatch):
    c = client
    _, path, worker, sign, activity, opened, stop = linear_request(c, monkeypatch)
    finish(c, worker, sign, opened, False)
    candidate = post(
        c,
        "/plans/rebuild",
        dict(ref(opened), request_id="rebuild", ref="integration", note="Recheck", reply=PLAN),
    )
    assert (
        c.post(
            c.p + path + "/recover", json=dict(mode="retry", reason="Already waiting for a replacement")
        ).status_code
        == 409
    )
    stop()
    assert get(c, "/plans/" + candidate["id"])["status"] == "withdrawn"
    assert not get(c, "/approvals", sign) and len(activity) == 2


def test_plan_rejection_keeps_origin_and_changed_message_cannot_replace_signed_text(client, monkeypatch):
    c = client
    _, path, spec, worker, sign, messages = setup(c, monkeypatch)
    first = post(c, path + "/plans", spec)
    vote(c, proposal_gate(c, sign, first), sign, False)
    assert len(get(c, "/tasks")) == 1 and get(c, path + "/thread")["next_phase"] == "plan"
    opened = launch(c, path, dict(spec, request_id="new-review"), sign)
    assert opened["status"] == "launched"
    reply = get(c, path + "/thread")["steps"][1]["id"]
    vote(c, gate(c, reply), allow=False)
    assert (
        c.post(c.p + path + "/thread", json=dict(PLAN, next_step="Different scope")).status_code == 409
    )
    new = post(c, path + "/thread", PLAN)
    assert new["id"] != reply
    assert len(messages) == 1 and not post(c, "/claim", token=worker)["job"]
    vote(c, gate(c, None), allow=False)
    assert get(c, "/actions/" + new["id"])["status"] == "cancelled"
    assert not get(c, "/approvals") and get(c, path + "/thread")["stopped"]


def test_assigned_executor_cannot_cancel_a_whole_linked_plan(client, monkeypatch):
    c = client
    t, path, spec, worker, sign, _ = setup(c, monkeypatch)
    other, _ = identity(c, "gemini", "executor")
    spec["parts"][0]["agent_id"] = other
    launch(c, path, spec, sign)
    put(c, "/agents/" + t["agent_id"] + "/permissions", {"permissions": ["read", "execute", "dispatch"]})
    key = post(
        c,
        "/credentials",
        dict(label="Separate dispatch", agent_id=t["agent_id"], permissions=["read", "dispatch"]),
    )["token"]
    res = c.post(c.p + path + "/cancel", json={}, headers={"Authorization": "Bearer " + key})
    assert res.status_code == 403 and all(s["status"] == "awaiting_approval" for s in get(c, "/tasks"))
    post(c, path + "/cancel")
    assert all(s["status"] == "cancelled" for s in get(c, "/tasks"))
    assert not get(c, "/approvals")
