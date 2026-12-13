"""Project workbench. Scheduling, upstream state and execution are separate observations."""

from datetime import UTC, date, datetime, timedelta
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from . import drafts, replies
from .events import emit
from .orchestrator import read_task
from .security import now, require

SAMPLE_SECONDS = 3600
OPEN = "t.status NOT IN ('succeeded','cancelled','rejected')"
URGENT = f"({OPEN} AND t.priority=10)"
OVERDUE = f"({OPEN} AND t.due_at IS NOT NULL AND t.due_at<:at)"
WATCHED = "w.task_id IS NOT NULL"
WATCH_JOIN = (
    "LEFT JOIN task_watches w ON w.project_id=t.project_id AND w.task_id=t.id AND w.user_id=:viewer"
)


def issue_url(value):
    try:
        parsed = urlsplit(value or "")
        if (
            parsed.scheme == "https"
            and parsed.hostname == "linear.app"
            and parsed.netloc == "linear.app"
            and not parsed.query
            and not parsed.fragment
            and "\\" not in value
            and not any(char.isspace() for char in value)
        ):
            return value
    except (ValueError, TypeError, AttributeError):
        pass
    return None


def source_ref(tx, task):
    row = tx.one(
        "SELECT connection_id,issue,creation_action FROM source_links WHERE task_id=? AND project_id=?",
        task["id"],
        task["project_id"],
    )
    if row:
        return row
    src = task.get("source_json") or {}
    if not isinstance(src, dict) or not all(
        isinstance(src.get(k), str) and src[k] for k in ("connection_id", "issue")
    ):
        return None
    return {k: src[k] for k in ("connection_id", "issue")}


def bind_source(tx, actor, task_id, action_id):
    require(actor.interactive, "Use an interactive owner session", 403)
    task = read_task(tx, actor, task_id)
    require(task["ownership"] == "local" and not task["superseded_by"], "Choose current local work")
    action = tx.get("actions", actor.project, action_id)
    conn = tx.get("connections", actor.project, action["connection_id"])
    agent = tx.get("agents", actor.project, task["agent_id"])
    created = action["operation"] == "issue.create"
    result = action["result"] or {}
    require(
        (created or action["operation"] == "issue.read")
        and action["status"] == "succeeded"
        and conn["provider"] == "linear"
        and conn["status"] == "connected"
        and agent["boundary"] == conn["boundary"]
        and result,
        "Choose a successful Linear read or verified creation in the same account boundary",
        403,
    )
    if created:
        report = replies.latest(tx, actor.project, action=action_id)
        require(
            report and report["state"] == "matched" and drafts.can_verify(tx, action),
            "Verify the issue from its original author grant before linking",
            403,
        )
        draft = tx.get("issue_drafts", actor.project, action["params"]["draft_id"])
        require(
            draft["material"].get("source_task") in (None, task_id),
            "This creation was reviewed for a different task",
            403,
        )
        result = result.get("issue") or {}
    require(result.get("id"), "No original issue in the receipt", 403)
    issue = result["id"]
    link = source_ref(tx, task)
    require(
        not link
        or (
            link["connection_id"] == conn["id"]
            and link["issue"] in (issue, result.get("identifier"))
            and (not created or "creation_action" not in link or link["creation_action"] == action_id)
        ),
        "Preserve the original linked issue",
    )
    inserted = tx.sql(
        "INSERT OR IGNORE INTO source_links(project_id,task_id,connection_id,issue,linked_by,created_at,creation_action)"
        " VALUES(?,?,?,?,?,?,?)",
        actor.project,
        task_id,
        conn["id"],
        issue,
        actor.id,
        now(),
        action_id if created else None,
    )
    if not inserted.rowcount:
        return source_sample(tx, task, now())
    emit(
        tx, actor.project, actor.id, "task.source_linked", task=task, issue=issue, action_id=action["id"]
    )
    return source_sample(tx, task, now())


