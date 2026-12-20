"""Project-scoped, read-only evidence for clients that connect to ADC."""

from collections import defaultdict

from .db import Tx
from .gemini import policy as gemini
from .mcp_policy import CONTACT_SCOPE, grant_allowed
from .security import now


def client_access(tx: Tx, project: str, agents: list, lease: int, *, execution_only=False):
    """Summarize access without exposing credential records or merging distinct grants."""
    at = now()
    clients = {a["id"]: a for a in agents if a["adapter"] == "external"}
    if not clients:
        return {}

    grants = defaultdict(list)
    refresh = set()
    latest = {}
    modes = defaultdict(set)
    for row in tx.sql(
        """SELECT c.id,c.subject,c.kind,c.scopes,c.last_used,c.alternate_subject,c.alternate_last_used,
                  o.redirects FROM credentials c
        JOIN agents a ON a.id=c.subject AND a.project_id=c.project_id
        LEFT JOIN oauth_clients o ON o.id=c.client_id
        WHERE a.project_id=? AND a.adapter='external' AND a.enabled=1
        AND c.revoked_at IS NULL AND c.expires_at>?
        AND (c.kind='agent' OR (c.kind IN ('mcp','refresh') AND c.resource=?))""",
        project,
        at,
        tx.mcp_resource,
    ):
        subject = row["subject"]
        other = row["alternate_subject"]
        if subject not in clients or (other and other not in clients):
            continue
        if pin := gemini.lookup(tx, clients[subject]):
            if row["id"] != pin["credential_id"] or not gemini.active(tx, clients[subject]):
                continue
        if row["kind"] != "agent" and not grant_allowed(
            tx.settings, row["redirects"] or [], clients[subject], row["scopes"], clients.get(other)
        ):
            continue
        for ident, used in ((subject, row["last_used"]), (other, row["alternate_last_used"])):
            if not ident:
                continue
            scopes = set(row["scopes"]).intersection(clients[ident]["permissions"])
            if row["kind"] != "agent" and row["scopes"] == [CONTACT_SCOPE]:
                scopes = {CONTACT_SCOPE}
            if not scopes or (execution_only and "execute" not in scopes):
                continue
            if row["kind"] == "refresh":
                refresh.add(ident)
                continue
            grants[ident].append(scopes)
            if row["kind"] == "mcp":
                modes[ident].add(
                    "contact" if CONTACT_SCOPE in scopes else "shared" if other else "dedicated"
                )
            if used:
                latest[ident] = max(latest.get(ident, 0), used)

    result = {}
    for ident, agent in clients.items():
        contact = latest.get(ident)
        active = grants[ident]
        if not agent["enabled"]:
            state = "disabled"
        elif contact:
            state = "seen" if contact > at - lease else "idle"
        elif active:
            state = "awaiting_contact"
        elif ident in refresh:
            state = "needs_refresh"
        elif agent["last_seen"]:
            state = "disconnected"
        else:
            state = "registered"
        result[ident] = {
            "state": state,
            "last_contact_at": contact,
            "oauth_modes": sorted(modes[ident]),
            "can_dispatch": any("dispatch" in g for g in active),
            "can_coordinate": any({"read", "dispatch", "inbox"} <= g for g in active),
            "can_acknowledge": any("inbox" in g for g in active),
            "can_execute": any("execute" in g for g in active),
            "can_review": any("approve" in g for g in active),
        }
    return result


def last_delegation(tx: Tx, project: str, agent_id: str):
    """Follow a request through its current attempt to the requester's own receipt."""
    return tx.one(
        """WITH latest AS (
            SELECT id,project_id,agent_id,requester,status,created_at,current_run FROM tasks
            WHERE project_id=? AND requester=? AND agent_id<>requester AND ownership='local'
            ORDER BY rowid DESC LIMIT 1
        )
        SELECT t.id AS task_id,t.agent_id AS executor_id,t.status,t.created_at,
               r.id AS run_id,r.dispatched_at,r.accepted_at,r.started_at,r.ended_at,
               e.id AS completion_event_id,ack.at AS received_at
        FROM latest t
        LEFT JOIN runs r ON r.id=t.current_run AND r.project_id=t.project_id AND r.task_id=t.id
        LEFT JOIN events e ON e.task_id=t.id AND e.project_id=t.project_id AND e.type='task.succeeded'
            AND t.status='succeeded' AND r.status='succeeded' AND json_extract(e.data,'$.run_id')=r.id
        LEFT JOIN receipts ack ON ack.event_id=e.id AND ack.recipient=t.requester""",
        project,
        agent_id,
    )
