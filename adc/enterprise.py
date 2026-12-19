"""Private organization capabilities. Inspection never contacts a provider or issues a grant."""

from collections import defaultdict
from typing import Literal

from . import replies, reviews, shadow
from .adapters import ADAPTERS, OFFICE, allows_operation_source
from .events import emit
from .models import Agent, Identifier, Model, Policy, Project
from .registry import list_agents, register_agent
from .security import now, redact, require

PLATFORMS = {
    "google": ("gmail", "drive", "calendar", "docs", "sheets"),
    "microsoft": ("mail", "drive", "calendar"),
    "linear": ("issue", "project", "session"),
    "slack": ("channels", "messages", "thread", "message", "review"),
    "github": (),
}

# Templates are disabled, credential-free starting points. Never edit a similar live identity.
TEMPLATES = {
    "requester": ("Private requester", "duet", "coordinator", ["read", "inbox", "dispatch"]),
    "lead": ("Private review lead", "dot", "coordinator", ["read", "inbox", "approve"]),
    "executor": ("Private executor", "codex", "executor", ["read", "inbox", "execute"]),
    "first": ("Private reviewer A", "claude-code", "reviewer", ["read", "approve"]),
    "second": ("Private reviewer B", "gemini", "reviewer", ["read", "approve"]),
    "office": ("Private office client", "custom", "coordinator", ["read", "tools"]),
}


class Selection(Model):
    requester_id: Identifier
    executor_id: Identifier
    lead_id: Identifier
    acceptance: Literal["small", "medium", "large"]


def sandbox(tx, actor, name):
    """Prepare a separate project without cloning connections, personal grants or work."""
    from .accounts import new_project

    require(actor.id == "host", "Use the host command", 403)
    require(not tx.meta("fenced"), "Restored installation is fenced", 423)
    label = Project(name=name).name
    require(redact(label) == label, "Choose a public project label", 422)
    owners = tx.all("SELECT user_id FROM members WHERE project_id=? AND role='owner'", actor.project)
    require(len(owners) == 1, "Select a reference project with exactly one owner")
    owner = owners[0]["user_id"]
    marker = "enterprise.sandbox." + actor.project
    previous = tx.meta(marker)
    existing = tx.all("SELECT id FROM projects WHERE name=? COLLATE NOCASE", label)
    if previous:
        require(
            existing == [{"id": previous}]
            and tx.all("SELECT user_id,role FROM members WHERE project_id=?", previous)
            == [{"user_id": owner, "role": "owner"}],
            "The sandbox, membership or project label changed. Inspect it before continuing.",
        )
        return {"project_id": previous, "created": False}
    require(not existing, "A project already uses this label")
    pid = new_project(tx, owner, label)["id"]
    initialize_sandbox(tx, pid)
    tx.set_meta(marker, pid)
    return {"project_id": pid, "created": True}


def initialize_sandbox(tx, pid):
    """Called only inside the transaction that created the project."""
    from .transfer import host_owner

    policy = Policy(approve_all=True).model_dump()
    tx.edit("projects", pid, policy=policy)
    emit(tx, pid, "host", "policy.updated", settings=policy)
    templates(tx, host_owner(tx, pid), create=True)
    tx.set_meta("enterprise.pilots_only." + pid, True)


def templates(tx, actor, *, create=False):
    actor.need("manage")
    if create:
        require(actor.interactive or actor.id == "host", "Interactive owner required", 403)
        require(not tx.meta("fenced"), "Restored installation is fenced", 423)
    result = []
    for kind, (name, provider, role, rights) in TEMPLATES.items():
        existing = tx.one("SELECT * FROM agents WHERE project_id=? AND name=?", actor.project, name)
        alias = "org-" + kind
        if existing:
            status = (
                "registered"
                if (
                    existing["boundary"] == "organization"
                    and existing["provider"] == provider
                    and existing["adapter"] == "external"
                    and existing["role"] == role
                    and existing["account"] == alias
                    and set(existing["permissions"]) == set(rights)
                )
                else "name_conflict"
            )
        elif not create:
            status = "available"
        else:
            new = register_agent(
                tx,
                actor,
                Agent(
                    name=name,
                    provider=provider,
                    role=role,
                    account=alias,
                    boundary="organization",
                    adapter="external",
                    permissions=rights,
                ),
            )
            tx.edit("agents", new["id"], enabled=False)
            emit(
                tx,
                actor.project,
                actor.id,
                "enterprise.identity_prepared",
                agent_id=new["id"],
                enabled=False,
            )
            status = "created_disabled"
        result.append(
            dict(key=kind, name=name, provider=provider, role=role, permissions=rights, status=status)
        )
    return result


