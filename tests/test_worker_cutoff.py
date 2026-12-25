"""The worker list, claim gate and recovery transition use a half-open lease."""

import asyncio

import pytest
from conftest import post

from adc import __version__, execution, registry
from adc.security import now
from adc.workers import node


def count_online(c, worker):
    with c.store.tx(write=False) as tx:
        return tx.one(
            "SELECT count(*) AS n FROM events WHERE type='worker.online' AND source=?", worker
        )["n"]


@pytest.mark.parametrize("offset", [-1, 0, 1])
@pytest.mark.parametrize("managed", [True, False])
def test_same_deadline_for_visibility_claim_and_reconnect(client, monkeypatch, offset, managed):
    c = client
    at = now()
    lease = c.store.settings.lease_seconds
    for mod in (execution, registry, node):
        monkeypatch.setattr(mod, "now", lambda: at)
    if managed:
        w = post(c, "/workers", {"name": "Local", "kind": "managed"})
        actor = node.Managed(c.store, w)
        adapter = "text"

        def heartbeat():
            asyncio.run(actor.heartbeat([]))
    else:
        w = post(c, "/workers", {"name": "Outpost"})
        credential = c.post("/api/v1/enroll", json={"code": w["code"]}).json()
        key = credential["token"]
        adapter = "codex"
        payload = {
            "resources": {
                "platform": "test",
                "architecture": "test",
                "version": __version__,
                "cli_login": {"codex": True},
            },
            "adapters": ["codex"],
        }

        def heartbeat():
            post(c, "/heartbeat", payload, key)

    heartbeat()
    with c.store.tx() as tx:
        tx.edit("workers", w["id"], heartbeat=at - lease + offset)
    expected = "online" if offset > 0 else "offline"
    assert c.get(c.p + "/workers").json()[0]["availability"] == expected
    before = count_online(c, w["id"])
    assert before == 1
    heartbeat()
    heartbeat()
    assert count_online(c, w["id"]) == before + int(offset <= 0)
    assert c.get(c.p + "/workers").json()[0]["availability"] == "online"
    assert adapter in c.get(c.p + "/workers").json()[0]["adapters"]


@pytest.mark.parametrize("offset", [-1, 0, 1])
def test_queued_work_cannot_be_claimed_at_exact_expiration(client, monkeypatch, offset):
    from fastapi import HTTPException

    c = client
    at = now()
    lease = c.store.settings.lease_seconds
    for mod in (execution, registry, node):
        monkeypatch.setattr(mod, "now", lambda: at)
    worker = post(c, "/workers", {"name": "On device", "kind": "managed"})
    actor = node.Managed(c.store, worker)
    asyncio.run(actor.heartbeat([]))
    agent = post(
        c,
        "/agents",
        {
            "name": "Counter",
            "provider": "text",
            "adapter": "text",
            "account": "local",
            "worker_id": worker["id"],
        },
    )
    task = post(
        c,
        "/tasks",
        {"title": "Count", "agent_id": agent["id"], "prompt": "sample input", "approval": "none"},
    )
    assert task["status"] == "queued"
    with c.store.tx() as tx:
        tx.edit("workers", worker["id"], heartbeat=at - lease + offset)
    if offset <= 0:
        with pytest.raises(HTTPException, match="Heartbeat required"):
            asyncio.run(actor.next())
        result = c.get(c.p + "/tasks/" + task["id"]).json()
        assert result["status"] == "queued" and not result["runs"]
        asyncio.run(actor.heartbeat([]))
    job = asyncio.run(actor.next())
    assert job["task"]["id"] == task["id"] and job["run"]["attempt"] == 1
    assert not asyncio.run(actor.next())
