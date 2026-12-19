"""Durable pull leases. An old executor can never finish a newer attempt."""

from . import continuations
from .adapters import interrupt_actions
from .db import Tx
from .events import emit, prune_mcp_events, record_once, request_payload
from .identity import Actor
from .models import Progress
from .orchestrator import ACTIVE, transition
from .security import json_text, now, redact, require, uid


def offer(tx, actor, run):
    task = tx.get("tasks", actor.project, run["task_id"])
    agent = tx.get("agents", actor.project, task["agent_id"])
    session = tx.get("sessions", actor.project, task["session_id"])
    deps = tx.all(
        "SELECT t.id,t.title,t.result,t.evidence,t.revision FROM dependencies d JOIN tasks t ON d.depends_on=t.id "
        "WHERE d.task_id=?",
        task["id"],
    )
    return {"run": run, "task": task, "adapter": agent["adapter"], "session": session, "inputs": deps}


def active_runs(tx, actor):
    actor.need("execute")
    return [
        offer(tx, actor, r)
        for r in tx.all(
            "SELECT * FROM runs WHERE project_id=? AND actor=? "
            "AND ended_at IS NULL AND deadline>? AND lease_until>?",
            actor.project,
            actor.id,
            now(),
            now(),
        )
    ]


def claim(tx: Tx, actor: Actor, lease: int):
    actor.need("execute")
    args = [actor.project]
    if actor.kind == "worker":
        worker = tx.get("workers", actor.project, actor.id)
        require(worker["enabled"], "Worker disabled", 403)
        require(worker["heartbeat"] and worker["heartbeat"] >= now() - lease, "Heartbeat required")
        count = tx.one("SELECT COUNT(*) AS n FROM runs WHERE actor=? AND ended_at IS NULL", actor.id)[
            "n"
        ]
        if count >= worker["capacity"]:
            return None
        condition = (
            "t.worker_id=? AND a.adapter IN (SELECT value FROM json_each(?)) "
            "AND (a.adapter<>'local-model' OR t.model=?)"
        )
        args.extend([actor.id, worker["adapters"], worker["resources"].get("local_model")])
    else:
        require(actor.kind == "agent", "Only an execution identity can claim tasks", 403)
        condition = "t.agent_id=? AND a.adapter='external' AND t.worker_id IS NULL"
        args.append(actor.id)
        if tx.one("SELECT 1 FROM runs WHERE actor=? AND ended_at IS NULL", actor.id):
            return None
    from .followup import HOLD
    from .threads import WAIT

    task = tx.one(
        "SELECT t.* FROM tasks t JOIN agents a ON a.id=t.agent_id WHERE t.project_id=? "
        "AND t.status='queued' AND t.ownership='local' AND a.enabled=1 AND "
        f"NOT EXISTS(SELECT 1 FROM followups WHERE task_id=t.id AND {HOLD}) AND "
        f"NOT {WAIT} AND "
        "(a.connection_id IS NULL OR EXISTS (SELECT 1 FROM connections c WHERE c.id=a.connection_id "
        "AND c.status='connected')) AND "
        "EXISTS (SELECT 1 FROM json_each(a.permissions) WHERE value='execute') AND "
        + condition
        + " ORDER BY t.priority DESC,t.created_at,t.rowid LIMIT 1",
        *args,
    )
    if not task:
        return None
    if task["pilot_id"]:
        from .pilots import can_run

        if not can_run(tx, task):
            return None
    attempt = tx.one("SELECT COUNT(*)+1 AS n FROM runs WHERE task_id=?", task["id"])["n"]
    run = tx.add(
        "runs",
        id=uid("run"),
        project_id=actor.project,
        task_id=task["id"],
        session_id=task["session_id"],
        actor=actor.id,
        status="dispatched",
        attempt=attempt,
        dispatched_at=now(),
        deadline=now() + task["timeout"],
        lease_until=now() + lease,
    )
    transition(tx, task, actor.id, "dispatched", current_run=run["id"], reason=None)
    return offer(tx, actor, run)


def live_run(tx, actor, key):
    run = tx.get("runs", actor.project, key)
    require(run["actor"] == actor.id, "This run is leased to a different identity", 403)
    task = tx.get("tasks", actor.project, run["task_id"])
    require(
        task["ownership"] == "local" and key == task["current_run"] and run["status"] in ACTIVE,
        "This run no longer owns the task",
    )
    require(run["lease_until"] > now() and run["deadline"] > now(), "Execution lease expired")
    return run, task


def pulse(tx, actor, running, lease):
    stop = []
    for key in set(running):
        run = tx.one(
            "SELECT * FROM runs WHERE project_id=? AND id=? AND actor=?", actor.project, key, actor.id
        )
        if (
            not run
            or run["status"] not in ACTIVE
            or run["deadline"] <= now()
            or run["lease_until"] <= now()
        ):
            stop.append(key)
        elif run["status"] == "cancelling":
            stop.append(key)
        elif run["status"] in ("running", "accepted"):
            tx.edit("runs", key, lease_until=now() + lease)
    return {"stop": stop, "time": now(), "lease_seconds": lease}


