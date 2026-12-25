"""Bind a reviewed breakdown to an existing, confirmed source request."""

from . import drafts, planning, replies, reviews, threads
from .events import emit
from .models import Assignment
from .security import digest, json_text, now, require


def authority(actor):
    actor.need("manage", "dispatch", "read")
    require(actor.interactive, "Use the original owner's interactive session", 403)


def outstanding(tx, tid):
    return tx.one(
        "SELECT id,status,revision FROM work_plans WHERE thread_task=? AND status IN ('pending','approved')",
        tid,
    )


def anchor(tx, actor, tid):
    authority(actor)
    task = tx.get("tasks", actor.project, tid)
    require(task["requester"] == actor.id, "Only the original operator can link the request", 403)
    require(
        task["ownership"] == "local"
        and not task["superseded_by"]
        and task["writeback"]
        and (task.get("source_json") or {}).get("incoming"),
        "Choose a current original-thread request",
    )
    return task


def stageable(tx, task):
    tid = task["id"]
    return bool(
        not task["workflow_id"]
        and task["status"] in threads.PRE_START
        and not task["current_run"]
        and not tx.one("SELECT 1 FROM runs WHERE task_id=?", tid)
        and not tx.one("SELECT 1 FROM dependencies WHERE task_id=? OR depends_on=?", tid, tid)
        and not tx.one("SELECT 1 FROM tasks WHERE session_id=? AND id<>?", task["session_id"], tid)
    )


def capture(tx, actor, task, spec, agents, reply, *, replacing=False):
    """Seal reviewed text and opaque evidence, never raw provider credentials or webhook bodies."""
    tid = task["id"]
    source = task["source_json"]
    info = threads.context(tx, task)
    record = tx.get("incoming", actor.project, source["incoming"])
    conn = tx.get("connections", actor.project, source["connection_id"])
    require(
        info
        and threads.same_identity(conn, info)
        and record["task_id"] == tid
        and record["status"] == "routed"
        and record["connection_id"] == conn["id"]
        and source == {**record["source_json"], "connection_id": conn["id"], "incoming": record["id"]},
        "The original event, identity or reply destination has changed",
    )
    require(record["decision"] in {None, "handoff"}, "Confirm an assignment before routing the message")
    steps = threads.inspected(tx, tid, actor.project)
    require(steps[0].get("check") == "matched", "Verify the original understanding first")
    if replacing:
        require(
            task["status"] in {"changes_requested", "failed"}
            and info["ready"]
            and steps[1].get("check") == "matched",
            "Verify the prior plan and delivery before replacing work",
        )
    else:
        require(
            stageable(tx, task) and not info["ready"] and steps[1]["status"] == "not_requested",
            "Use an unstarted standalone request before drafting the second reply",
        )
    integration = spec.integration
    minimum = {"none": 0, "small": 1, "independent": 2, "medium": 2, "large": 3}
    require(
        task["agent_id"] == integration.agent_id
        and task["model"] == agents["integration"]["model"]
        and task["worker_id"] == agents["integration"]["worker_id"]
        and agents["integration"]["boundary"] == info["boundary"]
        and (not task["lead_id"] or task["lead_id"] == spec.lead_id)
        and (not task["criteria"] or task["criteria"] == integration.criteria)
        and minimum[integration.acceptance] >= minimum[task["review_level"]],
        "Retain the executor, model, boundary, lead, criteria and required review level",
        409,
    )
    require(reply is not None, "Review the exact plan reply before proposing work", 422)
    threads.routing(
        conn, source, "plan", threads.content(task, reply, chinese=conn["provider"] == "linear")
    )
    threads.routing(conn, source, "delivery", "Check delivery permissions")
    issue = tx.one(
        "SELECT connection_id, issue, creation_action FROM source_links WHERE task_id=? AND project_id=?",
        tid,
        actor.project,
    )
    if issue and issue["creation_action"]:
        action = tx.get("actions", actor.project, issue["creation_action"])
        report = replies.latest(tx, actor.project, action=action["id"])
        require(
            report
            and report["state"] == "matched"
            and action["connection_id"] == issue["connection_id"]
            and drafts.can_verify(tx, action)
            and action["params"]["issue_id"] == issue["issue"],
            "Verify the original issue creation before using this plan",
        )
    evidence = {
        "source": source,
        "identity": info["identity"],
        "incoming": record["external_id"],
        "understanding": steps[0]["id"],
        "session": task["session_id"],
        "version": task["plan_version"],
        "title": task["title"],
        "prompt": task["prompt"],
        "criteria": task["criteria"],
        "level": task["review_level"],
        "lead": task["lead_id"],
        "priority": task["priority"],
        "issue": issue,
    }
    return {
        "task_id": tid,
        "first_task": info["first_task"] or tid,
        "receipt": steps[0]["id"],
        "binding": digest(json_text(evidence)),
        "reply": reply.model_dump(),
    }


def prepare(tx, actor, tid, spec, agents, reply, *, replacing=False):
    task = anchor(tx, actor, tid)
    require(not outstanding(tx, tid), "Review the existing proposal for this request")
    for unit in [*spec.parts, spec.integration]:
        unit.approval = "founder"
    spec.integration.priority = task["priority"]
    spec.integration.timeout = task["timeout"]
    for field in ("due_at", "eta_at", "estimate"):
        if getattr(spec.integration, field) is None and task[field] is not None:
            spec.integration = type(spec.integration).model_validate(
                {**spec.integration.model_dump(), field: task[field]}
            )
    return capture(tx, actor, task, spec, agents, reply, replacing=replacing)