def private_grants(tx, pid):
    # Do not combine a read-only key with a different key's approval permission.
    available = defaultdict(list)
    for row in tx.all(
        """SELECT c.subject,c.scopes,c.last_used FROM credentials c
                         LEFT JOIN gemini_bindings g ON g.agent_id=c.subject
                         WHERE c.project_id=? AND c.kind='agent' AND c.revoked_at IS NULL
                         AND c.expires_at>? AND g.agent_id IS NULL""",
        pid,
        now(),
    ):
        available[row["subject"]].append((set(row["scopes"]), row["last_used"]))
    return available


def roster(tx, pid, grants):
    from .pilots import restricted

    sandboxed = restricted(tx, pid)
    result = []
    for a in list_agents(tx, pid, tx.lease_seconds):
        if a["boundary"] != "organization":
            continue
        row = {k: a[k] for k in ("id", "name", "role", "adapter", "provider", "availability", "enabled")}
        row["family"] = reviews.family(a)
        row["gateway"] = bool(a.get("gemini_gateway"))
        role = a["role"]

        def seen(*permissions, agent=a):
            return any(
                used and set(permissions) <= scopes for scopes, used in grants[agent["id"]]
            ) and set(permissions) <= set(agent["permissions"])

        possible = []
        if a["enabled"]:
            if a["adapter"] == "external":
                if role == "coordinator" and seen("read", "dispatch", "inbox"):
                    possible.append("requester")
                if role == "coordinator" and seen("read", "approve"):
                    possible.append("lead")
                if role == "reviewer" and row["family"] and seen("read", "approve"):
                    possible.append("reviewer")
                if role == "executor" and seen("execute"):
                    possible.append("executor")
            elif (
                role == "executor"
                and "execute" in a["permissions"]
                and a["availability"] == "online"
                and (not sandboxed or a["adapter"] == "text")
            ):
                possible.append("executor")
        row["eligible"] = possible
        result.append(row)
    return result


def evaluate(tx, pid, selection):
    from .pilots import restricted

    members = roster(tx, pid, private_grants(tx, pid))
    by_id = {a["id"]: a for a in members}
    positions = {
        "requester": selection.requester_id,
        "executor": selection.executor_id,
        "lead": selection.lead_id,
    }
    missing = []
    if restricted(tx, pid) and selection.acceptance == "small":
        missing.append("Select medium or large for an independently reviewed pilot.")
    if len(set(positions.values())) < 3:
        missing.append("Select three separate identities for the pilot.")
    for role, key in positions.items():
        if role not in by_id.get(key, {}).get("eligible", []):
            missing.append(f"Check organization {role} access and contact.")
    needed = reviews.LEVELS[selection.acceptance]
    family = by_id.get(selection.executor_id, {}).get("family")
    if needed and not family:
        missing.append("Identify the executor service.")
    services = set()
    if family:
        for row in members:
            if (
                "reviewer" in row["eligible"]
                and row["family"] != family
                and row["id"] not in positions.values()
            ):
                services.add(row["family"])
    if needed > len(services):
        missing.append("Connect enough independent review services.")
    return {
        "eligible": not missing,
        "missing": missing,
        "review_services": sorted(services),
        "required": needed,
    }


