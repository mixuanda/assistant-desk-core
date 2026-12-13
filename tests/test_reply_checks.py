"""Collaboration acceptance against isolated HTTP transports. No remote accounts."""

import asyncio
import hashlib
import hmac
import json
from urllib.parse import parse_qs, urlsplit

import httpx
import jwt
import pytest
from conftest import external, post
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

from adc import integrations
from adc.adapters.collaboration import Linear
from adc.adapters.github import GitHub
from adc.security import now, token

TEXT = "Ready for a second review."
REPO = "sample/project"


def http(monkeypatch, handler):
    client = httpx.AsyncClient

    def answer(req):
        assert req.url.scheme == "https"
        result = handler(req)
        if isinstance(result, httpx.Response):
            return result
        return httpx.Response(200, json=result)

    monkeypatch.setattr(
        httpx, "AsyncClient", lambda **kw: client(transport=httpx.MockTransport(answer), **kw)
    )


def approve(c):
    gates = c.get(c.p + "/approvals").json()
    assert len(gates) == 1
    return post(c, "/approvals/" + gates[0]["id"], {"approve": True, "note": "Checked target"})


def execute(c, cid, operation, params, *, expected="succeeded"):
    body = {"operation": operation, "params": params}
    path = "/connections/" + cid + "/actions"
    key = {"Idempotency-Key": token("test")}
    item = post(c, path, body, **key)
    assert post(c, path, body, **key)["id"] == item["id"]
    if item["status"] == "awaiting_approval":
        assert not asyncio.run(integrations.execute_one(c.store))
        assert c.post(c.p + "/actions/" + item["id"] + "/verify-reply").status_code == 409
        approve(c)
    assert asyncio.run(integrations.execute_one(c.store))
    assert not asyncio.run(integrations.execute_one(c.store))
    result = c.get(c.p + "/actions/" + item["id"]).json()
    assert result["status"] == expected, result.get("error")
    return result


def verify(c, item, state="matched", different=()):
    path = "/actions/" + item["id"]
    check = post(c, path + "/verify-reply")
    assert check["state"] == state and check["action_id"] == item["id"]
    assert check["operation"] == item["operation"]
    if state != "unavailable":
        assert check["checks"] == {k: k not in different for k in ("object", "target", "author", "text")}
    else:
        assert check["detail"] and check["checks"] == {}
    fresh = c.get(c.p + path).json()
    assert fresh["reply_check"]["last"] == check
    assert fresh["status"] == "succeeded" and fresh["result"] == item["result"]
    assert fresh["updated_at"] == item["updated_at"]
    proof = c.get(c.p + "/connections/" + item["connection_id"] + "/diagnostics").json()
    assert proof["last_reply_check"] == check
    return check


def finish(c, key, *, checkpoint=None):
    approve(c)
    job = post(c, "/claim", token=key)["job"]
    for kind in ("accept", "start", "complete"):
        payload = {"kind": kind, "event_id": job["run"]["id"] + "-" + kind, "message": TEXT}
        if checkpoint and kind == "complete":
            payload["checkpoint"] = checkpoint
        post(c, "/runs/" + job["run"]["id"] + "/events", payload, key)
    return c.get(c.p + "/tasks/" + job["task"]["id"]).json()


def signed_github(c, conn, event, payload, *, delivery="delivery-1", valid=True):
    raw = json.dumps(
        {
            "installation": {"id": 37},
            "repository": {"full_name": REPO},
            "sender": {"type": "User", "login": "sam"},
            "action": "created",
            **payload,
        }
    ).encode()
    secret = conn["secrets"]["signing_secret"] if valid else token()
    mac = hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest()
    return c.post(
        "/hooks/" + conn["id"],
        content=raw,
        headers={
            "X-GitHub-Event": event,
            "X-Hub-Signature-256": "sha256=" + mac,
            "X-GitHub-Delivery": delivery,
        },
    )


