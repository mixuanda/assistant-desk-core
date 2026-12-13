"""Business plans, reviewed goal overlap, private watches and capacity evidence."""

import unicodedata

from .agent_evidence import client_access
from .events import emit
from .orchestrator import read_task
from .registry import list_agents, list_workers
from .security import now, redact, require, uid


def goal_key(goal):
    return " ".join(unicodedata.normalize("NFKC", redact(goal)).casefold().split()) if goal else None


def matches(tx, actor, goal, boundary=None, session=None, title=None):
    actor.need("read")
    if actor.kind == "agent":
        boundary = tx.get("agents", actor.project, actor.id)["boundary"]
    rows = tx.all(
        "SELECT t.id,t.title,t.status,t.agent_id,t.requester,t.goal,t.scope,t.created_at,t.session_id,t.project_id "
        "FROM tasks t JOIN agents a ON a.id=t.agent_id WHERE t.project_id=? AND (t.goal_key=? OR t.title=? COLLATE NOCASE) "
        "AND t.superseded_by IS NULL AND (? IS NULL OR a.boundary=?) AND t.session_id IS NOT ? "
        "AND (?='user' OR t.agent_id=? OR t.requester=?) ORDER BY t.rowid DESC LIMIT 51",
        actor.project,
        goal_key(goal),
        redact(title),
        boundary,
        boundary,
        session,
        actor.kind,
        actor.id,
        actor.id,
    )
    return rows


def fields(body):
    estimate = body.estimate.model_dump(exclude_none=True) if body.estimate else None
    return dict(due_at=body.due_at, eta_at=body.eta_at, estimate=estimate or None)


def prepare(tx, actor, body, agent, *, current_session=None):
    if body.goal:
        found = matches(
            tx, actor, body.goal, agent["boundary"], current_session or body.session_id, body.title
        )
        require(len(found) <= 50, "Narrow the goal and title before comparing more than 50 tasks")
        require(
            {m["id"] for m in found} == set(body.distinct_tasks) and (not found or body.overlap_note),
            "Compare all matching goals and titles before dispatch. Reuse an existing task or explain the difference.",
        )
    else:
        require(
            not body.distinct_tasks and not body.overlap_note, "Provide the goal being compared", 422
        )
    return dict(
        **fields(body), goal=redact(body.goal), goal_key=goal_key(body.goal), scope=redact(body.scope)
    )


def amend(tx, actor, task_id, body):
    actor.need("dispatch")
    task = read_task(tx, actor, task_id)
    require(
        task["ownership"] == "local"
        and not task["superseded_by"]
        and task["status"] not in {"succeeded", "rejected", "cancelled"},
        "Only open local work can be rescheduled",
    )
    require(task["plan_version"] == body.plan_version, "The work plan changed. Review the latest dates.")
    update = {k: v for k, v in fields(body).items() if k in body.model_fields_set}
    before = {k: task[k] for k in update}
    require(before != update, "No change to this plan", 422)
    tx.edit("tasks", task_id, **update, plan_version=body.plan_version + 1, updated_at=now())
    emit(
        tx,
        actor.project,
        actor.id,
        "task.rescheduled",
        task=task,
        previous=before,
        plan=update,
        note=redact(body.note),
    )
    return {**update, "plan_version": body.plan_version + 1}