def source_sample(tx, task, at):
    link = source_ref(tx, task)
    if not link:
        return None
    pid = task["project_id"]
    cid = link["connection_id"]
    issue = link["issue"]
    conn = tx.one(
        "SELECT status FROM connections WHERE project_id=? AND id=? AND provider='linear'", pid, cid
    )
    if not conn:
        return None
    # Pull from the ADC ledger only. Loading the dashboard never contacts a provider.
    read = tx.one(
        """SELECT id,updated_at AS at,json_extract(result,'$.state.type') AS state,
                   json_extract(result,'$.url') AS url,'issue.read' AS method FROM actions
                  WHERE project_id=? AND connection_id=? AND operation='issue.read' AND status='succeeded'
                  AND (json_extract(result,'$.id')=? OR json_extract(result,'$.identifier')=?)
                  ORDER BY updated_at DESC,rowid DESC LIMIT 1""",
        pid,
        cid,
        issue,
        issue,
    )
    event = tx.one(
        """SELECT id,at,json_extract(source_json,'$.issue_state') AS state,
                 COALESCE(json_extract(source_json,'$.issue_url'),json_extract(source_json,'$.url')) AS url,
                 kind AS method FROM incoming WHERE project_id=? AND connection_id=?
                 AND json_extract(source_json,'$.issue')=?
                 AND (kind LIKE 'issue.%' OR kind IN ('session.created','session.prompted'))
                 AND json_extract(source_json,'$.issue_state') IS NOT NULL
                 ORDER BY at DESC,rowid DESC LIMIT 1""",
        pid,
        cid,
        issue,
    )
    obs = max((x for x in (event, read) if x), key=lambda x: x["at"], default={})
    coverage = (
        "unavailable"
        if conn["status"] != "connected"
        else "missing"
        if not obs.get("state")
        else "stale"
        if obs["at"] + SAMPLE_SECONDS <= at
        else "recent"
    )
    url = issue_url(obs.get("url"))
    if created := link.get("creation_action"):
        item = tx.get("actions", pid, created)
        report = replies.latest(tx, pid, action=created) or {}
        # A creation check proves content at a point in time. It never supplies a current status.
        link["creation"] = {
            "state": report.get("state") if drafts.can_verify(tx, item) else "unavailable",
            "at": report.get("at"),
        }
        url = url or issue_url(item["result"]["issue"].get("url"))
    return {**link, **obs, "coverage": coverage, "url": url}


def timing(day, zone):
    try:
        tz = ZoneInfo(zone)
    except (ValueError, ZoneInfoNotFoundError):
        require(False, "Choose an IANA time zone", 422)
    local = datetime.fromtimestamp(now(), UTC).astimezone(tz)
    start = day or local.date()
    require(date(1970, 1, 1) <= start <= date(9999, 12, 28), "Date outside report range", 422)
    boundaries = [
        int(datetime.combine(start + timedelta(days=i), datetime.min.time(), tzinfo=tz).timestamp())
        for i in range(3)
    ]
    return start, *boundaries


def signals(row, at):
    running = (
        row["status"] == "running"
        and bool(row.get("started_at"))
        and row["run_state"] == "running"
        and not row["ended_at"]
        and row["deadline"] > at
        and row["lease_until"] > at
    )
    bound = bool(row["bound_session"])
    if running:
        state = "running" if bound else "unbound"
    elif row["status"] == "running":
        state = "expired"
    elif row.get("ended_at") and row.get("started_at"):
        state = "ended"
    elif row["status"] == "cancelling":
        state = "stopping"
    else:
        state = "not_started"
    row.update(
        running=running,
        execution_state=state,
        bound_session=bound,
        late=not row.get("superseded_by")
        and row["status"] not in {"succeeded", "cancelled", "rejected"}
        and bool(row["due_at"] and row["due_at"] < at),
        urgent=not row.get("superseded_by")
        and row["priority"] == 10
        and row["status"] not in {"succeeded", "cancelled", "rejected"},
    )


def decorate(tx, row, at):
    signals(row, at)
    row["source"] = source_sample(tx, row, at)
    src = row["source"] or {}
    row["mismatch"] = src.get("coverage") == "recent" and (
        (src.get("state") == "started" and not row["running"])
        or (src.get("state") == "completed" and row["status"] != "succeeded")
        or (src.get("state") in {"unstarted", "backlog", "canceled"} and row["running"])
    )
    row["dependencies"] = tx.all(
        "SELECT t.id,t.title,t.status FROM tasks t JOIN dependencies d ON t.id=d.depends_on "
        "WHERE d.task_id=? ORDER BY t.rowid",
        row["id"],
    )
    if row["last_seq"] is not None:
        row["changes"] = tx.all(
            "SELECT seq,type,at FROM events WHERE task_id=? AND seq>? ORDER BY seq DESC LIMIT 5",
            row["id"],
            row["last_seq"],
        )
    from .followup import HOLD, completion
    from .threads import WAIT

    row["thread_wait"] = bool(tx.one(f"SELECT 1 FROM tasks t WHERE t.id=? AND {WAIT}", row["id"]))
    row["receipt"] = completion(tx, row)
    row["held"] = bool(tx.one(f"SELECT 1 FROM followups WHERE task_id=? AND {HOLD}", row["id"]))
    row.pop("source_json", None)
    return row


