"""Task creation, routing, gates and single-writer recovery."""

from fastapi import HTTPException

from . import drafts, reviews
from .db import Tx
from .events import emit
from .identity import Actor
from .models import Decision, Recover, Task, Workflow
from .security import now, redact, require, uid

ACTIVE = ("dispatched", "accepted", "running", "cancelling")
WAITING = ("queued", "awaiting_approval", "blocked", "awaiting_review")
TERMINAL = (
    "succeeded",
    "failed",
    "interrupted",
    "timed_out",
    "cancelled",
    "rejected",
    "changes_requested",
)
SESSION_BUSY = "('blocked','awaiting_approval','queued','dispatched','accepted','running','cancelling','awaiting_review')"


def read_task(tx: Tx, actor: Actor, task_id: str):
    actor.need("read")
    task = tx.get("tasks", actor.project, task_id)
    require(actor.can_read_task(task), "This task belongs to another identity", 403)
    return task


def detail(tx, actor, task_id):
    task = read_task(tx, actor, task_id)
    task["dependencies"] = tx.all(
        "SELECT t.id,t.title,t.status FROM dependencies d JOIN tasks t ON t.id=d.depends_on WHERE d.task_id=?",
        task_id,
    )
    task["runs"] = tx.all("SELECT * FROM runs WHERE task_id=? ORDER BY attempt", task_id)
    task["session"] = tx.get("sessions", actor.project, task["session_id"])
    if actor.kind == "agent" and actor.id != task["agent_id"]:
        # A coordinator can read the result but does not inherit the executor's memory.
        task["session"] = {k: task["session"][k] for k in ("id", "agent_id", "status", "updated_at")}
    task["approvals"] = tx.all("SELECT * FROM approvals WHERE task_id=? ORDER BY created_at", task_id)
    task["submissions"] = tx.all("SELECT * FROM submissions WHERE task_id=? ORDER BY rowid", task_id)
    task["writebacks"] = tx.all(
        "SELECT id,operation,status,result,error,updated_at,phase FROM actions WHERE task_id=? OR update_task_id=? ORDER BY rowid DESC",
        task_id,
        task_id,
    )
    if actor.kind == "agent":
        for reply in task["writebacks"]:
            reply.pop("result", None)
    return task


def select_agent(tx: Tx, actor: Actor, body: Task, project):
    boundary = body.boundary
    if actor.kind == "agent":
        own = tx.get("agents", actor.project, actor.id)
        require(not boundary or own["boundary"] == boundary, "Cross-account routing denied", 403)
        boundary = own["boundary"]
    if body.agent_id:
        agents = [tx.get("agents", actor.project, body.agent_id)]
    else:
        require(project["automation"], "Automatic routing is disabled in project settings")
        require(
            body.capability and boundary,
            "Automatic routing requires a capability and account boundary",
            422,
        )
        agents = tx.all(
            "SELECT a.* FROM agents a WHERE a.project_id=? AND enabled=1 "
            "ORDER BY (SELECT COUNT(*) FROM tasks t WHERE t.agent_id=a.id "
            f"AND ownership='local' AND status IN {SESSION_BUSY}),a.created_at,a.id",
            actor.project,
        )
    for agent in agents:
        if not agent["enabled"] or "execute" not in agent["permissions"]:
            continue
        if boundary and agent["boundary"] != boundary:
            continue
        if body.capability and body.capability not in agent["capabilities"]:
            continue
        if (
            not body.agent_id
            and body.composite
            and body.text_artifact != (agent["adapter"] != "external")
        ):
            continue
        if body.model and body.model not in agent["models"]:
            continue
        if body.worker_id and agent["worker_id"] != body.worker_id:
            continue
        if (
            agent["connection_id"]
            and tx.get("connections", actor.project, agent["connection_id"])["status"] != "connected"
        ):
            continue
        if agent["worker_id"]:
            worker = tx.get("workers", actor.project, agent["worker_id"])
            if not worker["enabled"]:
                continue
            if not body.agent_id and (
                not worker["heartbeat"]
                or worker["heartbeat"] <= now() - tx.lease_seconds
                or (
                    worker["kind"] != "managed"
                    and not tx.one(
                        "SELECT 1 FROM credentials WHERE subject=? AND project_id=? "
                        "AND kind='worker' AND revoked_at IS NULL AND expires_at>?",
                        worker["id"],
                        actor.project,
                        now(),
                    )
                )
                or agent["adapter"] not in worker["adapters"]
                or (worker["resources"].get("cli_login") or {}).get(agent["adapter"]) is False
                or (
                    agent["adapter"] == "local-model"
                    and worker["resources"].get("local_model") not in agent["models"]
                )
            ):
                continue
        return agent
    require(False, "No eligible agent for this boundary, capability, worker and model", 422)


