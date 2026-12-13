"""Revision-bound delivery checks, separate from a pre-run permission to execute."""

from .events import emit
from .identity import Actor
from .security import digest, json_text, now, redact, require

LEVELS = {"independent": 1, "small": 0, "medium": 1, "large": 2}
FAMILIES = {
    "openai": {"openai", "dot", "work", "business", "chatgpt", "codex", "codex-cloud"},
    "anthropic": {"anthropic", "claude", "duet", "claude-code", "cowork"},
    "google": {
        "google",
        "google-ai",
        "gemini",
        "gemini-cli",
        "gemini-agent",
        "agy",
        "minis",
        "workspace-agent",
    },
    "local-text": {"text"},
}


def family(agent):
    """Aliases, models, accounts and separate nodes cannot supply extra votes."""
    provider = agent["provider"]
    if provider in ("custom", "local-model"):
        provider = agent.get("service_id")
    if not provider:
        return None
    key = provider.lower().replace("_", "-").replace(".", "-")
    compact = key.replace("-", "")
    for source, aliases in FAMILIES.items():
        if compact in {s.replace("-", "") for s in aliases}:
            return source
    return "custom-" + key if key in {"human", "lead"} else key


def contributors(tx, pid, task_id):
    return tx.all(
        """WITH RECURSIVE sources(id) AS (
            VALUES (?) UNION SELECT d.depends_on FROM dependencies d JOIN sources s ON d.task_id=s.id
        )
        SELECT DISTINCT a.id,a.provider,a.service_id FROM sources s JOIN tasks t ON t.id=s.id
        JOIN agents a ON t.agent_id=a.id WHERE t.project_id=?""",
        task_id,
        pid,
    )


def artifact_policy(agent, text_artifact):
    require(
        text_artifact == (agent["adapter"] != "external"),
        "For a bundled executor explicitly choose final text as the delivery. "
        "For a file or build use an external executor reporting a merged artifact.",
        422,
    )


def settings(tx, actor, agent, body, deps, source):
    level = body.acceptance
    if level == "auto":
        # Incoming routes retain their separate input check unless a delivery policy is requested.
        level = "independent" if body.approval == "review" and not source else "none"
    require(
        not body.text_artifact or body.composite, "Only composite deliveries need a text artifact", 422
    )
    if body.composite:
        artifact_policy(agent, body.text_artifact)
        require(
            level in ("small", "medium", "large")
            and deps
            and all(d["review_level"] != "none" for d in deps),
            "Composite work needs a sized review and independently checked prerequisites",
            422,
        )
    if level in ("small", "medium", "large"):
        require(body.criteria and body.lead_id, "Provide acceptance criteria and a review lead", 422)
        lead = tx.get("agents", actor.project, body.lead_id)
        require(
            lead["id"] != agent["id"]
            and lead["enabled"]
            and lead["role"] == "coordinator"
            and lead["boundary"] == agent["boundary"]
            and {"read", "approve"} <= set(lead["permissions"]),
            "Select an authorized coordinator in this boundary, separate from the executor",
            422,
        )
        if deps:
            require(
                not any(
                    a["id"] == lead["id"] for d in deps for a in contributors(tx, actor.project, d["id"])
                ),
                "A contributor cannot be the final reviewer",
                422,
            )
        if level in ("medium", "large"):
            require(
                family(agent)
                and all(family(a) for d in deps for a in contributors(tx, actor.project, d["id"])),
                "Identify each implementation service before requesting independent service reviews",
                422,
            )
    else:
        require(not body.lead_id, "A review lead requires a small, medium or large delivery", 422)
        require(not body.criteria or level != "none", "Select a delivery review for these criteria", 422)
    return dict(
        review_level=level,
        criteria=redact(body.criteria),
        lead_id=body.lead_id,
        composite=body.composite,
        text_artifact=body.text_artifact,
    )


def children(tx, task):
    return tx.all(
        "SELECT t.id,t.status,t.revision,t.current_run FROM dependencies d JOIN tasks t "
        "ON t.id=d.depends_on WHERE d.task_id=? ORDER BY t.id",
        task["id"],
    )


def snapshot(tx, task, artifact):
    from .workplans import binding

    plan = binding(tx, task)
    text = task.get("text_artifact")
    if text:
        # Hash exactly what the reviewer can read after redaction, with no extra newline.
        # The submission revision separately binds the run, evidence and accepted inputs.
        reference = "text-sha256:" + digest(task["result"]["text"])
        require(artifact in (None, reference), "The recorded text does not match its reference")
        artifact = reference
    return dict(
        **({"text_artifact": True} if text else {}),
        **({"work_plan": plan} if plan else {}),
        task_id=task["id"],
        run_id=task["current_run"],
        artifact=artifact,
        criteria=task["criteria"],
        level=task["review_level"],
        executor=task["agent_id"],
        lead_id=task["lead_id"],
        result=task["result"],
        evidence=task["evidence"],
        composite=bool(task["composite"]),
        inputs=children(tx, task),
    )


def open_gate(tx, task, position):
    from .orchestrator import request_approval

    count = LEVELS[task["review_level"]]
    final = position >= count
    label = "Coordinator sign-off" if final else f"Independent delivery review {position + 1} of {count}"
    reason = f"{label}. Inspect the submitted result and evidence for this revision."
    return request_approval(
        tx,
        Actor(task["agent_id"], "agent", task["project_id"]),
        "signoff" if final else "delivery",
        reason,
        task,
        revision=task["revision"],
    )


