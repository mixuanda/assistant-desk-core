"""The loopback bridge and ADC independently enforce this small organization surface."""

from ..security import now, require

SCOPES = ("read", "inbox", "dispatch")
CORE_PATH = "/api/v1/gemini/mcp"
BINDING_HEADER = "X-ADC-Gemini"
TOOLS = {
    "whoami": (),
    "list_agents": (),
    "list_tasks": ("limit", "before", "status"),
    "get_task": ("task_id",),
    "get_session": ("session_id",),
    "list_inbox": ("after", "limit", "pending"),
    "check_alerts": ("after", "limit", "event_id"),
    "ack_event": ("event_id",),
    "submit_task": ("title", "prompt", "request_id", "agent_id", "approval", "reason"),
    "continue_session": (
        "title",
        "prompt",
        "request_id",
        "agent_id",
        "session_id",
        "approval",
        "reason",
    ),
}
DISPATCH = {"submit_task", "continue_session"}


def binding(project, coordinator, executor):
    # These are consistency checks, never proof of identity. The server also requires the pinned key.
    return f"v1:{project}:{coordinator}:{executor}"


def valid_call(name, args, executor):
    return (
        isinstance(name, str)
        and name in TOOLS
        and isinstance(args, dict)
        and args.keys() <= set(TOOLS[name])
        and (name not in DISPATCH or args.get("agent_id") == executor)
    )


def eligible(tx, agent, executor, credential):
    return bool(
        agent
        and executor
        and credential
        and agent["provider"] == "gemini-agent"
        and agent["enabled"]
        and agent["boundary"] == "organization"
        and agent["role"] == "coordinator"
        and agent["adapter"] == "external"
        and not agent["worker_id"]
        and not agent["connection_id"]
        and set(SCOPES) == set(agent["permissions"]) == set(credential["scopes"])
        and credential["subject"] == agent["id"]
        and credential["kind"] == "agent"
        and not credential["family"]
        and not credential["alternate_subject"]
        and credential["revoked_at"] is None
        and credential["expires_at"] > now()
        and credential["project_id"] == executor["project_id"] == agent["project_id"]
        and executor["enabled"]
        and executor["boundary"] == "organization"
        and executor["provider"] == executor["adapter"] == "text"
        and executor["role"] == "executor"
        and "execute" in executor["permissions"]
        and executor["worker_id"]
        and not executor["connection_id"]
        and tx.one(
            "SELECT 1 FROM workers WHERE id=? AND project_id=? AND kind='managed' AND enabled=1",
            executor["worker_id"],
            agent["project_id"],
        )
    )


def lookup(tx, agent):
    if not agent or agent["provider"] != "gemini-agent":
        return None
    return tx.one(
        "SELECT * FROM gemini_bindings WHERE agent_id=? AND project_id=?",
        agent["id"],
        agent["project_id"],
    )


def active(tx, agent):
    row = lookup(tx, agent)
    if row and eligible(
        tx,
        agent,
        tx.get("agents", row["project_id"], row["executor_id"]),
        tx.get("credentials", row["project_id"], row["credential_id"]),
    ):
        return row
    return None


def bind(tx, actor, coordinator, executor, credential, replace=None):
    from ..events import emit
    from ..pilots import restricted

    require(actor.id == "host", "Only the host can bind a Gemini gateway", 403)
    require(
        not restricted(tx, actor.project), "Keep gateway access separate from the pilot sandbox", 403
    )
    pid = actor.project
    agent = tx.get("agents", pid, coordinator)
    target = tx.get("agents", pid, executor)
    key = tx.get("credentials", pid, credential)
    require(
        eligible(tx, agent, target, key),
        "Use an enabled organization Gemini Agent, a local organization text executor and an exact read/inbox/dispatch agent credential",
        422,
    )
    old = lookup(tx, agent)
    if old:
        require(old["executor_id"] == executor, "Use a new coordinator for a different executor")
        if old["credential_id"] == credential:
            return {"bound": True, "changed": False}
        require(replace == old["credential_id"], "Specify the current credential ID to rotate a binding")
        if tx.sql(
            "UPDATE credentials SET revoked_at=? WHERE id=? AND revoked_at IS NULL", now(), replace
        ).rowcount:
            emit(tx, pid, actor.id, "credential.revoked", credential=replace)
        tx.sql(
            "UPDATE gemini_bindings SET credential_id=?,bound_at=? WHERE agent_id=?",
            credential,
            now(),
            coordinator,
        )
    else:
        require(not replace, "No binding to replace")
        require(
            not tx.one(
                "SELECT 1 FROM subscriptions WHERE agent_id=? AND status='active' AND expires_at>?",
                coordinator,
                now(),
            ),
            "Revoke this identity's previous subscriptions before binding",
        )
        require(
            not tx.one(
                "SELECT 1 FROM tasks WHERE agent_id=? OR (requester=? AND (agent_id<>? OR source_json IS NOT NULL OR external_key IS NOT NULL OR ownership<>'local'))",
                coordinator,
                coordinator,
                executor,
            ),
            "Use a dedicated coordinator without other task history",
        )
        tx.add(
            "gemini_bindings",
            agent_id=coordinator,
            executor_id=executor,
            project_id=pid,
            credential_id=credential,
            bound_at=now(),
        )
    emit(
        tx, pid, actor.id, "gemini.bound", agent_id=coordinator, executor_id=executor, rotated=bool(old)
    )
    return {"bound": True, "changed": True}
