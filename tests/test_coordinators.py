"""Qualification of independent ADC identities using disposable protocol clients."""

import json

import pytest
from conftest import external, post

from adc.identity import issue
from adc.security import now

COORDINATOR = ["read", "dispatch", "inbox"]


def coordinator(c, provider="dot"):
    return post(
        c,
        "/agents",
        {"name": provider.title(), "provider": provider, "account": "sample", "role": "coordinator"},
    )


def credential(c, agent, scopes):
    return post(c, "/credentials", {"label": "Sample grant", "agent_id": agent, "permissions": scopes})


def auth(key):
    return {"Authorization": "Bearer " + key}


def roster(c, agent):
    return next(a for a in c.get(c.p + "/agents").json() if a["id"] == agent)


def proof(c, agent):
    return c.get(c.p + "/agents/" + agent + "/diagnostics").json()


def tool(c, key, name, **arguments):
    msg = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "params": {"name": name, "arguments": arguments},
    }
    result = c.post("/mcp", json=msg, headers=auth(key)).json()["result"]
    assert not result["isError"], result
    return json.loads(result["content"][0]["text"])


def test_suggestions_do_not_change_api_defaults_or_existing_grants(client):
    c = client
    catalog = c.get("/api/v1/catalog").json()["agents"]
    assert {k for k, v in catalog.items() if v["suggested_role"] == "coordinator"} == {
        "dot",
        "duet",
        "chatgpt",
        "cowork",
        "work",
        "gemini",
        "gemini-agent",
    }
    agent = post(c, "/agents", {"provider": "dot", "name": "Existing client", "account": "sample"})
    assert agent["role"] == "executor" and "dispatch" not in agent["permissions"]
    assert c.put(
        c.p + "/agents/" + agent["id"] + "/profile",
        json={"role": "coordinator", "models": [], "capabilities": []},
    ).is_success
    assert roster(c, agent["id"])["permissions"] == agent["permissions"]
    assert coordinator(c)["permissions"] == COORDINATOR
    assert post(
        c,
        "/agents",
        {
            "provider": "duet",
            "name": "Read only",
            "account": "sample",
            "role": "coordinator",
            "permissions": ["read"],
        },
    )["permissions"] == ["read"]


def test_client_access_uses_current_single_grants_without_credentials_in_roster(client):
    c = client
    dot = coordinator(c)["id"]
    assert roster(c, dot)["client_access"]["state"] == "registered"
    a = credential(c, dot, ["read", "inbox"])
    b = credential(c, dot, ["dispatch"])
    access = roster(c, dot)["client_access"]
    assert access["state"] == "awaiting_contact" and access["can_dispatch"]
    assert access["can_acknowledge"] and not access["can_coordinate"]
    assert not access["can_execute"] and not access["can_review"]
    assert c.get(c.p + "/events", headers=auth(a["token"])).is_success
    assert roster(c, dot)["client_access"]["state"] == "seen"
    with c.store.tx() as tx:
        tx.edit("credentials", a["id"], last_used=now() - tx.lease_seconds - 1)
    assert roster(c, dot)["client_access"]["state"] == "idle"
    assert c.delete(c.p + "/credentials/" + a["id"]).is_success
    assert roster(c, dot)["client_access"]["last_contact_at"] is None
    assert roster(c, dot)["client_access"]["state"] == "awaiting_contact"
    with c.store.tx() as tx:
        tx.edit("credentials", b["id"], expires_at=now())
    current = roster(c, dot)
    assert current["last_seen"] and current["availability"] == "disconnected"
    assert not current["client_access"]["can_dispatch"]
    full = credential(c, dot, COORDINATOR)
    assert roster(c, dot)["client_access"]["can_coordinate"]
    for path in ("/agents", "/overview"):
        data = c.get(c.p + path).json()
        agents = data["agents"] if isinstance(data, dict) else data
        assert agents[0]["client_access"] == roster(c, dot)["client_access"]
        assert all(
            value not in json.dumps(agents)
            for key in (a, b, full)
            for value in [key["token"], key["id"], key["label"]]
        )
    assert c.get(c.p + "/agents", headers=auth(full["token"])).status_code == 403
    monitor = post(c, "/credentials", {"label": "Aggregate", "permissions": ["monitor"]})
    assert "client_access" not in c.get(c.p + "/monitor", headers=auth(monitor["token"])).text