@pytest.fixture
def github(client, monkeypatch):
    c = client
    agent, key = external(c)
    signing = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem = signing.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
    ).decode()
    secrets = {"app_id": "51", "installation_id": "37", "private_key": pem, "signing_secret": token()}
    state = {
        "grants": [],
        "writes": [],
        "reads": [],
        "tokens": [],
        "app": 51,
        "installation": 37,
        "comment": {
            "id": 72,
            "user": {"login": "review[bot]"},
            "issue_url": "https://api.github.com/repos/" + REPO + "/issues/14",
            "html_url": "https://github.com/" + REPO + "/issues/14#issuecomment-72",
            "body": TEXT,
        },
    }

    def handle(req):
        assert req.url.host == "api.github.com"
        path = req.url.path
        auth = req.headers["authorization"].removeprefix("Bearer ")
        if path.startswith("/app") or path.endswith("/installation"):
            claims = jwt.decode(auth, signing.public_key(), algorithms=["RS256"])
            assert claims["iss"] == "51" and claims["exp"] - claims["iat"] <= 600
            if path == "/app":
                return {"id": state["app"], "slug": "review"}
            if path == "/repos/" + REPO + "/installation":
                return {"id": state["installation"]}
            assert req.method == "POST" and path == "/app/installations/37/access_tokens"
            data = json.loads(req.content)
            assert data["repositories"] == ["project"]
            state["grants"].append(data["permissions"])
            state["tokens"].append(token("ephemeral"))
            return {"token": state["tokens"][-1]}
        assert auth == state["tokens"][-1]
        base = "/repos/" + REPO
        assert path.startswith(base)
        if req.method == "POST":
            assert path == base + "/issues/14/comments"
            assert json.loads(req.content) == {"body": TEXT}
            state["writes"].append(path)
            return state["comment"]
        assert req.method == "GET"
        state["reads"].append(path)
        if path == base:
            return {"full_name": REPO}
        if path == base + "/issues/comments/72":
            return state["comment"]
        return {"id": 14}

    http(monkeypatch, handle)
    conn = post(
        c,
        "/connections",
        {
            "name": "Delivery",
            "provider": "github",
            "boundary": "personal",
            "auth": "installation",
            "secrets": secrets,
            "config": {
                "repository": REPO,
                "operations": list(GitHub.operations),
                "mention": "@review",
                "route_agent": agent,
                "writeback": True,
                "expected_identity": "review[bot]",
            },
        },
    )
    identity = post(c, "/connections/" + conn["id"] + "/test")
    assert identity["identity"] == "review[bot]"
    with c.store.tx(write=False) as tx:
        stored = tx.get("connections", c.pid, conn["id"])
        assert "access_token" not in c.store.vault.open(conn["id"], stored["encrypted"])
    return {**conn, "secrets": secrets}, state, key


def test_signed_issue_mention_review_reply_and_independent_readback(client, github):
    c = client
    conn, state, key = github
    c.put(c.p + "/policy", json={"automation": True}).raise_for_status()
    comment = {"id": 12, "body": "@review, please check this.", "user": {"login": "sam"}}
    payload = {"issue": {"number": 14, "id": 911}, "comment": comment}

    def send(**kwargs):
        return signed_github(c, conn, "issue_comment", payload, **kwargs)

    assert send(valid=False).status_code == 403
    for change in [{"installation": {"id": 90}}, {"repository": {"full_name": "other/project"}}]:
        assert signed_github(c, conn, "issue_comment", {**payload, **change}).status_code == 403
    bot = {"sender": {"type": "Bot", "login": "review[bot]"}}
    assert signed_github(c, conn, "issue_comment", {**payload, **bot}).json() == {"ignored": True}
    for n, other in enumerate(["@review-extra", "@reviewer", "x@review", ""]):
        candidate = {**payload, "comment": {**comment, "id": 20 + n, "body": other}}
        signed_github(c, conn, "issue_comment", candidate).raise_for_status()
    assert c.get(c.p + "/tasks").json() == []
    item = send().json()
    assert not item["duplicate"] and send(delivery="delivery-2").json()["duplicate"]
    task = finish(c, key)
    assert task["source_json"]["comment_id"] == 12 and task["source_json"]["delivery"] == "delivery-1"
    assert not state["writes"] and not asyncio.run(integrations.execute_one(c.store))
    approve(c)
    assert asyncio.run(integrations.execute_one(c.store))
    action = c.get(c.p + "/actions/" + task["writebacks"][0]["id"]).json()
    assert action["reply_check"]["permission"] == "issue.read"
    assert state["grants"][-1] == {"metadata": "read", "issues": "write"}
    verify(c, action)
    assert state["grants"][-1] == {"metadata": "read", "issues": "read"}
    assert state["reads"][-1].endswith("/issues/comments/72")
    state["comment"].update(
        body="Changed upstream body", user={"login": "someone"}, id=73, issue_url="other"
    )
    verify(c, action, "different", ("text", "author", "object", "target"))
    state["comment"] = httpx.Response(404, json={"message": "Remote private reason"})
    verify(c, action, "unavailable")
    serialized = str(c.get(c.p + "/events").json())
    assert "Changed upstream body" not in serialized and "Remote private reason" not in serialized
    assert all(t not in serialized for t in state["tokens"]) and len(state["writes"]) == 1


