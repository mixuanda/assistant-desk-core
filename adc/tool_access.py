"""Per-agent access to fixed, reviewed connector operations.

Tool clients never receive provider credentials. Owner consent to a particular
operation is distinct from permission to request it.
"""

from . import drafts
from .adapters import ADAPTERS, allows_operation_source
from .events import emit, record_once
from .security import now, require, uid


def revoke_grants(tx, actor, *, agent_id=None, connection_id=None):
    require(agent_id or connection_id, "Specify a grant target")
    for grant in tx.all(
        "SELECT * FROM tool_grants WHERE project_id=? AND revoked_at IS NULL "
        "AND (? IS NULL OR agent_id=?) AND (? IS NULL OR connection_id=?)",
        actor.project,
        agent_id,
        agent_id,
        connection_id,
        connection_id,
    ):
        tx.edit("tool_grants", grant["id"], revoked_at=now())
        drafts.withdraw(tx, grant["id"])
        tx.sql(
            "UPDATE approvals SET status='withdrawn',decided_at=? WHERE status='pending' AND action_id IN "
            "(SELECT id FROM actions WHERE grant_id=?)",
            now(),
            grant["id"],
        )
        tx.sql(
            "UPDATE actions SET status='cancelled',updated_at=? WHERE grant_id=? AND "
            "status IN ('queued','awaiting_approval')",
            now(),
            grant["id"],
        )
        emit(
            tx,
            actor.project,
            actor.id,
            "tools.revoked",
            grant_id=grant["id"],
            agent_id=grant["agent_id"],
            connection_id=grant["connection_id"],
        )


def set_grant(tx, actor, agent_id, connection_id, operations):
    actor.need("manage")
    require(actor.interactive, "An interactive owner must authorize tool access", 403)
    agent = tx.get("agents", actor.project, agent_id)
    conn = tx.get("connections", actor.project, connection_id)
    requested = sorted(set(operations))
    if requested:
        require(
            agent["enabled"] and "tools" in agent["permissions"],
            "Enable this agent's tools permission first",
        )
        require(agent["boundary"] == conn["boundary"], "Account boundary mismatch", 403)
        require(
            allows_operation_source(conn, delegated=True),
            "Use a separate office client registered for AI agents",
            403,
        )
        require(conn["status"] == "connected", "Verify the connector first")
        if "receipt.reaction" in requested:
            require(
                conn["provider"] == "slack"
                and conn["config"].get("receipt_agent") == agent_id
                and agent["boundary"] == "organization"
                and "inbox" in agent["permissions"],
                "Grant reactions to the designated receiving agent only",
                403,
            )
        if "issue.create" in requested:
            require(
                conn["provider"] == "linear"
                and conn["config"].get("author_agent") == agent_id
                and "issue.search" in requested,
                "Grant creation and search to the original Linear author only",
                403,
            )
            drafts.check_setup(tx, actor.project, conn["config"], conn["boundary"])
        require(
            set(requested) <= set(conn["config"].get("operations", [])),
            "Operation not permitted by this connection",
            403,
        )
    previous = tx.one(
        "SELECT * FROM tool_grants WHERE agent_id=? AND connection_id=? AND revoked_at IS NULL",
        agent_id,
        connection_id,
    )
    if previous and previous["operations"] == requested:
        return previous
    revoke_grants(tx, actor, agent_id=agent_id, connection_id=connection_id)
    if not requested:
        return {"operations": []}
    item = tx.add(
        "tool_grants",
        id=uid("grt"),
        project_id=actor.project,
        agent_id=agent_id,
        connection_id=connection_id,
        operations=requested,
        granted_by=actor.id,
        created_at=now(),
    )
    emit(
        tx,
        actor.project,
        actor.id,
        "tools.granted",
        grant_id=item["id"],
        agent_id=agent_id,
        connection_id=connection_id,
        operations=requested,
    )
    return item


def check_agent(actor):
    actor.need("tools")
    require(actor.kind == "agent", "An agent credential is required", 403)


def grants(tx, actor, agent_id=None):
    if agent_id is None:
        check_agent(actor)
        agent_id = actor.id
    else:
        actor.need("manage")
    agent = tx.get("agents", actor.project, agent_id)
    entries = []
    for entry in tx.all(
        "SELECT * FROM tool_grants WHERE project_id=? AND agent_id=? AND revoked_at IS NULL",
        actor.project,
        agent_id,
    ):
        conn = tx.get("connections", actor.project, entry["connection_id"])
        if conn["boundary"] != agent["boundary"] or (
            actor.kind == "agent" and not allows_operation_source(conn, delegated=True)
        ):
            continue
        specs = ADAPTERS[conn["provider"]].describe()["operations"]
        if "receipt.reaction" in specs:
            specs["receipt.reaction"] = {
                **specs["receipt.reaction"],
                "required": ["event"],
                "optional": [],
            }
        if "issue.create" in specs:
            specs["issue.create"] = {
                **specs["issue.create"],
                "required": ["draft_id", "revision"],
                "optional": [],
            }
        entries.append(
            {
                "connection_id": conn["id"],
                "name": conn["name"],
                "provider": conn["provider"],
                "status": conn["status"],
                "approval": "founder",
                "operations": {k: specs[k] for k in entry["operations"] if k in specs},
            }
        )
    return entries


def resolve(tx, actor, connection_id, operation):
    check_agent(actor)
    conn = tx.get("connections", actor.project, connection_id)
    agent = tx.get("agents", actor.project, actor.id)
    grant = tx.one(
        "SELECT * FROM tool_grants WHERE project_id=? AND agent_id=? AND connection_id=? "
        "AND revoked_at IS NULL",
        actor.project,
        actor.id,
        connection_id,
    )
    require(
        grant
        and allows_operation_source(conn, delegated=True)
        and agent["enabled"]
        and "tools" in agent["permissions"]
        and agent["boundary"] == conn["boundary"]
        and operation in grant["operations"]
        and operation in conn["config"].get("operations", []),
        "Operation outside the active tool grant",
        403,
    )
    return grant, conn, agent


def request_operation(tx, actor, connection_id, operation, params, request_id):
    from .integrations import queue_action

    grant, conn, agent = resolve(tx, actor, connection_id, operation)

    def enqueue():
        if operation == "issue.create":
            item = drafts.submit(tx, actor, grant, conn, agent, params)
        else:
            item = queue_action(
                tx, actor, conn, operation, params, grant_id=grant["id"], agent_name=agent["name"]
            )
        return {"id": item["id"], "status": item["status"], "operation": item["operation"]}

    return record_once(tx, actor, request_id, "tool." + grant["id"], [operation, params], enqueue)


def result(tx, actor, action_id):
    check_agent(actor)
    item = tx.get("actions", actor.project, action_id)
    require(
        item["grant_id"] and item["requester"] == actor.id,
        "This action belongs to another identity",
        403,
    )
    grant, _, _ = resolve(tx, actor, item["connection_id"], item["operation"])
    require(grant["id"] == item["grant_id"], "The original tool grant is no longer active", 403)
    data = {
        k: item[k]
        for k in (
            "id",
            "connection_id",
            "operation",
            "status",
            "created_at",
            "updated_at",
            "result",
            "error",
        )
    }
    if item["operation"] == "issue.create" and "issue.read" in grant["operations"]:
        from .replies import latest

        report = latest(tx, actor.project, action=action_id)
        data["readback"] = {k: report[k] for k in ("state", "checks", "at")} if report else None
    return data