def test_reducing_grants_and_disabling_do_not_revive_access(client):
    c = client
    dot = coordinator(c)["id"]
    path = c.p + "/agents/" + dot
    key = credential(c, dot, COORDINATOR)["token"]
    assert tool(c, key, "whoami")["role"] == "coordinator"
    for permissions in (["read"], COORDINATOR):
        assert c.put(path + "/permissions", json={"permissions": permissions}).is_success
        assert not roster(c, dot)["client_access"]["can_dispatch"]
        assert tool(c, key, "whoami")["grants"] == ["read"]
    for enabled, state in ((False, "disabled"), (True, "registered")):
        assert c.put(path + "/enabled", json={"enabled": enabled}).is_success
        assert roster(c, dot)["client_access"]["state"] == state
        assert c.get(c.p + "/tasks", headers=auth(key)).status_code == 401


def test_mcp_access_ignores_other_resources_expired_tokens_and_refresh_only(client):
    c = client
    duet = coordinator(c, "duet")["id"]
    client_id = c.post(
        "/oauth/register", json={"redirect_uris": list(c.store.settings.oauth_redirects)}
    ).json()["client_id"]
    with c.store.tx() as tx:
        wrong = issue(tx, "mcp", duet, c.pid, COORDINATOR, "wrong", 60)
        tx.edit("credentials", wrong["id"], resource="https://other.example.org/mcp", last_used=now())
        access = issue(tx, "mcp", duet, c.pid, COORDINATOR, "access", 60, "sample")
        tx.edit(
            "credentials", access["id"], resource=tx.mcp_resource, client_id=client_id, expires_at=now()
        )
        refresh = issue(tx, "refresh", duet, c.pid, COORDINATOR, "refresh", 60, "sample")
        tx.edit(
            "credentials", refresh["id"], resource=tx.mcp_resource, client_id=client_id, last_used=now()
        )
    info = roster(c, duet)["client_access"]
    assert info["state"] == "needs_refresh" and info["last_contact_at"] is None
    assert not info["can_dispatch"] and not info["can_coordinate"]
    with c.store.tx() as tx:
        tx.edit("credentials", access["id"], expires_at=now() + 60)
    assert roster(c, duet)["client_access"]["state"] == "awaiting_contact"
    assert tool(c, access["token"], "whoami")["provider"] == "duet"
    assert roster(c, duet)["client_access"]["state"] == "seen"
    assert c.delete(c.p + "/credentials/" + refresh["id"]).is_success
    assert roster(c, duet)["client_access"]["state"] == "disconnected"


