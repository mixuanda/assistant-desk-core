"""Original-author Linear proposals against a private, synthetic GraphQL service."""

import asyncio
import json
from types import SimpleNamespace

import pytest
from conftest import post

from adc import integrations
from adc.adapters.collaboration import Linear
from adc.security import token


def rpc(c, key, name, *, error=False, hidden=False, **arguments):
    res = c.post(
        "/mcp",
        headers={"Authorization": "Bearer " + key},
        json={
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": name, "arguments": arguments},
        },
    ).json()
    if hidden:
        assert res["error"] == {"code": -32602, "message": "Unknown or unauthorized tool"}
        return
    res = res["result"]
    assert res["isError"] == error, res
    if not error:
        return json.loads(res["content"][0]["text"])


def identity(c, provider, name):
    agent = post(
        c,
        "/agents",
        dict(
            provider=provider,
            name=name,
            account="Example",
            role="coordinator",
            permissions=["tools", "approve", "read", "inbox", "dispatch"],
        ),
    )
    key = post(
        c, "/credentials", dict(label="Grant", agent_id=agent["id"], permissions=agent["permissions"])
    )["token"]
    return agent["id"], key


def gates(c):
    return c.get(c.p + "/approvals").json()


def authorize(c, item):
    gate = next(g for g in gates(c) if g["action_id"] == item["id"])
    assert gate["kind"] == "founder"
    return post(c, "/approvals/" + gate["id"], dict(approve=True, note="Reviewed app and scope"))


@pytest.fixture
def setup(client, monkeypatch):
    c = client
    author, key = identity(c, "duet", "Writer")
    lead, review = identity(c, "dot", "Review lead")
    other, outsider = identity(c, "gemini", "Unrelated agent")
    state = SimpleNamespace(
        key=key,
        review=review,
        outsider=outsider,
        other=other,
        writes=[],
        edits={},
        checks=0,
        author=author,
        lead=lead,
        viewer="app-1",
        reported="app-1",
        team="team-a",
        more=False,
        parent_title="Specification",
        matches=[
            dict(
                id="existing",
                title="Same title",
                team={"id": "team-a"},
                identifier="ABC-1",
                url="https://linear.example/test",
                updatedAt="before",
            )
        ],
    )

    async def graphql(self, query, variables=None):
        assert "createAsUser" not in query
        if "viewer {" in query:
            return {"id": state.viewer, "organization": {"id": "org"}}
        if "searchIssues(" in query:
            assert variables == {"term": "Same title", "team": "team-a"}
            return {"nodes": state.matches, "pageInfo": {"hasNextPage": state.more}}
        if "issue(id:" in query and variables["id"] != "parent":
            data = state.writes[0]
            assert variables["id"] == data["id"] and "creator{id}" in query
            state.checks += 1
            if callback := getattr(state, "during_read", None):
                callback()
            return {
                "id": data["id"],
                "identifier": "ABC-2",
                "title": data["title"],
                "description": data["description"],
                "team": {"id": state.team},
                "creator": {"id": state.reported},
                "parent": {"id": data["parentId"]} if data.get("parentId") else None,
                **state.edits,
            }
        if "issue(id:" in query:
            assert variables["id"] == "parent"
            return {"id": "parent", "team": {"id": "team-a"}, "title": state.parent_title}
        assert "issueCreate(" in query
        data = variables["input"]
        assert set(data) <= {"id", "teamId", "title", "description", "parentId"}
        assert data["teamId"] == "team-a" and data["title"] == "Same title"
        assert "Three tests pass" in data["description"]
        state.writes.append(data)
        return {
            "success": True,
            "issue": {
                "id": data["id"],
                "title": data["title"],
                "team": {"id": state.team},
                "identifier": "ABC-2",
                "url": "https://linear.example/ABC-2",
                "creator": {"id": state.reported},
                "parent": {"id": data["parentId"]} if data.get("parentId") else None,
            },
        }

    monkeypatch.setattr(Linear, "gql", graphql)
    state.ops = ["issue.search", "issue.create", "issue.read"]
    cfg = dict(operations=state.ops, team="team-a", author_agent=author, issue_reviewer=lead)
    state.setup = dict(
        name="Writer app",
        auth="oauth",
        provider="linear",
        boundary="personal",
        config=cfg,
        secrets=dict(client_id="test", client_secret=token(), signing_secret=token()),
    )
    conn = post(c, "/connections", state.setup)
    state.cid = conn["id"]
    state.grants = c.p + "/agents/" + author + "/tools/" + state.cid
    post(c, "/connections/" + state.cid + "/test")
    c.put(state.grants, json={"operations": state.ops}).raise_for_status()
    return state


