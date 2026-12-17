"""Private reverse messages and prospective task signals in separate account boundaries."""

from .events import emit, record_once
from .gemini import policy as gemini
from .mcp_policy import eligible
from .models import AlertRoute
from .security import now, redact, require

# Labels are server-defined. Never interpolate task titles, evidence, reasons or prompts.
SIGNALS = {
    "approval.requested": ("decision", "A personal task needs approval or review."),
    "blocker.opened": ("blocker", "A new blocker needs attention."),
    "task.failed": ("blocker", "A personal task failed."),
    "task.timed_out": ("blocker", "A personal task timed out."),
    "task.interrupted": ("blocker", "A personal task was interrupted."),
    "task.changes_requested": ("blocker", "A review requested changes."),
    "task.succeeded": ("completion", "A personal task succeeded."),
}
FLAGS = tuple(AlertRoute.model_fields)
EVENT = "alert.created"


def supported(tx, agent):
    if agent and agent["provider"] == "gemini-agent":
        return bool(gemini.active(tx, agent))
    return bool(
        agent
        and agent["provider"] in tx.settings.personal_clients
        and eligible(agent, {"inbox"}, agent["provider"])
    )


def route(tx, project, ident):
    row = tx.one(
        "SELECT a.*,r.peers,r.push FROM alert_routes r JOIN agents a ON a.id=r.agent_id "
        "AND a.project_id=r.project_id WHERE r.project_id=? AND r.agent_id=? AND r.enabled=1",
        project,
        ident,
    )
    return row if supported(tx, row) else None


def require_client(actor, *, allow_gateway=False):
    actor.need("inbox")
    require(
        actor.kind == "agent"
        and (
            actor.id in dict(actor.mcp_identities).values() or (allow_gateway and actor.gateway_executor)
        ),
        "Use the authorized coordinator connection",
        403,
    )


def owner(actor):
    actor.human()
    actor.need("manage")
    require(actor.interactive and actor.role == "owner", "Sign in as project owner", 403)


def stop_push(tx, agent_id):
    # An opt-out expires these leases without affecting dedicated adc.inbox subscriptions.
    tx.sql(
        "UPDATE subscriptions SET status='expired' WHERE agent_id=? AND alert_provider IS NOT NULL "
        "AND status='active'",
        agent_id,
    )


def disable(tx, agent_id):
    tx.sql(
        "UPDATE alert_routes SET enabled=0,peers=0,decisions=0,blockers=0,completions=0,push=0,"
        "last_checked=NULL,requested_host=NULL,requested_at=NULL,updated_at=? WHERE agent_id=?",
        now(),
        agent_id,
    )
    tx.sql("UPDATE alerts SET retired_at=? WHERE recipient=? AND retired_at IS NULL", now(), agent_id)
    stop_push(tx, agent_id)


def configure(tx, actor, ident, settings, *, initialize=False):
    if initialize:
        require(actor.id == "host" and settings.enabled, "Only initialize a new enabled route")
    else:
        owner(actor)
    agent = tx.get("agents", actor.project, ident)
    if settings.enabled:
        require(
            supported(tx, agent),
            "Choose a personal MCP coordinator or a bound organization Gemini Agent with inbox",
            422,
        )
        if agent["boundary"] == "organization":
            require(
                not settings.peers and not settings.push,
                "Gemini accepts owner notes and checks its own task alerts only",
                422,
            )
        require(
            not settings.peers or "dispatch" in agent["permissions"],
            "Peer messaging requires dispatch",
            422,
        )
    elif any(settings.model_dump(exclude={"enabled"}).values()):
        require(False, "Turn off all options when disabling a route", 422)
    existing = tx.one("SELECT * FROM alert_routes WHERE agent_id=?", ident)
    values = settings.model_dump()
    if not existing:
        tx.add("alert_routes", agent_id=ident, project_id=actor.project, updated_at=now(), **values)
    else:
        require(not initialize, "Edit an existing alert route on the private dashboard")
        if not settings.enabled:
            disable(tx, ident)
        else:
            tx.sql(
                "UPDATE alert_routes SET enabled=1,peers=?,decisions=?,blockers=?,completions=?,"
                "push=?,updated_at=? WHERE agent_id=?",
                settings.peers,
                settings.decisions,
                settings.blockers,
                settings.completions,
                settings.push,
                now(),
                ident,
            )
            if not settings.push:
                stop_push(tx, ident)
                tx.sql(
                    "UPDATE alert_routes SET requested_host=NULL,requested_at=NULL WHERE agent_id=?",
                    ident,
                )
            # Do not resurrect old pending items when a category is enabled again.
            tx.sql(
                """UPDATE alerts SET retired_at=? WHERE recipient=? AND retired_at IS NULL AND
                ((kind='decision' AND NOT ?) OR (kind='blocker' AND NOT ?) OR
                 (kind='completion' AND NOT ?) OR (kind='message' AND sender IN
                    (SELECT id FROM agents WHERE project_id=?) AND NOT ?))""",
                now(),
                ident,
                settings.decisions,
                settings.blockers,
                settings.completions,
                actor.project,
                settings.peers,
            )
    emit(tx, actor.project, actor.id, "alert.route_updated", agent_id=ident, **values)
    return {"agent_id": ident, **values}