def request_approval(tx, actor, kind, reason, task=None, action_id=None, *, revision=None):
    item = tx.add(
        "approvals",
        id=uid("apr"),
        project_id=actor.project,
        task_id=task["id"] if task else None,
        action_id=action_id,
        revision=revision,
        kind=kind,
        status="pending",
        reason=redact(reason),
        requested_by=actor.id,
        created_at=now(),
    )
    emit(
        tx,
        actor.project,
        actor.id,
        "approval.requested",
        task=task,
        approval_id=item["id"],
        kind=kind,
        reason=item["reason"],
        action_id=action_id,
        **({"revision": revision} if revision else {}),
    )
    return item


def gate(body, agent, policy):
    if body.approval == "founder":
        return "founder", body.reason or "Owner decision required before dispatch."
    if agent["adapter"] == "local-model" and policy.get("approve_api", True):
        return "founder", "Allow this prompt to be sent to the assigned worker’s local text model."
    if agent["adapter"] == "model-api" and policy.get("approve_api", True):
        return "founder", "Allow this prompt to be sent to the linked, separately billed model API."
    if agent["adapter"] not in ("external", "text", "model-api", "local-model") and policy.get(
        "approve_cli", True
    ):
        return "founder", "Allow execution on the assigned node under its local account."
    if body.approval == "review" or body.acceptance == "large" or policy.get("approve_all"):
        return "review", body.reason or "Review this task before releasing it."
    return None


def ensure_free(tx, session_id):
    require(
        not tx.one(f"SELECT 1 FROM tasks WHERE session_id=? AND status IN {SESSION_BUSY}", session_id),
        "This session already has unfinished work",
    )


class CoordinatorMismatch(HTTPException):
    """Distinguish a verified requester mismatch for owner diagnostics only."""


