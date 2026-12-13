"""Evidence-led recovery, private owner items and explicit, non-executing decisions."""

from . import replies, reviews
from .events import emit
from .orchestrator import read_task
from .security import digest, json_text, now, redact, require, uid

OPEN_INTERNAL = "kind='internal' AND status NOT IN ('closed','withdrawn')"
HOLD = "kind='internal' AND status IN ('open','evidence')"
CLOSED = {"closed", "withdrawn"}


def completion(tx, task):
    """Only an original-recipient receipt or an exact original writeback check counts."""
    if task["status"] != "succeeded" or not task["current_run"]:
        return None
    pid, tid = task["project_id"], task["id"]
    if task.get("source_json") and task["source_json"].get("incoming"):
        if not task["writeback"]:
            return {"kind": "source", "state": "no_writeback", "received": False}
        reply = tx.one(
            "SELECT a.id,a.status FROM actions a WHERE a.project_id=? AND (a.task_id=? OR (a.update_task_id=? AND a.phase='delivery')) "
            "AND a.connection_id=? AND NOT EXISTS(SELECT 1 FROM incoming i WHERE i.first_action=a.id) "
            "ORDER BY a.rowid DESC LIMIT 1",
            pid,
            tid,
            tid,
            task["source_json"]["connection_id"],
        )
        checked = (
            replies.latest(tx, pid, action=reply["id"])
            if reply and reply["status"] == "succeeded"
            else None
        )
        return dict(
            kind="source",
            action_id=reply["id"] if reply else None,
            state=checked["state"]
            if checked
            else (
                ("unchecked" if reply["status"] == "succeeded" else reply["status"])
                if reply
                else "missing"
            ),
            received=bool(checked and checked["state"] == "matched"),
            at=checked.get("at") if checked else None,
        )
    row = tx.one(
        "SELECT e.id AS event_id,r.at FROM events e JOIN runs j ON j.id=? AND j.task_id=e.task_id "
        "AND j.status='succeeded' AND j.project_id=e.project_id "
        "LEFT JOIN receipts r ON r.event_id=e.id AND r.recipient=? WHERE e.project_id=? AND e.task_id=? "
        "AND e.type='task.succeeded' AND json_extract(e.data,'$.run_id')=j.id ORDER BY e.seq DESC LIMIT 1",
        task["current_run"],
        task["requester"],
        pid,
        tid,
    )
    return dict(
        kind="requester",
        event_id=row["event_id"] if row else None,
        state="acknowledged" if row and row["at"] else "pending" if row else "missing",
        received=bool(row and row["at"]),
        at=row["at"] if row else None,
    )


def observed(tx, task):
    run = tx.one(
        "SELECT id,status,attempt,started_at,ended_at,lease_until,deadline FROM runs "
        "WHERE project_id=? AND id=? AND task_id=?",
        task["project_id"],
        task["current_run"],
        task["id"],
    )
    if run:
        run["live"] = not run["ended_at"] and min(run.pop("lease_until"), run.pop("deadline")) > now()
    session = tx.get("sessions", task["project_id"], task["session_id"])
    current = not tx.one(
        "SELECT 1 FROM tasks WHERE session_id=? AND rowid>(SELECT rowid FROM tasks WHERE id=?)",
        session["id"],
        task["id"],
    )
    return dict(
        status=task["status"],
        run=run,
        session_id=session["id"],
        has_result=bool(task["result"]),
        revision=task["revision"],
        checkpoint=bool(session["checkpoint"] or session["external_id"]),
        current_session=current,
        receipt=completion(tx, task),
    )


def leader(tx, task, key):
    require(key, "Designate the responsible coordinator", 422)
    agent = tx.get("agents", task["project_id"], key)
    executor = tx.get("agents", task["project_id"], task["agent_id"])
    require(
        agent["enabled"]
        and agent["role"] == "coordinator"
        and key != executor["id"]
        and {"read", "dispatch"} <= set(agent["permissions"])
        and agent["boundary"] == executor["boundary"],
        "Select an active coordinator in the same boundary",
        403,
    )


def owner(actor):
    return actor.interactive and "manage" in actor.grants


def authorized(tx, actor, item, task):
    actor.need("read")
    if item["kind"] != "internal":
        require(owner(actor) and actor.id == item["owner_id"], "No such personal item", 404)
    elif actor.kind == "agent":
        actor.need("dispatch")
        require(
            item["lead_id"] == actor.id and actor.can_read_task(task),
            "This item belongs to another coordinator",
            403,
        )
        leader(tx, task, actor.id)
    else:
        actor.human()


def describe(tx, actor, item, task=None):
    task = task or tx.get("tasks", actor.project, item["task_id"])
    authorized(tx, actor, item, task)
    check = observed(tx, task)
    history = tx.all(
        "SELECT version,kind,recorded_by,note,at,snapshot FROM followup_steps WHERE item_id=? ORDER BY version",
        item["id"],
    )
    return {
        **item,
        "title": task["title"],
        "history": history,
        "current": check,
        "observation": digest(json_text([item["id"], item["version"], check])),
    }


