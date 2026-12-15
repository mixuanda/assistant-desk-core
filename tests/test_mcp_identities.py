"""A single hosted endpoint can grant one identity or an explicit, per-call pair."""

import json
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace

import pytest
import test_personal_mcp as oauth
from conftest import external, post

from adc import continuations
from adc.security import now

personal = oauth.personal
PAIRS = [("chatgpt", "dot"), ("cowork", "duet")]
ALL = ("chatgpt", "cowork", "dot", "duet")


@pytest.fixture
def hosted(personal):
    c = personal
    c.store.settings = replace(c.store.settings, personal_clients=ALL)
    c.ids = {p: oauth.identity(c, p) for p in ALL}
    return c


def consent(c, path, first, second):
    return c.post(
        path, json={"project_id": c.pid, "allow": True, "agent_id": first, "alternate_agent_id": second}
    )


def authorize(c, base, alternate, scope="dispatch inbox read", *, reverse=False):
    path, form = oauth.begin(c, base, scope=scope)
    first, second = c.ids[base], c.ids[alternate]
    reply = consent(c, path, second, first) if reverse else consent(c, path, first, second)
    form["code"] = oauth.callback(reply.json()["redirect"], base)["code"][0]
    return form


def token(c, form):
    return c.post(oauth.HOST + "/oauth/token", data=form)


def pair(c, base="chatgpt", alternate="dot", **options):
    form = authorize(c, base, alternate, **options)
    result = token(c, form)
    assert result.status_code == 200
    values = result.json()
    return auth(values), {
        "grant_type": "refresh_token",
        "refresh_token": values["refresh_token"],
        "resource": oauth.PUBLIC,
        "client_id": form["client_id"],
    }


def auth(values):
    return {"Authorization": "Bearer " + values["access_token"]}


def rpc(c, headers, name="whoami", **args):
    response = c.post(
        oauth.PUBLIC,
        headers=headers,
        json={
            "jsonrpc": "2.0",
            "id": 8,
            "method": "tools/call",
            "params": {"name": name, "arguments": args},
        },
    )
    assert response.status_code == 200
    return response.json()


def result(obj):
    assert not obj["result"]["isError"], obj
    return json.loads(obj["result"]["content"][0]["text"])


def call(c, headers, name="whoami", **args):
    return result(rpc(c, headers, name, **args))


def roster(c):
    return {a["id"]: a["client_access"] for a in c.get(c.p + "/agents").json() if a.get("client_access")}


@pytest.mark.parametrize(("base", "extra"), PAIRS)
def test_vendor_consent_is_exact_and_dedicated_grants_stay_single(hosted, base, extra):
    c = hosted
    path, _ = oauth.begin(c, base)
    info = c.get(path).json()
    assert info["provider"] == base and info["providers"] == [base, extra]
    assert c.store.settings.mcp_redirects == tuple(oauth.CALLBACK.values())
    for provider in set(ALL) - {base, extra}:
        assert oauth.approve(c, path, c.ids[provider]).status_code == 403
        assert consent(c, path, c.ids[base], c.ids[provider]).status_code == 403
    for other in (
        c.ids[base],
        oauth.identity(c, base, name="Another base"),
        oauth.identity(c, extra, name="Wrong boundary", boundary="organization"),
        oauth.identity(c, extra, name="Wrong role", role="reviewer", permissions=oauth.SCOPES),
        oauth.identity(c, extra, name="Missing inbox", permissions=["read", "dispatch"]),
    ):
        assert consent(c, path, c.ids[base], other).status_code == 403
    project = c.post("/api/v1/projects", json={"name": "Other"}).json()["id"]
    elsewhere = c.post(
        f"/api/v1/projects/{project}/agents",
        json={"name": "Elsewhere", "account": "lab", "provider": extra, "role": "coordinator"},
    ).json()["id"]
    assert consent(c, path, c.ids[base], elsewhere).status_code == 404
    original, old_refresh = oauth.get_pair(c, base, c.ids[base])
    companion, refresh = oauth.get_pair(c, base, c.ids[extra])
    assert call(c, original)["id"] == c.ids[base]
    assert call(c, companion)["id"] == c.ids[extra]
    assert call(c, companion, as_identity=extra)["connection_mode"] == "dedicated"
    assert rpc(c, original, as_identity=extra)["error"]["code"] == -32602
    assert rpc(c, companion, as_identity=base)["error"]["code"] == -32602
    assert rpc(c, companion, provider=base)["error"]["code"] == -32602
    assert call(c, auth(token(c, refresh).json()))["id"] == c.ids[extra]
    assert call(c, auth(token(c, old_refresh).json()))["id"] == c.ids[base]


