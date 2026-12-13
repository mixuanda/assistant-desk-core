"""A plan is checked in advance. Each accepted input is checked again at integration."""

import pytest
from conftest import post
from test_delivery_reviews import complete, get, identity, rpc, task, team, vote
from test_workbench import put


def proposal(a, lead, key="plan", **change):
    def unit(label):
        return dict(agent_id=a, prompt="Check " + label, criteria="Attach " + label + " evidence")

    return dict(
        request_id=key,
        title="Continue a saved exercise",
        goal="Restore the last saved position",
        scope="Isolated exercise",
        lead_id=lead,
        parts=[
            dict(
                ref="store", title="Persist progress", estimate={"input_tokens": 120}, **unit("storage")
            ),
            dict(ref="screen", title="Restore the view", requires=["store"], **unit("reload")),
            dict(ref="notes", title="Document the feature", **unit("text")),
        ],
        integration={**unit("reopen on another client"), **change},
    )


def proposal_gate(c, sign, plan):
    return next(r for r in get(c, "/approvals", sign) if r["id"] == plan["approval_id"])


def ref(row):
    return {"plan_id": row["id"], "revision": row["revision"]}


def setup(c, **changes):
    a, k, review, sign, one, two = team(c)
    spec = proposal(a, review["lead_id"], **changes)
    row = post(c, "/plans", spec)
    return a, k, spec, row, sign, one, two


def check(c, worker, sign, step, allow=True):
    ready = complete(c, worker, get(c, "/tasks/" + step["id"], worker))
    gate = next(r for r in get(c, "/approvals", sign) if r["task_id"] == step["id"])
    assert gate["submission"]["work_plan"]["complete"]
    vote(c, gate, sign, allow)
    return ready


def test_plan_author_review_and_fresh_launch_bind_version_and_all_children(client):
    c = client
    a, k, spec, row, sign, one, two = setup(c, acceptance="large")
    assert post(c, "/plans", spec) == row
    assert get(c, "/tasks") == [] and not post(c, "/claim", token=k)["job"]
    assert c.post(c.p + "/plans/launch", json=ref(row)).status_code == 409
    gate = proposal_gate(c, sign, row)
    assert gate["kind"] == "work_plan" and gate["submission"]["inputs"]["integration"] == [
        "store",
        "screen",
        "notes",
    ]
    assert not get(c, "/approvals", one)
    vote(c, gate, one, expected=403)
    vote(c, gate, sign, revision="prior", expected=409)
    vote(c, gate, sign)
    assert not get(c, "/tasks")
    assert (
        c.post(
            c.p + "/plans/launch", json=ref(row), headers={"Authorization": "Bearer " + sign}
        ).status_code
        == 403
    )
    assert c.post(c.p + "/plans/launch", json=dict(ref(row), revision="wrong")).status_code == 409
    launched = post(c, "/plans/launch", ref(row))
    assert post(c, "/plans/launch", ref(row)) == launched and len(get(c, "/tasks")) == 4
    nodes = {r["ref"]: r for r in launched["steps"]}
    assert nodes["store"]["status"] == "queued" and nodes["screen"]["status"] == "blocked"
    assert nodes["notes"]["status"] == "queued" and nodes["integration"]["status"] == "awaiting_approval"
    vote(c, get(c, "/approvals", one)[0], one)
    assert get(c, "/tasks/" + nodes["integration"]["id"])["status"] == "blocked"
    for name in ("store", "screen", "notes"):
        check(c, k, sign, nodes[name])
    final = complete(c, k, get(c, "/tasks/" + nodes["integration"]["id"], k))
    gate = get(c, "/approvals", one)[0]
    assert gate["submission"]["work_plan"]["revision"] == launched["revision"]
    assert len(gate["submission"]["inputs"]) == 3
    vote(c, gate, one)
    vote(c, get(c, "/approvals", two)[0], two)
    vote(c, get(c, "/approvals", sign)[0], sign)
    assert get(c, "/tasks/" + final["id"])["status"] == "succeeded"
    assert (
        c.post(
            c.p + "/plans/rebuild", json=dict(ref(row), request_id="again", ref="notes", note="new")
        ).status_code
        == 409
    )