def fresh(tx, actor, row, spec, agents):
    data = row["material"].get("thread")
    require(bool(data) == bool(row["thread_task"]), "Missing original request")
    if not data:
        return
    task = anchor(tx, actor, row["thread_task"])
    require(
        capture(
            tx,
            actor,
            task,
            spec,
            agents,
            Assignment.model_validate(data["reply"]),
            replacing=bool(row["previous"]),
        )
        == data,
        "The original request changed. Withdraw this proposal and review again.",
    )


def integrate(tx, actor, row, body, stage):
    """Keep one intake ID and session. Replace only the unstarted brief and its pre-run gate."""
    from .orchestrator import request_approval

    task = anchor(tx, actor, row["thread_task"])
    agent = tx.get("agents", actor.project, task["agent_id"])
    deps = [tx.get("tasks", actor.project, tid) for tid in body.depends_on]
    require(
        all(
            d["workflow_id"] == row["id"] and d["ownership"] == "local" and d["requester"] == actor.id
            for d in deps
        ),
        "Use the approved inputs only",
    )
    delivery = reviews.settings(tx, actor, agent, body, deps, task["source_json"])
    plan = planning.prepare(tx, actor, body, agent, current_session=task["session_id"])
    tx.sql(
        "UPDATE approvals SET status='withdrawn',decided_at=? WHERE task_id=? AND action_id IS NULL AND status='pending'",
        now(),
        task["id"],
    )
    for d in deps:
        tx.add("dependencies", task_id=task["id"], depends_on=d["id"])
    tx.edit(
        "tasks",
        task["id"],
        title=body.title,
        prompt=body.prompt,
        workflow_id=row["id"],
        stage=stage,
        status="awaiting_approval",
        reason=None,
        updated_at=now(),
        plan_version=task["plan_version"] + 1,
        **plan,
        **delivery,
    )
    tx.edit("sessions", task["session_id"], status="awaiting_approval", updated_at=now())
    current = tx.get("tasks", actor.project, task["id"])
    emit(
        tx,
        actor.project,
        actor.id,
        "task.planned",
        task=current,
        plan_id=row["id"],
        revision=row["revision"],
        depends_on=body.depends_on,
    )
    request_approval(
        tx,
        actor,
        "founder",
        "Review the linked plan and the integrated delivery before starting any part.",
        current,
    )
    return current


def attach(tx, actor, row, root):
    signed = row["material"]["thread"]
    if row["previous"]:
        old = anchor_for_rebuild(tx, actor, row)
        info = threads.context(tx, old)
        tx.add(
            "coordination",
            project_id=actor.project,
            task_id=root,
            connection_id=info["connection_id"],
            identity=info["identity"],
            boundary=info["boundary"],
            first_task=signed["first_task"],
            ready=0,
            stopped=0,
            created_at=now(),
        )
        tx.edit("incoming", old["source_json"]["incoming"], task_id=root)
        tx.sql(
            "INSERT INTO source_links(project_id,task_id,connection_id,issue,linked_by,created_at,creation_action) "
            "SELECT project_id,?,connection_id,issue,linked_by,created_at,creation_action FROM source_links WHERE task_id=?",
            root,
            old["id"],
        )
    result = threads.queue(tx, actor, root, Assignment.model_validate(signed["reply"]))
    emit(
        tx,
        actor.project,
        actor.id,
        "plan.linked",
        task=tx.get("tasks", actor.project, root),
        plan_id=row["id"],
        revision=row["revision"],
        first_task=signed["first_task"],
        reply=result["id"],
    )


def anchor_for_rebuild(tx, actor, row):
    # Inside launch the prior integration has already been marked superseded.
    prior = tx.get("tasks", actor.project, row["thread_task"])
    require(
        row["material"]["rebuild"]["previous_steps"]["integration"]["id"] == prior["id"],
        "Prior integration changed",
    )
    return prior


def stop_plan(tx, task):
    from .orchestrator import cancel_local

    pending = outstanding(tx, task["id"])
    if pending:
        tx.sql(
            "UPDATE approvals SET status='withdrawn',decided_at=? WHERE id="
            "(SELECT approval_id FROM work_plans WHERE id=?) AND status='pending'",
            now(),
            pending["id"],
        )
        tx.edit("work_plans", pending["id"], status="withdrawn")
        emit(
            tx,
            task["project_id"],
            "system",
            "plan.withdrawn",
            task=task,
            plan_id=pending["id"],
            note="Original request stopped",
        )
    if not task.get("workflow_id"):
        return
    for child in tx.all(
        "SELECT t.* FROM tasks t JOIN plan_steps s ON s.plan_id=t.workflow_id AND s.task_id=t.id "
        "JOIN plan_steps root ON root.plan_id=s.plan_id AND root.ref='integration' "
        "JOIN work_plans p ON p.id=s.plan_id WHERE root.task_id=? AND p.thread_task IS NOT NULL "
        "AND t.id<>root.task_id AND t.project_id=? AND s.retained=0 AND t.ownership='local' AND "
        "t.status IN ('queued','blocked','dispatched','accepted','running','awaiting_approval','awaiting_review')",
        task["id"],
        task["project_id"],
    ):
        cancel_local(tx, "system", child)