@pytest.mark.parametrize(("base", "extra"), PAIRS)
def test_existing_grant_and_pending_consent_never_expand(personal, base, extra):
    c = personal
    core = oauth.identity(c, base)
    companion = oauth.identity(c, extra)
    h, refresh = oauth.get_pair(c, base, core)
    path, _ = oauth.begin(c, base)
    assert consent(c, path, core, companion).status_code == 403
    c.store.settings = replace(c.store.settings, personal_clients=ALL)
    assert c.get(path).status_code == 400
    assert consent(c, path, core, companion).status_code == 400
    assert call(c, h)["id"] == core
    assert "error" in rpc(c, h, as_identity=extra)
    renewed = auth(token(c, refresh).json())
    assert call(c, renewed)["id"] == core and "error" in rpc(c, renewed, as_identity=extra)


@pytest.mark.parametrize(("base", "extra"), PAIRS)
@pytest.mark.parametrize("reverse", [False, True])
def test_discovery_is_unbound_and_every_call_requires_a_choice(hosted, base, extra, reverse):
    c = hosted
    h, refresh = pair(c, base, extra, reverse=reverse)
    c.store.settings = replace(c.store.settings, mcp_event_hosts=("receiver.example.org",))
    init = c.post(
        oauth.PUBLIC,
        json={"jsonrpc": "2.0", "id": 1, "method": "initialize"},
        headers={**h, "Accept": "application/json, text/event-stream"},
    )
    assert "mcp-session-id" not in init.headers
    assert set(init.json()["result"]["capabilities"]) == {"tools"}
    for method in ("resources/list", "resources/read", "resources/subscribe", "events/list"):
        r = c.post(
            oauth.PUBLIC,
            json={"jsonrpc": "2.0", "id": 2, "method": method, "params": {"uri": "adc://inbox/pending"}},
            headers=h,
        ).json()
        if method == "resources/list":
            assert r["result"]["resources"] == []
        else:
            assert "error" in r
    tools = c.post(oauth.PUBLIC, json=oauth.LIST, headers=h).json()["result"]["tools"]
    for tool in tools:
        schema = tool["inputSchema"]
        assert set(schema["properties"]["as_identity"]["enum"]) == {base, extra}
        assert ("as_identity" in schema.get("required", [])) == (tool["name"] != "whoami")
    discovery = call(c, h)
    assert discovery["selection_required"] and "id" not in discovery
    assert set(discovery["available_identities"]) == {base, extra}
    assert rpc(c, h, "list_agents")["error"]["code"] == -32602
    for wrong in ("", None, 0, [], {}, c.ids[extra], "DOT", *set(ALL) - {base, extra}):
        assert rpc(c, h, as_identity=wrong)["error"]["code"] == -32602
    status = roster(c)
    for key in (base, extra):
        assert status[c.ids[key]]["state"] == "awaiting_contact"
        assert status[c.ids[key]]["oauth_modes"] == ["shared"]
    identity = call(c, h, as_identity=extra)
    assert identity["provider"] == extra and identity["id"] == c.ids[extra]
    assert identity["connection_mode"] == "shared" and identity["grants"] == oauth.SCOPES
    status = roster(c)
    assert status[c.ids[base]]["state"] == "awaiting_contact" and status[c.ids[extra]]["state"] == "seen"
    assert "error" in rpc(c, h, "list_inbox")
    assert call(c, h)["selection_required"]
    assert call(c, h, as_identity=base)["id"] == c.ids[base]
    assert c.post("/mcp", headers=h, json=oauth.WHO).status_code == 401
    assert c.get(c.p + "/agents", headers=h).status_code == 401
    renewed = auth(token(c, refresh).json())
    assert c.post(oauth.PUBLIC, headers=h, json=oauth.WHO).status_code == 401
    assert call(c, renewed)["selection_required"]
    assert all(call(c, renewed, as_identity=k)["id"] == c.ids[k] for k in (base, extra))
    assert token(c, refresh).status_code == 400
    assert c.post(oauth.PUBLIC, headers=renewed, json=oauth.WHO).status_code == 401