@pytest.mark.parametrize(("provider", "other"), [("dot", "duet"), ("duet", "dot")])
def test_probe_dispatch_completion_and_correct_recipient(client, provider, other):
    c = client
    caller = coordinator(c, provider)["id"]
    key = credential(c, caller, COORDINATOR)["token"]
    peer = coordinator(c, other)["id"]
    outsider = credential(c, peer, COORDINATOR)["token"]
    worker, runner = external(c)
    org, _ = external(c, "Team", boundary="organization")
    who = tool(c, key, "whoami")
    assert (who["id"], who["provider"], who["project_id"], who["role"], who["boundary"]) == (
        caller,
        provider,
        c.pid,
        "coordinator",
        "personal",
    )
    assert who["grants"] == sorted(COORDINATOR) and "account" not in who
    eligible = tool(c, key, "list_agents")
    assert [(a["id"], a["project_id"]) for a in eligible] == [(worker, who["project_id"])]
    assert not any("account" in x or "credentials" in x for x in eligible)
    probe = post(c, "/agents/" + caller + "/ping")
    assert tool(c, outsider, "list_inbox") == []
    assert c.post(c.p + "/events/" + probe["id"] + "/ack", headers=auth(outsider)).status_code == 403
    tool(c, key, "ack_event", event_id=probe["id"])
    assert proof(c, caller)["probe"]["received_at"]
    assert proof(c, peer)["probe"] is None
    assert proof(c, caller)["last_delegation"] is None
    work = {"title": "Sample", "prompt": "Synthetic task", "agent_id": worker}
    for target in (org, caller):
        assert (
            c.post(c.p + "/tasks", json={**work, "agent_id": target}, headers=auth(key)).status_code
            == 422
        )
    assert c.post(c.p + "/claim", json={}, headers=auth(key)).status_code == 403
    task = tool(c, key, "submit_task", **work, request_id="demo", approval="founder")
    assert proof(c, caller)["last_delegation"]["status"] == "awaiting_approval"
    decision = "/approvals/" + c.get(c.p + "/approvals").json()[0]["id"]
    approval = {"approve": True, "note": "Checked synthetic task"}
    assert c.post(c.p + decision, json=approval, headers=auth(key)).status_code == 403
    post(c, decision, approval)
    assert c.get(c.p + "/tasks/" + task["id"], headers=auth(outsider)).status_code == 403
    job = post(c, "/claim", token=runner)["job"]
    run = job["run"]["id"]
    assert proof(c, caller)["last_delegation"]["accepted_at"] is None
    for kind in ["accept", "start", "complete"]:
        body = {"kind": kind, "event_id": kind}
        if kind == "complete":
            body["message"] = "Sample completion"
        post(c, "/runs/" + run + "/events", body, runner)
    evidence = proof(c, caller)["last_delegation"]
    assert evidence["task_id"] == task["id"] and evidence["executor_id"] == worker
    assert evidence["status"] == "succeeded" and evidence["run_id"] == run
    assert all(
        evidence[k] for k in ("created_at", "dispatched_at", "accepted_at", "started_at", "ended_at")
    )
    assert evidence["received_at"] is None and "Sample" not in json.dumps(evidence)
    completion = next(e for e in tool(c, key, "list_inbox") if e["type"] == "task.succeeded")
    assert completion["id"] == evidence["completion_event_id"]
    tool(c, runner, "ack_event", event_id=completion["id"])
    assert proof(c, caller)["last_delegation"]["received_at"] is None
    assert (
        c.post(c.p + "/events/" + completion["id"] + "/ack", headers=auth(outsider)).status_code == 403
    )
    assert proof(c, peer)["last_delegation"] is None
    for _ in range(2):
        tool(c, key, "ack_event", event_id=completion["id"])
    received = proof(c, caller)
    assert received["last_delegation"]["received_at"] and received["last_run"] is None
    assert proof(c, worker)["last_run"]["id"] == run
    assert proof(c, worker)["last_delegation"] is None
    assert tool(c, key, "get_task", task_id=task["id"])["result"]["text"] == "Sample completion"
    next_task = post(c, "/tasks", work, key)
    latest = proof(c, caller)["last_delegation"]
    assert latest["task_id"] == next_task["id"] and latest["status"] == "queued"
    assert latest["completion_event_id"] is None and latest["received_at"] is None
    assert c.get(c.p + "/agents/" + peer + "/diagnostics", headers=auth(key)).status_code == 403
    second = c.post("/api/v1/projects", json={"name": "Other"}).json()["id"]
    assert c.get("/api/v1/projects/" + second + "/agents").json() == []
    assert c.get("/api/v1/projects/" + second + "/agents/" + caller + "/diagnostics").status_code == 404