def test_rework_only_replaces_affected_children_and_merged_revision(client):
    c = client
    a, k, spec, row, sign, one, two = setup(c)
    vote(c, proposal_gate(c, sign, row), sign)
    launched = post(c, "/plans/launch", ref(row))
    old = {r["ref"]: r for r in launched["steps"]}
    for name in ("store", "screen", "notes"):
        check(c, k, sign, old[name])
    old_root = check(c, k, sign, old["integration"], False)
    put(c, "/tasks/" + old_root["id"] + "/watch", {"watching": True})
    request = dict(ref(row), request_id="recheck", ref="store", note="Repeat restore after saving")
    new = post(c, "/plans/rebuild", request)
    assert post(c, "/plans/rebuild", request) == new
    assert c.post(c.p + "/plans/rebuild", json={**request, "request_id": "again"}).status_code == 409
    gate = proposal_gate(c, sign, new)
    assert gate["submission"]["rebuild"]["replace"] == ["integration", "screen", "store"]
    vote(c, gate, sign)
    rebuilt = post(c, "/plans/launch", ref(new))
    steps = {r["ref"]: r for r in rebuilt["steps"]}
    assert steps["notes"]["id"] == old["notes"]["id"] and steps["notes"]["retained"]
    assert len(get(c, "/tasks")) == 7
    assert not post(c, "/claim", token=k)["job"]
    gates = get(c, "/approvals")
    assert len(gates) == 3 and all(gate["kind"] == "founder" for gate in gates)
    for before in gates:
        vote(c, before)
    for name in ("store", "screen", "integration"):
        assert steps[name]["id"] != old[name]["id"]
        check(c, k, sign, steps[name])
    assert (
        c.post(
            c.p + "/tasks/" + old_root["id"] + "/recover", json={"mode": "retry", "reason": "Old"}
        ).status_code
        == 409
    )
    assert c.post(c.p + "/tasks", json=task(a, depends_on=[old["store"]["id"]])).status_code == 409
    assert not post(c, "/claim", token=k)["job"]
    assigned = get(c, "/plans/" + new["id"])["steps"]
    assert all(r["status"] == "succeeded" for r in assigned)
    new_root = get(c, "/tasks/" + steps["integration"]["id"])
    assert new_root["revision"] != old_root["revision"]
    assert new_root["submissions"][0]["material"]["work_plan"]["inputs"] == {
        n: steps[n]["id"] for n in ("store", "screen", "notes")
    }
    counts = get(c, "/desk")["counts"]
    assert (counts["open"], counts["all"], counts["changes"]) == (0, 4, 1)
    history = get(c, "/desk?view=changes")["items"][0]
    assert history["id"] == old_root["id"] and history["superseded_by"] == new_root["id"]
    assert history["changes"][0]["type"] == "task.superseded"
    assert get(c, "/overview")["tasks"] == {"succeeded": 4}
    matches = post(c, "/desk/matches", {"goal": spec["goal"]})
    assert [m["id"] for m in matches] == [new_root["id"]]
    put(c, "/tasks/" + old_root["id"] + "/watch", {"watching": False})
    assert get(c, "/desk")["counts"]["changes"] == 0
    assert get(c, "/plans")["items"][1]["successor"] == new["id"]


@pytest.mark.parametrize(
    "error", ["duplicate", "unknown", "cycle", "missing_criteria", "incomplete", "same_title"]
)
def test_incomplete_plan_never_schedules_a_partial_graph(client, error):
    c = client
    a, _, review, *_ = team(c)
    spec = proposal(a, review["lead_id"])
    if error == "same_title":
        spec["parts"][1]["title"] = spec["title"].upper()
    if error == "duplicate":
        spec["parts"][2]["ref"] = "screen"
    if error == "unknown":
        spec["parts"][2]["requires"] = ["unknown"]
    if error == "cycle":
        spec["parts"][0]["requires"] = ["screen"]
    if error == "missing_criteria":
        spec["parts"][2].pop("criteria")
    if error == "incomplete":
        spec["parts"] = spec["parts"][:1]
    assert c.post(c.p + "/plans", json=spec).status_code == 422
    assert not get(c, "/tasks") and not get(c, "/approvals") and not get(c, "/plans")["items"]


def test_private_mcp_plan_is_scoped_and_declined_plan_cannot_launch(client):
    c = client
    a, _, review, sign, _, _ = team(c)
    _, author = identity(c, "duet", "coordinator")
    _, other = identity(c, "gemini", "coordinator")
    spec = proposal(a, review["lead_id"])
    plan = rpc(c, author, "propose_plan", **spec)
    assert rpc(c, author, "propose_plan", **spec) == plan
    assert rpc(c, author, "get_plan", plan_id=plan["id"])["steps"] == []
    assert (
        c.get(c.p + "/plans/" + plan["id"], headers={"Authorization": "Bearer " + other}).status_code
        == 403
    )
    vote(c, proposal_gate(c, sign, plan), sign, False)
    assert (
        c.post(
            c.p + "/plans/launch", json=ref(plan), headers={"Authorization": "Bearer " + author}
        ).status_code
        == 409
    )
    fresh = rpc(c, author, "propose_plan", **dict(spec, request_id="second"))
    vote(c, proposal_gate(c, sign, fresh), sign)
    launched = rpc(c, author, "launch_plan", **ref(fresh))
    assert len(launched["steps"]) == 4 and launched["status"] == "launched"
    assert rpc(c, author, "launch_plan", **ref(fresh)) == launched