def request(c, state, op, params, request_id="write", error=False):
    return rpc(
        c,
        state.key,
        "request_operation",
        connection_id=state.cid,
        request_id=request_id,
        operation=op,
        params=params,
        error=error,
    )


def propose(c, state, parent=False, *, error=False):
    search = request(c, state, "issue.search", {"term": "Same title"}, "lookup")
    authorize(c, search)
    assert asyncio.run(integrations.execute_one(c.store))
    payload = dict(
        connection_id=state.cid,
        search_id=search["id"],
        request_id="proposal",
        title="Same title",
        description="A distinct goal for review",
        criteria="Three tests pass",
    )
    if parent:
        read = request(c, state, "issue.read", {"issue": "parent"}, "parent")
        authorize(c, read)
        assert asyncio.run(integrations.execute_one(c.store))
        payload["parent_read_id"] = read["id"]
    draft = rpc(c, state.key, "propose_linear_issue", **payload, error=error)
    if not error:
        assert rpc(c, state.key, "propose_linear_issue", **payload) == draft
        rpc(c, state.key, "propose_linear_issue", **{**payload, "request_id": "other"}, error=True)
        return draft


def sign(c, state, draft, *, allow=True):
    gate = rpc(c, state.review, "pending_approvals")[0]
    assert gate["kind"] == "issue_draft" and gate["submission"]["app"] == "org:app-1"
    assert gate["submission"]["candidates"][0]["id"] == "existing"
    args = dict(
        approval_id=draft["approval_id"],
        request_id="review",
        revision=draft["revision"],
        note="Compared scope, team and criteria",
        approve=allow,
    )
    if allow:
        rpc(c, state.review, "decide_approval", error=True, **args)
        args["distinct_from"] = ["existing"]
    else:
        args["existing_issue"] = "existing"
    for credential in [state.key, state.outsider]:
        assert rpc(c, credential, "pending_approvals") == []
        rpc(c, credential, "decide_approval", error=True, **args)
    rpc(c, state.review, "decide_approval", error=True, **{**args, "revision": "stale"})
    return rpc(c, state.review, "decide_approval", **args)


def ref(draft):
    return {k: draft[k] for k in ("draft_id", "revision")}


def test_author_submits_once_with_approved_hierarchy_and_independent_owner_consent(client, setup):
    c, s = client, setup
    d = propose(c, s, parent=True)
    assert d["status"] == "pending"
    request(c, s, "issue.create", ref(d), error=True)
    assert not asyncio.run(integrations.execute_one(c.store)) and not s.writes
    sign(c, s, d)
    rpc(c, s.review, "get_linear_draft", draft_id=d["draft_id"], hidden=True)
    for p in [dict(ref(d), title="edited"), dict(ref(d), revision="changed")]:
        request(c, s, "issue.create", p, error=True)
    item = request(c, s, "issue.create", ref(d))
    assert request(c, s, "issue.create", ref(d)) == item
    request(c, s, "issue.create", ref(d), "again", error=True)
    assert item["status"] == "awaiting_approval"
    assert not asyncio.run(integrations.execute_one(c.store)) and not s.writes
    preview = gates(c)[0]["params"]
    assert preview["parent"] == "parent" and preview["revision"] == d["revision"]
    authorize(c, item)
    assert asyncio.run(integrations.execute_one(c.store))
    assert not asyncio.run(integrations.execute_one(c.store))
    proof = rpc(c, s.key, "get_operation", action_id=item["id"])
    assert proof["status"] == "succeeded" and proof["result"]["author"] == "org:app-1"
    assert proof["result"]["issue"]["identifier"] == "ABC-2"
    assert len(s.writes) == 1 and s.writes[0]["parentId"] == "parent"
    assert rpc(c, s.key, "get_linear_draft", draft_id=d["draft_id"])["operation_status"] == "succeeded"


