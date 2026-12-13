"""Exercise a real bundled integration, including approvals on the recorded text."""

import asyncio
import hashlib

import pytest
from conftest import external, post
from test_delivery_reviews import get, identity, task, vote
from test_plans import proposal, proposal_gate, ref

from adc.db import Store
from adc.events import request_payload
from adc.models import PlanProposal, Task
from adc.security import digest, json_text
from adc.workers.node import Managed, run_one


def bundled(c):
    w = post(c, "/workers", {"name": "Built in", "kind": "managed"})
    agent = post(
        c,
        "/agents",
        dict(name="Analyst", provider="text", adapter="text", account="local", worker_id=w["id"]),
    )
    lead, sign = identity(c, "dot", "coordinator", permissions=["read", "dispatch", "approve"])
    node = Managed(Store(c.store.settings), w)
    asyncio.run(node.heartbeat([]))
    return agent["id"], lead, sign, node


async def work(node):
    job = await node.next()
    assert job
    await run_one(node, job)
    return job


def test_only_explicit_text_integrations_can_use_bundled_workers(client):
    c = client
    agent, lead, _, _ = bundled(c)
    spec = proposal(agent, lead)
    assert c.post(c.p + "/plans", json=spec).status_code == 422
    assert not get(c, "/approvals") and not get(c, "/tasks")
    assert c.post(c.p + "/tasks", json=task(agent, text_artifact=True)).status_code == 422
    assert c.post(c.p + "/plans", json=proposal(agent, lead, text_artifact="true")).status_code == 422
    other, _ = external(c)
    assert c.post(c.p + "/plans", json=proposal(other, lead, text_artifact=True)).status_code == 422
    assert (
        "text_artifact"
        not in PlanProposal.model_validate(proposal(other, lead)).model_dump()["integration"]
    )
    assert "text_artifact" not in request_payload(Task(**task(other)))
    accepted = proposal(agent, lead, text_artifact=True)
    row = post(c, "/plans", accepted)
    assert post(c, "/plans", accepted) == row
    assert c.post(c.p + "/plans", json=spec).status_code == 409
    assert len(get(c, "/approvals")) == 1 and not get(c, "/tasks")


def test_builtin_merged_text_is_byte_verifiable_and_waits_for_independent_votes(client):
    c = client
    agent, lead, sign, node = bundled(c)
    _, one = identity(c, "claude-code")
    _, two = identity(c, "gemini")
    spec = proposal(agent, lead, acceptance="large", text_artifact=True)
    spec["integration"].update(
        prompt="Count the combined text.", criteria="Check totals on all summaries."
    )
    plan = post(c, "/plans", spec)
    gate = proposal_gate(c, sign, plan)
    assert gate["submission"]["spec"]["integration"]["text_artifact"] is True
    vote(c, gate, sign)
    launched = post(c, "/plans/launch", ref(plan))
    root = launched["steps"][-1]["id"]
    vote(c, get(c, "/approvals", one)[0], one)
    for _ in range(3):
        part = asyncio.run(work(node))["task"]
        assert not part["text_artifact"] and part["id"] != root
        vote(c, get(c, "/approvals", sign)[0], sign)
    job = asyncio.run(work(node))
    assert job["task"]["id"] == root and len(job["inputs"]) == 3
    dependent = post(c, "/tasks", task(agent, depends_on=[root]))
    first = get(c, "/approvals", one)[0]
    m = first["submission"]
    assert m["composite"] and m["text_artifact"] and m["work_plan"]["complete"]
    assert all(item["revision"] and item["status"] == "succeeded" for item in m["inputs"])
    expected = "text-sha256:" + hashlib.sha256(m["result"]["text"].encode("utf-8")).hexdigest()
    assert m["artifact"] == expected and digest(json_text(m)) == first["revision"]
    assert get(c, "/tasks/" + root)["submissions"][0]["artifact"] == expected
    assert not asyncio.run(node.next())
    vote(c, first, one)
    second = get(c, "/approvals", two)[0]
    assert second["submission"] == m and not asyncio.run(node.next())
    vote(c, second, two)
    final = get(c, "/approvals", sign)[0]
    assert final["submission"] == m and not asyncio.run(node.next())
    vote(c, final, sign)
    assert get(c, "/tasks/" + root)["status"] == "succeeded"
    assert asyncio.run(node.next())["task"]["id"] == dependent["id"]


@pytest.mark.parametrize("change", ["text", "policy", "evidence"])
def test_direct_text_integration_cannot_approve_a_changed_delivery(client, change):
    c = client
    agent, lead, sign, node = bundled(c)
    review = dict(acceptance="small", criteria="Check all text", lead_id=lead)
    first = post(c, "/tasks", task(agent, **review))
    asyncio.run(work(node))
    vote(c, get(c, "/approvals", sign)[0], sign)
    combined = task(agent, composite=True, depends_on=[first["id"]], **review)
    assert c.post(c.p + "/tasks", json=combined).status_code == 422
    t = post(c, "/tasks", dict(combined, text_artifact=True))
    asyncio.run(work(node))
    gate = get(c, "/approvals", sign)[0]
    assert gate["submission"]["text_artifact"] and gate["submission"]["artifact"].startswith(
        "text-sha256:"
    )
    with c.store.tx() as tx:
        fields = {
            "text": dict(result={"text": "Edited"}),
            "policy": dict(text_artifact=False),
            "evidence": dict(evidence=[]),
        }
        tx.edit("tasks", t["id"], **fields[change])
    vote(c, gate, sign, expected=409)
    assert get(c, "/tasks/" + t["id"])["status"] == "awaiting_review"