@pytest.mark.parametrize("kind", ["workflow_run", "check_run"])
def test_bot_ci_evidence_remains_informational(client, github, kind):
    c = client
    conn, state, _ = github
    c.put(c.p + "/policy", json={"automation": True}).raise_for_status()
    evidence = {"id": 700, "name": "Release checks", "head_sha": "f" * 40, "conclusion": "success"}
    raw = {"action": "completed", "sender": {"type": "Bot", "login": "build[bot]"}, kind: evidence}
    entry = signed_github(c, conn, kind, raw).json()
    row = c.get(c.p + "/incoming/" + entry["id"]).json()
    assert row["status"] == "pending" and row["source_json"]["object_id"] == 700
    assert row["source_json"]["head_sha"] == "f" * 40 and row["source_json"]["conclusion"] == "success"
    assert not state["writes"] and not c.get(c.p + "/tasks").json()


def test_github_specific_reads_installation_pin_and_uncertain_response(client, github):
    c = client
    conn, state, _ = github
    for op, params, path in [
        ("repository.read", {}, ""),
        ("issue.read", {"number": "14"}, "/issues/14"),
        ("pull.read", {"number": "14"}, "/pulls/14"),
        ("checks.list", {"sha": "f" * 40}, "/commits/" + "f" * 40 + "/check-runs"),
        ("runs.list", {}, "/actions/runs"),
    ]:
        item = execute(c, conn["id"], op, params)
        assert not item["reply_check"] and state["reads"][-1] == "/repos/" + REPO + path
    state["comment"]["issue_url"] = "other"
    action = execute(
        c, conn["id"], "issue.comment", {"number": "14", "text": TEXT}, expected="uncertain"
    )
    assert not action["reply_check"]
    assert c.post(c.p + "/actions/" + action["id"] + "/verify-reply").status_code == 409
    state["installation"] = 99
    before = len(state["tokens"])
    execute(c, conn["id"], "issue.read", {"number": "14"}, expected="failed")
    assert len(state["tokens"]) == before
    assert c.get(c.p + "/connections").json()[0]["status"] == "expired"


def slack(c, monkeypatch, *, granted=True, reviewer=None):
    secret = token()
    state = {"messages": [], "calls": [], "writes": [], "team": "TEAM", "signature": secret}

    def handle(req):
        assert req.url.host == "slack.com" and req.url.path.startswith("/api/")
        method = req.url.path.split("/")[-1]
        state["calls"].append(method)
        if method == "auth.test":
            return {"ok": True, "team_id": state["team"], "user_id": "APP", "bot_id": "BOT"}
        if method == "chat.postMessage":
            assert req.method == "POST"
            payload = json.loads(req.content)
            state["writes"].append(payload)
            message = {**payload, "team": "TEAM", "user": "APP", "ts": "91.2"}
            state["messages"] = [message]
            return {"ok": True, "message": message, "channel": "CHAN", "ts": "91.2"}
        if method == "conversations.list":
            return {"ok": True, "channels": [{"id": "CHAN"}, {"id": "ANOTHER"}]}
        assert req.method == "GET"
        assert method in {"conversations.history", "conversations.replies"}
        assert req.url.params["channel"] == "CHAN"
        if "oldest" in req.url.params:
            assert req.url.params["oldest"] == req.url.params["latest"] == "91.2"
            assert req.url.params["inclusive"] == "true"
            if method == "conversations.replies":
                assert req.url.params["ts"] == "90.1"
        if state.get("error"):
            return {"ok": False, "error": state["error"]}
        return {"ok": True, "messages": state["messages"]}

    http(monkeypatch, handle)
    cfg = {"operations": ["message.post"], "channel": "CHAN"}
    if granted:
        cfg["operations"] += ["messages.list", "thread.read", "channels.list"]
    if reviewer:
        cfg.update(reviewer_user=reviewer, reviewer_id="UOWNER")
        cfg["operations"].append("review.notify")
    conn = post(
        c,
        "/connections",
        {
            "name": "Chat",
            "provider": "slack",
            "auth": "bot",
            "boundary": "personal",
            "config": cfg,
            "secrets": {"access_token": token(), "signing_secret": secret},
        },
    )
    post(c, "/connections/" + conn["id"] + "/test")
    return conn["id"], state


