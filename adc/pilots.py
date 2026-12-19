"""One-shot private handoff of new organization work. Never infer a release from a snapshot."""

import json
from typing import Annotated, Literal

from pydantic import Field, StrictInt, StringConstraints

from . import enterprise, shadow, transfer
from .events import emit
from .models import Identifier, Model, Note, Task
from .security import digest, json_text, now, redact, require, uid

HOST_ONLY = "Only the host can change source ownership"


class Offer(Model):
    version: Literal[1]
    project_id: Identifier
    source: shadow.Source
    source_ref: shadow.Ref
    generation: shadow.Ref
    content_hash: shadow.Ref
    boundary: Literal["organization"]
    selection: enterprise.Selection
    criteria: Note
    expires_at: Annotated[StrictInt, Field(gt=0, le=2**53 - 1)]


class Work(Model):
    title: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
    prompt: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=65536)]


class Receipt(Model):
    version: Literal[1]
    project_id: Identifier
    source: shadow.Source
    source_ref: shadow.Ref
    generation: shadow.Ref
    pilot_id: Identifier
    return_hash: shadow.Ref
    status: Literal["received"]


def parse(raw, model):
    try:
        if len(raw) > 65536:
            raise ValueError
        data = json.loads(raw.decode("utf-8"), object_pairs_hook=shadow.unique)
        if not isinstance(data, dict) or type(data.get("version")) is not int:
            raise ValueError
        return model.model_validate(data, strict=True)
    except (RecursionError, ValueError, UnicodeError):
        raise ValueError("Expected a private version 1 handoff document") from None


def restricted(tx, pid):
    return bool(tx.meta("enterprise.pilots_only." + pid))


def check_policy(tx, pid, policy):
    if restricted(tx, pid):
        require(
            not policy.automation and policy.approve_all,
            "Keep automatic routing off and approvals on in a pilot sandbox",
            403,
        )


def unpaused(tx, pid, key):
    if key:
        row = tx.get("pilots", pid, key)
        require(
            row["status"] == "active" and not row["paused_at"],
            "Verify current source ownership on the host before proceeding",
            423,
        )


def host(tx, actor):
    actor.need("founder")
    require(actor.id == "host", HOST_ONLY, 403)
    require(restricted(tx, actor.project), "Select a dedicated enterprise sandbox", 403)
    require(not tx.meta("fenced"), "Restored installation is fenced", 423)


def describe(row):
    return {
        k: row[k]
        for k in (
            "id",
            "project_id",
            "source",
            "source_ref",
            "generation",
            "status",
            "created_at",
            "updated_at",
            "expires_at",
            "return_hash",
            "paused_at",
        )
    }


def list_pilots(tx, pid):
    return tx.all(
        """SELECT p.id,p.source,p.source_ref,p.status,p.paused_at,p.created_at,p.updated_at,p.expires_at,
        json_extract(p.snapshot,'$.selection.acceptance') AS acceptance,
        (SELECT COUNT(*) FROM tasks t WHERE t.pilot_id=p.id) AS turns,
        (SELECT t.id FROM tasks t WHERE t.pilot_id=p.id ORDER BY t.rowid DESC LIMIT 1) AS latest_task
        FROM pilots p WHERE p.project_id=? ORDER BY p.rowid DESC LIMIT 100""",
        pid,
    )


def ready(tx, pid, offer):
    require(not tx.meta("fenced"), "Restored installation is fenced", 423)
    selection = offer.selection
    require(selection.acceptance in {"medium", "large"}, "Independent review is required", 422)
    result = enterprise.evaluate(tx, pid, selection)
    require(result["eligible"], " ".join(result["missing"]))
    executor = tx.get("agents", pid, selection.executor_id)
    require(
        executor["adapter"] in {"external", "text"} and not executor["connection_id"],
        "Use a dedicated external or built-in text executor for this pilot",
        403,
    )


