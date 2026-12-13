"""Owner-initiated, read-only checks of already acknowledged collaboration replies."""

import asyncio
import time

from . import drafts, integrations
from .adapters import ADAPTERS, AdapterError
from .adapters.collaboration import instant_ms
from .events import emit
from .security import now, require


def option(connection, item):
    if item["status"] != "succeeded":
        return None
    provider = ADAPTERS[connection["provider"]](connection, {})
    read = provider.reply_permission(item["operation"], item["params"])
    if not read:
        return None
    operations = connection["config"].get("operations", [])
    reason = None
    if connection["status"] != "connected":
        reason = "The original connection must be active and verified."
    elif item["operation"] not in operations or read not in operations:
        reason = f"The original connection needs {read} for this check."
    return {"permission": read, "available": reason is None, "reason": reason}


def checkable(tx, connection, item):
    info = option(connection, item)
    if (
        info
        and info["available"]
        and item["operation"] == "issue.create"
        and not drafts.can_verify(tx, item)
    ):
        info.update(
            available=False, reason="The original author needs the same active grant with issue.read."
        )
    return info


def latest(tx, project, *, action=None, connection=None):
    # One append-only history. A later read never changes the saved write receipt.
    match, value = ("action_id", action) if action else ("connection_id", connection)
    row = tx.one(
        "SELECT data FROM events WHERE project_id=? AND type='reply.checked' "
        f"AND json_extract(data,'$.{match}')=? ORDER BY seq DESC LIMIT 1",
        project,
        value,
    )
    return row["data"] if row else None


def describe(tx, item):
    connection = tx.get("connections", item["project_id"], item["connection_id"])
    if info := checkable(tx, connection, item):
        return {**info, "last": latest(tx, item["project_id"], action=item["id"])}


def activity_timing(tx, item, source):
    """Separate provider, approval and readback clocks. None proves client display time."""
    webhook = source["event_ms"]
    session = source.get("session_created_ms")
    created = instant_ms((item["result"].get("agentActivity") or {}).get("createdAt"))
    gate = tx.one(
        "SELECT created_at,decided_at FROM approvals WHERE project_id=? AND action_id=? "
        "AND kind='founder' AND status='approved'",
        item["project_id"],
        item["id"],
    )
    checked = time.time_ns() // 1_000_000

    def elapsed(start, end):
        return end - start if type(start) is int and type(end) is int and end >= start else None

    return {
        "webhook_ms": webhook,
        "session_created_ms": session,
        "activity_created_ms": created,
        "session_to_activity_ms": elapsed(session, created),
        "webhook_to_activity_ms": elapsed(webhook, created),
        "approval_wait_seconds": elapsed(gate["created_at"], gate["decided_at"]) if gate else None,
        "checked_ms": checked,
        "elapsed_to_check_ms": elapsed(webhook, checked),
    }


async def verify(store, actor, key):
    require(actor.interactive, "Sign in as a project owner to verify a reply", 403)
    actor.need("manage")
    pid = actor.project
    with store.tx(write=False) as tx:
        require(not tx.meta("fenced"), "Restored installation is fenced", 423)
        item = tx.get("actions", pid, key)
        connection = tx.get("connections", pid, item["connection_id"])
        info = checkable(tx, connection, item)
        require(info, "Select a successful, supported reply")
        require(info["available"], info["reason"], 403)
    # The owner supplies only the ADC action ID. Derive the remote object, read
    # grant, original recipient and expected author from the same connection.
    client = None
    checks, state, detail = {}, "unavailable", None
    try:
        async with asyncio.timeout(45):
            client = await integrations.connected(store, pid, connection["id"])
            evidence = await client.check_reply(item)
        if set(evidence) != {"object", "target", "author", "text"} or any(
            type(value) is not bool for value in evidence.values()
        ):
            raise AdapterError("Incomplete reply evidence")
        checks = evidence
        state = "matched" if all(checks.values()) else "different"
    except AdapterError as exc:
        detail = str(exc)
        if client and exc.auth:
            integrations.failure(store, client.record, detail, "expired", actor.id)
    except TimeoutError:
        detail = "Reply check timed out. Check access and try again later."
    except (KeyError, AttributeError, TypeError, ValueError, IndexError):
        detail = "Incomplete reply evidence. Inspect the original message."
    record = client.record if client else connection
    with store.tx() as tx:
        current = tx.get("connections", pid, connection["id"])
        require(not tx.meta("fenced"), "Restored installation is fenced", 423)
        if item["operation"] == "issue.create":
            require(
                current["identity"] == connection["identity"]
                and current["boundary"] == connection["boundary"]
                and current["config"] == connection["config"]
                and drafts.allowed_read(tx, item)
                and (state == "unavailable" or drafts.can_verify(tx, item)),
                "Issue authorization changed during the check",
                403,
            )
        require(
            current["encrypted"] == record["encrypted"]
            and current["status"] != "revoked"
            and (current["status"] == "connected" or state == "unavailable"),
            "Connection changed during the check. Review its status.",
        )
        require(
            tx.one(
                "SELECT 1 FROM members m JOIN credentials c ON c.subject=m.user_id "
                "WHERE m.project_id=? AND m.user_id=? AND m.role='owner' AND c.kind='session' "
                "AND c.id=? AND c.revoked_at IS NULL AND c.expires_at>?",
                pid,
                actor.id,
                actor.credential,
                now(),
            ),
            "Owner session is no longer active",
            403,
        )
        report = {
            "action_id": key,
            "connection_id": connection["id"],
            "operation": item["operation"],
            "state": state,
            "checks": checks,
            "detail": detail,
            "at": now(),
        }
        if state == "matched":
            first = tx.one(
                "SELECT source_json FROM incoming WHERE first_action=? AND project_id=?", key, pid
            )
            if first and first["source_json"].get("event_ms"):
                report["first_activity"] = activity_timing(tx, item, first["source_json"])
            tx.sql(
                "UPDATE incoming SET status='handled' WHERE reply_action=? AND status='reply_pending'",
                key,
            )
        from .threads import checked

        saved = emit(tx, pid, actor.id, "reply.checked", **report)["data"]
        checked(tx, item)
        return saved