@pytest.mark.parametrize("thread", [False, True])
def test_slack_check_uses_exact_message_and_author(client, monkeypatch, thread):
    c = client
    cid, state = slack(c, monkeypatch)
    params = {"channel": "CHAN", "text": TEXT}
    if thread:
        params["thread_ts"] = "90.1"
    item = execute(c, cid, "message.post", params)
    parent = {"channel": "CHAN", "ts": "90.1", "user": "APP", "text": TEXT}
    if thread:
        state["messages"].insert(0, parent)
    verify(c, item)
    assert state["calls"][-1] == ("conversations.replies" if thread else "conversations.history")
    state["messages"][-1].update(thread_ts="another", user="U", text="modified")
    verify(c, item, "different", ("target", "author", "text"))
    state["messages"] = [parent]
    verify(c, item, "unavailable")
    state["error"] = "missing_scope"
    assert "missing_scope" in verify(c, item, "unavailable")["detail"]
    state["team"] = "another"
    verify(c, item, "unavailable")
    assert c.get(c.p + "/connections").json()[0]["status"] == "expired"
    assert len(state["writes"]) == 1


def test_reply_check_requires_same_owner_project_and_explicit_read_grant(client, monkeypatch):
    c = client
    cid, state = slack(c, monkeypatch, granted=False)
    item = execute(c, cid, "message.post", {"channel": "CHAN", "text": TEXT})
    assert not item["reply_check"]["available"] and item["reply_check"]["permission"] == "messages.list"
    path = "/actions/" + item["id"] + "/verify-reply"
    before = len(state["calls"])
    assert c.post(c.p + path).status_code == 403
    assert (
        c.post(
            c.p + path.replace("verify-reply", "reconcile"),
            json={"outcome": "confirmed", "evidence": "example"},
        ).status_code
        == 409
    )
    second = c.post("/api/v1/projects", json={"name": "Another project"}).json()["id"]
    assert c.post("/api/v1/projects/" + second + path).status_code == 404
    assert len(state["calls"]) == before


def test_revocation_and_machine_credentials_cannot_authorize_a_check(client, monkeypatch):
    c = client
    cid, state = slack(c, monkeypatch)
    item = execute(c, cid, "message.post", {"channel": "CHAN", "text": TEXT})
    path = c.p + "/actions/" + item["id"] + "/verify-reply"
    _, key = external(c)
    observer = post(c, "/credentials", {"label": "Read user", "permissions": ["read"]})
    before = len(state["calls"])
    for value in (key, observer["token"]):
        assert c.post(path, headers={"Authorization": "Bearer " + value}).status_code == 403
    c.delete(c.p + "/connections/" + cid).raise_for_status()
    assert c.post(path).status_code == 403
    assert len(state["calls"]) == before


def test_check_cannot_record_evidence_after_disconnect(client, monkeypatch):
    from adc.adapters.collaboration import Slack

    c = client
    cid, state = slack(c, monkeypatch)
    item = execute(c, cid, "message.post", {"channel": "CHAN", "text": TEXT})

    async def stale(self, action):
        with c.store.tx() as tx:
            tx.edit("connections", cid, status="revoked", encrypted=None)
        return {k: True for k in ("object", "target", "author", "text")}

    monkeypatch.setattr(Slack, "check_reply", stale)
    path = c.p + "/actions/" + item["id"]
    assert c.post(path + "/verify-reply").status_code == 409
    assert c.get(path).json()["reply_check"]["last"] is None