def test_account_change_invalidates_approved_assignment_and_proposer_can_withdraw(client):
    c = client
    a, _, _, plan, sign, *_ = setup(c)
    vote(c, proposal_gate(c, sign, plan), sign)
    with c.store.tx() as tx:
        tx.edit("agents", a, account="Different account")
    assert c.post(c.p + "/plans/launch", json=ref(plan)).status_code == 409
    assert not get(c, "/tasks")
    assert (
        post(c, "/plans/withdraw", dict(plan_id=plan["id"], note="Review reassignment"))["status"]
        == "withdrawn"
    )


@pytest.mark.parametrize("replace", [False, True])
def test_omitted_or_wrong_child_cannot_be_signed_at_integration(client, replace):
    c = client
    a, k, _, row, sign, *_ = setup(c)
    vote(c, proposal_gate(c, sign, row), sign)
    steps = post(c, "/plans/launch", ref(row))["steps"]
    for part in steps[:-1]:
        check(c, k, sign, part)
    other = post(
        c,
        "/tasks",
        task(
            a,
            acceptance="small",
            lead_id=get(c, "/plans/" + row["id"])["lead_id"],
            criteria="A separate test",
        ),
    )
    root = steps[-1]["id"]
    if replace:
        # Give the unrelated delivery a higher priority without changing the reviewed plan.
        with c.store.tx() as tx:
            tx.edit("tasks", other["id"], priority=10)
        complete(c, k, other)
        vote(c, get(c, "/approvals", sign)[0], sign)
    with c.store.tx() as tx:
        tx.sql("DELETE FROM dependencies WHERE task_id=? AND depends_on=?", root, steps[1]["id"])
        if replace:
            tx.add("dependencies", task_id=root, depends_on=other["id"])
    complete(c, k, get(c, "/tasks/" + root, k))
    gate = next(g for g in get(c, "/approvals", sign) if g["task_id"] == root)
    assert not gate["submission"]["work_plan"]["complete"]
    vote(c, gate, sign, expected=409)
    assert get(c, "/tasks/" + root)["status"] == "awaiting_review"
    vote(c, gate, sign, False)
    assert get(c, "/tasks/" + root)["status"] == "changes_requested"


def test_new_goal_conflict_after_review_rolls_back_the_entire_launch(client):
    c = client
    a, _, spec, row, sign, *_ = setup(c)
    vote(c, proposal_gate(c, sign, row), sign)
    other = post(c, "/tasks", task(a, goal=spec["goal"].upper()))
    assert c.post(c.p + "/plans/launch", json=ref(row)).status_code == 409
    assert [t["id"] for t in get(c, "/tasks")] == [other["id"]]
    assert not get(c, "/plans/" + row["id"])["steps"]
    post(c, "/plans/withdraw", {"plan_id": row["id"], "note": "Compare with the new request"})
    amended = dict(
        spec, request_id="distinguish", distinct_tasks=[other["id"]], overlap_note="A different client"
    )
    fresh = post(c, "/plans", amended)
    vote(c, proposal_gate(c, sign, fresh), sign)
    assert len(post(c, "/plans/launch", ref(fresh))["steps"]) == 4


def test_multiple_revisions_only_compare_against_latest_deliveries(client):
    c = client
    a, k, spec, row, sign, *_ = setup(c)
    for version in range(3):
        vote(c, proposal_gate(c, sign, row), sign)
        launched = post(c, "/plans/launch", ref(row))
        for approval in get(c, "/approvals"):
            vote(c, approval)
        for step in launched["steps"]:
            if not step["retained"]:
                check(c, k, sign, step, step["ref"] != "integration" or version == 2)
        if version != 2:
            row = post(
                c,
                "/plans/rebuild",
                dict(ref(row), request_id=f"return-{version}", ref="notes", note="Recheck the text"),
            )
    assert len(get(c, "/tasks")) == 8
    assert get(c, "/overview")["tasks"] == {"succeeded": 4}
    assert len(post(c, "/desk/matches", {"goal": spec["goal"]})) == 1
