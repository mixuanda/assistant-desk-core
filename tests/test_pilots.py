"""A synthetic source holds new work until an independently checked, acknowledged return."""

import json
from argparse import Namespace
from concurrent.futures import ThreadPoolExecutor

import pytest
from conftest import post
from fastapi import HTTPException
from test_delivery_reviews import complete, get, identity, rpc, vote
from test_enterprise import team

from adc import cli, enterprise, pilots, transfer
from adc.security import digest, json_text, now

WORK = {"title": "Read sample", "prompt": "Count these three words."}


@pytest.fixture
def sandbox(client, monkeypatch):
    c = client
    monkeypatch.setenv("ADC_HOME", str(c.store.settings.home))
    with c.store.tx() as tx:
        result = enterprise.sandbox(tx, transfer.host_owner(tx, c.pid), "Organization rehearsal")
    c.pid = result["project_id"]
    c.p = "/api/v1/projects/" + c.pid
    ids, members = team(c)
    offer = pilots.Offer(
        version=1,
        project_id=c.pid,
        source="synthetic",
        source_ref=digest("item"),
        generation=digest("generation"),
        boundary="organization",
        selection=ids,
        criteria="Check the word count",
        content_hash=digest(json_text(WORK)),
        expires_at=now() + 200,
    )
    return c, offer, {k: v[1] for k, v in members.items()}


def command(c, mode, **kwargs):
    return cli.run(Namespace(cmd="pilot", mode=mode, project=c.pid, **kwargs))


def reserve(c, offer, **kw):
    with c.store.tx() as tx:
        return pilots.reserve(
            tx, transfer.host_owner(tx, c.pid), offer.model_copy(update=kw), source_stopped=True
        )


def release(c, pid, confirmed_stopped=False):
    return command(c, "release", id=pid, evidence="test audit", confirmed_stopped=confirmed_stopped)


def private(data, path):
    path.write_text(json_text(data))
    path.chmod(0o600)
    return path