def enqueue(tx, project, recipient, sender, kind, code, *, text=None, **details):
    hint = emit(tx, project, "system", EVENT, recipients=[recipient])
    key = hint["id"]
    tx.add(
        "alerts",
        project_id=project,
        recipient=recipient,
        sender=sender,
        event_id=key,
        created_at=hint["at"],
        kind=kind,
        code=code,
        encrypted=tx.vault.seal(key, {"text": text}) if text is not None else None,
        **details,
    )
    return {"event_id": key, "recipient_id": recipient, "project_id": project, "created_at": hint["at"]}


def notify(tx, event, task):
    code = event["type"]
    if (
        code not in SIGNALS
        or task["ownership"] != "local"
        or task.get("source_json") is not None
        or task.get("external_key")
        or task.get("superseded_by")
    ):
        return
    project = event["project_id"]
    kind, _ = SIGNALS[code]
    executor = tx.get("agents", project, task["agent_id"])
    if executor["connection_id"]:
        return
    for agent in tx.all(
        f"SELECT a.* FROM alert_routes r JOIN agents a ON a.id=r.agent_id AND a.project_id=r.project_id "
        f"WHERE r.project_id=? AND r.enabled=1 AND r.{kind}s=1 AND a.boundary=?",
        project,
        executor["boundary"],
    ):
        if agent["boundary"] == "organization":
            pin = gemini.active(tx, agent)
            if not pin or agent["id"] != task["requester"] or pin["executor_id"] != task["agent_id"]:
                continue
        elif not supported(tx, agent):
            continue
        enqueue(
            tx,
            project,
            agent["id"],
            "system",
            kind,
            code,
            task_id=task["id"],
            origin_event=event["id"],
            approval_id=event["data"].get("approval_id"),
            followup_id=event["data"].get("item_id"),
        )


def peer(tx, actor):
    require_client(actor)
    actor.need("dispatch")
    own = route(tx, actor.project, actor.id)
    require(own and own["peers"], "Enable peer messages for this identity first", 403)


def recipients(tx, actor):
    peer(tx, actor)
    return [
        {k: a[k] for k in ("project_id", "id", "provider", "name")}
        for a in tx.all(
            "SELECT a.* FROM alert_routes r JOIN agents a ON r.agent_id=a.id AND a.project_id=r.project_id "
            "WHERE a.project_id=? AND r.enabled=1 AND r.peers=1 AND a.id<>? ORDER BY a.name",
            actor.project,
            actor.id,
        )
        if a["boundary"] == "personal" and supported(tx, a) and "dispatch" in a["permissions"]
    ]


def send(tx, actor, body):
    human = actor.kind == "user"
    if human:
        owner(actor)
    else:
        peer(tx, actor)

    def deliver():
        target = route(tx, actor.project, body.recipient_id)
        require(
            target
            and actor.id != target["id"]
            and (
                human
                or (
                    target["boundary"] == "personal"
                    and target["peers"]
                    and "dispatch" in target["permissions"]
                )
            ),
            "Choose an eligible recipient in this project",
            403,
        )
        require(
            redact(body.text) == body.text, "Remove credentials and secret links from the message", 422
        )
        require(not any(ord(c) < 32 and c not in "\n\t\r" for c in body.text), "Invalid message", 422)
        # Bound accidental exchanges between agents without limiting acknowledgements.
        if not human:
            count = tx.one(
                "SELECT count(*) AS n FROM alerts WHERE project_id=? AND sender=? AND created_at>?",
                actor.project,
                actor.id,
                now() - 60,
            )["n"]
            require(count < 10, "Too many messages. Pause before sending another.", 429)
        return enqueue(
            tx, actor.project, body.recipient_id, actor.id, "message", "message", text=body.text
        )

    return record_once(tx, actor, body.request_id, "send_message", body.model_dump(), deliver)


def status(tx, actor, event_id):
    require_client(actor)
    actor.need("dispatch")
    row = tx.one(
        """SELECT n.event_id,n.recipient AS recipient_id,n.created_at,n.fetched_at,n.retired_at,r.at AS received_at
        FROM alerts n LEFT JOIN receipts r ON r.event_id=n.event_id AND r.recipient=n.recipient
        WHERE n.project_id=? AND n.sender=? AND n.kind='message' AND n.event_id=?""",
        actor.project,
        actor.id,
        event_id,
    )
    require(row, "Message not found", 404)
    return row