def step(tx, actor, item, task, kind, status, note, snapshot=None):
    update = dict(status=status, updated_at=now(), version=item["version"] + 1)
    tx.edit("followups", item["id"], **update)
    tx.add(
        "followup_steps",
        id=uid("fup"),
        project_id=actor.project,
        item_id=item["id"],
        version=update["version"],
        kind=kind,
        recorded_by=actor.id,
        note=redact(note),
        at=now(),
        snapshot=snapshot or observed(tx, task),
    )
    if item["kind"] == "internal":
        emit(
            tx,
            actor.project,
            actor.id,
            "blocker." + kind,
            task=task,
            item_id=item["id"],
            lead_id=item["lead_id"],
            version=update["version"],
        )
    return {**item, **update}


def create(tx, actor, task_id, body):
    actor.need("dispatch")
    task = read_task(tx, actor, task_id)
    require(
        task["ownership"] == "local" and not task["superseded_by"],
        "Check the current task owner and version",
    )
    require(
        actor.interactive or actor.kind == "agent",
        "Use an interactive session or a designated coordinator",
        403,
    )
    require(redact(body.model_dump()) == body.model_dump(), "Remove credentials from the case", 422)
    if body.kind == "internal":
        require(not body.revision, "Use an owner review for a specific delivery", 422)
        leader(tx, task, body.lead_id)
        require(
            actor.interactive or actor.id == body.lead_id == task["requester"],
            "Only the original lead can report their own task",
            403,
        )
        require(task["status"] not in {"cancelled", "rejected"}, "This work has been stopped")
        personal = None
    else:
        require(owner(actor) and not body.lead_id, "Use your own interactive owner session", 403)
        personal = actor.id
        if body.kind == "owner_review":
            require(
                body.revision
                and body.revision == task["revision"]
                and task["result"]
                and task["status"] in {"awaiting_review", "succeeded"},
                "Select a delivered revision",
            )
        else:
            require(not body.revision, "No delivery stamp on an access request", 422)
    require(
        not tx.one(
            "SELECT 1 FROM followups WHERE task_id=? AND kind=? AND owner_id IS ? AND "
            "status NOT IN ('closed','withdrawn')",
            task_id,
            body.kind,
            personal,
        ),
        "This task already has an open item of this kind",
    )
    item = tx.add(
        "followups",
        id=uid("blk"),
        project_id=actor.project,
        task_id=task_id,
        **body.model_dump(),
        owner_id=personal,
        status="open",
        version=0,
        original_session=task["session_id"],
        original_run=task["current_run"],
        created_by=actor.id,
        created_at=now(),
        updated_at=now(),
    )
    return describe(tx, actor, step(tx, actor, item, task, "opened", "open", body.reason), task)


def listing(tx, actor, view, task_id=None, before=0, limit=40):
    actor.need("read")
    require(view in {"internal", "mine", "history", "all"}, "Unknown follow-up view", 422)
    private = actor.id if owner(actor) else ""
    if actor.kind == "agent":
        actor.need("dispatch")
        require(view == "internal", "Only designated internal work is available", 403)
    else:
        actor.human()
    query = {
        "internal": "f.kind='internal'",
        "mine": "f.owner_id IS NOT NULL",
        "history": "1",
        "all": "1",
    }[view]
    if view != "all":
        query += " AND f.status " + ("IN" if view == "history" else "NOT IN") + " ('closed','withdrawn')"
    rows = tx.all(
        "SELECT f.*,f.rowid AS cursor FROM followups f JOIN tasks t ON f.task_id=t.id "
        "WHERE f.project_id=? AND t.ownership='local' AND (f.owner_id IS NULL OR f.owner_id=?) "
        "AND (?='user' OR (f.lead_id=? AND t.requester=?)) AND (? IS NULL OR f.task_id=?) "
        f"AND (?=0 OR f.rowid<?) AND {query} ORDER BY f.rowid DESC LIMIT ?",
        actor.project,
        private,
        actor.kind,
        actor.id,
        actor.id,
        task_id,
        task_id,
        before,
        before,
        limit + 1,
    )
    return dict(
        items=[describe(tx, actor, r) for r in rows[:limit]],
        before=rows[limit - 1]["cursor"] if len(rows) > limit else None,
    )


