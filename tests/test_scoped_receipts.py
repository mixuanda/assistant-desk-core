"""Synthetic signed events, isolated project and only stubbed upstream calls."""

import asyncio
import hashlib
import hmac
import json
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest
from conftest import external, post
from test_intake import read

from adc import intake_receipts as receipts
from adc import integrations
from adc.adapters.collaboration import Linear
from adc.security import now, token


@pytest.fixture
def inbox(client, monkeypatch, request):
    c = client
    worker, _ = external(c, boundary="organization")
    secret = token()
    current = now()
    clock = SimpleNamespace(ms=current * 1000)
    monkeypatch.setattr(receipts, "time", SimpleNamespace(time_ns=lambda: clock.ms * 1_000_000))
    monkeypatch.setattr(receipts, "now", lambda: clock.ms // 1000)
    calls = []
    state = SimpleNamespace(
        identity="org:app",
        team="TEAM",
        session_state="pending",
        issue="work",
        author="creator",
        archived=None,
        issued=None,
        before=lambda: None,
        fail_after=False,
    )

    async def who(self):
        return state.identity

    async def gql(self, query, variables=None):
        card = dict(
            id=state.issue,
            team={"id": state.team},
            state={"type": "started"},
            creator={"id": state.author},
            createdAt=state.issued,
            archivedAt=state.archived,
        )
        if query.startswith("query"):
            state.before()
            if "agentSession" in query:
                return dict(
                    id=variables["id"],
                    appUser={"id": "app"},
                    issue=card,
                    status=state.session_state,
                    createdAt=state.issued,
                    creator={"id": state.author},
                )
            return card
        calls.append(variables["input"])
        if state.fail_after:
            raise TimeoutError()
        if "agentActivityCreate" in query:
            return dict(
                success=True,
                agentActivity=dict(
                    id="receipt",
                    user={"id": "app"},
                    agentSession={"id": variables["input"]["agentSessionId"]},
                ),
            )
        return dict(
            success=True,
            comment=dict(
                id="receipt",
                user={"id": "app"},
                issue=card,
                parent=None,
                url="https://example.invalid/work",
            ),
        )

    monkeypatch.setattr(Linear, "probe", who)
    monkeypatch.setattr(Linear, "gql", gql)
    cfg = dict(
        team="TEAM",
        route_agent=worker,
        writeback=True,
        expected_identity="org:app",
        operations=[
            "session.progress",
            "session.response",
            "session.read",
            "issue.read",
            "issue.comment",
        ],
    )
    if hasattr(request, "param"):
        cfg.update(writeback=False, operations=list(request.param))
    conn = post(
        c,
        "/connections",
        dict(
            name="Synthetic receiver",
            provider="linear",
            auth="oauth",
            boundary="organization",
            config=cfg,
            secrets=dict(client_id="lab", client_secret=token(), signing_secret=secret),
        ),
    )
    key = conn["id"]
    post(c, "/connections/" + key + "/test")
    c.put(c.p + "/policy", json={"automation": True}).raise_for_status()
    url = c.p + "/connections/" + key + "/receipt-permission"

    def consent(kind="session.created", **overrides):
        body = dict(
            kind=kind,
            team="TEAM",
            app="org:app",
            author="creator",
            issue="work" if kind == "session.created" else None,
            seconds=180,
            confirmation="仅允许一条固定收件回执",
        )
        return c.put(url, json={**body, **overrides})

    def send(packet):
        content = {"webhookTimestamp": clock.ms, "organizationId": "org", **packet}
        raw = json.dumps(content).encode()
        sig = hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest()
        result = c.post("/hooks/" + key, content=raw, headers={"Linear-Signature": sig})
        assert result.status_code == 200, result.text
        return result.json()

    def get(item):
        return read(c, "/incoming/" + item["id"])

    def build(kind="session.created", identifier="work", creator="creator", age=0, session="session"):
        stamp = datetime.fromtimestamp((clock.ms - age) / 1000, UTC).isoformat()
        state.issued = stamp
        issue = dict(
            id=identifier,
            creatorId=creator,
            createdAt=stamp,
            teamId="TEAM",
            state={"type": "unstarted"},
            title="Do not copy this arbitrary text",
            updatedAt=stamp,
        )
        if kind == "session.created":
            return dict(
                type="AgentSessionEvent",
                action="created",
                appUserId="app",
                oauthClientId="lab",
                agentSession=dict(
                    id=session, issueId=identifier, issue=issue, creatorId=creator, createdAt=stamp
                ),
                promptContext="Do not copy this arbitrary text",
            )
        return dict(type="Issue", action="create", actor=dict(id=creator), data=issue)

    return SimpleNamespace(
        c=c,
        worker=worker,
        key=key,
        send=send,
        get=get,
        consent=consent,
        url=url,
        build=build,
        calls=calls,
        clock=clock,
        state=state,
        run=lambda: asyncio.run(integrations.execute_one(c.store)),
    )


@pytest.mark.parametrize("kind", ["issue.create", "session.created"])
def test_default_never_sends_and_new_envelope_does_not_duplicate(inbox, kind):
    f = inbox
    event = f.build(kind)
    item = f.get(f.send(event))
    assert item["first_action_status"] == "awaiting_approval"
    assert f.send(event)["duplicate"] and not f.run()
    if kind == "issue.create":
        event["data"]["updatedAt"] = "2026-10-05T00:00:00Z"
        f.send(event)
        assert not item["task_id"]
    assert len(read(f.c, "/actions")) == 1 and not f.calls


@pytest.mark.parametrize("kind", ["issue.create", "session.created"])
def test_only_one_fresh_same_author_fixed_template_can_run(inbox, kind):
    f = inbox
    assert f.consent(kind).is_success
    f.clock.ms += 2000
    event = f.build(kind)
    item = f.get(f.send(event))
    assert item["first_action_status"] == "receipt_ready"
    assert f.send(event)["duplicate"]
    assert f.run() and not f.run()
    assert len(f.calls) == 1 and "已收到" in str(f.calls) and "arbitrary" not in str(f.calls)
    assert f.get(item)["first_action_status"] == "succeeded"
    if kind == "session.created":
        assert f.calls[0]["agentSessionId"] == "session"
        task = read(f.c, "/tasks/" + item["task_id"])
        assert task["status"] == "awaiting_approval" and not task["runs"]
    else:
        assert f.calls[0]["issueId"] == "work" and not read(f.c, "/tasks")
    second = f.get(
        f.send(f.build(kind, session="next", identifier="next" if kind == "issue.create" else "work"))
    )
    assert second["first_action_status"] == "awaiting_approval" and not f.run()


@pytest.mark.parametrize(
    "reason",
    [
        "preconsent",
        "creator",
        "issue",
        "mismatch",
        "expired",
        "missing_time",
        "too_late",
        "future",
        "not_created",
    ],
)
def test_untrusted_event_never_consumes_the_permission(inbox, reason):
    f = inbox
    assert f.consent(seconds=30).is_success
    if reason != "preconsent":
        f.clock.ms += 2000
    if reason == "expired":
        f.clock.ms += 30000
    if reason == "too_late":
        f.clock.ms += 14000
    e = f.build(
        creator="else" if reason == "creator" else "creator",
        identifier="other" if reason == "issue" else "work",
        age=10000 if reason == "too_late" else -1 if reason == "future" else 0,
    )
    if reason == "mismatch":
        e["actor"] = {"id": "different"}
    if reason == "missing_time":
        e["agentSession"].pop("createdAt")
    if reason == "not_created":
        e["action"] = "prompted"
        e["agentActivity"] = {"agentSessionId": "session", "id": "update"}
    item = f.get(f.send(e))
    assert item.get("first_action_status") in (None, "awaiting_approval")
    assert not f.run() and not f.calls
    with f.c.store.tx(write=False) as tx:
        assert not tx.meta(receipts.permit_key(f.key)).get("action")


@pytest.mark.parametrize(
    "reason",
    [
        "disable",
        "expire",
        "revoke",
        "missing_meta",
        "identity",
        "task",
        "issue",
        "closed",
        "during_lookup",
        "mutated",
        "stop",
        "archive",
        "creator",
        "time",
        "already_started",
    ],
)
def test_recheck_at_send_boundary_and_no_retry(inbox, reason):
    f = inbox
    assert f.consent().is_success
    f.clock.ms += 2000
    event = f.build()
    item = f.get(f.send(event))
    assert item["first_action_status"] == "receipt_ready"
    if reason == "disable":
        f.c.put(f.c.p + "/policy", json={"automation": False}).raise_for_status()
    if reason == "expire":
        f.clock.ms += 10000
    if reason == "revoke":
        f.c.delete(f.url).raise_for_status()
    if reason == "identity":
        f.state.identity = "org:different"
    if reason == "closed":
        f.state.session_state = "complete"
    if reason == "already_started":
        f.state.session_state = "active"
    if reason == "archive":
        f.state.archived = f.state.issued
    if reason == "creator":
        f.state.author = "other"
    if reason == "time":
        f.state.issued = None
    if reason == "issue":
        f.state.issue = "other"
    if reason == "during_lookup":
        f.state.before = lambda: setattr(f.clock, "ms", f.clock.ms + 11000)
    if reason == "stop":
        f.send(
            {
                **event,
                "action": "prompted",
                "agentActivity": dict(id="stop", agentSessionId="session", signal="stop"),
            }
        )
    if reason == "task":
        gate = next(g for g in read(f.c, "/approvals") if g["kind"] == "review")
        post(f.c, "/approvals/" + gate["id"], dict(approve=False, note="No work"))
    if reason in {"missing_meta", "mutated"}:
        with f.c.store.tx() as tx:
            if reason == "missing_meta":
                tx.set_meta("linear.fixed." + item["first_action"], None)
            else:
                tx.edit(
                    "actions",
                    item["first_action"],
                    params=dict(session="session", text="Something else"),
                )
    f.run()
    assert not f.calls and not f.run()
    assert f.get(item)["first_action_status"] in ("cancelled", "failed")


def test_unknown_provider_result_consumes_budget_and_cannot_be_overwritten(inbox):
    f = inbox
    assert f.consent().is_success
    f.clock.ms += 2000
    item = f.get(f.send(f.build()))
    f.state.fail_after = True
    assert f.run() and f.get(item)["first_action_status"] == "uncertain"
    assert f.consent().status_code == 409 and f.c.delete(f.url).status_code == 409
    assert not f.run() and len(f.calls) == 1


def test_narrow_owner_consent_and_no_generic_write_authority(inbox):
    f = inbox
    for kw in (
        dict(team="other"),
        dict(author="app"),
        dict(app="org:other"),
        dict(issue=None),
        dict(seconds=901),
        dict(confirmation=""),
        dict(text="not permitted"),
        dict(kind="issue.comment"),
    ):
        assert f.consent(**kw).status_code in (403, 422)
    assert f.consent().is_success and f.consent().status_code == 409
    f.clock.ms += 2000
    e = f.build("issue.create")
    e["actor"]["type"] = "application"
    assert not f.get(f.send(e))["first_action"]
    assert not f.run()


def test_question_is_local_until_edited_then_gets_fresh_owner_review(inbox):
    f = inbox
    event = dict(
        type="Comment",
        action="create",
        actor={"id": "creator"},
        data=dict(
            id="comment",
            userId="creator",
            teamId="TEAM",
            issueId="work",
            parentId="root",
            body="进展如何？",
        ),
    )
    item = f.get(f.send(event))
    assert item["reply_action_status"] == "draft" and item["draft_reply"] == receipts.QUESTION_DRAFT
    assert not read(f.c, "/approvals") and not f.run()
    path = "/incoming/" + item["id"] + "/reply"
    answer = post(f.c, path, dict(text="仍待复核。"))
    assert answer["id"] == item["reply_action"] and answer["params"]["parent"] == "root"
    assert answer["status"] == "awaiting_approval" and not f.run()
    assert f.c.post(f.c.p + path, json=dict(text="修改")).status_code == 409
    f.send({**event, "action": "remove"})
    assert f.get(item)["source_json"]["superseded"] and not f.run()
    assert read(f.c, "/actions")[0]["status"] == "cancelled"


@pytest.mark.parametrize("reserved", [False, True])
@pytest.mark.parametrize("reason", ["automation", "approve_all", "route", "agent", "restore", "auth"])
def test_withdrawn_authority_does_not_revive(inbox, reserved, reason):
    from adc.adapters import interrupt_actions

    f = inbox
    c = f.c
    assert f.consent("issue.create").is_success
    f.clock.ms += 2000
    item = f.get(f.send(f.build("issue.create"))) if reserved else None
    if reserved:
        assert item["first_action_status"] == "receipt_ready"
    if reason in {"automation", "approve_all"}:
        c.put(
            c.p + "/policy",
            json={"automation": reason != "automation", "approve_all": reason == "approve_all"},
        ).raise_for_status()
        c.put(c.p + "/policy", json={"automation": True}).raise_for_status()
    elif reason == "route":
        endpoint = c.p + "/connections/" + f.key + "/routing"
        c.put(endpoint, json={}).raise_for_status()
        c.put(endpoint, json={"route_agent": f.worker, "writeback": True}).raise_for_status()
    elif reason == "agent":
        for v in (False, True):
            c.put(c.p + "/agents/" + f.worker + "/enabled", json={"enabled": v}).raise_for_status()
    elif reason == "auth":
        with c.store.tx(write=False) as tx:
            original = tx.one("SELECT * FROM connections WHERE id=?", f.key)
        integrations.failure(c.store, original, "synthetic login failure", "expired")
        with c.store.tx() as tx:
            tx.edit("connections", f.key, status="connected")
    else:
        with c.store.tx() as tx:
            interrupt_actions(tx, restore=True)
    if reserved:
        f.run()
        assert f.get(item)["first_action_status"] in ("cancelled", "uncertain")
    else:
        item = f.get(f.send(f.build("issue.create")))
        assert item["first_action_status"] == "awaiting_approval"
        assert not f.run()
    assert not f.calls


def test_original_thread_templates_use_chinese_for_linear():
    from adc.threads import content

    task = {
        "revision": 1,
        "current_run": "a",
        "status": "succeeded",
        "result": {"run_id": "a", "text": "真实结果"},
    }
    for phase, marker in (("understanding", "理解"), ("plan", "分工"), ("delivery", "结果")):
        body = SimpleNamespace(
            phase=phase,
            revision=1,
            run_id="a",
            review="审阅",
            remaining="剩余",
            understanding="内容",
            responsibilities="责任",
            dependencies="依赖项",
            next_step="下一步",
        )
        assert marker in content(task, body, chinese=True).splitlines()[0]
        assert marker not in content(task, body).splitlines()[0]


@pytest.mark.parametrize(
    "loss", ["logout", "expire", "restored_without_session", "different_owner_session"]
)
def test_approval_must_remain_bound_to_issuing_login(inbox, loss):
    f = inbox
    answer = f.consent("issue.create")
    answer.raise_for_status()
    f.clock.ms += 2000
    source = f.get(f.send(f.build("issue.create")))
    assert source["first_action_status"] == "receipt_ready"
    with f.c.store.tx(write=False) as tx:
        row = tx.one("SELECT id FROM credentials WHERE kind='session' AND revoked_at IS NULL")
        assert row["id"] not in answer.text
        assert row["id"] not in f.c.get(f.url).text
    if loss == "logout":
        f.c.post("/api/v1/logout").raise_for_status()
    elif loss == "expire":
        with f.c.store.tx() as tx:
            tx.edit("credentials", row["id"], expires_at=f.clock.ms // 1000)
    elif loss == "restored_without_session":
        with f.c.store.tx() as tx:
            k = receipts.permit_key(f.key)
            permit = tx.meta(k)
            permit.pop("login", None)
            tx.set_meta(k, permit)
    else:
        with f.c.store.tx() as tx:
            tx.edit("credentials", row["id"], revoked_at=now())
        f.c.post(
            "/api/v1/login", json={"name": "owner", "password": "sample local passphrase"}
        ).raise_for_status()
    f.run()
    assert not f.calls and not f.run()
    with f.c.store.tx(write=False) as tx:
        assert (
            tx.one("SELECT status FROM actions WHERE id=?", source["first_action"])["status"]
            == "cancelled"
        )


@pytest.mark.parametrize(
    "kind,delay,expect",
    [
        ("session.created", 9999, 1),
        ("session.created", 10000, 0),
        ("issue.create", 59999, 1),
        ("issue.create", 60000, 0),
    ],
)
def test_exact_fixed_template_deadlines(inbox, kind, delay, expect):
    f = inbox
    assert f.consent(kind, seconds=180).is_success
    f.clock.ms += 2000
    item = f.get(f.send(f.build(kind)))
    assert item["first_action_status"] == "receipt_ready"
    f.state.before = lambda: setattr(f.clock, "ms", f.clock.ms + delay)
    f.run()
    assert len(f.calls) == expect and not f.run()


# Receipt-only scopes never request post-task writeback.
MINIMAL = [
    ("session.created", ("session.read", "session.progress")),
    ("issue.create", ("issue.read", "issue.comment")),
]


@pytest.mark.parametrize(("kind", "inbox"), MINIMAL, indirect=["inbox"])
def test_narrow_receipt_never_needs_result_writeback(inbox, kind):
    f = inbox
    assert f.c.get(f.url).json()["available"]
    endpoint = f.c.p + "/connections/" + f.key + "/routing"
    rejected = f.c.put(endpoint, json={"route_agent": f.worker, "writeback": True})
    assert rejected.status_code == 422 and "session.response" in rejected.text
    other = "issue.create" if kind == "session.created" else "session.created"
    assert f.consent(other).status_code == 403
    assert f.consent(kind).is_success
    f.clock.ms += 2000
    ev = f.build(kind)
    msg = f.send(ev)
    record = f.get(msg)
    assert record["first_action_status"] == "receipt_ready" and f.send(ev)["duplicate"]
    if kind == "session.created":
        task = read(f.c, "/tasks/" + record["task_id"])
        assert not task["writeback"] and not task["runs"] and task["status"] == "awaiting_approval"
    assert f.run() and not f.run()
    assert f.get(msg)["first_action_status"] == "succeeded" and len(f.calls) == 1
    repeat = f.build(kind, session="other", identifier="second" if kind == "issue.create" else "work")
    assert not f.get(f.send(repeat))["first_action"]
    assert len(read(f.c, "/actions")) == 1 and not f.run()


@pytest.mark.parametrize(("kind", "inbox"), MINIMAL, indirect=["inbox"])
@pytest.mark.parametrize(
    "case",
    [
        "no-consent",
        "late",
        "wrong-creator",
        "revoked",
        "different-app",
        "login-lost",
        "changed-mode",
        "ambiguous",
    ],
)
def test_narrow_receipt_cannot_fall_back_to_an_ordinary_approval(inbox, kind, case, monkeypatch):
    f = inbox
    if case != "no-consent":
        assert f.consent(kind, seconds=180).is_success
    f.clock.ms += 70000
    monkeypatch.setattr("adc.adapters.collaboration.now", lambda: f.clock.ms // 1000)
    ev = f.build(
        kind,
        creator="stranger" if case == "wrong-creator" else "creator",
        age=(10000 if kind == "session.created" else 60000) if case == "late" else 0,
    )
    record = f.get(f.send(ev))
    if case in {"no-consent", "late", "wrong-creator"}:
        assert not record["first_action"] and not f.run()
        assert not f.calls and not read(f.c, "/actions")
        return
    assert record["first_action_status"] == "receipt_ready"
    if case == "revoked":
        f.c.delete(f.url).raise_for_status()
    elif case == "different-app":
        f.state.identity = "org:wrong"
    elif case == "login-lost":
        with f.c.store.tx() as tx:
            key = receipts.permit_key(f.key)
            m = tx.meta(key)
            tx.sql("UPDATE credentials SET revoked_at=? WHERE id=?", now(), m["login"])
    elif case == "changed-mode":
        with f.c.store.tx() as tx:
            key = receipts.permit_key(f.key)
            m = tx.meta(key)
            m.pop("receipt_only")
            tx.set_meta(key, m)
    elif case == "ambiguous":
        f.state.fail_after = True
    f.run()
    assert not f.run()
    assert f.send(ev)["duplicate"]
    assert len(f.calls) == int(case == "ambiguous")
    with f.c.store.tx(write=False) as tx:
        jobs = tx.all("SELECT status FROM actions")
        assert len(jobs) == 1 and jobs[0]["status"] in (
            {"uncertain"} if case == "ambiguous" else {"cancelled", "failed"}
        )
        assert not tx.one("SELECT 1 FROM runs")
        assert not tx.one("SELECT 1 FROM approvals WHERE action_id IS NOT NULL")