def bind_session(tx, task, body):
    session = tx.get("sessions", task["project_id"], task["session_id"])
    changes = {}
    if body.external_session:
        require(
            not session["external_id"] or session["external_id"] == body.external_session,
            "External session cannot change during continuation",
        )
        require(redact(body.external_session) == body.external_session, "Invalid session reference", 422)
        changes["external_id"] = body.external_session
    if body.link:
        require(redact(body.link) == body.link, "Do not submit a signed link", 422)
        changes["link"] = body.link
    if body.checkpoint is not None:
        require(len(json_text(body.checkpoint)) <= 65536, "Checkpoint too large", 413)
        changes["checkpoint"] = redact(body.checkpoint)
    if changes:
        tx.edit("sessions", session["id"], **changes, updated_at=now())


def report(tx: Tx, actor: Actor, run_id: str, body: Progress, lease: int):
    actor.need("execute")
    return record_once(
        tx,
        actor,
        "run." + body.event_id,
        run_id,
        request_payload(body),
        lambda: _report(tx, actor, run_id, body, lease),
    )


def _report(tx, actor, key, body, lease):
    run, task = live_run(tx, actor, key)
    kind = body.kind
    if task["pilot_id"] and kind in ("accept", "start"):
        from .pilots import can_run

        require(can_run(tx, task), "Verify pilot ownership and review access before starting", 423)
    before = run["status"]
    if kind == "heartbeat":
        return pulse(tx, actor, [key], lease)
    if kind == "log":
        require(before in {"accepted", "running", "cancelling"} and body.message, "Not ready to log")
        require(len(body.message) <= 8192, "Log line too long", 413)
        tx.add(
            "logs",
            project_id=actor.project,
            run_id=key,
            at=now(),
            level=body.level,
            message=redact(body.message),
        )
        return {"id": key, "status": before}
    if kind == "checkpoint":
        require(
            before == "running" and (body.checkpoint is not None or body.external_session or body.link),
            "A running task and checkpoint or session reference are required",
        )
        bind_session(tx, task, body)
        emit(
            tx,
            actor.project,
            actor.id,
            "session.checkpoint",
            task=task,
            run_id=key,
            evidence=body.evidence,
        )
        return {"id": key, "status": before}
    allowed = {
        "accept": ({"dispatched"}, "accepted"),
        "start": ({"accepted"}, "running"),
        "complete": ({"running"}, "succeeded"),
        "fail": ({"accepted", "running", "cancelling"}, "failed"),
        "cancel": ({"cancelling"}, "cancelled"),
    }
    states, after = allowed[kind]
    require(before in states, f"Cannot {kind} a {before} run")
    changes = {"status": after, "lease_until": now() + lease}
    task_changes = {}
    if kind == "accept":
        changes["accepted_at"] = now()
    elif kind == "start":
        changes["started_at"] = now()
        bind_session(tx, task, body)
    else:
        bind_session(tx, task, body)
        if kind == "complete":
            require(body.message and body.message.strip(), "Completion requires a result", 422)
            task_changes["result"] = {
                "text": redact(body.message),
                "agent_id": task["agent_id"],
                "reported_by": actor.id,
                "run_id": key,
                "at": now(),
            }
        else:
            changes["reason"] = task_changes["reason"] = redact(body.message or after)
        changes["ended_at"] = now()
        changes["usage"] = body.usage.model_dump(exclude_none=True) if body.usage else None
        changes["evidence"] = task_changes["evidence"] = redact(body.evidence)
    tx.edit("runs", key, **changes)
    if after == "succeeded" and task["review_level"] != "none":
        from .reviews import submit

        revision = submit(tx, actor, task, task_changes, body.artifact)
        return {"id": key, "status": after, "task_status": "awaiting_review", "revision": revision}
    transition(tx, task, actor.id, after, **task_changes)
    if after == "succeeded" and task["source_json"] and task["writeback"]:
        from .integrations import queue_writeback

        queue_writeback(tx, actor, tx.get("tasks", actor.project, task["id"]))
    return {"id": key, "status": after}


def reconcile(tx: Tx):
    """Only unaccepted offers are safe to requeue automatically."""
    for run in tx.all(
        "SELECT * FROM runs WHERE ended_at IS NULL AND (deadline<=? OR lease_until<=?) LIMIT 200",
        now(),
        now(),
    ):
        task = tx.get("tasks", run["project_id"], run["task_id"])
        if task["current_run"] != run["id"] or task["ownership"] != "local":
            continue
        reason = "Executor stopped renewing its lease. Verify side effects."
        state = "interrupted"
        if run["deadline"] <= now():
            state = "timed_out"
            reason = "Execution deadline reached. Verify the executor stopped."
        elif run["status"] == "dispatched" and run["attempt"] < 4:
            state = "queued"
            reason = "Dispatch was not acknowledged. Offer expired."
        elif run["status"] == "cancelling":
            reason = "Cancellation was not confirmed. Check the executor."
        tx.edit(
            "runs",
            run["id"],
            status="expired" if state == "queued" else state,
            reason=reason,
            ended_at=now(),
        )
        transition(
            tx,
            task,
            "system",
            state,
            reason=reason,
            current_run=None if state == "queued" else run["id"],
        )
    tx.sql("DELETE FROM oauth_states WHERE expires_at<=?", now())
    tx.sql("DELETE FROM mcp_continuations WHERE at<=?", now() - continuations.RETENTION)
    prune_mcp_events(tx)
    for sub in tx.all("SELECT * FROM subscriptions WHERE expires_at<=? AND status='active'", now()):
        tx.edit("subscriptions", sub["id"], status="expired")
        emit(
            tx,
            sub["project_id"],
            "system",
            "subscription.expired",
            recipients=[sub["agent_id"]],
            subscription_id=sub["id"],
        )
    interrupt_actions(tx)
