import asyncio

import pytest
from conftest import external, post
from fastapi import HTTPException
from fastapi.testclient import TestClient

from adc import maintenance, transfer
from adc.adapters.base import AdapterError
from adc.adapters.office import Google
from adc.config import Settings
from adc.db import Store
from adc.main import create_app
from adc.security import redact


def test_shadow_import_single_owner_rollback_and_fenced_restore(client, tmp_path):
    c = client
    agent, _ = external(c)
    record = transfer.Record(
        external_key="source-42",
        owner="source",
        agent_id=agent,
        boundary="personal",
        account="example",
        permissions=["execute", "inbox", "read"],
        title="Inventory",
        prompt="Read this text.",
        status="queued",
        history=[{"event": "created"}],
        evidence=["inventory:42"],
        notifications=[{"rule": "owner"}],
        source={"thread": "test"},
        session={"external_id": "original", "checkpoint": {"count": 7}},
    )
    bundle = transfer.Bundle(version=1, tasks=[record])
    with c.store.tx() as tx:
        actor = transfer.host_owner(tx, c.pid)
        fingerprint = transfer.inventory(tx, actor, bundle, True)[0]["fingerprint"]
        assert not tx.one("SELECT 1 FROM tasks")
        with pytest.raises(HTTPException):
            transfer.adopt(tx, actor, record.external_key, "wrong", "unconfirmed")
        task = transfer.adopt(tx, actor, record.external_key, fingerprint, "source stopped")
        with pytest.raises(HTTPException):
            transfer.inventory(tx, actor, bundle, True)
        result = transfer.release(tx, actor, record.external_key, "switch back")
        assert result["owner"] == "source" and result["snapshot"] == record.model_dump()
        assert result["session"]["external_id"] == "original" and result["task"]["id"] == task["task_id"]
        # A historical result cannot create a new execution or a phantom approval.
        archive = record.model_copy(
            update={
                "status": "succeeded",
                "external_key": "previous",
                "session": {"checkpoint": {"count": 1}},
                "result": {"text": "Source result"},
            }
        )
        saved = transfer.inventory(tx, actor, transfer.Bundle(version=1, tasks=[archive]), True)[0]
        archived = transfer.adopt(
            tx, actor, archive.external_key, saved["fingerprint"], "source archived"
        )
        assert not tx.one("SELECT 1 FROM approvals WHERE task_id=?", archived["task_id"])
        assert not tx.one("SELECT 1 FROM runs WHERE task_id=?", archived["task_id"])
        session = tx.get("tasks", c.pid, archived["task_id"])["session_id"]
    follow = post(
        c, "/tasks", {"title": "Next", "prompt": "Next", "agent_id": agent, "session_id": session}
    )
    with c.store.tx() as tx:
        data = transfer.release(tx, actor, archive.external_key, "revert session")
        assert data["continuations"][0]["task"]["id"] == follow["id"]
        assert data["continuations"][0]["task"]["ownership"] == "released"
    assert c.post(c.p + "/tasks/" + follow["id"] + "/cancel").status_code == 409
    c.put(c.p + "/policy", json={"automation": True})
    queued = post(
        c, "/tasks", {"title": "Pending", "prompt": "Hold", "boundary": "personal", "capability": "edit"}
    )
    assert queued["agent_id"] == agent and queued["status"] == "queued"
    waiting = post(
        c,
        "/tasks",
        {
            "title": "Pending review",
            "prompt": "Read this",
            "agent_id": agent,
            "approval": "review",
        },
    )
    snap = maintenance.snapshot(c.store)
    assert len(snap["sha256"]) == 64
    dest = tmp_path / "restore"
    maintenance.restore(tmp_path / "backups" / snap["file"], tmp_path / "master.key", dest)
    cfg = Settings(dest, run_background=False)
    with TestClient(create_app(cfg), base_url=cfg.origin) as api:
        assert api.get("/healthz").json()["status"] == "fenced"
        assert api.get("/readyz").status_code == 503 and api.get("/readyz").json() == {
            "status": "fenced"
        }
        assert api.post(c.p + "/claim").status_code == 423
        with pytest.raises(ValueError, match="control lock"):
            maintenance.activate(Store(cfg), "live inspection must finish first")
    copy = Store(cfg)
    with copy.tx() as tx:
        assert not tx.one("SELECT 1 FROM credentials WHERE revoked_at IS NULL")
        assert not tx.one("SELECT 1 FROM projects WHERE automation=1")
        assert tx.get("tasks", c.pid, queued["id"])["status"] == "awaiting_approval"
        assert tx.one(
            "SELECT 1 FROM approvals WHERE task_id=? AND status='pending' AND kind='founder'",
            queued["id"],
        )
        assert tx.one(
            "SELECT 1 FROM approvals WHERE task_id=? AND kind='review' AND status='withdrawn'",
            waiting["id"],
        )
        assert tx.one(
            "SELECT 1 FROM approvals WHERE task_id=? AND kind='founder' AND status='pending'",
            waiting["id"],
        )
        assert transfer.export(tx, c.pid, record.external_key)["snapshot"] == record.model_dump()
    maintenance.activate(copy, "prior scheduler offline")