def test_slack_channels_and_review_button_are_bound_to_saved_message(client, monkeypatch):
    from urllib.parse import urlencode

    c = client
    agent, _ = external(c)
    with c.store.tx(write=False) as tx:
        owner = tx.one("SELECT user_id FROM members WHERE project_id=? AND role='owner'", c.pid)[
            "user_id"
        ]
    cid, state = slack(c, monkeypatch, reviewer=owner)
    channels = execute(c, cid, "channels.list", {})["result"]["channels"]
    assert channels == [{"id": "CHAN"}]
    for read, params in [("thread.read", {"ts": "90.1"}), ("messages.list", {})]:
        execute(c, cid, read, {**params, "channel": "CHAN"})
    task = post(
        c, "/tasks", {"title": "Proof", "agent_id": agent, "prompt": "Sample", "approval": "review"}
    )
    review = c.get(c.p + "/approvals").json()[0]["id"]
    item = post(
        c,
        "/connections/" + cid + "/actions",
        {"operation": "review.notify", "params": {"channel": "CHAN", "approval_id": review}},
        **{"Idempotency-Key": "review"},
    )
    notice = next(x for x in c.get(c.p + "/approvals").json() if x["action_id"] == item["id"])
    post(c, "/approvals/" + notice["id"], {"approve": True, "note": "Share the review"})
    assert asyncio.run(integrations.execute_one(c.store))
    assert state["writes"][0]["blocks"][1]["elements"][0]["value"] == review

    def click(channel="CHAN", who="UOWNER", ts="91.2"):
        payload = {
            "type": "block_actions",
            "team": {"id": "TEAM"},
            "user": {"id": who},
            "channel": {"id": channel},
            "message": {"ts": ts},
            "actions": [{"value": review, "action_id": "adc_approve"}],
        }
        body = urlencode({"payload": json.dumps(payload)}).encode()
        stamp = str(now())
        sig = hmac.new(
            state["signature"].encode(), b"v0:" + stamp.encode() + b":" + body, hashlib.sha256
        ).hexdigest()
        return c.post(
            "/hooks/" + cid,
            content=body,
            headers={
                "Content-Type": "application/x-www-form-urlencoded",
                "X-Slack-Signature": "v0=" + sig,
                "X-Slack-Request-Timestamp": stamp,
            },
        )

    assert click(who="STRANGER").status_code == 403
    assert click(channel="OTHER").status_code == 403
    assert click(ts="wrong").status_code == 403
    assert not click().json()["duplicate"] and click().json()["duplicate"]
    assert c.get(c.p + "/tasks/" + task["id"]).json()["status"] == "queued"


@pytest.fixture
def linear(client, monkeypatch):
    c = client
    agent, key = external(c)
    secret = token()
    access = token()
    issue = {"id": "issue-1", "identifier": "SAMPLE-14", "team": {"id": "team-a"}}
    session = {"id": "session-a", "appUser": {"id": "agent-a"}, "issue": issue}
    state = {
        "secret": secret,
        "writes": [],
        "issue": issue,
        "session": session,
        "user": {"id": "agent-a"},
        "reads": [],
    }

    def handle(req):
        assert req.method == "POST" and req.url.host == "api.linear.app"
        if req.url.path == "/oauth/token":
            form = parse_qs(req.content.decode())
            assert form["code"] == ["sample-code"] and form["code_verifier"]
            return {"access_token": access, "expires_in": 3600}
        assert req.url.path == "/graphql" and req.headers["Authorization"] == "Bearer " + access
        data = json.loads(req.content)
        q = data["query"]
        variables = data["variables"]
        if q.startswith("mutation"):
            values = variables["input"]
            state["writes"].append(values)
            if "issueUpdate(" in q:
                assert variables["id"] == issue["id"]
                field = "delegate" if "delegateId" in values else "state"
                item = {**issue, field: {"id": values[field + "Id"]}}
                kind = "issue"
            elif "commentCreate(" in q:
                assert values["issueId"] == issue["id"]
                item = {
                    "id": "comment-1",
                    "user": state["user"],
                    "issue": issue,
                    "parent": {"id": values["parentId"]} if "parentId" in values else None,
                }
                state["comment"] = {**item, "body": values["body"]}
                kind = "comment"
            elif "agentSessionCreateOnIssue(" in q:
                assert values["issueId"] == issue["id"]
                item = session
                kind = "agentSession"
            else:
                assert "agentActivityCreate(" in q and values["agentSessionId"] == session["id"]
                kind = "agentActivity"
                item = {"id": "activity-1", "user": state["user"], "agentSession": session}
                content = values["content"]
                state["activity"] = {
                    **item,
                    "content": {
                        "__typename": "AgentActivity" + content["type"].title() + "Content",
                        "body": content["body"],
                    },
                }
            return {"data": {kind + "Create": {"success": True, kind: item}}}
        state["reads"].append((q, variables))
        if "viewer" in q:
            return {"data": {"viewer": {"id": "agent-a", "organization": {"id": "org"}}}}
        if "agentActivity(" in q:
            assert variables["id"] == state["activity"]["id"]
            return {"data": {"agentActivity": state["activity"]}}
        if "comment(" in q:
            assert variables["id"] == state["comment"]["id"]
            return {"data": {"comment": state["comment"]}}
        if "project(" in q:
            return {"data": {"project": {"id": variables["id"], "teams": {"nodes": [issue["team"]]}}}}
        if "issue(" in q:
            return {"data": {"issue": issue}}
        assert "agentSession(" in q
        return {"data": {"agentSession": session}}

    http(monkeypatch, handle)
    conn = post(
        c,
        "/connections",
        {
            "name": "Planning",
            "provider": "linear",
            "boundary": "personal",
            "auth": "oauth",
            "secrets": {"client_id": "client-a", "client_secret": token(), "signing_secret": secret},
            "config": {
                "operations": [
                    name for name in Linear.operations if name not in {"issue.create", "issue.search"}
                ],
                "team": "team-a",
                "route_agent": agent,
                "writeback": True,
            },
        },
    )
    oauth = post(c, "/connections/" + conn["id"] + "/authorize")
    query = parse_qs(urlsplit(oauth["url"]).query)
    assert query["actor"] == ["app"] and query["code_challenge_method"] == ["S256"]
    assert set(query["scope"][0].split(",")) == {
        "write",
        "comments:create",
        "read",
        "app:assignable",
        "app:mentionable",
    }
    result = c.get(
        "/oauth/callback",
        params={"state": query["state"][0], "code": "sample-code"},
        follow_redirects=False,
    )
    assert result.status_code == 303
    assert c.get(c.p + "/connections").json()[0]["identity"] == "org:agent-a"
    return conn["id"], state, key


