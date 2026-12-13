"""Local day windows and optional, count-only reporting to a pinned project channel."""

import re

from . import desk
from .events import emit
from .followup import OPEN_INTERNAL
from .security import digest, json_text, now, require, uid
from .threads import WAIT

PLANNED = "((t.due_at>=:start AND t.due_at<:end) OR (t.eta_at>=:start AND t.eta_at<:end))"
STARTED = """EXISTS(SELECT 1 FROM runs j WHERE j.task_id=t.id AND j.started_at>=:start AND j.started_at<:end)"""
FINISHED = """EXISTS(SELECT 1 FROM runs j WHERE j.task_id=t.id AND j.status='succeeded' AND j.ended_at>=:start AND j.ended_at<:end)"""
DELIVERED = """EXISTS(SELECT 1 FROM events e WHERE e.task_id=t.id AND e.type='task.succeeded'
               AND e.at>=:start AND e.at<:end AND json_extract(e.data,'$.run_id')=t.current_run)"""
BLOCKERS = f"EXISTS(SELECT 1 FROM followups WHERE task_id=t.id AND {OPEN_INTERNAL})"
UNCONFIRMED = """(t.status='succeeded' AND r.status='succeeded' AND CASE
 WHEN json_extract(t.source_json,'$.incoming') IS NOT NULL THEN t.writeback=1 AND NOT EXISTS(
 SELECT 1 FROM actions a WHERE (a.task_id=t.id OR (a.update_task_id=t.id AND a.phase='delivery')) AND a.status='succeeded'
 AND a.connection_id=json_extract(t.source_json,'$.connection_id')
 AND NOT EXISTS(SELECT 1 FROM incoming i WHERE i.first_action=a.id)
 AND (SELECT json_extract(x.data,'$.state') FROM events x WHERE x.type='reply.checked'
 AND x.project_id=t.project_id AND json_extract(x.data,'$.action_id')=a.id ORDER BY x.seq DESC LIMIT 1)='matched')
 ELSE NOT EXISTS (SELECT 1 FROM events e JOIN receipts rc ON rc.event_id=e.id AND rc.recipient=t.requester
 WHERE e.project_id=t.project_id AND e.task_id=t.id AND e.type='task.succeeded'
 AND json_extract(e.data,'$.run_id')=r.id) END)"""
RISK = f"""({desk.OVERDUE} OR ({desk.OPEN} AND ((t.due_at IS NOT NULL AND t.eta_at>t.due_at) OR t.eta_at<:at)))"""
TOMORROW = f"""({desk.OPEN} AND (t.priority=10 OR t.due_at<:tomorrow_end OR t.eta_at<:tomorrow_end))"""
CHECKS = f"""(t.status IN ('interrupted','failed','changes_requested','timed_out','blocked')
 OR (t.status='running' AND (NOT {desk.ACTIVE} OR (s.external_id IS NULL AND s.checkpoint IS NULL)))
 OR (t.status='dispatched' AND r.lease_until<=:at) OR
 (t.status='succeeded' AND json_extract(t.source_json,'$.incoming') IS NOT NULL AND t.writeback=0)
 OR (t.status IN ('queued','blocked','awaiting_approval') AND {WAIT}) OR {BLOCKERS})"""
VIEWS = dict(
    planned=PLANNED,
    started=STARTED,
    completed=FINISHED,
    delivered=DELIVERED,
    risk=RISK,
    review="t.status='awaiting_review'",
    checks=CHECKS,
    unconfirmed=UNCONFIRMED,
    blockers=BLOCKERS,
    tomorrow=TOMORROW,
)


def preview(tx, actor, zone, view, before, limit):
    page = desk.board(tx, actor, view, zone, before, limit, views=VIEWS)
    _, start, end, _ = desk.timing(page["day"], zone)
    for item in page["items"]:
        item["day_runs"] = tx.all(
            "SELECT id,attempt,session_id,status,accepted_at,started_at,ended_at,usage "
            "FROM runs WHERE project_id=? AND task_id=? AND ((started_at>=? AND started_at<?) "
            "OR (ended_at>=? AND ended_at<?)) ORDER BY attempt DESC LIMIT 25",
            actor.project,
            item["id"],
            start,
            end,
            start,
            end,
        )
        item["open_blocker"] = tx.one(
            f"SELECT id,status,lead_id,resolver,updated_at FROM followups WHERE task_id=? AND {OPEN_INTERNAL}",
            item["id"],
        )
    page["pending_intake"] = tx.one(
        "SELECT COUNT(*) AS n FROM incoming WHERE project_id=? AND status='pending'", actor.project
    )["n"]
    page["local_only"] = True
    return page