def check(tx, actor, body):
    require_client(actor, allow_gateway=True)
    active = route(tx, actor.project, actor.id)
    result = {
        "project_id": actor.project,
        "recipient_id": actor.id,
        "enabled": bool(active),
        "items": [],
        "pending": 0,
        "has_more": False,
    }
    if not active:
        return result
    tx.sql("UPDATE alert_routes SET last_checked=? WHERE agent_id=?", now(), actor.id)
    base = """ FROM alerts n JOIN events e ON e.id=n.event_id
        LEFT JOIN receipts r ON r.event_id=n.event_id AND r.recipient=n.recipient
        LEFT JOIN agents a ON a.id=n.sender AND a.project_id=n.project_id
        LEFT JOIN tasks t ON t.id=n.task_id AND t.project_id=n.project_id
        LEFT JOIN agents x ON x.id=t.agent_id AND x.project_id=n.project_id
        WHERE n.project_id=? AND n.recipient=? AND n.retired_at IS NULL AND r.at IS NULL"""
    result["pending"] = tx.one("SELECT count(*) AS n" + base, actor.project, actor.id)["n"]
    rows = tx.all(
        "SELECT n.*,e.seq,a.provider AS sender_provider,t.requester,t.agent_id,x.provider AS executor"
        + base
        + " AND e.seq>? AND (? IS NULL OR n.event_id=?) ORDER BY e.seq LIMIT ?",
        actor.project,
        actor.id,
        body.after,
        body.event_id,
        body.event_id,
        body.limit + 1,
    )
    result["has_more"] = len(rows) > body.limit
    for row in rows[: body.limit]:
        item = {k: row[k] for k in ("event_id", "created_at", "seq", "kind", "code")}
        if row["kind"] == "message":
            item["from_provider"] = row["sender_provider"] or "owner"
            if row["sender_provider"]:
                item["sender_id"] = row["sender"]
            item["untrusted_text"] = tx.vault.open(row["event_id"], row["encrypted"])["text"]
        else:
            item["summary"] = SIGNALS[row["code"]][1]
            if actor.gateway_executor:
                item["summary"] = item["summary"].replace("personal task", "task you requested")
            item["executor_provider"] = row["executor"]
            item["task_ref"] = row["task_id"][-8:]
            if actor.id in {row["requester"], row["agent_id"]}:
                item["task_id"] = row["task_id"]
        if row["fetched_at"] is None:
            tx.sql("UPDATE alerts SET fetched_at=? WHERE event_id=?", now(), row["event_id"])
        result["items"].append(item)
    return result


def dashboard(tx, actor, before=0, limit=30):
    owner(actor)
    routes = []
    for agent in tx.all(
        """SELECT a.*,r.enabled AS listening,r.peers,r.decisions,r.blockers,r.completions,r.push,
        r.last_checked,r.requested_host,r.requested_at,
        (SELECT count(*) FROM alerts n WHERE n.recipient=a.id AND n.retired_at IS NULL
          AND NOT EXISTS(SELECT 1 FROM receipts WHERE event_id=n.event_id AND recipient=a.id)) AS pending,
        (SELECT max(s.expires_at) FROM subscriptions s WHERE s.agent_id=a.id AND
         s.alert_provider=a.provider AND s.status='active' AND s.expires_at>?) AS lease_until
        FROM agents a LEFT JOIN alert_routes r ON r.agent_id=a.id
        WHERE a.project_id=? AND (a.boundary='personal' OR EXISTS(
          SELECT 1 FROM gemini_bindings g WHERE g.agent_id=a.id AND g.project_id=a.project_id
        )) AND a.role='coordinator'
        AND a.adapter='external' ORDER BY a.provider,a.name""",
        now(),
        actor.project,
    ):
        if not supported(tx, agent) and agent["listening"] is None:
            continue
        routes.append(
            {
                **{
                    k: agent[k]
                    for k in (
                        "id",
                        "name",
                        "provider",
                        "boundary",
                        "pending",
                        "last_checked",
                        "requested_host",
                        "requested_at",
                        "lease_until",
                    )
                },
                "available": supported(tx, agent),
                "can_send": agent["boundary"] == "personal" and "dispatch" in agent["permissions"],
                "settings": {k: bool(agent["listening" if k == "enabled" else k]) for k in FLAGS},
            }
        )
    # Only delivery metadata goes to the owner. The note belongs to its intended endpoint.
    items = tx.all(
        """SELECT e.seq,n.event_id,n.recipient AS recipient_id,n.created_at,n.kind,n.code,n.task_id,
        n.fetched_at,n.retired_at,r.at AS received_at,coalesce(a.provider,
          CASE WHEN n.kind='message' THEN 'owner' ELSE 'system' END) AS sender,
        (SELECT max(d.delivered_at) FROM deliveries d WHERE d.event_id=n.event_id) AS delivered_at,
        (SELECT d.status FROM deliveries d WHERE d.event_id=n.event_id ORDER BY d.rowid DESC LIMIT 1)
        AS transport FROM alerts n JOIN events e ON e.id=n.event_id
        LEFT JOIN agents a ON a.id=n.sender AND a.project_id=n.project_id
        LEFT JOIN receipts r ON r.event_id=n.event_id AND r.recipient=n.recipient
        WHERE n.project_id=? AND (?=0 OR e.seq<?) ORDER BY e.seq DESC LIMIT ?""",
        actor.project,
        before,
        before,
        limit + 1,
    )
    return {
        "routes": routes,
        "items": items[:limit],
        "has_more": len(items) > limit,
        "hosts_configured": bool(tx.settings.mcp_event_hosts),
    }
