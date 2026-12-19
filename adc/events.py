"""Transactional event ledger, explicit receipts and idempotency."""

from .db import Tx
from .identity import Actor
from .mcp_policy import grant_allowed
from .security import digest, json_text, now, redact, require, uid


def revoke_mcp_events(tx, principal):
    tx.sql(
        "UPDATE subscriptions SET status='revoked' WHERE principal=? "
        "AND protocol='mcp-events' AND status='active'",
        principal,
    )


def prune_mcp_events(tx):
    # OAuth access tokens rotate. Bind delivery to the live grant family and audience.
    tx.sql(
        """UPDATE subscriptions AS s SET status='revoked'
        WHERE s.protocol='mcp-events' AND s.status='active' AND NOT EXISTS (
         SELECT 1 FROM credentials c JOIN agents a ON a.id=s.agent_id AND a.project_id=s.project_id
         WHERE coalesce(c.family,c.id)=s.principal
         AND ((s.alert_provider IS NULL AND c.subject=s.agent_id AND c.alternate_subject IS NULL)
          OR (s.alert_provider=a.provider AND c.kind IN ('mcp','refresh')
              AND s.agent_id IN (c.subject,c.alternate_subject)
              AND EXISTS (SELECT 1 FROM alert_routes r WHERE r.agent_id=s.agent_id
                          AND r.project_id=s.project_id AND r.enabled=1 AND r.push=1)))
         AND c.project_id=s.project_id AND c.revoked_at IS NULL AND c.expires_at>?
         AND (c.kind='agent' OR (c.kind IN ('mcp','refresh') AND c.resource=?))
         AND a.enabled=1 AND EXISTS (SELECT 1 FROM json_each(a.permissions) WHERE value='inbox')
         AND EXISTS (SELECT 1 FROM json_each(c.scopes) WHERE value='inbox')
        )""",
        now(),
        tx.mcp_resource,
    )
    # A live OAuth family also needs a still-approved callback and matching role.
    for row in tx.all(
        """SELECT DISTINCT s.principal,s.project_id,c.subject,c.alternate_subject,c.scopes,o.redirects,
                   s.alert_provider
           FROM subscriptions s JOIN credentials c ON c.family=s.principal AND c.project_id=s.project_id
           LEFT JOIN oauth_clients o ON o.id=c.client_id
           WHERE s.protocol='mcp-events' AND s.status='active'
           AND c.kind IN ('mcp','refresh') AND c.revoked_at IS NULL AND c.expires_at>?""",
        now(),
    ):
        primary = tx.get("agents", row["project_id"], row["subject"])
        alternate = (
            tx.get("agents", row["project_id"], row["alternate_subject"])
            if row["alternate_subject"]
            else None
        )
        if (
            row["alert_provider"] and row["alert_provider"] not in tx.settings.personal_clients
        ) or not grant_allowed(tx.settings, row["redirects"] or [], primary, row["scopes"], alternate):
            revoke_mcp_events(tx, row["principal"])
    tx.sql(
        "UPDATE subscriptions SET previous_encrypted=NULL,rotate_until=NULL WHERE rotate_until<=?", now()
    )


def emit(tx: Tx, project, source, event_type, *, task=None, recipients=(), ledger_only=False, **data):
    targets = set(recipients)
    if task and not ledger_only:
        targets.update([task["agent_id"], task["requester"]])
    event = tx.add(
        "events",
        id=uid("evt"),
        project_id=project,
        type=event_type,
        at=now(),
        source=source,
        task_id=task["id"] if task else None,
        session_id=task["session_id"] if task else None,
        recipients=sorted(targets),
        data=redact(data),
    )
    if ledger_only:
        return event
    if targets:
        for sub in tx.all(
            "SELECT * FROM subscriptions WHERE project_id=? AND status='active' AND expires_at>?",
            project,
            now(),
        ):
            # A personal alert has its own subscription, never a wildcard webhook.
            if (event_type == "alert.created") != bool(sub["alert_provider"]):
                continue
            if sub["task_filter"] and sub["task_filter"] != event["task_id"]:
                continue
            if sub["agent_id"] in targets and (not sub["types"] or event_type in sub["types"]):
                tx.add(
                    "deliveries",
                    id=uid("del"),
                    project_id=project,
                    subscription_id=sub["id"],
                    event_id=event["id"],
                    status="pending",
                    next_at=now(),
                )
    if task:
        from .alerts import notify

        notify(tx, event, task)
    return event


def request_payload(body):
    """Keep 0.5 idempotency fingerprints when optional v1 fields are not used."""
    from .models import Decision, Progress, Task, Workflow

    data = body.model_dump()
    if isinstance(body, Task):
        for name, default in {
            "acceptance": "auto",
            "criteria": None,
            "lead_id": None,
            "composite": False,
            "due_at": None,
            "eta_at": None,
            "estimate": None,
            "goal": None,
            "scope": None,
            "distinct_tasks": [],
            "overlap_note": None,
        }.items():
            if data.get(name) == default:
                data.pop(name, None)
    if isinstance(body, Workflow):
        data["stages"] = [request_payload(stage) for stage in body.stages]
    if isinstance(body, Decision):
        if not body.distinct_from:
            data.pop("distinct_from", None)
        if not body.existing_issue:
            data.pop("existing_issue", None)
    if isinstance(body, Decision) and not body.revision:
        data.pop("revision", None)
    if isinstance(body, Progress) and not body.artifact:
        data.pop("artifact", None)
    return data