def test_check_targets_one_probe_even_after_new_events_and_acknowledgment(client):
    c = client
    dot = coordinator(c)["id"]
    duet = coordinator(c, "duet")["id"]
    key = credential(c, dot, ["inbox"])["token"]
    first, target, last = (post(c, "/agents/" + dot + "/ping")["id"] for _ in range(3))
    path = "/agents/" + dot + "/diagnostics?probe_id=" + target
    seq = c.get(c.p + path).json()["probe"]["seq"]
    assert c.get(c.p + path.replace(dot, duet)).json()["probe"] is None
    assert proof(c, dot)["probe"]["id"] == last
    for received in (False, True):
        events = tool(c, key, "list_inbox", pending=False, after=seq - 1, limit=1)
        assert len(events) == 1 and events[0]["id"] == target
        assert events[0]["type"] == "connection.probe" and events[0]["recipients"] == [dot]
        assert bool(events[0]["received_at"]) == received
        tool(c, key, "ack_event", event_id=target)
    assert [e["id"] for e in tool(c, key, "list_inbox")] == [first, last]


def test_delegated_followup_retains_approval_and_restricts_memory(client):
    c = client
    requester = coordinator(c, "chatgpt")
    key = credential(c, requester["id"], COORDINATOR)["token"]
    other = credential(c, coordinator(c, "cowork")["id"], COORDINATOR)["token"]
    worker, runner = external(c)
    args = {"agent_id": worker, "title": "Original", "prompt": "One"}
    first = tool(c, key, "submit_task", **args, request_id="original", approval="founder")
    decision = {"approve": True, "note": "Confirm private sample"}
    post(c, "/approvals/" + c.get(c.p + "/approvals").json()[0]["id"], decision)
    job = post(c, "/claim", token=runner)["job"]
    path = "/runs/" + job["run"]["id"] + "/events"
    for kind in ("accept", "start", "complete"):
        body = {"kind": kind, "event_id": "first." + kind}
        if kind == "complete":
            body.update(
                message="Original answer",
                checkpoint={"private": "worker-only"},
                external_session="private-ref",
            )
        post(c, path, body, runner)
    sid = first["session_id"]
    assert c.get(c.p + "/sessions/" + sid, headers=auth(key)).status_code == 403
    shown = tool(c, key, "get_task", task_id=first["id"])
    assert "worker-only" not in json.dumps(shown) and "private-ref" not in json.dumps(shown)
    turn = {**args, "session_id": sid, "prompt": "Two"}

    def ask(who, **kw):
        return c.post(c.p + "/tasks", headers=auth(who), json={**turn, **kw})

    assert ask(other).status_code == 403
    assert ask(key, agent_id=external(c, "Other")[0]).status_code == 403
    follow = tool(c, key, "continue_session", **turn, request_id="follow")
    assert follow == tool(c, key, "continue_session", **turn, request_id="follow")
    assert follow["status"] == "awaiting_approval" and follow["session_id"] == sid
    assert post(c, "/claim", token=runner)["job"] is None
    assert not ask(key).is_success
    assert len(c.get(c.p + "/tasks").json()) == 2
    gate = c.get(c.p + "/approvals").json()[0]
    assert gate["kind"] == "founder"
    post(c, "/approvals/" + gate["id"], decision)
    second = post(c, "/claim", token=runner)["job"]
    assert second["session"]["checkpoint"] == {"private": "worker-only"}
    assert second["session"]["external_id"] == "private-ref"
    assert second["task"]["requester"] == requester["id"]
    assert second["task"]["id"] == follow["id"]
    for kind in ("accept", "start", "complete"):
        post(
            c,
            "/runs/" + second["run"]["id"] + "/events",
            {"kind": kind, "event_id": "second." + kind, "message": "Two"},
            runner,
        )
    # A subsequent human instruction makes the conversation mixed and thus private again.
    third = post(c, "/tasks", turn)
    run = post(c, "/claim", token=runner)["job"]["run"]
    assert run["task_id"] == third["id"]
    for kind in ("accept", "start", "complete"):
        post(
            c,
            "/runs/" + run["id"] + "/events",
            {"kind": kind, "event_id": "third." + kind, "message": "Private answer"},
            runner,
        )
    assert ask(key).status_code == 403