def test_link_instead_of_creating_and_raw_paths_are_closed(client, setup):
    c, s = client, setup
    d = propose(c, s)
    sign(c, s, d, allow=False)
    row = rpc(c, s.key, "get_linear_draft", draft_id=d["draft_id"])
    assert row["status"] == "linked" and row["linked_issue"] == "existing"
    request(c, s, "issue.create", ref(d), error=True)
    assert (
        c.post(
            c.p + "/connections/" + s.cid + "/actions",
            headers={"Idempotency-Key": "manual"},
            json={"operation": "issue.create", "params": ref(d)},
        ).status_code
        == 403
    )
    assert (
        c.put(c.p + "/agents/" + s.other + "/tools/" + s.cid, json={"operations": s.ops}).status_code
        == 403
    )
    assert not s.writes and not asyncio.run(integrations.execute_one(c.store))


@pytest.mark.parametrize("change", ["app", "matches", "parent", "lead", "grant", "creator", "team"])
def test_changes_before_or_after_submission_require_fresh_evidence(client, setup, change):
    c, s = client, setup
    d = propose(c, s, parent=True)
    sign(c, s, d)
    item = request(c, s, "issue.create", ref(d))
    authorize(c, item)
    if change == "app":
        s.viewer = "different-app"
    elif change == "matches":
        s.matches[0]["updatedAt"] = "after"
    elif change == "parent":
        s.parent_title = "Rewritten"
    elif change == "lead":
        c.put(c.p + "/agents/" + s.lead + "/enabled", json={"enabled": False}).raise_for_status()
    elif change == "grant":
        c.put(s.grants, json={"operations": []}).raise_for_status()
    elif change == "creator":
        s.reported = "someone-else"
    elif change == "team":
        s.team = "team-b"
    asyncio.run(integrations.execute_one(c.store))
    assert not asyncio.run(integrations.execute_one(c.store))
    action = c.get(c.p + "/actions/" + item["id"]).json()
    if change in {"creator", "team"}:
        assert action["status"] == "uncertain" and len(s.writes) == 1
    else:
        assert action["status"] in {"failed", "cancelled"} and not s.writes
    request(c, s, "issue.create", ref(d), "another-submit", error=True)


def test_truncated_search_or_revoked_review_cannot_proceed(client, setup):
    c, s = client, setup
    s.more = True
    propose(c, s, error=True)
    assert not gates(c)


def test_revoking_originating_grant_withdraws_pending_proposal(client, setup):
    c, s = client, setup
    d = propose(c, s)
    assert gates(c)
    c.put(s.grants, json={"operations": []}).raise_for_status()
    assert not gates(c)
    c.put(s.grants, json={"operations": s.ops}).raise_for_status()
    request(c, s, "issue.create", ref(d), error=True)
    rpc(c, s.key, "get_linear_draft", draft_id=d["draft_id"], error=True)
    assert not s.writes


def create_and_check(c, s, parent=True):
    draft = propose(c, s, parent=parent)
    sign(c, s, draft)
    item = request(c, s, "issue.create", ref(draft))
    authorize(c, item)
    assert asyncio.run(integrations.execute_one(c.store))
    assert len(s.writes) == 1 and not s.checks
    return item["id"], "/actions/" + item["id"] + "/verify-reply"


def test_creation_readback_compares_exact_approved_contents_and_records_only_checks(client, setup):
    c, s = client, setup
    aid, path = create_and_check(c, s)
    original = rpc(c, s.key, "get_operation", action_id=aid)
    assert original["readback"] is None
    rpc(c, s.outsider, "get_operation", action_id=aid, error=True)
    assert c.post(c.p + path, headers={"Authorization": "Bearer " + s.key}).status_code == 403
    report = post(c, path)
    assert report["state"] == "matched" and all(report["checks"].values())
    assert s.checks == 1
    for field, replacement, check in [
        ("title", "Edited", "text"),
        ("description", "Changed criteria", "text"),
        ("identifier", "Other", "object"),
        ("id", "Other", "object"),
        ("team", {"id": "different"}, "target"),
        ("parent", None, "target"),
        ("creator", {"id": "other"}, "author"),
    ]:
        s.edits = {field: replacement}
        report = post(c, path)
        assert report["state"] == "different" and report["checks"][check] is False
        assert sum(report["checks"].values()) == 3
        updated = rpc(c, s.key, "get_operation", action_id=aid)
        assert updated["result"] == original["result"]
        assert updated["readback"] == {k: report[k] for k in ("state", "checks", "at")}
        assert "Changed criteria" not in str(updated)
    s.edits = {"creator": None}
    assert post(c, path)["state"] == "unavailable"
    s.edits = {}
    s.viewer = "other-app"
    assert post(c, path)["state"] == "unavailable"
    assert len(s.writes) == 1 and s.checks == 9
    assert not asyncio.run(integrations.execute_one(c.store))