def test_new_work_round_trip_readback_reviews_and_continuations(sandbox, tmp_path):
    c, offer, keys = sandbox
    path = private(offer.model_dump(), tmp_path / "offer.json")
    hold = command(c, "reserve", file=path, source_stopped=True)
    assert hold == reserve(c, offer)
    pid = hold["id"]
    endpoint = f"/enterprise/pilots/{pid}/start"
    worker = keys["executor"]
    auth = keys["requester"]
    assert c.post(c.p + endpoint, json=WORK).status_code == 403
    _, impostor = identity(c, "duet", "coordinator", boundary="organization")
    assert (
        c.post(c.p + endpoint, json=WORK, headers={"Authorization": "Bearer " + impostor}).status_code
        == 403
    )
    assert (
        c.post(
            c.p + endpoint,
            json=WORK | {"prompt": "changed"},
            headers={"Authorization": "Bearer " + auth},
        ).status_code
        == 409
    )
    agent = offer.selection.executor_id
    with ThreadPoolExecutor(4) as pool:
        attempts = list(pool.map(lambda _: post(c, endpoint, WORK, auth), range(4)))
    created = attempts[0]
    assert {v["id"] for v in attempts} == {created["id"]}
    assert created["pilot_id"] == pid and created["status"] == "awaiting_approval"
    assert not post(c, "/claim", token=worker)["job"]
    assert not get(c, "/approvals", keys["first"])
    gate = get(c, "/approvals")[0]
    assert gate["kind"] == "founder"
    vote(c, gate)
    delivered = complete(c, worker, created)
    for index, name in enumerate(("first", "second", "lead")):
        key = keys[name]
        gate = get(c, "/approvals", key)[0]
        assert gate["revision"] == delivered["revision"] and len(gate["reviews"]) == index
        vote(c, gate, key)
    result = rpc(c, auth, "get_task", task_id=created["id"])
    assert result["status"] == "succeeded"
    event = next(
        e["id"] for e in get(c, "/events?task_id=" + created["id"]) if e["type"] == "task.succeeded"
    )
    assert rpc(c, auth, "ack_event", event_id=event)["received"] == event
    report = get(c, "/enterprise")
    assert report["observed"] == {"completed": 1, "reviewed": 1, "acknowledged": 1}
    assert report["pilots"][0]["turns"] == 1 and report["pilots_only"]
    assert post(c, endpoint, WORK, auth)["id"] == created["id"]
    turn = dict(
        title="Clarify", prompt="Confirm the count", session_id=created["session_id"], agent_id=agent
    )
    for h in ({}, {"Authorization": "Bearer " + impostor}, {"Authorization": "Bearer " + worker}):
        assert c.post(c.p + "/tasks", json=turn, headers=h).status_code == 403
    follow = rpc(c, auth, "continue_session", request_id="second", **turn)
    assert rpc(c, auth, "continue_session", request_id="second", **turn) == follow
    assert follow["status"] == "awaiting_approval"
    assert get(c, "/approvals")[0]["kind"] == "founder"
    assert get(c, "/tasks/" + follow["id"])["review_level"] == "large"
    record = release(c, pid)
    assert record["status"] == "released" and record == release(c, pid)
    assert not post(c, "/claim", token=worker)["job"]
    assert (
        c.post(c.p + endpoint, json=WORK, headers={"Authorization": "Bearer " + auth}).status_code == 409
    )
    assert (
        c.post(c.p + "/tasks", json=turn, headers={"Authorization": "Bearer " + auth}).status_code == 403
    )
    delta = tmp_path / "delta.json"
    command(c, "export", id=pid, output=delta)
    with pytest.raises(FileExistsError):
        command(c, "export", id=pid, output=delta)
    assert not delta.stat().st_mode & 0o077
    back = json.loads(delta.read_text())
    assert back["return_hash"] == digest(json_text(back["delta"])) == record["return_hash"]
    a, b = back["delta"]["turns"]
    assert a["task"]["ownership"] == b["task"]["ownership"] == "released"
    assert len(a["runs"]) == 1 and not b["runs"]
    assert len(a["approvals"]) == 4 and b["approvals"][0]["status"] == "withdrawn"
    assert a["receipts"][0]["event_id"] == event
    assert a["session"]["id"] == b["session"]["id"]
    assert auth not in delta.read_text()
    receipt = {
        k: back["delta"][k]
        for k in ["version", "project_id", "generation", "source_ref", "source", "pilot_id"]
    }
    receipt.update(status="received", return_hash=back["return_hash"])
    rc = tmp_path / "receipt.json"
    with pytest.raises(HTTPException, match="Mismatched"):
        command(c, "confirm", file=private(receipt | {"return_hash": digest("bad")}, rc))
    confirmed = command(c, "confirm", file=private(receipt, rc))
    assert confirmed["status"] == "returned" and confirmed == command(c, "confirm", file=rc)
    assert reserve(c, offer) == confirmed
    with pytest.raises(HTTPException, match="already"):
        reserve(c, offer, generation=digest("new"))
    command(c, "export", id=pid, output=tmp_path / "again")
    assert (tmp_path / "again").read_bytes() == delta.read_bytes()


def test_handoff_denies_expired_unbound_and_ordinary_jobs(sandbox):
    c, offer, keys = sandbox
    with c.store.tx() as tx:
        with pytest.raises(HTTPException):
            pilots.reserve(tx, transfer.host_owner(tx, c.pid), offer, source_stopped=False)
    for changes in (
        {"expires_at": now() - 1},
        {"expires_at": now() + 86401},
        {"project_id": "foreign"},
        {"selection": offer.selection.model_copy(update={"acceptance": "small"})},
    ):
        with pytest.raises(HTTPException):
            reserve(c, offer, **changes)
    assert (
        c.post(c.p + "/tasks", json=WORK | {"agent_id": offer.selection.executor_id}).status_code == 403
    )
    row = reserve(c, offer)
    with pytest.raises(HTTPException):
        reserve(c, offer, source_ref=digest("different"))
    with c.store.tx() as tx:
        tx.edit("pilots", row["id"], expires_at=1)
    path = c.p + "/enterprise/pilots/" + row["id"] + "/start"
    assert (
        c.post(path, json=WORK, headers={"Authorization": "Bearer " + keys["requester"]}).status_code
        == 409
    )
    assert release(c, row["id"])["status"] == "released"
    with c.store.tx() as tx:
        assert not tx.one("SELECT 1 FROM tasks")
        assert not tx.one("SELECT 1 FROM runs")