def reserve(tx, actor, offer, *, source_stopped):
    host(tx, actor)
    require(source_stopped, "Confirm that the previous scheduler is stopped for this item")
    pid = actor.project
    require(offer.project_id == pid, "Handoff project mismatch", 403)
    payload = offer.model_dump()
    require(redact(offer.criteria) == offer.criteria, "Remove secrets from acceptance criteria", 422)
    fingerprint = digest(json_text(payload))
    existing = tx.one(
        "SELECT * FROM pilots WHERE source_ref=? OR generation=?", offer.source_ref, offer.generation
    )
    if existing:
        require(
            existing["project_id"] == pid and existing["fingerprint"] == fingerprint,
            "This reference or generation has already been used",
        )
        return describe(existing)
    require(now() < offer.expires_at <= now() + 86400, "Use a fresh offer valid for at most one day")
    require(
        not tx.one(
            "SELECT 1 FROM shadow_items WHERE ref=? OR case_ref=? LIMIT 1",
            offer.source_ref,
            offer.source_ref,
        ),
        "Do not convert an existing inventory item into a new pilot",
    )
    ready(tx, pid, offer)
    stamp = now()
    row = tx.add(
        "pilots",
        id=uid("plt"),
        project_id=pid,
        source=offer.source,
        source_ref=offer.source_ref,
        generation=offer.generation,
        status="reserved",
        snapshot=payload,
        fingerprint=fingerprint,
        created_at=stamp,
        expires_at=offer.expires_at,
        updated_at=stamp,
        return_hash=None,
        paused_at=None,
    )
    # Notify the original requester through the private inbox only. A notice carries
    # neither the source reference nor the work and creates no webhook delivery.
    emit(
        tx,
        pid,
        actor.id,
        "pilot.reserved",
        pilot_id=row["id"],
        expires_at=offer.expires_at,
        recipients=[offer.selection.requester_id],
        ledger_only=True,
    )
    return describe(row)


def reconcile(tx, actor, offer, evidence, *, source_stopped):
    host(tx, actor)
    require(
        source_stopped and evidence.strip() and len(evidence) <= 2000 and redact(evidence) == evidence,
        "Verify both the prior host and source have stopped. Supply the evidence reference.",
    )
    row = tx.one(
        "SELECT * FROM pilots WHERE project_id=? AND source_ref=?", actor.project, offer.source_ref
    )
    require(
        row
        and row["paused_at"]
        and row["status"] in {"reserved", "active"}
        and row["fingerprint"] == digest(json_text(offer.model_dump())),
        "Match the exact paused generation and offer",
    )
    tx.edit("pilots", row["id"], paused_at=None, updated_at=now())
    emit(tx, actor.project, actor.id, "pilot.reconciled", pilot_id=row["id"], evidence=evidence)
    return describe(tx.get("pilots", actor.project, row["id"]))


def private_coordinator(tx, actor):
    if (
        actor.kind != "agent"
        or actor.gateway_executor
        or not {"read", "inbox", "dispatch"} <= set(actor.grants)
        or not restricted(tx, actor.project)
    ):
        return False
    return bool(
        tx.one(
            """SELECT 1 FROM credentials c JOIN agents a ON a.id=c.subject AND a.project_id=c.project_id
        WHERE c.id=? AND c.kind='agent' AND c.subject=? AND c.project_id=?
        AND c.revoked_at IS NULL AND c.expires_at>? AND a.enabled=1 AND a.role='coordinator'
        AND a.boundary='organization' AND a.adapter='external'
        AND NOT EXISTS(SELECT 1 FROM gemini_bindings g WHERE g.agent_id=a.id)""",
            actor.credential,
            actor.id,
            actor.project,
            now(),
        )
    )


