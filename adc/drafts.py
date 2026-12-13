"""Linear proposals signed by a reviewer, submitted only by the original app."""

from uuid import uuid4

from .events import emit, record_once
from .security import digest, json_text, now, redact, require, uid


def check_setup(tx, project, config, boundary):
    if "issue.create" not in config.get("operations", []):
        return
    require(
        config.get("team")
        and config.get("author_agent")
        and config.get("issue_reviewer")
        and "issue.search" in config["operations"],
        "Choose a team, an originating agent, a review coordinator and issue.search",
        422,
    )
    author = tx.get("agents", project, config["author_agent"])
    lead = tx.get("agents", project, config["issue_reviewer"])
    require(
        author["enabled"]
        and "tools" in author["permissions"]
        and lead["enabled"]
        and lead["role"] == "coordinator"
        and {"read", "approve"} <= set(lead["permissions"])
        and lead["id"] != author["id"]
        and author["boundary"] == boundary == lead["boundary"],
        "Choose a separate, authorized issue author and coordinator in this boundary",
        422,
    )


def check_binding(tx, conn, identity):
    config = conn["config"]
    if conn["provider"] != "linear" or "issue.create" not in config.get("operations", []):
        return
    require(
        not tx.one(
            "SELECT 1 FROM connections WHERE project_id=? AND provider='linear' AND identity=? "
            "AND id<>? AND status<>'revoked' AND json_extract(config,'$.author_agent')<>?",
            conn["project_id"],
            identity,
            conn["id"],
            config["author_agent"],
        ),
        "This Linear app is already assigned to another originating agent",
        403,
    )


def active(tx, row):
    project = row["project_id"]
    conn = tx.get("connections", project, row["connection_id"])
    grant = tx.get("tool_grants", project, row["grant_id"])
    author = tx.get("agents", project, row["author_id"])
    lead = tx.get("agents", project, row["lead_id"])
    cfg = conn["config"]
    return (
        conn["status"] == "connected"
        and conn["provider"] == "linear"
        and cfg.get("author_agent") == author["id"]
        and cfg.get("issue_reviewer") == lead["id"]
        and cfg.get("team") == row["material"]["team"]
        and conn["identity"] == row["material"]["app"]
        and grant["revoked_at"] is None
        and grant["agent_id"] == author["id"]
        and grant["connection_id"] == conn["id"]
        and {"issue.search", "issue.create"} <= set(grant["operations"]) <= set(cfg["operations"])
        and author["enabled"]
        and "tools" in author["permissions"]
        and lead["enabled"]
        and author["boundary"] == lead["boundary"] == conn["boundary"]
        and author["id"] != lead["id"]
        and lead["role"] == "coordinator"
        and {"read", "approve"} <= set(lead["permissions"])
    )


def receipt(tx, actor, grant, key, operation):
    row = tx.get("actions", actor.project, key)
    require(
        row["requester"] == actor.id
        and row["grant_id"] == grant["id"]
        and row["connection_id"] == grant["connection_id"]
        and row["operation"] == operation
        and row["status"] == "succeeded"
        and row["result"],
        "Use a successful read by this author with the same active tool grant",
        403,
    )
    return row