def test_revoked_reviewer_holds_dispatch_and_running_work_cannot_return(sandbox):
    c, offer, keys = sandbox
    pid = reserve(c, offer)["id"]
    post(c, f"/enterprise/pilots/{pid}/start", WORK, keys["requester"])
    vote(c, get(c, "/approvals")[0])
    with c.store.tx() as tx:
        tx.sql("UPDATE credentials SET revoked_at=1 WHERE hash=?", digest(keys["second"]))
    assert not post(c, "/claim", token=keys["executor"])["job"]
    _, other = identity(c, "gemini", "reviewer", boundary="organization")
    rpc(c, other, "whoami")
    job = post(c, "/claim", token=keys["executor"])["job"]
    assert job["task"]["pilot_id"] == pid
    with pytest.raises(HTTPException, match="Stop"):
        release(c, pid, True)
    with c.store.tx() as tx:
        tx.edit("runs", job["run"]["id"], ended_at=now(), status="interrupted")
        tx.edit("tasks", job["task"]["id"], status="interrupted")
    with pytest.raises(HTTPException, match="Confirm"):
        release(c, pid)
    assert release(c, pid, True)["status"] == "released"


def test_private_handoff_requires_exact_fields_and_private_files(sandbox, tmp_path):
    c, offer, _ = sandbox
    data = offer.model_dump_json().encode()
    for raw in [
        data.replace(b'"version":1', b'"version":true'),
        b"[]",
        b"{" * 65537,
        b"[" + b"[" * 3000,
        b'{"version":1,"version":1}',
        b"\xff",
    ]:
        with pytest.raises(ValueError):
            pilots.parse(raw, pilots.Offer)
    path = private(offer.model_dump(), tmp_path / "sample")
    path.chmod(0o644)
    with pytest.raises(HTTPException, match="0600"):
        command(c, "reserve", file=path, source_stopped=True)
    path.chmod(0o600)
    alias = tmp_path / "alias"
    alias.symlink_to(path)
    with pytest.raises(HTTPException, match="regular file"):
        command(c, "reserve", file=alias, source_stopped=True)


def test_sandbox_rejects_unrelated_boundaries_and_write_routes(sandbox):
    from test_google_workspace import config

    c, _, _ = sandbox
    assert (
        c.post(
            c.p + "/agents",
            json={"name": "Personal", "account": "outside", "provider": "text", "adapter": "text"},
        ).status_code
        == 403
    )
    assert c.post(c.p + "/connections", json=config(["gmail.send"])).status_code == 403
    assert c.post(c.p + "/connections", json=config(["drive.list"])).status_code == 201
    assert c.put(c.p + "/policy", json={"automation": True}).status_code == 403
    assert c.put(c.p + "/policy", json={"approve_all": False}).status_code == 403
    assert c.put(c.p + "/policy", json={"approve_all": True}).is_success