def delegated_turn(tx, actor, agent, session, body):
    """Allow the single original coordinator to append without granting session reads."""
    actor.need("read", "dispatch")
    caller = tx.get("agents", actor.project, actor.id)
    require(
        caller["enabled"] and caller["role"] == "coordinator" and body.agent_id == session["agent_id"],
        "A delegated turn requires the original coordinator and an explicit executor",
        403,
    )
    last = tx.one(
        "SELECT * FROM tasks WHERE project_id=? AND session_id=? ORDER BY rowid DESC LIMIT 1",
        actor.project,
        session["id"],
    )
    refusal = "Only the original coordinator may append to an exclusively delegated session"
    if last and last["requester"] != actor.id:
        raise CoordinatorMismatch(403, refusal)
    require(
        last
        and last["status"] == "succeeded"
        and not tx.one(
            "SELECT 1 FROM tasks WHERE session_id=? AND (requester<>? OR external_key IS NOT NULL OR "
            "source_json IS NOT NULL OR ownership<>'local' OR agent_id<>? OR worker_id IS NOT ?)",
            session["id"],
            actor.id,
            session["agent_id"],
            session["worker_id"],
        ),
        refusal,
        403,
    )
    require(
        body.model is None or body.model == last["model"], "The original model must be retained", 409
    )
    require(
        (not last["model"] and not agent["models"]) or last["model"] in agent["models"],
        "The original model is no longer available",
    )
    # A new turn must never lower the approvals that protected the previous one.
    mode = body.approval
    prior = tx.one(
        "SELECT kind FROM approvals WHERE task_id=? AND action_id IS NULL "
        "AND kind IN ('founder','review') AND status='approved' ORDER BY kind LIMIT 1",
        last["id"],
    )
    if prior and (mode == "none" or prior["kind"] == "founder"):
        mode = prior["kind"]
    update = {"model": last["model"], "approval": mode}
    if last["review_level"] != "none":
        require(
            body.acceptance in {"auto", last["review_level"]}
            and body.lead_id in {None, last["lead_id"]}
            and body.criteria in {None, last["criteria"]},
            "Continue with the original delivery policy, criteria and reviewer",
        )
        if last["composite"]:
            require(
                not body.text_artifact or last["text_artifact"],
                "Keep the original merged delivery format",
            )
            update["text_artifact"] = bool(last["text_artifact"])
            require(
                set(body.depends_on) == {d["id"] for d in reviews.children(tx, last)},
                "Include every original dependency when continuing a composite delivery",
            )
        update.update(
            acceptance=last["review_level"],
            criteria=last["criteria"],
            lead_id=last["lead_id"],
            composite=bool(last["composite"]) or body.composite,
        )
    return body.model_copy(update=update)


def create_task(
    tx: Tx,
    actor: Actor,
    body: Task,
    *,
    workflow=None,
    stage=None,
    source=None,
    writeback=False,
    pilot_id=None,
):
    actor.need("dispatch")
    from .pilots import lineage

    pilot_id = lineage(
        tx, actor, body, initial=pilot_id, standalone=not (source or workflow or writeback)
    )
    project = tx.one("SELECT * FROM projects WHERE id=?", actor.project)
    policy = project["policy"]
    require(body.timeout <= policy.get("max_timeout", 86400), "Timeout exceeds project limit", 422)
    agent = select_agent(tx, actor, body, project)
    deps = []
    for dep in dict.fromkeys(body.depends_on):
        parent = tx.get("tasks", actor.project, dep)
        require(actor.can_read_task(parent), "No access to prerequisite", 403)
        require(not parent["superseded_by"], "Choose the latest version of this prerequisite")
        require(parent["ownership"] == "local", "Prerequisite belongs to a different scheduler")
        require(
            tx.get("agents", actor.project, parent["agent_id"])["boundary"] == agent["boundary"],
            "Dependencies cannot transfer data across account boundaries",
            403,
        )
        deps.append(parent)
    if body.session_id:
        session = tx.get("sessions", actor.project, body.session_id)
        require(
            session["agent_id"] == agent["id"] and session["worker_id"] == agent["worker_id"],
            "Session identity or worker mismatch",
            403,
        )
        if actor.kind == "agent" and session["agent_id"] != actor.id:
            body = delegated_turn(tx, actor, agent, session, body)
        require(
            not tx.one("SELECT 1 FROM tasks WHERE session_id=? AND ownership!='local'", session["id"]),
            "The original owner has resumed control of this session",
        )
        require(
            session["status"] == "succeeded" and (session["external_id"] or session["checkpoint"]),
            "This session cannot be resumed. Recover failed runs from their task.",
        )
        ensure_free(tx, session["id"])
        origin = tx.one(
            "SELECT COALESCE(external_key,json_extract(source_json,'$.import_lineage')) AS lineage "
            "FROM tasks WHERE session_id=? ORDER BY rowid DESC LIMIT 1",
            session["id"],
        )
        if origin and origin["lineage"]:
            source = {**(source or {}), "import_lineage": origin["lineage"]}
        tx.edit("sessions", session["id"], status="pending", updated_at=now())
    else:
        session = tx.add(
            "sessions",
            id=uid("ses"),
            project_id=actor.project,
            agent_id=agent["id"],
            worker_id=agent["worker_id"],
            status="pending",
            created_at=now(),
            updated_at=now(),
        )
    from .planning import prepare

    plan = prepare(tx, actor, body, agent)
    delivery = reviews.settings(tx, actor, agent, body, deps, source)
    approval = gate(body, agent, policy)
    state = "blocked" if any(d["status"] != "succeeded" for d in deps) else "queued"
    if approval:
        state = "awaiting_approval"
    task = tx.add(
        "tasks",
        id=uid("tsk"),
        project_id=actor.project,
        title=redact(body.title),
        prompt=redact(body.prompt),
        agent_id=agent["id"],
        worker_id=agent["worker_id"],
        session_id=session["id"],
        model=body.model or next(iter(agent["models"]), None),
        priority=body.priority,
        status=state,
        timeout=body.timeout,
        requester=actor.id,
        workflow_id=workflow,
        stage=stage,
        pilot_id=pilot_id,
        source_json=source,
        writeback=writeback,
        created_at=now(),
        updated_at=now(),
        ownership="local",
        **delivery,
        **plan,
    )
    for dep in deps:
        tx.add("dependencies", task_id=task["id"], depends_on=dep["id"])
    emit(
        tx,
        actor.project,
        actor.id,
        "task.created",
        task=task,
        status=state,
        agent_id=agent["id"],
        workflow_id=workflow,
        stage=stage,
        depends_on=body.depends_on,
        resumed=bool(body.session_id),
        **(
            {"distinct_tasks": body.distinct_tasks, "overlap_note": redact(body.overlap_note)}
            if body.distinct_tasks
            else {}
        ),
    )
    if approval:
        request_approval(tx, actor, *approval, task)
    elif state == "queued":
        emit(tx, actor.project, actor.id, "task.queued", task=task)
    return tx.get("tasks", actor.project, task["id"])