def change(tx, actor, item_id, body):
    item = tx.get("followups", actor.project, item_id)
    task = tx.get("tasks", actor.project, item["task_id"])
    record = describe(tx, actor, item, task)
    actor.need("dispatch")
    require(
        actor.interactive or actor.kind == "agent",
        "Use an interactive session or a designated coordinator",
        403,
    )
    require(task["ownership"] == "local" and item["status"] not in CLOSED, "Item is no longer active")
    require(body.version == item["version"], "This item changed. Read the latest evidence.")
    require(redact(body.note) == body.note, "Remove credentials from the note", 422)
    action = body.step
    current = record["current"]
    if body.owner_override:
        require(
            owner(actor) and item["kind"] == "internal" and action in {"verify", "close"},
            "Invalid owner override",
            403,
        )
    if action == "withdraw":
        require(
            owner(actor) or actor.id == item["created_by"],
            "Only the reporter or owner can withdraw",
            403,
        )
        state = "withdrawn"
    elif item["kind"] != "internal":
        require(action == "close", "Complete or withdraw a personal item", 422)
        require(
            item["kind"] != "owner_review"
            or (
                task["revision"] == item["revision"]
                and task["status"] in {"awaiting_review", "succeeded"}
            ),
            "Delivery changed. Withdraw this item.",
        )
        state = "closed"
    elif action == "evidence":
        require(
            item["status"] in {"open", "evidence"}
            or (
                item["status"] in {"verified", "recovery_requested"}
                and task["status"]
                in {"failed", "changes_requested", "interrupted", "timed_out", "cancelled"}
            ),
            "This blocker is already cleared",
        )
        state = "evidence"
    else:
        require(
            actor.id == item["lead_id"] or body.owner_override,
            "Ask the assigned coordinator to check this work",
            403,
        )
        require(
            body.observation == record["observation"],
            "Inspect the current run, session and receipt before acting",
        )
        if action == "verify":
            require(item["status"] == "evidence", "Provide clearance evidence first")
            run = current["run"]
            require(
                not run or run["ended_at"] or run["live"], "Reconcile the expired lease before clearance"
            )
            state = "verified"
        else:
            require(item["status"] in {"verified", "recovery_requested"}, "Verify clearance first")
            require(
                current["receipt"] and current["receipt"]["received"],
                "Wait for the original completion receipt",
            )
            state = "closed"
    label = "owner_" + action if body.owner_override else action
    updated = step(tx, actor, item, task, label, state, body.note, current)
    return describe(tx, actor, updated, task)


def before_recovery(tx, actor, task):
    item = tx.one(f"SELECT * FROM followups WHERE task_id=? AND {OPEN_INTERNAL}", task["id"])
    if not item:
        return
    require(item["status"] == "verified", "Verify blocker clearance before requesting another recovery")
    last = tx.one(
        "SELECT snapshot FROM followup_steps WHERE item_id=? AND version=?", item["id"], item["version"]
    )
    require(
        last and last["snapshot"] == observed(tx, task),
        "The run changed. Submit current evidence and verify it before recovery.",
    )
    step(
        tx,
        actor,
        item,
        task,
        "recovery_requested",
        "recovery_requested",
        "Existing founder gate required.",
    )


def decisions(tx, actor, task_id):
    actor.human()
    read_task(tx, actor, task_id)
    return tx.all(
        "SELECT * FROM release_decisions WHERE project_id=? AND task_id=? ORDER BY rowid DESC",
        actor.project,
        task_id,
    )


def record_decision(tx, actor, task_id, body):
    require(owner(actor), "Use an interactive owner session", 403)
    task = read_task(tx, actor, task_id)
    require(
        task["ownership"] == "local"
        and task["status"] == "succeeded"
        and task["revision"] == body.revision,
        "An accepted delivery revision is required",
    )
    require(not task["superseded_by"], "This revision has been replaced")
    record = tx.get("submissions", actor.project, body.revision)
    material = reviews.snapshot(tx, task, record["material"]["artifact"])
    require(
        material == record["material"]
        and digest(json_text(material)) == body.revision
        and tx.one(
            "SELECT 1 FROM approvals WHERE task_id=? AND revision=? AND status='approved' AND kind=?",
            task_id,
            body.revision,
            "delivery" if task["review_level"] == "independent" else "signoff",
        ),
        "Check the accepted revision before recording a decision",
    )
    require(
        redact(body.target) == body.target and redact(body.note) == body.note,
        "Remove credentials from this decision",
        422,
    )
    prior = tx.one(
        "SELECT id,decision FROM release_decisions WHERE task_id=? AND revision=? AND purpose=? AND target=? ORDER BY rowid DESC LIMIT 1",
        task_id,
        body.revision,
        body.purpose,
        body.target,
    )
    require((prior or {}).get("id") == body.previous, "Review the prior decision for this target")
    require((prior or {}).get("decision") != body.decision, "This decision is already recorded")
    require(
        body.decision != "revoke" or (prior and prior["decision"] == "allow"),
        "Only a recorded permission can be revoked",
    )
    row = tx.add(
        "release_decisions",
        id=uid("dec"),
        project_id=actor.project,
        task_id=task_id,
        **body.model_dump(),
        decided_by=actor.id,
        decided_at=now(),
    )
    emit(
        tx,
        actor.project,
        actor.id,
        "delivery.decision",
        task=task,
        decision_id=row["id"],
        purpose=body.purpose,
        decision=body.decision,
        revision=body.revision,
    )
    return row