def test_linear_issue_and_session_targets_checked_in_addition_to_authorship(client, linear):
    cid, state, _ = linear
    c = client
    issue = {"issue": "SAMPLE-14"}
    execute(c, cid, "issue.read", issue)
    execute(c, cid, "project.read", {"project": "project-1"})
    execute(c, cid, "session.read", {"session": "session-a"})
    for op, extra in [
        ("issue.delegate", {"delegate": "agent-a"}),
        ("issue.state", {"state": "state-a"}),
        ("session.start", {}),
    ]:
        execute(c, cid, op, {**issue, **extra})
    comment = execute(c, cid, "issue.comment", {**issue, "text": TEXT, "parent": "parent"})
    verify(c, comment)
    state["comment"]["parent"] = {"id": "elsewhere"}
    verify(c, comment, "different", ("target",))
    for op in ["session.progress", "session.error", "session.response"]:
        activity = execute(c, cid, op, {"session": "session-a", "text": TEXT})
        verify(c, activity)
        state["activity"]["content"]["__typename"] = "AgentActivityPromptContent"
        verify(c, activity, "different", ("target",))
    state["session"]["appUser"]["id"] = "outsider"
    execute(c, cid, "session.response", {"session": "session-a", "text": TEXT}, expected="failed")
    state["issue"]["team"]["id"] = "other"
    execute(c, cid, "issue.comment", {**issue, "text": TEXT}, expected="failed")
    assert len(state["writes"]) == 7