def workflow(tx, actor, body: Workflow):
    stages = []
    workflow_id = uid("flow")
    for n, stage in enumerate(body.stages, 1):
        if stages:
            stage = stage.model_copy(update={"depends_on": [*stage.depends_on, stages[-1]["id"]]})
        stages.append(create_task(tx, actor, stage, workflow=workflow_id, stage=n))
    return {"id": workflow_id, "tasks": stages}


def state_for(tx, task_id):
    if tx.one(
        "SELECT 1 FROM approvals WHERE task_id=? AND status='pending' AND action_id IS NULL", task_id
    ):
        return "awaiting_approval"
    if tx.one(
        "SELECT 1 FROM dependencies d JOIN tasks t ON d.depends_on=t.id "
        "WHERE d.task_id=? AND t.status<>'succeeded'",
        task_id,
    ):
        return "blocked"
    return "queued"


def transition(tx, task, source, status, **changes):
    require(task["ownership"] == "local", "A different system owns this task")
    if (
        task.get("source_json")
        and task["status"] == "awaiting_approval"
        and status != "awaiting_approval"
    ):
        from .integrations import withdraw_first_activity

        withdraw_first_activity(tx, task)
    if task.get("source_json") and status in {"cancelled", "rejected", "cancelling"}:
        from .threads import stop

        stop(tx, task)
    tx.edit("tasks", task["id"], status=status, updated_at=now(), **changes)
    tx.edit("sessions", task["session_id"], status=status, updated_at=now())
    emit(
        tx,
        task["project_id"],
        source,
        "task." + status,
        task=task,
        run_id=changes.get("current_run", task.get("current_run")),
        reason=changes.get("reason"),
        evidence=changes.get("evidence", []),
        **({"revision": changes["revision"]} if changes.get("revision") else {}),
    )
    if status == "succeeded":
        for child in tx.all(
            "SELECT t.* FROM tasks t JOIN dependencies d ON t.id=d.task_id WHERE "
            "d.depends_on=? AND t.status='blocked' AND ownership='local'",
            task["id"],
        ):
            if state_for(tx, child["id"]) == "queued":
                transition(tx, child, "system", "queued")


