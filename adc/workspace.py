"""Permission reviews and evidence for a single verified organization connection."""

from .adapters import ADAPTERS, OFFICE, allows_operation_source
from .security import digest, json_text, require


def last_check(tx, project, connection):
    """A service check belongs only to the grant under which it was collected."""
    latest = tx.one(
        """SELECT data FROM events WHERE project_id=? AND
           type IN ('connection.services_checked','connection.workspace_consent','connection.revoked')
           AND json_extract(data,'$.connection_id')=? ORDER BY seq DESC LIMIT 1""",
        project,
        connection,
    )
    return latest["data"].get("report") if latest else None


def changes(before, after):
    return {
        "before": sorted(set(before)),
        "after": sorted(set(after)),
        "added": sorted(set(after) - set(before)),
        "removed": sorted(set(before) - set(after)),
    }


def candidate(store, tx, record, selection, *, reviewed):
    """Validate again at confirmation, before the exchange and inside the commit."""
    from .pilots import restricted

    require(not tx.meta("fenced"), "Restored installation is fenced", 423)
    provider = record["provider"]
    config = record["config"]
    require(
        provider in OFFICE
        and record["auth"] == "oauth"
        and record["status"] == "connected"
        and record["boundary"] == "organization"
        and record["identity"]
        and config.get("domain" if provider == "google" else "tenant")
        and (reviewed or not config.get("operations"))
        and allows_operation_source(record, delegated=False),
        "Select a verified organization owner connection. Review any existing permissions first.",
    )
    operations = selection["operations"]
    adapter = ADAPTERS[provider]
    allowed = adapter.operations
    require(
        len(set(operations)) == len(operations) and all(op in allowed for op in operations),
        "Select distinct, known operations for this provider",
        422,
    )
    writes = sorted(op for op in operations if allowed[op].write)
    require(
        reviewed or (operations and not writes), "Review permission changes before adding writes", 422
    )
    pilot = restricted(tx, record["project_id"])
    require(not (pilot and writes), "Pilot sandbox connections allow read operations only", 403)
    require(
        not tx.one(
            """SELECT 1 FROM actions WHERE project_id=? AND connection_id=? AND
               status IN ('awaiting_approval','queued','sending','uncertain') LIMIT 1""",
            record["project_id"],
            record["id"],
        ),
        "Complete, cancel or reconcile outstanding actions on this connection first.",
    )
    require(
        store.vault.open(record["id"], record["encrypted"]).get(provider + "_subject"),
        "Verify the account first",
    )
    updated = {**config, "operations": operations}
    if provider == "google":
        updated["file_access"] = selection["file_access"]
    elif reviewed:
        require(selection["file_access"] == "selected", "File selection mode is Google only", 422)
    proposed = {**record, "config": updated}
    previous_files = config.get("file_access", "selected") if provider == "google" else None
    next_files = updated.get("file_access")
    ops = changes(config.get("operations", []), operations)
    require(
        ops["added"] or ops["removed"] or previous_files != next_files,
        "Select a different operation or file access mode.",
        422,
    )
    report = {
        "operations": ops,
        "file_access": {"before": previous_files, "after": next_files},
        "scopes": changes(adapter(record, {}).scopes(), adapter(proposed, {}).scopes()),
        "writes": writes,
        "pilot": pilot,
    }
    return proposed, report


def fingerprint(report):
    return digest(json_text(report))