def watch(tx, actor, task_id, body):
    require(actor.interactive, "Use an interactive account for personal watches", 403)
    read_task(tx, actor, task_id)
    who = (actor.project, actor.id, task_id)
    if not body.watching:
        tx.sql("DELETE FROM task_watches WHERE project_id=? AND user_id=? AND task_id=?", *who)
        return {"watching": False}
    cursor = tx.one(
        "SELECT COALESCE(MAX(seq),0) AS latest FROM events WHERE project_id=? AND task_id=?",
        actor.project,
        task_id,
    )["latest"]
    through = body.through if body.through is not None else cursor
    require(
        through == 0
        or tx.one(
            "SELECT 1 FROM events WHERE seq=? AND project_id=? AND task_id=?",
            through,
            actor.project,
            task_id,
        ),
        "Mark a visible event on this task",
    )
    tx.sql(
        "INSERT OR IGNORE INTO task_watches(project_id,user_id,task_id,last_seq,watched_at,seen_at)"
        " VALUES(?,?,?,?,?,?)",
        *who,
        through,
        now(),
        now(),
    )
    if body.through is not None:
        tx.sql(
            "UPDATE task_watches SET last_seq=?,seen_at=? WHERE project_id=? AND user_id=? AND task_id=? AND last_seq<?",
            through,
            now(),
            *who,
            through,
        )
    return {
        "watching": True,
        "latest_seq": cursor,
        "last_seq": tx.one(
            "SELECT last_seq FROM task_watches WHERE project_id=? AND user_id=? AND task_id=?", *who
        )["last_seq"],
    }


def save_quota(tx, actor, agent_id, body):
    require(actor.interactive, "Use an interactive owner session", 403)
    agent = tx.get("agents", actor.project, agent_id)
    require(
        body.observed_at <= now() and body.expires_at > body.observed_at,
        "Use a valid observation period",
        422,
    )
    require(body.remaining is not None or body.consumed is not None, "Enter a known measurement", 422)
    require(redact(body.reference) == body.reference, "Remove credentials from the reference", 422)
    row = tx.add(
        "quota_samples",
        id=uid("qta"),
        project_id=actor.project,
        agent_id=agent["id"],
        **body.model_dump(),
        recorded_by=actor.id,
        created_at=now(),
    )
    emit(tx, actor.project, actor.id, "quota.recorded", agent_id=agent_id, sample=row["id"])
    return row


def capacity(tx, actor):
    from .queries import usage

    at = now()
    workers = {w["id"]: w for w in list_workers(tx, actor.project, tx.lease_seconds)}
    totals = {u["agent_id"]: u for u in usage(tx, actor.project)}
    pending = {
        q["agent_id"]: q["n"]
        for q in tx.all(
            "SELECT agent_id,COUNT(*) AS n FROM tasks WHERE project_id=? AND status='queued' "
            "AND ownership='local' GROUP BY agent_id",
            actor.project,
        )
    }
    out = []
    agents = list_agents(tx, actor.project, tx.lease_seconds)
    contacts = client_access(tx, actor.project, agents, tx.lease_seconds, execution_only=True)
    for agent in agents:
        if "execute" not in agent["permissions"]:
            continue
        key = agent["id"]
        worker = workers.get(agent["worker_id"])
        active = (
            worker["busy"]
            if worker
            else tx.one("SELECT COUNT(*) AS n FROM runs WHERE actor=? AND ended_at IS NULL", key)["n"]
        )
        slots = worker["capacity"] if worker else 1
        client = contacts.get(key, {})
        ready = agent["enabled"] and (
            agent["availability"] == "online"
            if worker
            else client.get("state") == "seen" and client.get("can_execute")
        )
        if worker and agent["adapter"] in ("codex", "claude-code", "gemini-cli", "agy"):
            ready = ready and (worker["resources"].get("cli_login") or {}).get(agent["adapter"]) is True
        sample = tx.one(
            "SELECT * FROM quota_samples WHERE agent_id=? AND project_id=? ORDER BY observed_at DESC,rowid DESC LIMIT 1",
            key,
            actor.project,
        )
        if sample:
            sample["expired"] = sample["expires_at"] <= at
        out.append(
            dict(
                id=key,
                worker_id=agent["worker_id"],
                availability=agent["availability"],
                capacity=slots,
                active=active,
                available=max(0, slots - active) if ready else 0,
                queued=pending.get(key, 0),
                quota=sample,
                usage=totals.get(key),
                as_of=at,
            )
        )
    return out