def test_signed_linear_event_continues_same_agent_session_and_stops_pending_response(client, linear):
    cid, state, key = linear
    c = client
    c.put(c.p + "/policy", json={"automation": True}).raise_for_status()

    def event(activity=None, *, team="team-a", timestamp=None):
        body = {
            "type": "AgentSessionEvent",
            "action": "prompted" if activity else "created",
            "webhookTimestamp": (timestamp or now()) * 1000,
            "organizationId": "org",
            "oauthClientId": "client-a",
            "appUserId": "agent-a",
            "agentSession": {
                "id": "session-a",
                "issueId": "issue-1",
                "appUserId": "agent-a",
                "organizationId": "org",
                "issue": {"id": "issue-1", "teamId": team, "title": "Sample task"},
            },
        }
        if activity:
            body["agentActivity"] = {
                "agentSessionId": "session-a",
                "id": activity,
                "content": {"body": "Another turn"},
                "signal": "stop" if activity == "stop" else None,
            }
        raw = json.dumps(body).encode()
        sig = hmac.new(state["secret"].encode(), raw, hashlib.sha256).hexdigest()
        return c.post("/hooks/" + cid, content=raw, headers={"Linear-Signature": sig})

    assert event(timestamp=now() - 90).status_code == 403
    assert event(team="other").json()["ignored"]
    assert not event().json()["duplicate"] and event().json()["duplicate"]
    gates = c.get(c.p + "/approvals").json()
    assert {gate["kind"] for gate in gates} == {"review", "founder"} and len(gates) == 2
    initial = next(gate for gate in gates if gate["kind"] == "founder")
    assert initial["operation"] == "session.progress"
    post(
        c,
        "/approvals/" + initial["id"],
        {"approve": False, "note": "Skip the initial reply in this scenario"},
    )
    first = finish(c, key, checkpoint={"turn": 1})
    assert first["source_json"]["session"] == "session-a" and first["source_json"]["issue"] == "issue-1"
    approve(c)
    assert asyncio.run(integrations.execute_one(c.store))
    action = c.get(c.p + "/actions/" + first["writebacks"][0]["id"]).json()
    verify(c, action)
    assert not event("next").json()["duplicate"]
    second = finish(c, key, checkpoint={"turn": 2})
    assert second["session_id"] == first["session_id"] and second["id"] != first["id"]
    assert not event("stop").json()["duplicate"]
    assert event("stop").json()["duplicate"] and not asyncio.run(integrations.execute_one(c.store))
    assert c.get(c.p + "/tasks/" + second["id"]).json()["writebacks"][0]["status"] == "cancelled"
    assert len(state["writes"]) == 1


def test_github_followup_pins_original_sender_issue_and_agent(client, github):
    c = client
    conn, state, key = github

    def send(user, n, issue_id=900, number=14):
        sender = {"id": user, "login": "reader-" + str(user), "type": "User"}
        event = signed_github(
            c,
            conn,
            "issue_comment",
            {
                "issue": {"id": issue_id, "number": number},
                "sender": sender,
                "comment": {"id": n, "user": sender, "body": "@review turn " + str(n)},
            },
        )
        return post(
            c,
            "/incoming/" + event.json()["id"] + "/route",
            {"agent_id": conn["config"]["route_agent"], "approval": "review"},
        )

    first = send(1, 10)
    finish(c, key, checkpoint={"turn": 1})
    other = send(2, 11)
    assert other["session_id"] != first["session_id"]
    finish(c, key, checkpoint={"turn": 1})
    elsewhere = send(1, 12, issue_id=901, number=15)
    assert elsewhere["session_id"] != first["session_id"]
    finish(c, key, checkpoint={"turn": 1})
    again = send(1, 13)
    assert again["session_id"] == first["session_id"]
    final = finish(c, key, checkpoint={"turn": 2})
    assert final["session"]["checkpoint"] == {"turn": 2}
    assert not state["writes"]


@pytest.mark.parametrize("approved_notice", [False, True])
def test_closed_slack_review_withdraws_unsent_buttons(client, monkeypatch, approved_notice):
    c = client
    agent, _ = external(c)
    with c.store.tx(write=False) as tx:
        owner = tx.one("SELECT user_id FROM members WHERE project_id=? AND role='owner'", c.pid)[
            "user_id"
        ]
    cid, state = slack(c, monkeypatch, reviewer=owner)
    post(
        c,
        "/tasks",
        {"title": "Pending review", "agent_id": agent, "prompt": "Sample", "approval": "review"},
    )
    review = c.get(c.p + "/approvals").json()[0]["id"]
    item = post(
        c,
        "/connections/" + cid + "/actions",
        {"operation": "review.notify", "params": {"channel": "CHAN", "approval_id": review}},
        **{"Idempotency-Key": "notice"},
    )
    notice = next(x for x in c.get(c.p + "/approvals").json() if x["action_id"] == item["id"])
    if approved_notice:
        post(c, "/approvals/" + notice["id"], {"approve": True, "note": "Share the notice"})
    post(c, "/approvals/" + review, {"approve": True, "note": "Resolved locally"})
    assert not asyncio.run(integrations.execute_one(c.store))
    assert c.get(c.p + "/actions/" + item["id"]).json()["status"] == "cancelled"
    assert not state["writes"] and not c.get(c.p + "/approvals").json()