def test_restored_backup_cannot_resume_source_authority_by_activation(sandbox, tmp_path):
    from adc import maintenance
    from adc.config import Settings
    from adc.db import Store

    c, offer, keys = sandbox
    pid = reserve(c, offer)["id"]
    created = post(c, f"/enterprise/pilots/{pid}/start", WORK, keys["requester"])
    snap = maintenance.snapshot(c.store)
    assert release(c, pid)["status"] == "released"
    target = tmp_path / "restored"
    source = c.store.settings.home
    maintenance.restore(
        source / "backups" / snap["file"], source / "master.key", target, sha256=snap["sha256"]
    )
    restored = Store(Settings(target, run_background=False))
    maintenance.activate(restored, "New host")
    with restored.tx() as tx:
        actor = transfer.host_owner(tx, c.pid)
        task = tx.get("tasks", c.pid, created["id"])
        assert not pilots.can_run(tx, task)
        with pytest.raises(HTTPException, match="Reconcile"):
            pilots.release(tx, actor, pid, "not ready")
        for fresh in (offer.model_copy(update={"generation": digest("later")}), offer):
            with pytest.raises(HTTPException):
                pilots.reconcile(
                    tx, actor, fresh, "wrong generation or not stopped", source_stopped=fresh != offer
                )
        assert tx.get("pilots", c.pid, pid)["paused_at"]
        assert not pilots.reconcile(
            tx, actor, offer, "Host and source paused for synthetic exercise", source_stopped=True
        )["paused_at"]
        assert not pilots.can_run(tx, task)
        assert (
            tx.one("SELECT kind FROM approvals WHERE status='pending' AND task_id=?", task["id"])["kind"]
            == "founder"
        )


def test_review_access_rechecked_just_before_start(sandbox):
    c, offer, keys = sandbox
    pid = reserve(c, offer)["id"]
    post(c, f"/enterprise/pilots/{pid}/start", WORK, keys["requester"])
    vote(c, get(c, "/approvals")[0])
    job = post(c, "/claim", token=keys["executor"])["job"]
    path = "/runs/" + job["run"]["id"] + "/events"
    post(c, path, {"kind": "accept", "event_id": "accepted"}, keys["executor"])
    with c.store.tx() as tx:
        tx.sql("UPDATE credentials SET revoked_at=1 WHERE hash=?", digest(keys["first"]))
    assert (
        c.post(
            c.p + path,
            headers={"Authorization": "Bearer " + keys["executor"]},
            json={"event_id": "start", "kind": "start"},
        ).status_code
        == 423
    )
    with c.store.tx() as tx:
        assert not tx.get("runs", c.pid, job["run"]["id"])["started_at"]


def test_init_can_start_in_an_isolated_project(tmp_path, monkeypatch):
    monkeypatch.setenv("ADC_HOME", str(tmp_path / "home"))
    password = tmp_path / "private"
    password.write_text("temporary operator passphrase")
    password.chmod(0o600)
    project = cli.run(
        Namespace(
            cmd="init", name="Owner", project="Private pilot", password_file=password, pilot_only=True
        )
    )["project_id"]
    report = cli.run(Namespace(cmd="enterprise", project=project, mode="report"))
    assert (
        report["pilots_only"]
        and len(report["team"]) == 6
        and not any(a["enabled"] for a in report["team"])
    )


def mcp(c, key, method, **params):
    return c.post(
        "/mcp",
        headers={"Authorization": "Bearer " + key},
        json={
            "jsonrpc": "2.0",
            "id": 1,
            "method": method,
            "params": params,
        },
    )