def eligible(conn):
    config = conn["config"]
    return bool(
        conn["status"] == "connected"
        and conn["provider"] == "slack"
        and conn["identity"]
        and re.fullmatch(r"C[A-Z0-9]{5,31}", config.get("channel") or "")
        and {"message.post", "messages.list"} <= set(config.get("operations", []))
    )


def channel(tx, actor, connection_id, zone):
    actor.need("manage")
    require(actor.interactive, "Use an interactive owner session", 403)
    conn = tx.get("connections", actor.project, connection_id)
    require(
        eligible(conn),
        "Select a verified Slack connection pinned to a project channel with readback",
        403,
    )
    at = now()
    day, start, end, tomorrow = desk.timing(None, zone)
    target = conn["config"]["channel"]
    fields = {
        "day": day.isoformat(),
        "zone": zone,
        "connection_id": conn["id"],
        "boundary": conn["boundary"],
        "channel": target,
        "identity": conn["identity"],
    }
    params = dict(
        pid=actor.project,
        tid=None,
        viewer=actor.id,
        start=start,
        end=end,
        tomorrow_end=tomorrow,
        at=at,
        boundary=conn["boundary"],
    )
    counts = tx.db.execute(
        "SELECT "
        + ",".join(f'COUNT(*) FILTER (WHERE {cond}) AS "{key}"' for key, cond in VIEWS.items())
        + " "
        + desk.BASE
        + " AND EXISTS (SELECT 1 FROM agents a WHERE a.id=t.agent_id AND a.boundary=:boundary)",
        params,
    ).fetchone()
    # Only fixed labels, a validated time zone and boundary-scoped counts can leave ADC.
    text = (
        f"ADC daily summary · {day} · {zone}\n"
        f"Planned {counts['planned']} · Started {counts['started']} · Run completed {counts['completed']} · Delivered {counts['delivered']}\n"
        f"At risk {counts['risk']} · Delivery review {counts['review']} · Open blockers {counts['blockers']} · Unconfirmed {counts['unconfirmed']}\n"
        f"Tomorrow and carryover {counts['tomorrow']}"
    )
    latest = tx.one(
        "SELECT a.id,a.status,r.fingerprint FROM channel_reports r JOIN actions a ON a.id=r.action_id "
        "WHERE r.project_id=? AND r.connection_id=? AND r.day=? ORDER BY r.rowid DESC LIMIT 1",
        actor.project,
        conn["id"],
        day.isoformat(),
    )
    return {
        **fields,
        "text": text,
        "fingerprint": digest(json_text([fields, text])),
        "previous": latest,
        "can_request": not latest or latest["status"] in {"cancelled", "rejected", "not_applied"},
    }


def request_channel(tx, actor, body):
    from .integrations import queue_action

    data = channel(tx, actor, body.connection_id, body.zone)
    require(
        body.fingerprint == data["fingerprint"],
        "The summary or channel changed. Review a fresh preview.",
    )
    require(
        data["can_request"] and (data["previous"] or {}).get("id") == body.previous,
        "A report request exists. Inspect its exact delivery status first.",
    )
    conn = tx.get("connections", actor.project, body.connection_id)
    action = queue_action(
        tx, actor, conn, "message.post", {"channel": data["channel"], "text": data["text"]}
    )
    receipt = tx.add(
        "channel_reports",
        id=uid("rep"),
        project_id=actor.project,
        connection_id=body.connection_id,
        day=data["day"],
        zone=data["zone"],
        boundary=conn["boundary"],
        channel=data["channel"],
        actor_identity=conn["identity"],
        fingerprint=body.fingerprint,
        requested_by=actor.id,
        action_id=action["id"],
        created_at=now(),
    )
    emit(tx, actor.project, actor.id, "daily.requested", report_id=receipt["id"], action_id=action["id"])
    return dict(id=receipt["id"], action_id=action["id"], status=action["status"])


def valid_channel(tx, conn, action):
    report = tx.one("SELECT * FROM channel_reports WHERE action_id=?", action["id"])
    if not report:
        return True
    if not eligible(conn):
        return False
    fields = {
        "day": report["day"],
        "zone": report["zone"],
        "connection_id": conn["id"],
        "boundary": conn["boundary"],
        "channel": conn["config"]["channel"],
        "identity": conn["identity"],
    }
    return (
        report["project_id"] == conn["project_id"]
        and report["connection_id"] == conn["id"]
        and report["boundary"] == conn["boundary"]
        and report["actor_identity"] == conn["identity"]
        and report["channel"] == action["params"]["channel"] == fields["channel"]
        and digest(json_text([fields, action["params"]["text"]])) == report["fingerprint"]
        and set(action["params"]) == {"channel", "text"}
        and action["operation"] == "message.post"
    )