def submit(tx, actor, task, changes, artifact):
    from .orchestrator import transition

    task = {**task, **changes}
    material = snapshot(tx, task, redact(artifact) if artifact else None)
    revision = digest(json_text(material))
    task["revision"] = revision
    tx.add(
        "submissions",
        id=revision,
        project_id=actor.project,
        task_id=task["id"],
        run_id=task["current_run"],
        artifact=material["artifact"] or revision,
        material=material,
        created_at=now(),
    )
    transition(tx, task, actor.id, "awaiting_review", revision=revision, **changes)
    open_gate(tx, task, 0)
    return revision


def votes(tx, task):
    return tx.all(
        "SELECT decided_by,service,decision,decided_at FROM approvals WHERE task_id=? "
        "AND kind='delivery' AND status='approved' AND revision=? ORDER BY rowid",
        task["id"],
        task["revision"],
    )


def eligible(tx, actor, task, gate):
    if "approve" not in actor.grants or "read" not in actor.grants:
        return None
    contributors_here = contributors(tx, actor.project, task["id"])
    if actor.id in {a["id"] for a in contributors_here}:
        return None
    if actor.kind == "user":
        if actor.interactive and task["review_level"] == "independent" and actor.id != task["requester"]:
            return "human"
        return None
    if actor.kind != "agent":
        return None
    reviewer = tx.get("agents", actor.project, actor.id)
    executor = tx.get("agents", actor.project, task["agent_id"])
    if not reviewer["enabled"] or reviewer["boundary"] != executor["boundary"]:
        return None
    if gate["kind"] == "signoff":
        return "lead" if actor.id == task["lead_id"] and reviewer["role"] == "coordinator" else None
    if reviewer["role"] != "reviewer" or actor.id in {task["lead_id"], task["requester"]}:
        return None
    service = family(reviewer)
    excluded = {family(a) for a in contributors_here}
    if not service or None in excluded or service in excluded:
        return None
    if any(v["service"] == service or v["decided_by"] == actor.id for v in votes(tx, task)):
        return None
    return service


def present(tx, actor, gate):
    if gate["kind"] not in {"delivery", "signoff"}:
        return gate
    task = tx.get("tasks", actor.project, gate["task_id"])
    allowed = bool(eligible(tx, actor, task, gate)) and gate["status"] == "pending"
    if actor.kind == "agent" and not allowed:
        return None
    gate["can_decide"] = allowed
    if allowed:
        record = tx.get("submissions", actor.project, gate["revision"])
        gate["submission"] = record["material"]
        gate["reviews"] = votes(tx, task)
    return gate


def still_authorized(tx, project, vote):
    reviewer = tx.get("agents", project, vote["decided_by"])
    return (
        reviewer["enabled"]
        and reviewer["role"] == "reviewer"
        and {"read", "approve"} <= set(reviewer["permissions"])
        and family(reviewer) == vote["service"]
    )


def decide(tx, actor, gate, body):
    from .orchestrator import transition

    task = tx.get("tasks", actor.project, gate["task_id"])
    require(
        task["status"] == "awaiting_review"
        and task["ownership"] == "local"
        and gate["revision"] == task["revision"] == body.revision
        and body.revision,
        "Review this exact pending delivery revision",
    )
    service = eligible(tx, actor, task, gate)
    require(service, "This identity cannot review this delivery", 403)
    record = tx.get("submissions", actor.project, body.revision)
    original = record["material"]
    actual = snapshot(tx, task, original["artifact"])
    require(
        record["task_id"] == task["id"]
        and actual == original
        and digest(json_text(actual)) == body.revision,
        "The submitted work or an input has changed. Review a fresh delivery.",
    )
    level = task["review_level"]
    count = LEVELS[level]
    prior = votes(tx, task)
    final = gate["kind"] == "signoff"
    require(len(prior) == count if final else len(prior) < count, "Check the order of the reviews")
    if body.approve:
        require(actual["evidence"], "Return the delivery for missing evidence")
        require(
            actual.get("work_plan", {}).get("complete", True),
            "A planned input is missing or linked to the wrong delivery",
        )
        if task["composite"]:
            require(
                actual["artifact"]
                and actual["inputs"]
                and all(p["status"] == "succeeded" and p["revision"] for p in actual["inputs"]),
                "Composite delivery requires a merged artifact and every accepted input",
            )
        require(
            all(still_authorized(tx, actor.project, v) for v in prior if v["service"] != "human"),
            "An earlier reviewer is unavailable. Return this revision for review.",
        )
    state = "approved" if body.approve else "rejected"
    tx.edit(
        "approvals",
        gate["id"],
        status=state,
        service=service,
        decision=redact(body.note),
        decided_by=actor.id,
        decided_at=now(),
    )
    emit(
        tx,
        actor.project,
        actor.id,
        "approval." + state,
        task=task,
        kind=gate["kind"],
        approval_id=gate["id"],
        revision=body.revision,
        service=service,
        note=redact(body.note),
    )
    if not body.approve:
        transition(tx, task, actor.id, "changes_requested", reason=redact(body.note))
    elif final or level == "independent":
        transition(tx, task, actor.id, "succeeded", evidence=task["evidence"], revision=body.revision)
        if task["source_json"] and task["writeback"]:
            from .integrations import queue_writeback

            queue_writeback(tx, actor, tx.get("tasks", actor.project, task["id"]))
    else:
        open_gate(tx, task, len(prior) + 1)
    return tx.get("approvals", actor.project, gate["id"])
