"""Observable workbench checks with disposable teams and provider evidence."""

from conftest import external, post
from test_delivery_reviews import get, task
from test_intake import setup as connector

from adc.security import now


def put(c, path, body, status=200, key=None):
    res = c.put(c.p + path, json=body, headers={"Authorization": "Bearer " + key} if key else {})
    assert res.status_code == status, res.text
    return res.json()


def test_attention_is_a_union_and_is_not_runtime_timeout(client):
    c = client
    a, _ = external(c)
    ids = []
    for n in range(5):
        entry = post(
            c,
            "/tasks",
            task(
                a,
                due_at=now() + (-100 if n < 3 else 2400),
                eta_at=now() + 300,
                priority=10 if n in {2, 3} else 0,
                depends_on=ids[:1] if n == 2 else [],
                estimate={"input_tokens": 300},
            ),
        )
        ids.append(entry["id"])
    run = get(c, "/desk?view=attention&limit=2&zone=Asia%2FTaipei")
    counts = run["counts"]
    assert (counts["overdue"], counts["urgent"], counts["attention"]) == (3, 2, 4)
    other = get(c, "/desk?view=attention&limit=2&before=" + str(run["before"]))
    assert not other["before"]
    all_items = run["items"] + other["items"]
    assert {x["id"] for x in all_items} == set(ids[:4])
    both = next(x for x in all_items if x["urgent"] and x["late"])
    assert both["dependencies"][0]["id"] == ids[0]
    assert not both["deadline"] and both["due_at"] < both["eta_at"]
    assert both["estimate"] == {"input_tokens": 300} and not both["usage"]
    assert c.get(c.p + "/desk?zone=Unknown%2FZone").status_code == 422
    assert c.get(c.p + "/desk?view=arbitrary").status_code == 422
    path = "/tasks/" + ids[2] + "/plan"
    changed = {"plan_version": 1, "due_at": now() + 100, "eta_at": now() + 200, "note": "Later deadline"}
    assert put(c, path, changed)["plan_version"] == 2
    put(c, path, changed, 409)
    assert get(c, "/desk")["counts"]["overdue"] == 2
    actual = get(c, "/tasks/" + ids[2])
    assert actual["timeout"] == 900 and actual["plan_version"] == 2


def test_watches_are_personal_and_cursor_only_advances_when_acknowledged(client):
    c = client
    agent, key = external(c)
    t, u = (post(c, "/tasks", task(agent)) for _ in range(2))
    path = "/tasks/" + t["id"]
    assert put(c, path + "/watch", dict(watching=True))["watching"]
    first = get(c, "/desk?view=watching")["items"][0]
    assert first["id"] == t["id"] and first["unread"] == 0
    user = {"name": "secondmember", "password": "test another passphrase"}
    put(c, "/members", dict(**user, role="viewer"))
    c.post("/api/v1/login", json=user).raise_for_status()
    assert not get(c, "/desk?view=watching")["items"]
    put(c, "/tasks/" + u["id"] + "/watch", dict(watching=True))
    put(c, path + "/plan", dict(plan_version=1, due_at=now() + 100, note="Changed"), 403)
    c.post(
        "/api/v1/login", json={"name": "owner", "password": "sample local passphrase"}
    ).raise_for_status()
    assert get(c, "/desk?view=watching")["counts"]["watching"] == 1
    put(c, path + "/plan", dict(plan_version=1, eta_at=now() + 200, note="More details"))
    changed = get(c, "/desk?view=changes")["items"][0]
    assert changed["unread"] == 1 and changed["changes"][0]["type"] == "task.rescheduled"
    put(c, path + "/watch", dict(watching=True, through=changed["latest_seq"] + 1), 409)
    put(c, path + "/plan", dict(plan_version=2, due_at=now() + 300, note="More changes"))
    put(c, path + "/watch", dict(watching=True, through=changed["latest_seq"]))
    assert get(c, "/desk?view=changes")["items"][0]["unread"] == 1
    put(c, path + "/watch", dict(watching=True, through=first["latest_seq"]))
    assert get(c, "/desk?view=changes")["items"][0]["unread"] == 1
    put(c, path + "/watch", dict(watching=False))
    assert not get(c, "/desk?view=watching")["items"]
    assert not any("watch" in e["type"] for e in get(c, "/events"))
    assert c.get(c.p + "/desk", headers={"Authorization": "Bearer " + key}).status_code == 403
    c.post("/api/v1/login", json=user).raise_for_status()
    assert get(c, "/desk?view=watching")["items"][0]["id"] == u["id"]


def test_proof_of_execution_uses_session_and_lease_not_card_state(client, monkeypatch):
    c = client
    send, agent = connector(c, monkeypatch)
    item = send(
        dict(
            type="Issue",
            action="update",
            data={
                "id": "sample",
                "state": {"type": "started"},
                "title": "Upstream",
                "url": "https://linear.app/sample/issue/S-1",
            },
        )
    )
    t = post(c, "/incoming/" + item["id"] + "/route", {"agent_id": agent, "approval": "none"})

    def row():
        return get(c, "/desk?view=all&task_id=" + t["id"])["items"][0]

    assert row()["mismatch"] and row()["execution_state"] == "not_started"
    assert row()["source"]["url"].endswith("S-1") and row()["source"]["coverage"] == "recent"
    key = post(c, "/credentials", dict(label="Exec", agent_id=agent, permissions=["read", "execute"]))[
        "token"
    ]
    job = post(c, "/claim", token=key)["job"]
    path = "/runs/" + job["run"]["id"] + "/events"
    post(c, path, dict(kind="accept", event_id="accepted"), key)
    assert not row()["running"]
    post(c, path, dict(kind="start", event_id="start"), key)
    assert row()["running"] and row()["execution_state"] == "unbound"
    post(c, path, dict(kind="checkpoint", event_id="saved", checkpoint={"value": "hidden"}), key)
    post(c, path, dict(kind="log", event_id="log", message="Ran checks"), key)
    running = row()
    assert (
        running["execution_state"] == "running"
        and not running["mismatch"]
        and running["progress"] == "Ran checks"
    )
    assert "hidden" not in str(running)
    with c.store.tx() as tx:
        tx.edit("incoming", item["id"], at=now() - 4000)
        tx.edit("runs", job["run"]["id"], lease_until=now() - 1)
    stale = row()
    assert not stale["running"] and stale["execution_state"] == "expired"
    assert stale["source"]["coverage"] == "stale" and stale["source"]["state"] == "started"
    assert not stale["mismatch"]