HISTORY = f"""FROM tasks t
    LEFT JOIN runs r ON r.id=t.current_run AND r.task_id=t.id
    JOIN sessions s ON s.id=t.session_id
    {WATCH_JOIN}
    WHERE t.project_id=:pid AND t.ownership='local'"""
CURRENT = "t.superseded_by IS NULL"
BASE = HISTORY + " AND " + CURRENT
ACTIVE = "(t.status='running' AND r.status='running' AND r.started_at IS NOT NULL AND r.ended_at IS NULL AND r.lease_until>:at AND r.deadline>:at)"
TRACKED = "(w.last_seq IS NOT NULL AND EXISTS(SELECT 1 FROM events e WHERE e.task_id=t.id AND e.seq>w.last_seq))"
CHECK = f"({OPEN} AND ({OVERDUE} OR {URGENT}))"
IN_PROGRESS = "(t.status IN ('accepted','running','cancelling','dispatched','awaiting_review'))"
WINDOW = "(r.started_at>=:start AND r.started_at<:end)"
VIEWS = {
    "open": OPEN,
    "running": ACTIVE,
    "attention": CHECK,
    "watching": WATCHED,
    "changes": TRACKED,
    "progress": IN_PROGRESS,
    "all": "1",
    "today": f"({WINDOW} OR {IN_PROGRESS} OR (t.updated_at>=:start AND t.updated_at<:end))",
}


def board(tx, actor, view, zone, before, limit, task_id=None, *, views=None):
    views = views or VIEWS
    require(view in views, "Unknown workbench view", 422)
    at = now()
    day, start, end, tomorrow_end = timing(None, zone)
    params = dict(
        pid=actor.project,
        viewer=actor.id,
        before=before,
        limit=limit + 1,
        at=at,
        start=start,
        end=end,
        tomorrow_end=tomorrow_end,
        tid=task_id,
    )
    # A watch remains attached to the old ID until its user has seen the replacement.
    # Never silently follow another ID or count a returned revision as current work.
    counts = {
        name: cond if name in ("watching", "changes") else f"({CURRENT} AND ({cond}))"
        for name, cond in {**views, "urgent": URGENT, "overdue": OVERDUE}.items()
    }
    selected = views[view] if task_id else counts[view]
    summary = tx.db.execute(
        "SELECT "
        + ",".join(f'COUNT(*) FILTER (WHERE {cond}) AS "{name}"' for name, cond in counts.items())
        + " "
        + HISTORY,
        params,
    ).fetchone()
    rows = tx.db.execute(
        f"""SELECT t.rowid AS cursor,t.id,t.project_id,t.title,t.status,t.priority,t.superseded_by,
          t.created_at,t.updated_at,t.due_at,t.eta_at,t.estimate,t.goal,t.scope,t.plan_version,
          t.current_run,t.agent_id,t.worker_id,t.model,t.session_id,t.source_json,t.reason,t.requester,t.writeback,
          t.review_level,r.status AS run_state,r.attempt,r.dispatched_at,r.accepted_at,
          r.started_at,r.ended_at,r.lease_until,r.deadline,r.usage,s.link,
          (s.external_id IS NOT NULL OR s.checkpoint IS NOT NULL) AS bound_session,
          (SELECT MAX(at) FROM logs l WHERE l.run_id=r.id) AS last_log_at,
          (SELECT substr(message,1,300) FROM logs l WHERE l.run_id=r.id ORDER BY seq DESC LIMIT 1) AS progress,
          w.last_seq,w.watched_at,w.seen_at,
          COALESCE((SELECT MAX(seq) FROM events e WHERE e.task_id=t.id),0) AS latest_seq,
          (SELECT COUNT(*) FROM events e WHERE e.task_id=t.id AND e.seq>w.last_seq) AS unread
          {HISTORY} AND ({selected}) AND (:before=0 OR t.rowid<:before)
          AND (:tid IS NULL OR t.id=:tid) ORDER BY t.rowid DESC LIMIT :limit""",
        params,
    ).fetchall()
    return {
        "as_of": at,
        "day": day,
        "zone": zone,
        "counts": summary,
        "items": [decorate(tx, row, at) for row in rows[:limit]],
        "before": rows[limit - 1]["cursor"] if len(rows) > limit else None,
    }
