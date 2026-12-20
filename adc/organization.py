"""Contact-only pairing for the two pinned coordinators of an isolated pilot installation.

The OAuth capability is never mapped to a private key or general inbox access.
Pairing messages live in the audit ledger, outside task feeds and subscriptions.
"""

from .events import emit
from .mcp_policy import CONTACT_CALLBACKS, CONTACT_SCOPE, grant_allowed
from .security import digest, json_text, now, require

SESSION_SECONDS = 8 * 3600
ACCESS_SECONDS = 900
PROBE_SECONDS = 600


def target(cfg, provider):
    if cfg.organization_project and provider in cfg.organization_contacts:
        return {
            "project_id": cfg.organization_project,
            "agent_id": cfg.organization_contacts[provider],
        }


def isolated(tx, pid):
    return bool(
        pid
        and pid == tx.settings.organization_project
        and tx.meta("enterprise.pilots_only." + pid)
        and not tx.meta("fenced")
    )


def active(tx, pid, agent):
    return tx.one(
        """SELECT family,expires_at FROM credentials WHERE project_id=? AND subject=?
        AND kind='refresh' AND scopes=? AND resource=? AND expires_at>? AND revoked_at IS NULL
        ORDER BY created_at DESC LIMIT 1""",
        pid,
        agent,
        json_text([CONTACT_SCOPE]),
        tx.mcp_resource,
        now(),
    )


def limits(tx, pid, subject, family, refreshing):
    """A refresh never extends the original deadline. Only one current pairing per client."""
    require(isolated(tx, pid), "An isolated pilot project is required", 403)
    if not refreshing:
        require(not active(tx, pid, subject), "Disconnect the existing organization contact first")
        return ACCESS_SECONDS, SESSION_SECONDS
    first = tx.one(
        """SELECT MIN(created_at) AS started FROM credentials
        WHERE family=? AND project_id=? AND subject=? AND scopes=? AND kind='refresh'""",
        family,
        pid,
        subject,
        json_text([CONTACT_SCOPE]),
    )
    remaining = (first["started"] or 0) + SESSION_SECONDS - now()
    require(remaining > 0, "invalid_grant", 400)
    return min(remaining, ACCESS_SECONDS), remaining


def binding(tx, actor):
    require(actor.kind == "agent" and isolated(tx, actor.project), "Contact unavailable", 403)
    row = tx.one(
        """SELECT c.family FROM credentials c JOIN credentials r ON c.family=r.family
        WHERE c.id=? AND c.kind='mcp' AND c.project_id=? AND c.subject=?
        AND c.scopes=? AND c.resource=? AND c.revoked_at IS NULL AND c.expires_at>?
        AND r.kind='refresh' AND r.subject=c.subject AND r.project_id=c.project_id
        AND r.client_id=c.client_id AND r.scopes=c.scopes AND r.resource=c.resource
        AND r.revoked_at IS NULL AND r.expires_at>?""",
        actor.credential,
        actor.project,
        actor.id,
        json_text([CONTACT_SCOPE]),
        tx.mcp_resource,
        now(),
        now(),
    )
    require(row and row["family"], "Contact expired", 401)
    return digest(row["family"])


def latest(tx, pid, agent, link):
    # Only the last challenge for this exact OAuth family. Old pairings cannot confirm a new one.
    return tx.one(
        """SELECT e.id,e.at,json_extract(e.data,'$.expires_at') AS expires_at,r.at AS received_at
        FROM events e LEFT JOIN receipts r ON e.id=r.event_id AND r.recipient=?
        WHERE e.project_id=? AND e.type='organization.probe' AND e.task_id IS NULL
        AND json_extract(e.data,'$.agent_id')=? AND json_extract(e.data,'$.binding')=?
        ORDER BY e.seq DESC LIMIT 1""",
        agent,
        pid,
        agent,
        link,
    )


def status(tx, pid, provider):
    cfg = tx.settings
    aid = cfg.organization_contacts[provider]
    agent = tx.one("SELECT * FROM agents WHERE project_id=? AND id=?", pid, aid)
    allowed = bool(agent and grant_allowed(cfg, [CONTACT_CALLBACKS[provider]], agent, [CONTACT_SCOPE]))
    entry = active(tx, pid, aid)
    result = {"provider": provider, "agent_id": aid, "available": allowed, "paired": bool(entry)}
    if not entry:
        return result
    link = digest(entry["family"])
    probe = latest(tx, pid, aid, link)
    return {**result, "binding": link, "expires_at": entry["expires_at"], "probe": probe}


def report(tx, pid):
    if not isolated(tx, pid):
        return None
    return {
        "resource": tx.mcp_resource,
        "scope": CONTACT_SCOPE,
        "clients": [status(tx, pid, p) for p in CONTACT_CALLBACKS],
    }


def action(tx, owner, provider, change, expected):
    owner.need("manage")
    pid = owner.project
    require(
        owner.interactive and isolated(tx, pid) and provider in CONTACT_CALLBACKS,
        "Use the organization project owner",
        403,
    )
    current = status(tx, pid, provider)
    require(
        current["paired"] and current["binding"] == expected,
        "Contact changed. Refresh before continuing.",
    )
    aid = current["agent_id"]
    if change == "disconnect":
        row = active(tx, pid, aid)
        require(row and digest(row["family"]) == expected, "Contact changed")
        tx.sql(
            "UPDATE credentials SET revoked_at=? WHERE family=? AND revoked_at IS NULL",
            now(),
            row["family"],
        )
        emit(
            tx,
            pid,
            owner.id,
            "organization.disconnected",
            ledger_only=True,
            agent_id=aid,
            binding=expected,
        )
    else:
        require(change == "probe" and current["available"], "Contact is unavailable")
        probe = current["probe"]
        if not probe or probe["received_at"] is not None or probe["expires_at"] <= now():
            emit(
                tx,
                pid,
                owner.id,
                "organization.probe",
                ledger_only=True,
                agent_id=aid,
                binding=expected,
                expires_at=min(now() + PROBE_SECONDS, current["expires_at"]),
            )
    return status(tx, pid, provider)


def receive(tx, actor, event_id=None):
    link = binding(tx, actor)
    probe = latest(tx, actor.project, actor.id, link)
    pending = probe and probe["received_at"] is None and probe["expires_at"] > now()
    if event_id is None:
        if not pending:
            return []
        return [
            {**probe, "type": "organization.probe", "agent_id": actor.id, "project_id": actor.project}
        ]
    require(
        probe and probe["id"] == event_id and (pending or probe["received_at"] is not None),
        "No matching organization contact probe",
        403,
    )
    if pending:
        tx.sql("INSERT INTO receipts(event_id,recipient,at) VALUES (?,?,?)", event_id, actor.id, now())
        emit(
            tx,
            actor.project,
            actor.id,
            "organization.received",
            ledger_only=True,
            event_id=event_id,
            binding=link,
        )
    return {"received": event_id}