def propose(tx, actor, body):
    from .orchestrator import read_task, request_approval
    from .tool_access import resolve

    grant, conn, _ = resolve(tx, actor, body.connection_id, "issue.create")
    cfg = conn["config"]
    require(
        conn["provider"] == "linear"
        and conn["status"] == "connected"
        and cfg.get("author_agent") == actor.id
        and "issue.search" in grant["operations"],
        "Use the original Linear app and its bound agent",
        403,
    )
    check_setup(tx, actor.project, cfg, conn["boundary"])
    require(redact(body.model_dump()) == body.model_dump(), "Remove credentials from the proposal", 422)

    def create():
        if body.source_task:
            task = read_task(tx, actor, body.source_task)
            require(
                task["requester"] == actor.id
                and task["ownership"] == "local"
                and not task["superseded_by"]
                and tx.get("agents", actor.project, task["agent_id"])["boundary"] == conn["boundary"],
                "Only the original requester may link current local work in this boundary",
                403,
            )
        search = receipt(tx, actor, grant, body.search_id, "issue.search")
        result = search["result"]
        require(
            search["params"]["term"] == body.title and result["more"] is False,
            "Search for the exact proposed title and review all matches first",
        )
        require(
            not tx.one("SELECT 1 FROM issue_drafts WHERE search_id=?", body.search_id),
            "Search already attached to a proposal. Run a new search for a new draft.",
        )
        parent = None
        if body.parent_read_id:
            parent = receipt(tx, actor, grant, body.parent_read_id, "issue.read")["result"]
            require(
                parent.get("id") and (parent.get("team") or {}).get("id") == cfg["team"],
                "Choose a parent in the original team",
                403,
            )
        material = dict(
            draft_id=uid("drf"),
            issue_id=str(uuid4()),
            app=conn["identity"],
            author=actor.id,
            lead=cfg["issue_reviewer"],
            team=cfg["team"],
            connection_id=conn["id"],
            title=body.title,
            description=body.description,
            criteria=body.criteria,
            source_task=body.source_task,
            search_id=body.search_id,
            search_digest=digest(json_text(result)),
            candidates=result["candidates"],
            parent_read_id=body.parent_read_id,
            parent={k: parent.get(k) for k in ("id", "identifier", "title", "url")} if parent else None,
            parent_digest=digest(json_text(parent)) if parent else None,
        )
        revision = digest(json_text(material))
        gate = request_approval(
            tx,
            actor,
            "issue_draft",
            "Review the goal, matching issues, parent, acceptance criteria and original Linear app.",
            revision=revision,
        )
        row = tx.add(
            "issue_drafts",
            id=material["draft_id"],
            project_id=actor.project,
            grant_id=grant["id"],
            connection_id=conn["id"],
            author_id=actor.id,
            lead_id=material["lead"],
            search_id=body.search_id,
            title=body.title,
            approval_id=gate["id"],
            status="pending",
            revision=revision,
            material=material,
            created_at=now(),
            updated_at=now(),
        )
        emit(
            tx,
            actor.project,
            actor.id,
            "issue.proposed",
            draft_id=row["id"],
            approval_id=gate["id"],
            revision=revision,
            recipients=[actor.id, row["lead_id"]],
        )
        return {
            "draft_id": row["id"],
            "revision": revision,
            "status": row["status"],
            "approval_id": gate["id"],
        }

    return record_once(
        tx, actor, body.request_id, "issue.propose." + grant["id"], body.model_dump(), create
    )


def view(tx, actor, key):
    from .tool_access import resolve

    row = tx.get("issue_drafts", actor.project, key)
    if actor.kind == "agent":
        grant, _, _ = resolve(tx, actor, row["connection_id"], "issue.create")
        require(
            row["author_id"] == actor.id and row["grant_id"] == grant["id"], "Wrong draft author", 403
        )
    else:
        actor.need("manage")
    gate = tx.get("approvals", actor.project, row["approval_id"])
    row["decision"] = gate["decision"]
    if row["action_id"]:
        row["operation_status"] = tx.get("actions", actor.project, row["action_id"])["status"]
    return row


def from_gate(tx, actor, gate):
    return tx.one(
        "SELECT * FROM issue_drafts WHERE project_id=? AND approval_id=?", actor.project, gate["id"]
    )


def eligible(tx, actor, row):
    return (
        actor.kind == "agent"
        and row
        and row["lead_id"] == actor.id
        and {"read", "approve"} <= actor.grants
        and row["status"] == "pending"
        and active(tx, row)
    )


def present(tx, actor, gate):
    row = from_gate(tx, actor, gate)
    allowed = eligible(tx, actor, row)
    if not row or (actor.kind == "agent" and not allowed):
        return None
    gate.update(title=row["title"], can_decide=bool(allowed))
    if allowed or "manage" in actor.grants:
        gate.update(submission=row["material"], draft_id=row["id"])
    return gate


