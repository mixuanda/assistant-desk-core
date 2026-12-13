import asyncio

from conftest import external, post

from adc.db import Store
from adc.execution import reconcile
from adc.security import now
from adc.workers.node import Managed, run_one


def test_local_execution_approval_dependency_continuation_and_restart(client):
    c = client
    w = post(c, "/workers", {"name": "Built in", "kind": "managed"})
    agent = post(
        c,
        "/agents",
        {
            "name": "Analyst",
            "provider": "text",
            "adapter": "text",
            "account": "local",
            "worker_id": w["id"],
        },
    )
    first = {"title": "Count", "agent_id": agent["id"], "prompt": "blue blue sky", "approval": "founder"}
    flow = post(c, "/workflows", {"stages": [first, {**first, "title": "Review", "approval": "none"}]})
    one, two = flow["tasks"]
    assert (one["status"], two["status"]) == ("awaiting_approval", "blocked")
    gate = c.get(c.p + "/approvals").json()[0]
    post(c, "/approvals/" + gate["id"], {"approve": True, "note": "Verified local work"})
    node = Managed(Store(c.store.settings), w)

    async def run():
        await node.heartbeat([])
        job = await node.next()
        assert job
        await run_one(node, job)
        return job

    job = asyncio.run(run())
    assert job["task"]["id"] == one["id"]
    result = c.get(c.p + "/tasks/" + one["id"]).json()
    assert result["status"] == "succeeded" and "3 words" in result["result"]["text"]
    assert result["result"]["agent_id"] == agent["id"] and result["evidence"]
    assert asyncio.run(run())["inputs"][0]["result"] == result["result"]
    post(c, "/tasks", {**first, "approval": "none", "session_id": one["session_id"], "prompt": "again"})
    turn = asyncio.run(run())
    assert turn["session"]["checkpoint"]["turns"] == 1
    detail = c.get(c.p + "/tasks/" + turn["task"]["id"]).json()
    assert "turn 2" in detail["result"]["text"] and "4 words across" in detail["result"]["text"]
    observed = c.get(c.p + "/agents/" + agent["id"] + "/diagnostics").json()
    assert observed["continued_session"]["completed_turns"] == 2
    assert observed["probe"] is None and observed["operator_observations"] == []
    assert c.get(c.p + "/overview").json()["usage"][0]["cost_usd"] is None
    post(c, "/tasks", {**first, "approval": "none"})
    lease = asyncio.run(node.next())["run"]["id"]
    from adc.models import Progress

    asyncio.run(node.progress(lease, Progress(kind="accept", event_id="permission-test")))
    assert c.put(
        c.p + "/agents/" + agent["id"] + "/permissions", json={"permissions": ["read"]}
    ).is_success
    assert asyncio.run(node.heartbeat([lease]))["stop"] == [lease]


def test_independent_receipts_deduplication_wrong_identity_cancel_and_expiry(client):
    c = client
    a, key = external(c)
    b, other = external(c, "Reviewer")
    payload = {"title": "Analyze", "prompt": "Task details", "agent_id": a}
    headers = {"Idempotency-Key": "dispatch-once"}
    task = post(c, "/tasks", payload, **headers)
    assert post(c, "/tasks", payload, **headers) == task
    assert (
        c.post(c.p + "/tasks", json={**payload, "title": "different"}, headers=headers).status_code
        == 409
    )
    job = post(c, "/claim", token=key)["job"]
    run = job["run"]["id"]
    path = f"/runs/{run}/events"
    event = {"kind": "accept", "event_id": "ack1"}
    assert (
        c.post(c.p + path, json=event, headers={"Authorization": "Bearer " + other}).status_code == 403
    )
    assert post(c, path, event, key) == post(c, path, event, key)
    post(c, path, {"kind": "start", "event_id": "start", "external_session": "ext-123"}, key)
    post(c, path, {"kind": "log", "event_id": "log", "message": "Authorization: Bearer " + key}, key)
    assert key not in c.get(c.p + "/logs").text
    assert post(c, "/tasks/" + task["id"] + "/cancel")["status"] == "cancelling"
    assert post(c, path, {"kind": "heartbeat", "event_id": "beat"}, key)["stop"] == [run]
    assert post(c, path, {"kind": "cancel", "event_id": "stop"}, key)["status"] == "cancelled"
    inbox = c.get(c.p + "/events?pending=true", headers={"Authorization": "Bearer " + key}).json()
    post(c, "/events/" + inbox[0]["id"] + "/ack", token=key)
    assert (
        len(c.get(c.p + "/events?pending=true", headers={"Authorization": "Bearer " + key}).json())
        == len(inbox) - 1
    )
    with c.store.tx() as tx:
        tx.sql("UPDATE credentials SET expires_at=? WHERE subject=?", now() - 1, b)
    assert c.post(c.p + "/claim", headers={"Authorization": "Bearer " + other}).status_code == 401


def test_timeout_and_lost_lease_cannot_replay(client):
    c = client
    a, key = external(c)
    for field, outcome in [("deadline", "timed_out"), ("lease_until", "interrupted")]:
        task = post(c, "/tasks", {"title": "Task", "prompt": "Review", "agent_id": a})
        run = post(c, "/claim", token=key)["job"]["run"]["id"]
        path = f"/runs/{run}/events"
        post(c, path, {"kind": "accept", "event_id": field}, key)
        post(c, path, {"kind": "start", "event_id": field + "start", "external_session": field}, key)
        with c.store.tx() as tx:
            tx.edit("runs", run, **{field: now() - 1})
        with Store(c.store.settings).tx() as tx:
            reconcile(tx)
        assert c.get(c.p + "/tasks/" + task["id"]).json()["status"] == outcome
        assert (
            c.post(
                c.p + path,
                json={"event_id": "late", "kind": "complete", "message": "late"},
                headers={"Authorization": "Bearer " + key},
            ).status_code
            == 409
        )
        route = "/tasks/" + task["id"] + "/recover"
        recovery = {"mode": "resume", "reason": "Inspected prior execution"}
        assert c.post(c.p + route, json=recovery).status_code == 409
        assert post(c, route, {**recovery, "confirmed_stopped": True})["status"] == "awaiting_approval"


def test_local_model_requires_a_matching_complete_text_turn(monkeypatch):
    import pytest

    from adc.workers.local_model import LocalModel
    from adc.workers.runners import RunError

    runner = LocalModel("test-model", 8080)
    job = {
        "task": {"prompt": "Next", "model": "test-model"},
        "inputs": [],
        "session": {"checkpoint": {}},
    }
    response = {
        "model": "test-model",
        "choices": [{"message": {"role": "assistant", "content": "Finished"}, "finish_reason": "stop"}],
    }
    messages = []

    async def request(method, path, **kwargs):
        if method == "GET":
            assert path == "models"
            return {"data": [{"id": "test-model"}]}
        assert path == "chat/completions" and method == "POST"
        messages.append(kwargs["json"]["messages"])
        return response

    async def progress(kind, **kwargs):
        assert kind == "log"

    monkeypatch.setattr(runner, "request", request)
    result = asyncio.run(runner.execute(job, progress))
    assert result.usage is None
    job["session"]["checkpoint"] = result.checkpoint
    response["model"] = "wrong-model"
    with pytest.raises(RunError):
        asyncio.run(runner.execute(job, progress))
    assert len(messages[1]) == 3 and messages[1][1]["content"] == "Finished"
    response["model"] = "test-model"
    response["choices"][0]["finish_reason"] = "length"
    with pytest.raises(RunError):
        asyncio.run(runner.execute(job, progress))
