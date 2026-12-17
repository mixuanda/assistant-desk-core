"""Read models for the dashboard, agents and monitoring clients."""

from . import drafts, reviews, workplans
from .events import feed
from .orchestrator import read_task
from .registry import list_agents, list_workers
from .security import now, require


def tasks(tx, actor, limit=50, before=0, status=None, search=None):
    actor.need("read")
    conditions = ["project_id=?"]
    params = [actor.project]
    if actor.kind == "agent":
        conditions.append("(agent_id=? OR requester=?)")
        params.extend([actor.id, actor.id])
    if before:
        conditions.append("rowid<?")
        params.append(before)
    if status:
        conditions.append("status=?")
        params.append(status)
    if search:
        conditions.append("(instr(lower(title),lower(?))>0 OR id=?)")
        params.extend([search, search])
    return tx.all(
        "SELECT rowid AS cursor,id,title,status,agent_id,worker_id,session_id,requester,priority,"
        "workflow_id,stage,model,current_run,created_at,updated_at,reason,ownership,review_level,lead_id,revision,"
        "due_at,eta_at,estimate,goal,scope,plan_version,superseded_by "
        "FROM tasks WHERE " + " AND ".join(conditions) + " ORDER BY rowid DESC LIMIT ?",
        *params,
        min(200, max(1, limit)),
    )


def session_detail(tx, actor, session_id):
    actor.need("read")
    session = tx.get("sessions", actor.project, session_id)
    if actor.gateway_executor:
        # Only project this requester's turns. The worker checkpoint is private.
        turns = tx.all(
            "SELECT id,title,status,created_at FROM tasks WHERE project_id=? AND "
            "session_id=? AND agent_id=? AND requester=? ORDER BY rowid",
            actor.project,
            session_id,
            actor.gateway_executor,
            actor.id,
        )
        require(turns and session["agent_id"] == actor.gateway_executor, "Session unavailable", 403)
        return {k: session[k] for k in ("id", "agent_id", "status", "updated_at")} | {"tasks": turns}
    require(
        actor.kind == "user" or actor.id == session["agent_id"],
        "Session belongs to another identity",
        403,
    )
    session["tasks"] = tx.all(
        "SELECT id,title,status,created_at FROM tasks WHERE session_id=? ORDER BY rowid", session_id
    )
    return session


def approvals(tx, actor, pending_only=True, before=0, limit=200, decided_only=False):
    actor.need("approve" if actor.kind == "agent" else "read")
    where = ["ap.project_id=?"]
    params = [actor.project]
    if decided_only:
        where.append("ap.status<>'pending'")
    elif pending_only:
        where.append("ap.status='pending'")
    if before:
        where.append("ap.rowid<?")
        params.append(before)
    if actor.kind == "agent":
        boundary = tx.get("agents", actor.project, actor.id)["boundary"]
        where.append(
            "((((ap.kind='review' AND ap.requested_by<>? AND t.agent_id<>?) OR ap.kind IN ('delivery','signoff')) "
            "AND g.boundary=?) OR (ap.kind='issue_draft' AND d.lead_id=?) OR (ap.kind='work_plan' AND p.lead_id=?))"
        )
        params.extend([actor.id, actor.id, boundary, actor.id, actor.id])
    fields = "a.params" if "manage" in actor.grants else "NULL AS params"
    query = (
        f"SELECT ap.rowid AS cursor,ap.*,t.title,a.operation,{fields},a.connection_id FROM approvals ap "
        "LEFT JOIN tasks t ON t.id=ap.task_id LEFT JOIN agents g ON g.id=t.agent_id "
        "LEFT JOIN work_plans p ON p.approval_id=ap.id "
        "LEFT JOIN issue_drafts d ON d.approval_id=ap.id LEFT JOIN actions a ON a.id=ap.action_id WHERE "
        + " AND ".join(where)
    )
    # Scan past ineligible gates before applying the caller's page size.
    page = []
    cursor = 0
    size = max(32, limit)
    while len(page) < limit:
        tail = " AND ap.rowid<?" if cursor else ""
        gates = tx.all(
            query + tail + " ORDER BY ap.rowid DESC LIMIT ?",
            *params,
            *([cursor] if cursor else []),
            size,
        )
        for gate in gates:
            item = (
                drafts.present(tx, actor, gate)
                if gate["kind"] == "issue_draft"
                else workplans.present(tx, actor, gate)
                if gate["kind"] == "work_plan"
                else reviews.present(tx, actor, gate)
            )
            if item:
                page.append(item)
                if len(page) == limit:
                    break
        if len(gates) < size:
            break
        cursor = gates[-1]["cursor"]
    return page