def test_parallel_choices_have_distinct_tasks_idempotency_and_receipts(hosted):
    c = hosted
    h, _ = pair(c)
    keys = ("chatgpt", "dot")
    executor, _ = external(c)
    probes = {k: post(c, "/agents/" + c.ids[k] + "/ping")["id"] for k in keys}
    work = {
        "request_id": "same",
        "title": "Synthetic",
        "prompt": "Demo",
        "agent_id": executor,
        "approval": "founder",
    }

    def submit(k):
        return call(c, h, "submit_task", as_identity=k, **work)

    assert "error" in rpc(c, h, "submit_task", **work)
    assert c.get(c.p + "/tasks").json() == []
    with ThreadPoolExecutor(max_workers=4) as pool:
        jobs = list(pool.map(submit, keys * 4))
    assert len({job["id"] for job in jobs}) == 2
    assert len(c.get(c.p + "/approvals").json()) == 2
    for k, job in zip(keys * 4, jobs, strict=True):
        assert job["requester"] == c.ids[k] and job["status"] == "awaiting_approval"
    for i, k in enumerate(keys):
        other = keys[1 - i]
        tasks = call(c, h, "list_tasks", as_identity=k)
        assert [t["id"] for t in tasks] == [jobs[i]["id"]]
        assert rpc(c, h, "get_task", task_id=jobs[1 - i]["id"], as_identity=k)["result"]["isError"]
        assert rpc(c, h, "cancel_task", task_id=jobs[1 - i]["id"], as_identity=k)["result"]["isError"]
        assert rpc(c, h, "ack_event", event_id=probes[other], as_identity=k)["result"]["isError"]
        events = call(c, h, "list_inbox", as_identity=k)
        assert probes[k] in {e["id"] for e in events} and probes[other] not in {e["id"] for e in events}
        assert call(c, h, "ack_event", event_id=probes[k], as_identity=k)["received"] == probes[k]
    assert c.get(c.p + "/tasks").json()[0]["status"] == "awaiting_approval"


@pytest.mark.parametrize("change", ["permission", "disabled", "role", "configured", "revoke"])
def test_pair_rechecked_at_exchange_use_and_rotation(hosted, change):
    c = hosted
    h, refresh = pair(c)
    peer, _ = oauth.get_pair(c, "chatgpt", c.ids["chatgpt"])
    form = authorize(c, "chatgpt", "dot")
    path = c.p + "/agents/" + c.ids["dot"]
    if change == "permission":
        assert c.put(path + "/permissions", json={"permissions": ["read", "inbox"]}).is_success
        assert token(c, form).status_code == 400
        assert c.put(path + "/permissions", json={"permissions": oauth.SCOPES}).is_success
        assert call(c, h, as_identity="chatgpt")["grants"] == ["inbox", "read"]
        assert call(c, auth(token(c, refresh).json()), as_identity="dot")["grants"] == ["inbox", "read"]
        assert call(c, peer)["grants"] == oauth.SCOPES
        return
    if change == "disabled":
        assert c.put(path + "/enabled", json={"enabled": False}).is_success
    elif change == "role":
        assert c.put(
            path + "/profile", json={"role": "executor", "models": [], "capabilities": []}
        ).is_success
    elif change == "configured":
        c.store.settings = replace(c.store.settings, personal_clients=("chatgpt", "cowork", "duet"))
    else:
        creds = c.get(c.p + "/credentials").json()
        entry = next(
            r for r in creds if r["alternate_subject"] == c.ids["dot"] and r["kind"] == "refresh"
        )
        assert c.delete(c.p + "/credentials/" + entry["id"]).is_success
    if change != "revoke":
        assert token(c, form).status_code == 400
    if change == "disabled":
        assert c.put(path + "/enabled", json={"enabled": True}).is_success
    assert c.post(oauth.PUBLIC, headers=h, json=oauth.WHO).status_code == 401
    assert token(c, refresh).status_code == 400
    assert call(c, peer)["provider"] == "chatgpt"


@pytest.mark.parametrize("change", ["permission", "role", "disabled"])
def test_restoring_access_never_revives_an_unexchanged_code(hosted, change):
    c = hosted
    path = c.p + "/agents/" + c.ids["duet"]
    pending, direct = oauth.begin(c, "cowork")
    direct["code"] = oauth.callback(
        oauth.approve(c, pending, c.ids["duet"]).json()["redirect"], "cowork"
    )["code"][0]
    shared = authorize(c, "cowork", "duet")
    unrelated = authorize(c, "chatgpt", "dot")
    h, refresh = oauth.get_pair(c, "cowork", c.ids["duet"])
    if change == "permission":
        for scopes in (["read", "inbox"], oauth.SCOPES):
            assert c.put(path + "/permissions", json={"permissions": scopes}).is_success
    elif change == "role":
        for role in ("executor", "coordinator"):
            assert c.put(
                path + "/profile", json={"role": role, "models": [], "capabilities": []}
            ).is_success
    else:
        for enabled in (False, True):
            assert c.put(path + "/enabled", json={"enabled": enabled}).is_success
    for form in (direct, shared):
        assert token(c, form).status_code == 400
    assert token(c, unrelated).status_code == 200
    if change == "permission":
        assert call(c, h)["grants"] == ["inbox", "read"]
    else:
        assert c.post(oauth.PUBLIC, headers=h, json=oauth.WHO).status_code == 401
        assert token(c, refresh).status_code == 400


