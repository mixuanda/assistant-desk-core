"""Opt-in, three-part replies. No client-supplied destinations or identities."""

from fastapi import HTTPException

from . import replies
from .adapters import ADAPTERS, AdapterError
from .events import emit
from .orchestrator import read_task
from .security import now, redact, require

PHASES = ("understanding", "plan", "delivery")
REPLACEABLE = {"rejected", "cancelled", "not_applied", "failed"}
PRE_START = {"queued", "blocked", "awaiting_approval"}
WAIT = """EXISTS(SELECT 1 FROM coordination o JOIN connections cc ON cc.id=o.connection_id
  WHERE o.task_id=t.id AND (o.ready=0 OR o.stopped=1 OR cc.status<>'connected'
  OR cc.identity IS NOT o.identity OR cc.boundary<>o.boundary))"""


def current(tx, task_id, phase):
    return tx.one(
        "SELECT id,phase,operation,status,updated_at FROM actions WHERE update_task_id=? "
        "AND phase=? ORDER BY rowid DESC LIMIT 1",
        task_id,
        phase,
    )


def inspected(tx, task_id, pid):
    steps = []
    for phase in PHASES:
        action = current(tx, task_id, phase)
        if action:
            check = (
                replies.latest(tx, pid, action=action["id"]) if action["status"] == "succeeded" else None
            )
            steps.append(
                dict(**action, checked_at=(check or {}).get("at"), check=(check or {}).get("state"))
            )
        else:
            steps.append(dict(phase=phase, status="not_requested"))
    return steps


def prior_match(steps, phase):
    return all(s.get("check") == "matched" for s in steps[: PHASES.index(phase)])


def context(tx, task):
    return tx.one(
        "SELECT * FROM coordination WHERE project_id=? AND task_id=?", task["project_id"], task["id"]
    )


def describe(tx, actor, task_id):
    task = read_task(tx, actor, task_id)
    actor.human()
    info = context(tx, task)
    steps = inspected(tx, task_id, actor.project)
    pending = None
    if (
        task["ownership"] == "local"
        and task["writeback"]
        and (task["source_json"] or {}).get("incoming")
        and not (info or {}).get("stopped")
    ):
        for record in steps:
            phase = record["phase"]
            if record["status"] in REPLACEABLE | {"not_requested"}:
                if phase == "delivery":
                    if task["status"] == "succeeded":
                        pending = phase
                elif task["status"] in PRE_START and not task["current_run"]:
                    pending = phase
                break
            if record.get("check") != "matched":
                break
    return dict(
        active=bool(info),
        stopped=bool(info and info["stopped"]),
        ready=bool(info and info["ready"]),
        next_phase=pending,
        steps=steps,
    )


def routing(conn, source, phase, text):
    provider = ADAPTERS[conn["provider"]](conn, {})
    if source.get("session") and conn["provider"] == "linear" and phase != "delivery":
        op, params = "session.progress", {"session": source["session"], "text": text}
    else:
        op, params = provider.writeback(source, text)
    require(
        params.get("text") == text,
        "Message exceeds the provider limit. Supply a smaller deliverable.",
        422,
    )
    provider.check_operation(op, params)
    read = provider.reply_permission(op, params)
    require(
        read and read in conn["config"].get("operations", []),
        "Grant the original reply readback first",
        403,
    )
    return op, params


def content(task, body):
    if body.phase == "understanding":
        return "Received. My understanding\n" + body.understanding
    if body.phase == "plan":
        return f"Responsibilities\n{body.responsibilities}\n\nDependencies\n{body.dependencies}\n\nNext step\n{body.next_step}"
    require(
        task["status"] == "succeeded"
        and task["result"]
        and task["current_run"] == body.run_id == task["result"]["run_id"]
        and task["revision"] == body.revision,
        "Select the current accepted delivery and its run",
    )
    review = "Delivery accepted" if task["revision"] else "No delivery gate requested"
    return f"Result\n{task['result']['text']}\n\n{review}\n{body.review}\n\nRemaining questions\n{body.remaining}"


def same_identity(conn, info):
    return (
        conn["status"] == "connected"
        and conn["identity"] == info["identity"]
        and conn["id"] == info["connection_id"]
        and conn["boundary"] == info["boundary"]
        and not info["stopped"]
    )