def test_account_binding_and_private_checkpoints(client, monkeypatch):
    c = client
    _, coordinator = external(c, "Coordinator", ["read", "dispatch"])
    agent, executor = external(c)
    task = post(c, "/tasks", {"title": "Edit", "prompt": "Test", "agent_id": agent}, coordinator)
    run = post(c, "/claim", token=executor)["job"]["run"]["id"]
    for kind in ("accept", "start", "complete"):
        post(
            c,
            f"/runs/{run}/events",
            {
                "kind": kind,
                "event_id": kind,
                "message": "Done",
                "checkpoint": {"memory": "private context"} if kind == "complete" else None,
            },
            executor,
        )
    assert (
        "private context"
        not in c.get(
            c.p + "/tasks/" + task["id"], headers={"Authorization": "Bearer " + coordinator}
        ).text
    )

    node = post(c, "/workers", {"name": "Isolated machine", "kind": "local"})
    config = {
        "name": "Code",
        "provider": "codex",
        "adapter": "codex",
        "account": "personal",
        "worker_id": node["id"],
        "boundary": "personal",
    }
    runner = post(c, "/agents", config)
    planner = post(
        c,
        "/agents",
        {
            "name": "Planner",
            "provider": "codex",
            "adapter": "external",
            "role": "coordinator",
            "account": "personal",
        },
    )
    assert planner["id"] != runner["id"] and "execute" not in planner["permissions"]
    assert (
        c.post(
            c.p + "/agents",
            json={
                **config,
                "name": "Team",
                "provider": "claude-code",
                "adapter": "claude-code",
                "boundary": "organization",
            },
        ).status_code
        == 409
    )

    async def userinfo(*args, **kwargs):
        return {
            "sub": "fixture",
            "email_verified": True,
            "email": "example@example.org",
            "hd": "example.org",
        }

    monkeypatch.setattr(Google, "api", userinfo)
    client = Google({"boundary": "personal", "config": {}}, {"scope": "openid email"})
    with pytest.raises(AdapterError):
        asyncio.run(client.probe())
    client.record["boundary"] = "organization"
    client.config["domain"] = "example.org"
    assert asyncio.run(client.probe()) == "example@example.org"
    for item in [
        'password="two private words"',
        "https://example.org/item?X-Goog-Signature=private",
        "client_secret=private",
        "Authorization: Bearer private",
    ]:
        assert "private" not in redact(item)


def test_secret_markers_in_external_text_are_suppressed():
    for marker in ("whsec_", "GOCSPX-", "1//"):
        assert redact("note " + marker + "private" * 5) == "note [redacted]"


def test_import_plan_identifies_silent_policy_and_evidence_loss(client):
    c = client
    agent, _ = external(c)
    row = transfer.Record(
        external_key="history",
        owner="previous",
        agent_id=agent,
        boundary="personal",
        account="example",
        permissions=["read", "inbox", "execute"],
        title="Rehearsal",
        prompt="Sample only",
        status="queued",
        history=[],
        evidence=[],
        notifications=[{"target": "owner"}],
        source={"review": "independent"},
    )
    with c.store.tx() as tx:
        owner = transfer.host_owner(tx, c.pid)
        staged = transfer.inventory(tx, owner, transfer.Bundle(version=1, tasks=[row]), stage=True)[0]
        assert staged["differences"] == ["unmapped_source_policy"]
        assert staged["warnings"] == ["host_requester", "archived_notifications_only"]
        with pytest.raises(HTTPException, match="Require evidence"):
            transfer.adopt(tx, owner, row.external_key, staged["fingerprint"], "source released")
        closed = row.model_copy(update={"status": "succeeded", "dependencies": ["not-adopted"]})
        assert transfer.inspect(tx, c.pid, closed)["differences"] == [
            "missing_result",
            "missing_evidence",
            "unmapped_dependencies",
        ]
        row = row.model_copy(update={"session": {"external_id": "same"}, "source": {}})
        other = row.model_copy(update={"external_key": "second"})
        with pytest.raises(HTTPException, match="Duplicate external session"):
            transfer.inventory(tx, owner, transfer.Bundle(version=1, tasks=[row, other]))
        assert tx.one("SELECT 1 FROM tasks") is None
