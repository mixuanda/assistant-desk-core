"""Read-only, installation-wide maintenance signals for the host administrator."""

import sqlite3
from contextlib import closing, contextmanager

from . import __version__
from .db import SCHEMA_VERSION, Tx, row_factory
from .maintenance import backup_state
from .security import now

# This is an early warning. Enrollment validity is controlled by the worker credential.
NOTICE_SECONDS = 14 * 86400


@contextmanager
def offline_tx(settings):
    """Read the original schema without creating a new installation or running migrations."""
    with closing(sqlite3.connect(settings.database.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        db.row_factory = row_factory
        db.execute("PRAGMA query_only=ON")
        db.execute("BEGIN")
        tx = Tx(db, settings)
        if tx.one("PRAGMA user_version")["user_version"] != SCHEMA_VERSION:
            raise ValueError("Use the matching ADC version for this installation")
        yield tx


def offline_report(settings):
    with offline_tx(settings) as tx:
        return report(settings, tx)


def workers(tx, at):
    summary = {
        "enabled": 0,
        "online": 0,
        "paired": 0,
        "unpaired": 0,
        "expiring": 0,
        "earliest_expiry": None,
        "version_mismatch": 0,
        "login_failed": 0,
    }
    for row in tx.all(
        "SELECT w.kind,w.heartbeat,w.resources,(SELECT max(c.expires_at) FROM credentials c "
        "WHERE c.subject=w.id AND c.project_id=w.project_id AND c.kind='worker' "
        "AND c.revoked_at IS NULL) AS expiry FROM workers w WHERE w.enabled=1"
    ):
        summary["enabled"] += 1
        if row["kind"] != "managed":
            expires = row["expiry"]
            if not expires or expires <= at:
                summary["unpaired"] += 1
                continue
            summary["paired"] += 1
            summary["expiring"] += expires <= at + NOTICE_SECONDS
            summary["earliest_expiry"] = min(summary["earliest_expiry"] or expires, expires)
        if row["heartbeat"] and row["heartbeat"] > at - tx.lease_seconds:
            summary["online"] += 1
            info = row["resources"]
            if info.get("version") and info["version"] != __version__:
                summary["version_mismatch"] += 1
            if False in (info.get("cli_login") or {}).values():
                summary["login_failed"] += 1
    return summary


def report(settings, tx):
    at = now()
    latest = tx.meta("last_backup")
    backup = backup_state(settings.home, latest, tx.meta("backup_verification"))
    hours = tx.meta("maintenance", {}).get("backup_hours", 0)
    backup["overdue"] = bool(hours and (not latest or latest["at"] + hours * 3600 + 60 < at))
    nodes = workers(tx, at)

    def count(query, *args):
        return tx.one("SELECT count(*) AS n FROM " + query, *args)["n"]

    traffic = {
        "active_runs": count("runs WHERE ended_at IS NULL"),
        "queued_tasks": count("tasks WHERE ownership='local' AND status='queued'"),
        "operations": count("actions WHERE status IN ('sending','queued','receipt_ready')"),
        "deliveries": count(
            "deliveries d JOIN subscriptions s ON s.id=d.subscription_id "
            "WHERE d.status IN ('sending','retry','pending') AND s.status='active' AND s.expires_at>?",
            at,
        ),
        "authorizations": count("oauth_states WHERE expires_at>?", at),
    }
    follow_up = {
        "uncertain": count("actions WHERE status='uncertain'"),
        "dead": count("deliveries WHERE status='dead'"),
        "pending_decisions": count("approvals WHERE status='pending'"),
        "expiring_subscriptions": count(
            "subscriptions WHERE status='active' AND expires_at>? AND expires_at<=?",
            at,
            at + 86400,
        ),
    }
    fenced = tx.meta("fenced", False)
    initialized = bool(tx.one("SELECT 1 FROM users LIMIT 1"))
    quiet = not any(traffic.values())
    checks = {
        "claimed": initialized,
        "active": not fenced,
        "quiet": quiet,
        "snapshot": backup["state"] == "verified" and not backup["overdue"],
        "workers": nodes["online"] == nodes["enabled"]
        and not (nodes["login_failed"] or nodes["version_mismatch"] or nodes["expiring"]),
        "decisions": not follow_up["pending_decisions"],
        "receipts": not (follow_up["uncertain"] or follow_up["dead"]),
        "subscriptions": not follow_up["expiring_subscriptions"],
    }
    return {
        "at": at,
        "schema": SCHEMA_VERSION,
        "version": __version__,
        "ok": all(checks.values()),
        "checks": checks,
        "workers": nodes,
        "backup": backup,
        "traffic": traffic,
        "follow_up": follow_up,
    }