@pytest.mark.parametrize("when", ["before", "during", "missing"])
def test_issue_verification_stays_with_the_original_read_grant(client, setup, when):
    c, s = client, setup
    if when == "missing":
        c.put(s.grants, json={"operations": ["issue.search", "issue.create"]}).raise_for_status()
    aid, path = create_and_check(c, s, parent=False)

    def revoke():
        with c.store.tx() as tx:
            tx.sql("UPDATE tool_grants SET revoked_at=1 WHERE connection_id=?", s.cid)

    if when == "before":
        revoke()
    if when == "during":
        s.during_read = revoke
    assert c.post(c.p + path).status_code == 403
    assert s.checks == int(when == "during") and len(s.writes) == 1
    option = c.get(c.p + "/actions/" + aid).json()["reply_check"]
    assert option["last"] is None and not option["available"]
    result = rpc(c, s.key, "get_operation", action_id=aid, error=when != "missing")
    if result:
        assert "readback" not in result


def test_signed_thread_to_approved_issue_reviewed_work_and_original_delivery(client, setup, monkeypatch):
    from test_thread_plans import accept_gates, confirm, finish, launch
    from test_thread_plans import setup as open_thread
    from test_workbench import put

    c, s = client, setup
    aid, check = create_and_check(c, s, parent=False)
    t, path, spec, worker, _, messages = open_thread(c, monkeypatch)
    spec["lead_id"] = s.lead
    link = {"action_id": aid}
    put(c, path + "/source", link, 403)
    s.edits = {"parent": {"id": "unexpected"}}
    assert post(c, check)["state"] == "different"
    put(c, path + "/source", link, 403)
    s.edits = {}
    assert post(c, check)["state"] == "matched"
    source = put(c, path + "/source", link)
    assert source["issue"] == s.writes[0]["id"] and source["creation_action"] == aid
    assert source["coverage"] == "missing" and source["creation"]["state"] == "matched"
    assert source["url"] is None
    assert put(c, path + "/source", link) == source
    opened = launch(c, path, spec, s.review)
    assert opened["thread_task"] == t["id"]
    accept_gates(c, path, worker)
    task = finish(c, worker, s.review, opened)
    confirm(c, task)
    assert len(messages) == 3 and len(s.writes) == 1
    evidence = c.get(c.p + "/desk?view=all&task_id=" + t["id"]).json()["items"][0]["source"]
    assert evidence == source


def test_changed_creation_blocks_launch_of_a_signed_plan(client, setup, monkeypatch):
    from test_plans import proposal_gate
    from test_plans import ref as plan_ref
    from test_thread_plans import setup as open_thread
    from test_thread_plans import vote
    from test_workbench import put

    c, s = client, setup
    aid, check = create_and_check(c, s)
    assert post(c, check)["state"] == "matched"
    t, path, spec, _, key, _ = open_thread(c, monkeypatch)
    put(c, path + "/source", {"action_id": aid})
    plan = post(c, path + "/plans", spec)
    vote(c, proposal_gate(c, key, plan), key)
    s.edits = {"description": "Another delivery"}
    assert post(c, check)["state"] == "different"
    assert c.post(c.p + "/plans/launch", json=plan_ref(plan)).status_code == 409
    assert len(c.get(c.p + "/tasks").json()) == 1
    assert len(s.writes) == 1
    evidence = c.get(c.p + "/desk?view=all&task_id=" + t["id"]).json()["items"][0]["source"]
    assert evidence["creation"]["state"] == "different"