def record_once(tx: Tx, actor: Actor, key, operation, payload, fn):
    if not key:
        return fn()
    require(0 < len(key) <= 200, "Invalid idempotency key", 422)
    fingerprint = digest(json_text([operation, payload]))
    saved = tx.one(
        "SELECT * FROM idempotency WHERE project_id=? AND actor=? AND key=?",
        actor.project,
        actor.id,
        key,
    )
    if saved:
        require(saved["fingerprint"] == fingerprint, "Idempotency key used with another request")
        return saved["response"]
    response = fn()
    tx.add(
        "idempotency",
        project_id=actor.project,
        actor=actor.id,
        key=key,
        fingerprint=fingerprint,
        response=response,
        created_at=now(),
    )
    return response


def feed(tx, actor, after=0, limit=50, pending=False, task_id=None, descending=False):
    actor.need("inbox" if actor.kind == "agent" else "read")
    where = ["e.project_id=?"]
    params = [actor.id, actor.project]
    if after:
        where.append("e.seq<?" if descending else "e.seq>?")
        params.append(after)
    join = ""
    if actor.kind == "agent" or pending:
        join = "JOIN event_targets i ON i.project_id=e.project_id AND i.seq=e.seq "
        where.append("i.recipient=?")
        params.append(actor.id)
    if pending:
        where.append("r.at IS NULL")
        where.append(
            """NOT EXISTS (SELECT 1 FROM tasks t WHERE t.id=e.task_id
               AND t.ownership='released' AND t.pilot_id IS NOT NULL)"""
        )
        where.append(
            """(e.type<>'pilot.reserved' OR EXISTS(SELECT 1 FROM pilots p
              WHERE p.id=json_extract(e.data,'$.pilot_id') AND p.project_id=e.project_id
              AND p.status='reserved' AND p.paused_at IS NULL AND p.expires_at>?))"""
        )
        params.append(now())
        where.append(
            "NOT EXISTS (SELECT 1 FROM alerts n WHERE n.event_id=e.id AND n.retired_at IS NOT NULL)"
        )
    if actor.kind == "agent":
        from .pilots import private_coordinator

        if not private_coordinator(tx, actor):
            where.append("e.type<>'pilot.reserved'")
    if actor.kind == "agent" and not actor.mcp_identities:
        where.append("e.type<>'alert.created'")
    if task_id:
        where.append("e.task_id=?")
        params.append(task_id)
    order = "DESC" if descending else "ASC"
    return tx.all(
        f"SELECT e.*,r.at AS received_at FROM events e {join}LEFT JOIN receipts r "
        "ON e.id=r.event_id AND r.recipient=? WHERE "
        + " AND ".join(where)
        + f" ORDER BY e.seq {order} LIMIT ?",
        *params,
        min(200, max(1, limit)),
    )


def acknowledge(tx, actor, event_id):
    actor.need("inbox" if actor.kind == "agent" else "read")
    event = tx.get("events", actor.project, event_id)
    require(actor.id in event["recipients"], "Not the recipient", 403)
    if event["type"] == "pilot.reserved":
        from .pilots import private_coordinator

        require(private_coordinator(tx, actor), "Use a private organization requester key", 403)
        require(
            tx.one(
                """SELECT 1 FROM pilots WHERE id=? AND project_id=? AND status IN ('reserved','active')
                AND paused_at IS NULL AND (status='active' OR expires_at>?)""",
                event["data"]["pilot_id"],
                actor.project,
                now(),
            )
            or tx.one("SELECT 1 FROM receipts WHERE event_id=? AND recipient=?", event_id, actor.id),
            "This handoff is no longer open",
        )
    if event["task_id"]:
        require(
            not tx.one(
                "SELECT 1 FROM tasks WHERE id=? AND ownership='released' AND pilot_id IS NOT NULL",
                event["task_id"],
            )
            or tx.one("SELECT 1 FROM receipts WHERE event_id=? AND recipient=?", event_id, actor.id),
            "This pilot has already been released",
        )
    if event["type"] == "alert.created":
        from .alerts import require_client

        require_client(actor, allow_gateway=True)
        require(
            tx.one(
                "SELECT 1 FROM alerts n LEFT JOIN receipts r ON r.event_id=n.event_id AND r.recipient=n.recipient "
                "WHERE n.event_id=? AND n.recipient=? AND n.fetched_at IS NOT NULL "
                "AND (n.retired_at IS NULL OR r.at IS NOT NULL)",
                event_id,
                actor.id,
            ),
            "Use check_alerts to fetch this pending alert before acknowledging it",
        )
    if tx.sql("INSERT OR IGNORE INTO receipts VALUES (?,?,?)", event_id, actor.id, now()).rowcount:
        emit(
            tx,
            actor.project,
            actor.id,
            "event.received",
            event_id=event_id,
            related_task=event["task_id"],
        )
    return {"received": event_id}