def queue(tx, actor, task_id, body):
    from .integrations import queue_action, withdraw_first_activity

    actor.need("manage")
    require(actor.interactive, "Use an interactive owner session", 403)
    task = read_task(tx, actor, task_id)
    view = describe(tx, actor, task_id)
    require(view["next_phase"] == body.phase, "Check the previous reply, task state and exact phase")
    source = task["source_json"]
    conn = tx.get("connections", actor.project, source["connection_id"])
    require(
        conn["provider"] in {"linear", "slack", "github"}
        and conn["status"] == "connected"
        and conn["identity"],
        "Select a verified original thread",
    )
    require(
        tx.get("agents", actor.project, task["agent_id"])["boundary"] == conn["boundary"],
        "Wrong account boundary",
        403,
    )
    require(redact(body.model_dump()) == body.model_dump(), "Remove credentials from the reply", 422)
    text = content(task, body)
    op, params = routing(conn, source, body.phase, text)
    info = context(tx, task)
    if not info:
        require(
            body.phase == "understanding" and not task["current_run"],
            "Begin with the original request before dispatch",
        )
        info = tx.add(
            "coordination",
            project_id=actor.project,
            task_id=task_id,
            connection_id=conn["id"],
            identity=conn["identity"],
            boundary=conn["boundary"],
            ready=0,
            stopped=0,
            created_at=now(),
        )
    require(same_identity(conn, info), "Original identity changed. Reconcile the thread.", 403)
    first = None
    if body.phase == "understanding":
        item = tx.get("incoming", actor.project, source["incoming"])
        require(
            item["task_id"] == task_id and item["connection_id"] == conn["id"], "Source event mismatch"
        )
        if item["kind"] == "session.created" and conn["provider"] == "linear":
            first = (
                tx.get("actions", actor.project, item["first_action"]) if item["first_action"] else None
            )
            require(
                not first or first["status"] not in {"sending", "uncertain", "confirmed"},
                "Reconcile the first provider activity",
            )
            withdraw_first_activity(tx, task)
    action = queue_action(tx, actor, conn, op, params, task, phase=body.phase)
    if (
        body.phase == "understanding"
        and op == "session.progress"
        and item["kind"] == "session.created"
        and (not first or first["status"] != "succeeded")
    ):
        tx.edit("incoming", item["id"], first_action=action["id"])
    emit(
        tx,
        actor.project,
        actor.id,
        "thread.prepared",
        task=task,
        phase=body.phase,
        action_id=action["id"],
    )
    return {"id": action["id"], "phase": body.phase, "status": action["status"]}


def checked(tx, action):
    tid = action["update_task_id"]
    if not tid:
        return
    steps = inspected(tx, tid, action["project_id"])
    tx.sql(
        "UPDATE coordination SET ready=? WHERE task_id=? AND stopped=0",
        int(prior_match(steps, "delivery")),
        tid,
    )


def may_send(tx, conn, action):
    tid = action["update_task_id"]
    if not tid:
        return True
    task = tx.get("tasks", action["project_id"], tid)
    info = context(tx, task)
    phase = action["phase"]
    if (
        not info
        or not same_identity(conn, info)
        or task["ownership"] != "local"
        or not task["writeback"]
    ):
        return False
    if (
        task["status"] != "succeeded"
        if phase == "delivery"
        else task["status"] not in PRE_START or task["current_run"]
    ):
        return False
    if not prior_match(inspected(tx, tid, task["project_id"]), phase):
        return False
    try:
        expected = routing(conn, task["source_json"], phase, action["params"]["text"])
    except (KeyError, AdapterError, HTTPException):
        return False
    return expected == (action["operation"], action["params"])


def stop(tx, task):
    tx.sql("UPDATE coordination SET stopped=1,ready=0 WHERE task_id=?", task["id"])
    for row in tx.all(
        "SELECT id FROM actions WHERE update_task_id=? AND status IN ('queued','awaiting_approval')",
        task["id"],
    ):
        tx.sql(
            "UPDATE approvals SET status='withdrawn',decided_at=? WHERE action_id=? AND status='pending'",
            now(),
            row["id"],
        )
        tx.edit(
            "actions", row["id"], status="cancelled", updated_at=now(), error="Original request stopped."
        )
        emit(tx, task["project_id"], "system", "writeback.cancelled", task=task, action_id=row["id"])