def decide(tx: Tx, actor: Actor, approval_id, body: Decision):
    actor.need("approve")
    gate = tx.get("approvals", actor.project, approval_id)
    require(gate["status"] == "pending", "Approval already resolved")
    if gate["task_id"] and body.approve:
        from .pilots import unpaused

        unpaused(tx, actor.project, tx.get("tasks", actor.project, gate["task_id"])["pilot_id"])
    if gate["kind"] == "issue_draft":
        return drafts.decide(tx, actor, gate, body)
    require(not body.existing_issue and not body.distinct_from, "Unexpected issue comparison")
    if gate["kind"] == "work_plan":
        from .workplans import decide as decide_plan

        return decide_plan(tx, actor, gate, body)
    if gate["kind"] in {"delivery", "signoff"}:
        return reviews.decide(tx, actor, gate, body)
    require(not body.revision, "Unexpected delivery revision")
    if gate["kind"] == "founder":
        actor.human()
        actor.need("founder")
        require(actor.interactive, "Owner decisions require an interactive login", 403)
    task = tx.get("tasks", actor.project, gate["task_id"]) if gate["task_id"] else None
    if actor.kind == "agent":
        require(
            task and actor.id not in {task["agent_id"], gate["requested_by"]},
            "Agents cannot approve their own work",
            403,
        )
        require(
            tx.get("agents", actor.project, task["agent_id"])["boundary"]
            == tx.get("agents", actor.project, actor.id)["boundary"],
            "Wrong account boundary",
            403,
        )
    state = "approved" if body.approve else "rejected"
    tx.edit(
        "approvals",
        approval_id,
        status=state,
        decision=redact(body.note),
        decided_by=actor.id,
        decided_at=now(),
    )
    emit(
        tx,
        actor.project,
        actor.id,
        "approval." + state,
        task=task,
        approval_id=approval_id,
        note=redact(body.note),
    )
    if gate["action_id"]:
        action = tx.get("actions", actor.project, gate["action_id"])
        require(action["status"] == "awaiting_approval", "Action is no longer pending")
        tx.edit(
            "actions", action["id"], status="queued" if body.approve else "rejected", updated_at=now()
        )
        if action["grant_id"]:
            emit(
                tx,
                actor.project,
                actor.id,
                "action." + state,
                action_id=action["id"],
                recipients=[action["requester"]],
            )
    elif task:
        require(task["status"] == "awaiting_approval", "Task is no longer awaiting approval")
        transition(
            tx,
            task,
            actor.id,
            state_for(tx, task["id"]) if body.approve else "rejected",
            reason=None if body.approve else redact(body.note),
        )
    return tx.get("approvals", actor.project, approval_id)


def cancel(tx, actor, task_id):
    actor.need("dispatch")
    task = tx.get("tasks", actor.project, task_id)
    require(actor.can_read_task(task), "Not allowed to cancel this task", 403)
    if actor.kind == "agent" and task["workflow_id"]:
        require(
            not tx.one(
                "SELECT 1 FROM plan_steps s JOIN work_plans p ON p.id=s.plan_id "
                "WHERE s.task_id=? AND s.ref='integration' AND p.thread_task IS NOT NULL",
                task_id,
            ),
            "Only an operator or the original source can stop a linked plan",
            403,
        )
    return cancel_local(tx, actor.id, task)


def cancel_local(tx, source, task):
    require(task["ownership"] == "local", "A different system owns this task")
    task_id = task["id"]
    status = task["status"]
    if status in ("cancelled", "cancelling"):
        return task
    require(status not in TERMINAL, "Task already ended")
    if status in ("accepted", "running"):
        tx.edit("runs", task["current_run"], status="cancelling")
        transition(
            tx, task, source, "cancelling", reason="Stop requested. Waiting for executor confirmation."
        )
    else:
        if status == "dispatched":
            tx.edit("runs", task["current_run"], status="cancelled", ended_at=now())
        tx.sql(
            "UPDATE approvals SET status='withdrawn',decided_at=? WHERE task_id=? AND status='pending'",
            now(),
            task_id,
        )
        transition(tx, task, source, "cancelled", reason="Cancelled before acceptance")
    return tx.get("tasks", task["project_id"], task_id)