def test_assigned_mcp_handoff_and_private_receipt(sandbox, tmp_path):
    c, offer, keys = sandbox
    key = keys["requester"]

    def names(token):
        return {v["name"] for v in mcp(c, token, "tools/list").json()["result"]["tools"]}

    assert {"start_pilot", "list_assigned_pilots", "continue_session"} <= names(key)
    assert not {"submit_task", "submit_workflow", "launch_plan"} & names(key)
    assert not {"start_pilot", "list_assigned_pilots"} & names(keys["executor"])
    assert not {"start_pilot", "list_assigned_pilots"} & names(keys["lead"])
    assert rpc(c, key, "whoami")["pilots_only"] is True
    assert rpc(c, key, "list_assigned_pilots")["items"] == []
    held = reserve(c, offer)
    pid = held["id"]
    notice = next(i for i in rpc(c, key, "list_inbox") if i["type"] == "pilot.reserved")
    assert notice["data"] == {"pilot_id": pid, "expires_at": offer.expires_at}
    assert rpc(c, key, "ack_event", event_id=notice["id"])["received"] == notice["id"]
    first = rpc(c, key, "list_assigned_pilots")
    assert len(first["items"]) == 1 and first["items"][0]["pilot_id"] == pid
    for confidential in (
        offer.source_ref,
        offer.generation,
        offer.content_hash,
        offer.criteria,
        WORK["prompt"],
    ):
        assert confidential not in json_text(first)
    _, other = identity(c, "duet", "coordinator", boundary="organization")
    assert not rpc(c, other, "list_assigned_pilots")["items"]
    assert not any(e["type"] == "pilot.reserved" for e in rpc(c, other, "list_inbox"))
    for token, work in [(other, WORK), (key, {**WORK, "prompt": "Different"})]:
        result = mcp(
            c, token, "tools/call", name="start_pilot", arguments={"pilot_id": pid, **work}
        ).json()
        assert result["result"]["isError"]
    assert not get(c, "/tasks")
    task = rpc(c, key, "start_pilot", pilot_id=pid, **WORK)
    assert task["status"] == "awaiting_approval" and task["current_run"] is None
    assert post(c, f"/enterprise/pilots/{pid}/start", WORK, key)["id"] == task["id"]
    assert rpc(c, key, "start_pilot", pilot_id=pid, **WORK)["id"] == task["id"]
    assert rpc(c, key, "list_assigned_pilots")["items"][0]["initial_task_id"] == task["id"]
    assert len(get(c, "/tasks")) == 1 and len(get(c, "/approvals")) == 1
    release(c, pid)
    assert not rpc(c, key, "list_assigned_pilots")["items"]
    assert not any(e["task_id"] == task["id"] for e in rpc(c, key, "list_inbox"))
    assert rpc(c, key, "ack_event", event_id=notice["id"])["received"] == notice["id"]
    path = tmp_path / "return.json"
    command(c, "export", id=pid, output=path)
    assert json.loads(path.read_bytes())["delta"]["reservation_notice"]["received_at"]


def test_private_handoff_pagination_and_expired_notices(sandbox):
    c, offer, keys = sandbox
    key = keys["requester"]
    ids = [
        reserve(c, offer, source_ref=digest(f"item{i}"), generation=digest(f"g{i}"))["id"]
        for i in range(3)
    ]
    latest = rpc(c, key, "list_assigned_pilots", limit=2)
    assert [r["pilot_id"] for r in latest["items"]] == ids[::-1][:2]
    older = rpc(c, key, "list_assigned_pilots", before=latest["before"])
    assert [r["pilot_id"] for r in older["items"]] == ids[:1] and older["before"] is None
    notice = next(r for r in rpc(c, key, "list_inbox") if r["type"] == "pilot.reserved")
    with c.store.tx() as tx:
        tx.sql("UPDATE pilots SET expires_at=1")
        assert not tx.one("SELECT 1 FROM deliveries")
    assert rpc(c, key, "list_assigned_pilots")["items"] == []
    assert not any(r["type"] == "pilot.reserved" for r in rpc(c, key, "list_inbox"))
    assert mcp(c, key, "tools/call", name="ack_event", arguments={"event_id": notice["id"]}).json()[
        "result"
    ]["isError"]
    for pid in ids:
        release(c, pid)
    assert not rpc(c, key, "list_assigned_pilots")["items"]


def test_handoff_tools_stay_on_control_loopback(sandbox):
    from dataclasses import replace

    from adc.gemini import policy
    from adc.protocols import mcp as server

    c, offer, keys = sandbox
    with c.store.tx() as tx:
        actor = server.mcp_actor(tx, keys["requester"], False)
        assert not server.HANDOFF_TOOLS.intersection(server.available(tx, actor, True))
        assert not server.HANDOFF_TOOLS.intersection(
            server.available(tx, replace(actor, gateway_executor="test"), False)
        )
        tx.settings = replace(tx.settings, mcp_origin="https://mcp.example.org")
        with pytest.raises(HTTPException, match="private loopback"):
            server.mcp_actor(tx, keys["requester"], False)
        assert server.mcp_actor(tx, keys["requester"], True).id == actor.id
        with pytest.raises(HTTPException, match="gateway access"):
            policy.bind(
                tx,
                transfer.host_owner(tx, c.pid),
                actor.id,
                offer.selection.executor_id,
                actor.credential,
            )