def assigned(tx, actor, *, limit, before):
    require(private_coordinator(tx, actor), "Use a private organization requester key", 403)
    require(not tx.meta("fenced"), "Restored installation is fenced", 423)
    items = tx.all(
        """SELECT rowid AS position,id AS pilot_id,status,expires_at,created_at,
        json_extract(snapshot,'$.selection.executor_id') AS executor_id,
        json_extract(snapshot,'$.selection.lead_id') AS lead_id,
        json_extract(snapshot,'$.selection.acceptance') AS acceptance,
        (SELECT t.id FROM tasks t WHERE t.pilot_id=p.id ORDER BY t.rowid LIMIT 1) AS initial_task_id
        FROM pilots p WHERE project_id=? AND json_extract(snapshot,'$.selection.requester_id')=?
        AND paused_at IS NULL AND (status='active' OR (status='reserved' AND expires_at>?))
        AND (?=0 OR rowid<?) ORDER BY rowid DESC LIMIT ?""",
        actor.project,
        actor.id,
        now(),
        before,
        before,
        limit + 1,
    )
    return {
        "items": items[:limit],
        "before": items[limit - 1]["position"] if len(items) > limit else None,
    }


def requester(tx, actor, offer):
    actor.need("read", "dispatch", "inbox")
    require(
        actor.id == offer.selection.requester_id and private_coordinator(tx, actor),
        "Use the original coordinator's private credential",
        403,
    )


def start(tx, actor, pilot_id, work):
    from .orchestrator import create_task

    row = tx.get("pilots", actor.project, pilot_id)
    offer = Offer.model_validate(row["snapshot"])
    requester(tx, actor, offer)
    require(not row["paused_at"], "Reconcile this restored pilot first", 423)
    fields = work.model_dump()
    require(
        redact(fields) == fields and offer.content_hash == digest(json_text(fields)),
        "Task content differs from the released request",
    )
    if row["status"] == "active":
        return tx.one("SELECT * FROM tasks WHERE pilot_id=? ORDER BY rowid LIMIT 1", pilot_id)
    require(
        row["status"] == "reserved" and row["expires_at"] > now(), "This offer expired or was released"
    )
    ready(tx, actor.project, offer)
    s = offer.selection
    task = create_task(
        tx,
        actor,
        Task(
            **fields,
            agent_id=s.executor_id,
            boundary="organization",
            approval="founder",
            acceptance=s.acceptance,
            criteria=offer.criteria,
            lead_id=s.lead_id,
            reason="Check source custody, scope and review coverage before this pilot starts.",
        ),
        pilot_id=pilot_id,
    )
    tx.edit("pilots", pilot_id, status="active", updated_at=now())
    emit(tx, actor.project, actor.id, "pilot.started", pilot_id=pilot_id, task_id=task["id"])
    return task


def lineage(tx, actor, body, *, initial, standalone):
    """Only the original coordinator can append, even when using the normal task endpoint."""
    if not restricted(tx, actor.project):
        require(not initial, "A handoff needs a dedicated enterprise sandbox")
        return None
    require(
        standalone and not body.depends_on and not body.composite,
        "Pilot tasks must stay independent of other tasks and routes",
        403,
    )
    if initial:
        require(not body.session_id, "A pilot starts a fresh session")
        return initial
    require(body.session_id, "Use a reserved offer in this project", 403)
    row = tx.one(
        """SELECT p.* FROM pilots p JOIN tasks t ON t.pilot_id=p.id
        WHERE t.session_id=? AND p.project_id=? AND p.status='active' ORDER BY t.rowid DESC LIMIT 1""",
        body.session_id,
        actor.project,
    )
    require(row, "No active pilot owns this session", 403)
    require(not row["paused_at"], "Reconcile this restored pilot first", 423)
    offer = Offer.model_validate(row["snapshot"])
    requester(tx, actor, offer)
    require(body.agent_id == offer.selection.executor_id, "Retain the original pilot executor", 403)
    ready(tx, actor.project, offer)
    return row["id"]


