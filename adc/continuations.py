"""Private, bounded receipts for authenticated MCP continue_session calls."""

import secrets

from .security import now

RETENTION = 7 * 86400
PER_PROJECT = 500
UNCHECKED = {"selection_required", "identity_not_granted", "insufficient_scope"}


def record(tx, project, outcome):
    # No parameters, client IDs, session references, input text or exception messages.
    receipt = secrets.token_hex(8)
    tx.add("mcp_continuations", project_id=project, at=now(), receipt=receipt, outcome=outcome)
    tx.sql(
        "DELETE FROM mcp_continuations WHERE project_id=? AND seq<="
        "(SELECT seq FROM mcp_continuations WHERE project_id=? ORDER BY seq DESC LIMIT 1 OFFSET ?)",
        project,
        project,
        PER_PROJECT,
    )
    return receipt


def recent(tx, project, limit, receipt=None):
    observations = tx.all(
        "SELECT at,receipt,outcome FROM mcp_continuations WHERE project_id=? AND at>? "
        "AND (? IS NULL OR receipt=?) ORDER BY seq DESC LIMIT ?",
        project,
        now() - RETENTION,
        receipt,
        receipt,
        limit,
    )
    for row in observations:
        outcome = row["outcome"]
        row["arguments_valid"] = None if outcome in UNCHECKED else outcome != "invalid_arguments"
    return observations