def decide(tx, actor, gate, body):
    row = from_gate(tx, actor, gate)
    require(eligible(tx, actor, row), "This decision belongs to the designated coordinator", 403)
    require(
        gate["revision"] == body.revision == row["revision"] == digest(json_text(row["material"])),
        "Inspect the exact issue proposal",
    )
    candidates = {c["id"] for c in row["material"]["candidates"]}
    if body.approve:
        require(
            not body.existing_issue and set(body.distinct_from) == candidates,
            "Address every candidate before approving a different issue",
        )
    else:
        require(
            not body.distinct_from and (not body.existing_issue or body.existing_issue in candidates),
            "Link only an issue from the reviewed search",
        )
    state = "approved" if body.approve else "rejected"
    draft_state = "linked" if body.existing_issue else state
    tx.edit(
        "approvals",
        gate["id"],
        status=state,
        decision=redact(body.note),
        decided_by=actor.id,
        decided_at=now(),
    )
    tx.edit(
        "issue_drafts", row["id"], status=draft_state, linked_issue=body.existing_issue, updated_at=now()
    )
    emit(
        tx,
        actor.project,
        actor.id,
        "approval." + state,
        kind=gate["kind"],
        approval_id=gate["id"],
        draft_id=row["id"],
        revision=body.revision,
        existing_issue=body.existing_issue,
        distinct_from=body.distinct_from,
        recipients=[row["author_id"], actor.id],
    )
    return tx.get("approvals", actor.project, gate["id"])


def fields(row):
    material = row["material"]
    data = {k: material[k] for k in ("team", "title", "issue_id", "search_digest", "draft_id")}
    data["description"] = (
        material["description"] + "\n\n## Acceptance criteria\n\n" + material["criteria"]
    )
    data["revision"] = row["revision"]
    if material["parent"]:
        data.update(parent=material["parent"]["id"], parent_digest=material["parent_digest"])
    return data


def approved(tx, row):
    gate = tx.get("approvals", row["project_id"], row["approval_id"])
    return (
        gate["kind"] == "issue_draft"
        and gate["status"] == "approved"
        and gate["decided_by"] == row["lead_id"]
        and gate["requested_by"] == row["author_id"]
        and row["revision"] == gate["revision"] == digest(json_text(row["material"]))
        and active(tx, row)
    )


def submit(tx, actor, grant, conn, author, params):
    from .integrations import queue_action

    require(
        set(params) == {"draft_id", "revision"}
        and all(isinstance(s, str) and s for s in params.values()),
        "Submit only the approved draft_id and revision",
        422,
    )
    row = tx.get("issue_drafts", actor.project, params["draft_id"])
    require(
        row["author_id"] == actor.id
        and row["grant_id"] == grant["id"]
        and row["connection_id"] == conn["id"],
        "Only the original author and grant can submit this draft",
        403,
    )
    require(
        row["status"] == "approved"
        and not row["action_id"]
        and row["revision"] == params["revision"]
        and approved(tx, row),
        "A matching approved and unsubmitted draft is required",
    )
    action = queue_action(
        tx,
        actor,
        conn,
        "issue.create",
        fields(row),
        grant_id=grant["id"],
        agent_name=author["name"],
        draft_id=row["id"],
    )
    tx.edit("issue_drafts", row["id"], status="submitted", action_id=action["id"], updated_at=now())
    return action


def may_send(tx, action):
    row = tx.one(
        "SELECT * FROM issue_drafts WHERE project_id=? AND action_id=?",
        action["project_id"],
        action["id"],
    )
    return (
        row
        and row["status"] == "submitted"
        and approved(tx, row)
        and action["params"] == fields(row)
        and row["author_id"] == action["requester"]
        and row["grant_id"] == action["grant_id"]
        and row["connection_id"] == action["connection_id"]
        and tx.one(
            "SELECT 1 FROM approvals WHERE action_id=? AND kind='founder' AND status='approved'",
            action["id"],
        )
    )


def allowed_read(tx, action):
    if action["operation"] != "issue.create" or not action["grant_id"]:
        return False
    grant = tx.get("tool_grants", action["project_id"], action["grant_id"])
    return grant["revoked_at"] is None and "issue.read" in grant["operations"]


def can_verify(tx, action):
    return action["status"] == "succeeded" and allowed_read(tx, action) and bool(may_send(tx, action))


def withdraw(tx, grant_id):
    tx.sql(
        "UPDATE approvals SET status='withdrawn',decided_at=? WHERE status='pending' AND id IN "
        "(SELECT approval_id FROM issue_drafts WHERE grant_id=?)",
        now(),
        grant_id,
    )
    tx.sql(
        "UPDATE issue_drafts SET status='withdrawn',updated_at=? WHERE grant_id=? AND status IN ('pending','approved')",
        now(),
        grant_id,
    )