def test_receipts_distinguish_arguments_ownership_and_other_denials(hosted):
    c = hosted
    h, _ = pair(c, "cowork", "duet")
    web, _ = oauth.get_pair(c, "chatgpt", c.ids["chatgpt"])
    readonly, _ = pair(c, "chatgpt", "dot", scope="read inbox")
    worker, runner = external(c)
    details = dict(
        agent_id=worker, title="Lab not for audit", prompt="Text not for audit", approval="founder"
    )
    first = call(c, h, "submit_task", as_identity="cowork", request_id="lab.original", **details)
    sid = first["session_id"]
    post(c, "/approvals/" + c.get(c.p + "/approvals").json()[0]["id"], {"approve": True, "note": "Test"})
    job = post(c, "/claim", token=runner)["job"]
    for kind in ("accept", "start", "complete"):
        post(
            c,
            "/runs/" + job["run"]["id"] + "/events",
            {
                "kind": kind,
                "event_id": "lab." + kind,
                "message": "sample",
                **({"checkpoint": {"private": "history"}} if kind == "complete" else {}),
            },
            runner,
        )
    turn = dict(**details, request_id="lab.turn", session_id=sid)
    url = c.p + "/mcp/continuations"
    assert c.get(url).json() == []
    checks = []

    def attempt(headers, outcome, valid, **args):
        envelope = rpc(c, headers, "continue_session", **args)
        if "error" in envelope:
            assert envelope["error"]["code"] == -32602
            receipt = envelope["error"]["data"]["receipt"]
        else:
            assert envelope["result"]["isError"] == (outcome != "accepted")
            receipt = envelope["result"]["_meta"]["adc/receipt"]
        if outcome == "insufficient_scope":
            assert outcome in envelope["result"]["_meta"]["mcp/www_authenticate"][0]
        else:
            assert outcome not in json.dumps(envelope)
        [row] = c.get(url, params={"receipt": receipt}).json()
        assert set(row) == {"receipt", "at", "outcome", "arguments_valid"}
        assert (
            row["receipt"] == receipt and row["outcome"] == outcome and row["arguments_valid"] is valid
        )
        assert receipt not in checks
        checks.append(receipt)
        return envelope

    def counts():
        with c.store.tx(write=False) as tx:
            return [
                tx.one(f"SELECT count(*) n FROM {table}")["n"]
                for table in (
                    "events",
                    "runs",
                    "tasks",
                    "sessions",
                    "idempotency",
                    "approvals",
                    "receipts",
                )
            ]

    prior = counts()
    attempt(h, "selection_required", None, **turn)
    attempt(h, "identity_not_granted", None, as_identity="dot", **turn)
    attempt(readonly, "insufficient_scope", None, as_identity="dot", **turn)
    attempt(web, "invalid_arguments", False, session_id=sid)
    attempt(web, "invalid_arguments", False, **turn, **{"confidential key": True})
    attempt(web, "rejected", True, **{**turn, "session_id": "missing"})
    for headers, params in [(web, {}), (h, {"as_identity": "duet"})]:
        error = attempt(headers, "coordinator_mismatch", True, **turn, **params)
        assert "original coordinator" in error["result"]["content"][0]["text"]
        assert sid not in str(error) and "history" not in str(error)
    assert counts() == prior
    accepted = result(attempt(h, "accepted", True, as_identity="cowork", **turn))
    repeated = result(attempt(h, "accepted", True, as_identity="cowork", **turn))
    assert accepted["id"] == repeated["id"] and accepted["status"] == "awaiting_approval"
    assert len(c.get(c.p + "/tasks").json()) == 2
    records = c.get(url)
    assert [x["receipt"] for x in records.json()] == checks[::-1]
    for secret in (
        sid,
        worker,
        turn["prompt"],
        turn["title"],
        turn["request_id"],
        c.pid,
        *c.ids.values(),
    ):
        assert secret not in records.text
    assert c.get(oauth.HOST + url).status_code == 404
    assert c.get(url, headers=auth({"access_token": runner})).status_code == 403
    key = post(c, "/credentials", {"label": "admin", "permissions": ["manage"]})["token"]
    assert c.get(url, headers={"Authorization": "Bearer " + key}).status_code == 403
    pid = c.post("/api/v1/projects", json={"name": "New"}).json()["id"]
    assert c.get("/api/v1/projects/" + pid + "/mcp/continuations").json() == []
    assert c.get(url, params={"receipt": "bad"}).status_code == 422


def test_receipt_limit_and_expiration(client, monkeypatch):
    c = client
    monkeypatch.setattr(continuations, "PER_PROJECT", 3)
    with c.store.tx() as tx:
        values = [continuations.record(tx, c.pid, "invalid_arguments") for _ in range(6)]
        assert [r["receipt"] for r in continuations.recent(tx, c.pid, 10)] == values[:-4:-1]
        tx.sql("UPDATE mcp_continuations SET at=?", now() - continuations.RETENTION)
        assert not continuations.recent(tx, c.pid, 10)
        from adc.execution import reconcile

        reconcile(tx)
        assert not tx.one("SELECT * FROM mcp_continuations")