def halt_execution(tx, actor, *, agent_id=None, worker_id=None):
    """Stop active leases when their execution authorization is withdrawn."""
    for task in tx.all(
        "SELECT * FROM tasks WHERE project_id=? AND ownership='local' AND "
        "status IN ('dispatched','accepted','running') AND (agent_id=? OR worker_id=?)",
        actor.project,
        agent_id,
        worker_id,
    ):
        reason = "Execution permission withdrawn. Verify prior side effects."
        if task["status"] == "dispatched":
            tx.edit("runs", task["current_run"], status="cancelled", ended_at=now(), reason=reason)
            transition(tx, task, actor.id, "cancelled", reason=reason)
        else:
            tx.edit("runs", task["current_run"], status="cancelling", reason=reason)
            transition(tx, task, actor.id, "cancelling", reason=reason)


def recover(tx, actor, task_id, body: Recover):
    actor.human()
    actor.need("dispatch")
    task = tx.get("tasks", actor.project, task_id)
    if task["pilot_id"]:
        from .pilots import unpaused

        unpaused(tx, actor.project, task["pilot_id"])
    require(task["ownership"] == "local", "A different system owns this task")
    require(
        task["status"] in {"interrupted", "timed_out", "failed", "cancelled", "changes_requested"},
        "Task is not recoverable",
    )
    require(not task["superseded_by"], "This delivery has been superseded")
    from .followup import before_recovery
    from .threadplans import outstanding

    require(
        not outstanding(tx, task_id), "Withdraw the proposed replacement before recovering this task"
    )

    require(
        not tx.one("SELECT 1 FROM coordination WHERE task_id=? AND stopped=1", task_id),
        "This coordinated thread was stopped",
    )
    require(
        not tx.one(
            "SELECT 1 FROM plan_steps s JOIN coordination c ON c.task_id=s.task_id "
            "WHERE s.plan_id=? AND s.ref='integration' AND c.stopped=1",
            task["workflow_id"],
        ),
        "The original thread was stopped",
    )
    before_recovery(tx, actor, task)
    if task["status"] in {"interrupted", "timed_out"}:
        require(body.confirmed_stopped, "Confirm that the old executor has stopped before retrying")
    agent = tx.get("agents", actor.project, task["agent_id"])
    require(agent["enabled"] and "execute" in agent["permissions"], "Agent unavailable for execution")
    session = tx.get("sessions", actor.project, task["session_id"])
    ensure_free(tx, session["id"])
    if body.mode == "resume":
        require(session["checkpoint"] or session["external_id"], "No session reference or checkpoint")
        require(
            not tx.one(
                "SELECT 1 FROM tasks WHERE session_id=? AND rowid>(SELECT rowid FROM tasks WHERE id=?)",
                session["id"],
                task_id,
            ),
            "A newer task owns this session",
        )
    else:
        session = tx.add(
            "sessions",
            id=uid("ses"),
            project_id=actor.project,
            agent_id=agent["id"],
            worker_id=agent["worker_id"],
            status="pending",
            created_at=now(),
            updated_at=now(),
        )
    task["session_id"] = session["id"]
    emit(
        tx,
        actor.project,
        actor.id,
        "task.recovery_requested",
        task=task,
        mode=body.mode,
        reason=body.reason,
    )
    request_approval(
        tx, actor, "founder", "Check prior side effects before recovery. " + body.reason, task
    )
    transition(
        tx,
        task,
        actor.id,
        "awaiting_approval",
        current_run=None,
        session_id=session["id"],
        reason=None,
        result=None,
        evidence=[],
        revision=None,
    )
    return tx.get("tasks", actor.project, task_id)