def can_run(tx, task):
    row = tx.get("pilots", task["project_id"], task["pilot_id"])
    if row["status"] != "active" or row["paused_at"] or tx.meta("fenced"):
        return False
    offer = Offer.model_validate(row["snapshot"])
    selection = offer.selection
    return (
        task["agent_id"] == selection.executor_id
        and task["requester"] == selection.requester_id
        and task["lead_id"] == selection.lead_id
        and task["review_level"] == selection.acceptance
        and task["criteria"] == offer.criteria
        and not task["writeback"]
        and bool(
            tx.one(
                "SELECT 1 FROM approvals WHERE task_id=? AND kind='founder' AND status='approved'",
                task["id"],
            )
        )
        and enterprise.evaluate(tx, task["project_id"], selection)["eligible"]
    )


def release(tx, actor, pilot_id, evidence, *, confirmed_stopped=False):
    host(tx, actor)
    pid = actor.project
    row = tx.get("pilots", pid, pilot_id)
    if row["status"] in {"released", "returned"}:
        return describe(row)
    require(not row["paused_at"], "Reconcile this restored pilot first", 423)
    require(
        evidence.strip() and len(evidence) <= 2000 and redact(evidence) == evidence,
        "Provide a non-secret rollback reference",
    )
    tasks = tx.all("SELECT * FROM tasks WHERE project_id=? AND pilot_id=? ORDER BY rowid", pid, pilot_id)
    require(bool(tasks) == (row["status"] == "active"), "Review the handoff history")
    if any(t["status"] in {"timed_out", "interrupted"} for t in tasks):
        require(confirmed_stopped, "Confirm the old executor has stopped and its effects are reconciled")
    transfer.release_group(tx, actor, tasks, evidence)
    stamp = now()
    data = {
        "version": 1,
        "pilot_id": pilot_id,
        "project_id": pid,
        "source": row["source"],
        "source_ref": row["source_ref"],
        "generation": row["generation"],
        "fingerprint": row["fingerprint"],
        "status": "released",
        "released_at": stamp,
        "evidence": evidence,
        "reservation_notice": tx.one(
            """SELECT e.id,e.at,r.at AS received_at FROM events e
               LEFT JOIN receipts r ON r.event_id=e.id AND r.recipient=?
               WHERE e.project_id=? AND e.type='pilot.reserved' AND json_extract(e.data,'$.pilot_id')=?""",
            row["snapshot"]["selection"]["requester_id"],
            pid,
            pilot_id,
        ),
        "turns": [transfer.export_task(tx, pid, tx.get("tasks", pid, t["id"])) for t in tasks],
    }
    checksum = digest(json_text(data))
    tx.edit("pilots", pilot_id, status="released", updated_at=stamp, data=data, return_hash=checksum)
    emit(tx, pid, actor.id, "pilot.released", pilot_id=pilot_id, return_hash=checksum)
    return describe(tx.get("pilots", pid, pilot_id))


def export(tx, actor, pilot_id):
    actor.need("founder")
    require(actor.id == "host", HOST_ONLY, 403)
    row = tx.get("pilots", actor.project, pilot_id)
    require(
        row["status"] in {"released", "returned"}
        and row["data"]
        and row["return_hash"] == digest(json_text(row["data"])),
        "Release and verify the item before returning it",
    )
    return {"delta": row["data"], "return_hash": row["return_hash"]}


def confirm(tx, actor, receipt):
    host(tx, actor)
    row = tx.get("pilots", actor.project, receipt.pilot_id)
    require(
        row["status"] in {"released", "returned"}
        and all(
            row[k] == getattr(receipt, k)
            for k in ("project_id", "source", "source_ref", "generation", "return_hash")
        ),
        "Mismatched source receipt",
    )
    if row["status"] == "released":
        tx.edit("pilots", row["id"], status="returned", updated_at=now())
        emit(
            tx,
            actor.project,
            actor.id,
            "pilot.returned",
            pilot_id=row["id"],
            return_hash=row["return_hash"],
        )
    return describe(tx.get("pilots", actor.project, row["id"]))