def test_capacity_does_not_invent_allowance_or_count_unused_access(client):
    c = client
    a, k = external(c)

    def slots():
        return next(row for row in get(c, "/desk/capacity") if row["id"] == a)

    assert slots()["available"] == 0 and slots()["quota"] is None
    get(c, "/tasks", k)
    assert slots()["available"] == 1
    path = "/agents/" + a + "/quota"
    sample = dict(
        observed_at=now() - 10,
        expires_at=now() + 800,
        unit="tokens",
        remaining=0,
        reference="Provider export",
    )
    post(c, path, {**sample, "observed_at": now() - 300, "expires_at": now() - 200})
    assert slots()["quota"]["expired"]
    post(c, path, sample)
    assert slots()["quota"]["remaining"] == 0 and not slots()["quota"]["expired"]
    assert c.post(c.p + path, json=dict(sample, remaining=None)).status_code == 422
    assert c.post(c.p + path, json=dict(sample, observed_at=now() + 1_000)).status_code == 422
    post(c, "/tasks", task(a))
    assert slots()["queued"] == 1
    post(c, "/claim", token=k)
    assert slots()["active"] == 1 and slots()["available"] == 0
    assert slots()["usage"]["cost_usd"] is None


def test_same_explicit_goal_must_be_reviewed_but_same_title_is_not_a_merge(client):
    c = client
    a, _ = external(c)
    hidden, _ = external(c, "Other", boundary="organization")
    body = task(a, goal="Check the receipt", scope="Sample")
    t = post(c, "/tasks", body)
    another = dict(body, goal="  CHECK THE   RECEIPT  ", scope="Another example")
    assert c.post(c.p + "/tasks", json=another).status_code == 409
    assert post(c, "/desk/matches", {"goal": another["goal"]})[0]["id"] == t["id"]
    assert post(c, "/desk/matches", {"goal": another["goal"], "boundary": "organization"}) == []
    u = post(c, "/tasks", dict(another, agent_id=hidden))
    assert u["id"] != t["id"]
    newer = post(c, "/tasks", dict(another, distinct_tasks=[t["id"]], overlap_note="Different object"))
    assert newer["id"] != t["id"]
    assert len(get(c, "/tasks")) == 3


def test_same_title_different_goals_need_an_explicit_comparison_for_planned_work(client):
    c = client
    a, _ = external(c)
    t = post(c, "/tasks", task(a, goal="Review the contract"))
    body = task(a, goal="Check the receipts")
    assert c.post(c.p + "/tasks", json=body).status_code == 409
    assert post(c, "/desk/matches", dict(goal=body["goal"], title=body["title"]))[0]["id"] == t["id"]
    assert (
        post(c, "/tasks", dict(body, distinct_tasks=[t["id"]], overlap_note="Different objects"))["id"]
        != t["id"]
    )
    # A client that never opted into goals can still submit a title-only task.
    assert post(c, "/tasks", task(a))["id"] != t["id"]


def test_owner_can_only_link_valid_read_and_cannot_replace_original_issue(client, monkeypatch):
    from test_reply_checks import execute

    from adc.adapters.collaboration import Linear

    c = client
    _, a = connector(c, monkeypatch)
    cid = get(c, "/connections")[0]["id"]
    t = post(c, "/tasks", task(a))
    other, _ = external(c, "Other", boundary="organization")
    u = post(c, "/tasks", task(other))
    path = "/tasks/" + t["id"] + "/source"

    async def query(self, document, variables):
        key = variables["id"]
        return {
            "id": "different" if key == "bad" else key,
            "state": {"type": "started"},
            "url": "https://linear.app@other.example.org/secret",
        }

    monkeypatch.setattr(Linear, "gql", query)
    broken = execute(c, cid, "issue.read", {"issue": "bad"}, expected="failed")
    put(c, path, dict(action_id=broken["id"]), 403)
    action = execute(c, cid, "issue.read", {"issue": "first"})
    put(c, "/tasks/" + u["id"] + "/source", dict(action_id=action["id"]), 403)
    src = put(c, path, dict(action_id=action["id"]))
    assert src["state"] == "started" and src["url"] is None and src["coverage"] == "recent"
    assert put(c, path, dict(action_id=action["id"])) == src
    assert len([e for e in get(c, "/events") if e["type"] == "task.source_linked"]) == 1
    second = execute(c, cid, "issue.read", {"issue": "second"})
    put(c, path, dict(action_id=second["id"]), 409)
    with c.store.tx() as tx:
        tx.edit("connections", cid, status="revoked")
    assert get(c, "/desk?task_id=" + t["id"])["items"][0]["source"]["coverage"] == "unavailable"