def platforms(tx, pid, grants):
    from .pilots import restricted

    sandboxed = restricted(tx, pid)
    by_connection = defaultdict(list)
    agents = {
        r["id"]: set(r["permissions"])
        for r in tx.all(
            "SELECT id,permissions FROM agents WHERE project_id=? AND boundary='organization' AND enabled=1",
            pid,
        )
    }
    for grant in tx.all(
        "SELECT connection_id,agent_id,operations FROM tool_grants WHERE project_id=? AND revoked_at IS NULL",
        pid,
    ):
        agent = grant["agent_id"]
        if "tools" in agents.get(agent, set()) and any(
            "tools" in scopes and used for scopes, used in grants[agent]
        ):
            by_connection[grant["connection_id"]].append(grant)
    installed = defaultdict(list)
    for row in tx.all(
        """SELECT id,name,provider,status,config,tested_at,expires_at FROM connections
                         WHERE project_id=? AND boundary='organization' ORDER BY name""",
        pid,
    ):
        name = row["provider"]
        if name not in PLATFORMS:
            continue
        key = row["id"]
        ops = ADAPTERS[name].operations
        selected = set(row["config"].get("operations", [])).intersection(ops)
        active = row["status"] == "connected" and bool(row["tested_at"])
        if row["expires_at"] and row["expires_at"] <= now():
            active = False
        delegated = set()
        if active and allows_operation_source(row, delegated=True):
            for grant in by_connection[key]:
                delegated.update(selected.intersection(grant["operations"]))
        history = tx.all(
            """SELECT operation,status,count(*) n,max(updated_at) AS at FROM actions
                            WHERE connection_id=? AND project_id=? GROUP BY operation,status""",
            key,
            pid,
        )
        done = {
            a["operation"]: a["at"]
            for a in history
            if a["status"] == "succeeded" and a["operation"] in selected
        }
        uncertain = sum(a["n"] for a in history if a["status"] == "uncertain")
        last = replies.latest(tx, pid, connection=key)
        incoming = tx.one(
            "SELECT at FROM incoming WHERE project_id=? AND connection_id=? ORDER BY rowid DESC LIMIT 1",
            pid,
            key,
        )
        probe = tx.one(
            """SELECT data FROM events WHERE project_id=? AND type='connection.services_checked'
                        AND json_extract(data,'$.connection_id')=? ORDER BY seq DESC LIMIT 1""",
            pid,
            key,
        )
        checks = probe["data"].get("report", {}) if probe else {}
        tested = {
            p["operation"]: bool(p["ok"])
            for p in checks.get("checks", [])
            if p.get("operation") in selected
        }
        installed[name].append(
            {
                "id": key,
                "name": row["name"],
                "status": row["status"],
                "current": active,
                "tested_at": row["tested_at"],
                "use": row["config"].get("oauth_use", "interactive") if name in OFFICE else "standard",
                "uncertain": uncertain,
                "checked_at": checks.get("at"),
                "reply_state": last.get("state") if last else None,
                "reply_at": last.get("at") if last else None,
                "reply_operation": last.get("operation") if last else None,
                "incoming_at": incoming["at"] if incoming else None,
                "inbound": ADAPTERS[name].inbound,
                "operations": [
                    {
                        "name": op,
                        "write": ops[op].write,
                        "delegated": op in delegated and not (ops[op].write and sandboxed),
                        "last_success": done.get(op),
                        "probe": tested.get(op),
                    }
                    for op in sorted(selected)
                ],
            }
        )
    return [
        {
            "provider": provider,
            "services": services or sorted({k.split(".")[0] for k in ADAPTERS[provider].operations}),
            "connections": installed[provider],
        }
        for provider, services in PLATFORMS.items()
    ]


def report(tx, actor):
    from .pilots import list_pilots, restricted

    actor.need("manage")
    pid = actor.project
    grants = private_grants(tx, pid)
    observed = tx.one(
        """SELECT COUNT(*) AS completed,
        COALESCE(SUM(EXISTS(SELECT 1 FROM approvals v WHERE v.task_id=t.id AND v.revision=t.revision
        AND v.status='approved' AND v.kind IN ('delivery','signoff'))),0) AS reviewed,
        COALESCE(SUM(EXISTS(SELECT 1 FROM events e JOIN receipts s ON s.event_id=e.id
        WHERE e.project_id=t.project_id AND e.type='task.succeeded' AND e.task_id=t.id AND s.recipient=t.requester)),0) AS acknowledged
        FROM tasks t JOIN agents a ON a.project_id=t.project_id AND a.id=t.agent_id
        JOIN runs r ON r.id=t.current_run AND r.task_id=t.id AND r.status='succeeded'
        WHERE t.project_id=? AND a.boundary='organization' AND t.status='succeeded' AND t.ownership='local'""",
        pid,
    )
    return {
        "as_of": now(),
        "project_id": pid,
        "team": roster(tx, pid, grants),
        "observed": observed,
        "connections": platforms(tx, pid, grants),
        "templates": templates(tx, actor),
        "inventories": shadow.reports(tx, pid),
        "pilots_only": restricted(tx, pid),
        "pilots": list_pilots(tx, pid),
    }