def logs(tx, actor, run_id, limit, before):
    actor.need("read")
    if run_id:
        read_task(tx, actor, tx.get("runs", actor.project, run_id)["task_id"])
    else:
        require(actor.kind == "user", "Specify a run", 403)
    return tx.all(
        "SELECT * FROM logs WHERE project_id=? AND (? IS NULL OR run_id=?) AND "
        "(?=0 OR seq<?) ORDER BY seq DESC LIMIT ?",
        actor.project,
        run_id,
        run_id,
        before,
        before,
        limit,
    )


def usage(tx, project):
    return tx.all(
        """SELECT t.agent_id,COUNT(*) AS runs,COUNT(r.usage) AS reported,
        SUM(json_extract(r.usage,'$.input_tokens')) AS input_tokens,
        SUM(json_extract(r.usage,'$.output_tokens')) AS output_tokens,
        SUM(json_extract(r.usage,'$.cost_usd')) AS cost_usd,
        COUNT(json_extract(r.usage,'$.cost_usd')) AS priced_runs
        FROM runs r JOIN tasks t ON t.id=r.task_id WHERE r.project_id=?
        GROUP BY t.agent_id ORDER BY runs DESC""",
        project,
    )


def summary(tx, pid, lease):
    stats = {
        r["status"]: r["n"]
        for r in tx.all(
            "SELECT status,COUNT(*) AS n FROM tasks WHERE "
            "project_id=? AND ownership='local' AND superseded_by IS NULL GROUP BY status",
            pid,
        )
    }
    counts = {}
    for name, table, condition in [
        ("approvals", "approvals", "status='pending'"),
        ("founder", "approvals", "status='pending' AND kind='founder'"),
        ("delivery_errors", "deliveries", "status IN ('dead','retry')"),
        ("subscriptions_expired", "subscriptions", "status='expired'"),
        ("connections", "connections", "status NOT IN ('connected','revoked')"),
        ("action_errors", "actions", "status IN ('failed','uncertain')"),
        ("incoming", "incoming", "status='pending'"),
    ]:
        counts[name] = tx.one(
            f"SELECT COUNT(*) AS n FROM {table} WHERE project_id=? AND {condition}", pid
        )["n"]
    return {
        "as_of": now(),
        "tasks": stats,
        "counts": counts,
        "workers": list_workers(tx, pid, lease),
        "usage": usage(tx, pid),
    }


def overview(tx, actor, lease):
    pid = actor.project
    by_day = tx.all(
        "SELECT date(created_at,'unixepoch') AS day,COUNT(*) AS created, "
        "SUM(status='succeeded') AS succeeded FROM tasks WHERE project_id=? AND ownership='local' AND created_at>=? "
        "GROUP BY day ORDER BY day",
        pid,
        now() - 14 * 86400,
    )
    checks = tx.one(
        """SELECT
        EXISTS(SELECT 1 FROM connections WHERE project_id=? AND status='connected') AS connected,
        EXISTS(SELECT 1 FROM receipts r JOIN events e ON e.id=r.event_id
               WHERE e.project_id=? AND e.type='connection.probe') AS receipt,
        EXISTS(SELECT 1 FROM runs r JOIN tasks t ON t.id=r.task_id
               WHERE r.project_id=? AND r.status='succeeded' AND r.accepted_at IS NOT NULL
               AND r.started_at IS NOT NULL AND t.result IS NOT NULL) AS completed
        """,
        pid,
        pid,
        pid,
    )
    return {
        "checks": checks,
        **summary(tx, pid, lease),
        "agents": list_agents(tx, pid, lease),
        "activity": feed(tx, actor, limit=12, descending=True),
        "recent": tasks(tx, actor, 8),
        "by_day": by_day,
        "last_backup": tx.meta("last_backup") if actor.admin else None,
    }
