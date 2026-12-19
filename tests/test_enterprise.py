"""Check actual, project-scoped grants without running tasks or contacting providers."""

from argparse import Namespace

import pytest
from conftest import post
from fastapi import HTTPException
from test_delivery_reviews import get, identity, rpc
from test_shadow import compare, sample

from adc import cli, enterprise, transfer
from adc.security import digest


def team(c, *, size="large"):
    def org(service, role, **opts):
        agent, key = identity(c, service, role, boundary="organization", **opts)
        rpc(c, key, "whoami")
        return agent, key

    members = {
        "requester": org("duet", "coordinator"),
        "executor": org("codex", "executor"),
        "lead": org("dot", "coordinator", permissions=["read", "approve"]),
        "first": org("claude-code", "reviewer"),
        "second": org("gemini", "reviewer"),
    }
    return (
        dict(acceptance=size, **{k + "_id": members[k][0] for k in ("executor", "requester", "lead")}),
        members,
    )


def test_only_owner_can_prepare_disabled_placeholders(client):
    c = client
    _, key = identity(c, "dot", "coordinator", boundary="organization")
    assert c.get(c.p + "/enterprise", headers={"Authorization": "Bearer " + key}).status_code == 403
    assert c.post(c.p + "/enterprise/prepare", json={}).status_code == 422
    empty = get(c, "/enterprise")
    assert len(empty["team"]) == 1
    assert len(empty["connections"]) == 5
    assert not any(item["connections"] for item in empty["connections"])
    assert {r["status"] for r in empty["templates"]} == {"available"}
    with c.store.tx(write=False) as tx:
        count = tx.one("SELECT COUNT(*) AS n FROM credentials")
    assert {r["status"] for r in post(c, "/enterprise/prepare", {"confirm": "disabled-only"})} == {
        "created_disabled"
    }
    assert {r["status"] for r in post(c, "/enterprise/prepare", {"confirm": "disabled-only"})} == {
        "registered"
    }
    report = get(c, "/enterprise")
    assert len(report["team"]) == 7 and sum(a["enabled"] for a in report["team"]) == 1
    assert not any(a["eligible"] for a in report["team"] if not a["enabled"])
    assert not any(report["observed"].values())
    with c.store.tx(write=False) as tx:
        assert count == tx.one("SELECT COUNT(*) AS n FROM credentials")
    machine = post(c, "/credentials", {"permissions": ["read", "manage"], "label": "Test owner"})[
        "token"
    ]
    assert c.get(c.p + "/enterprise", headers={"Authorization": "Bearer " + machine}).status_code == 403


def test_enterprise_report_never_modifies_same_name_identity(client):
    c = client
    result = post(c, "/agents", {"name": "Private executor", "provider": "custom", "account": "test"})
    roles = post(c, "/enterprise/prepare", {"confirm": "disabled-only"})
    assert [r["key"] for r in roles if r["status"] == "name_conflict"] == ["executor"]
    with c.store.tx(write=False) as tx:
        saved = tx.get("agents", c.pid, result["id"])
    assert saved["enabled"] and saved["boundary"] == "personal"
    assert len(get(c, "/enterprise")["team"]) == 5


def test_enterprise_selection_and_independence(client):
    c = client
    selection, m = team(c)

    def check(**kw):
        return post(c, "/enterprise/check", selection | kw)

    assert check() == dict(
        eligible=True, missing=[], required=2, review_services=["anthropic", "google"]
    )
    personal, _ = identity(c, "duet", "coordinator")
    assert not check(requester_id=personal)["eligible"]
    assert not check(lead_id=m["requester"][0])["eligible"]
    for provider in ("cowork", "chatgpt", "codex"):
        _, key = identity(c, provider, boundary="organization")
        rpc(c, key, "whoami")
    with c.store.tx() as tx:
        tx.sql("UPDATE credentials SET revoked_at=1 WHERE subject=?", m["second"][0])
    assert not check()["eligible"]
    assert check()["review_services"] == ["anthropic"]
    assert check(acceptance="medium")["eligible"]
    with c.store.tx() as tx:
        tx.sql("UPDATE credentials SET scopes=? WHERE subject=?", ["read"], m["lead"][0])
    second = post(
        c, "/credentials", {"permissions": ["approve"], "label": "Other key", "agent_id": m["lead"][0]}
    )
    with c.store.tx() as tx:
        tx.sql("UPDATE credentials SET last_used=1 WHERE hash=?", digest(second["token"]))
    assert not check(acceptance="small")["eligible"]


def test_sandbox_isolated_and_repeatable(client, monkeypatch):
    c = client
    monkeypatch.setenv("ADC_HOME", str(c.store.settings.home))

    def command(mode, project, **kw):
        return cli.run(Namespace(cmd="enterprise", mode=mode, project=project, **kw))

    def sandbox():
        return command("sandbox", c.pid, name="Organization rehearsal", disabled_only=True)

    pid = sandbox()["project_id"]
    assert pid != c.pid
    projects = {p["id"]: p for p in c.get("/api/v1/me").json()["projects"]}
    assert projects[pid]["pilots_only"] is True
    assert projects[c.pid]["pilots_only"] is False
    assert sandbox() == {"project_id": pid, "created": False}
    report = command("report", pid)
    assert len(report["team"]) == 6
    with c.store.tx() as tx:
        assert not tx.one("SELECT 1 FROM agents WHERE project_id=?", c.pid)
        assert not tx.one("SELECT 1 FROM credentials WHERE project_id=?", pid)
        assert tx.one("SELECT policy FROM projects WHERE id=?", pid)["policy"]["approve_all"]
        assert not tx.one("SELECT policy FROM projects WHERE id=?", c.pid)["policy"]["approve_all"]
        with pytest.raises(HTTPException):
            enterprise.sandbox(tx, transfer.host_owner(tx, c.pid), "Another project")
    compare(c, sample(c))
    assert get(c, "/enterprise")["inventories"][0]["total"] == 2
    assert get(c, "/enterprise/shadow/office?limit=1")["revision"] == 1
    assert get(c, "/enterprise")["project_id"] == c.pid
    assert command("report", pid)["inventories"] == []
