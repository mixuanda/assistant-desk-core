"""Content-free comparisons. A source observation is never permission to start work."""

import json
from collections import Counter
from typing import Annotated, Literal

from pydantic import Field, StrictInt, StringConstraints, ValidationError

from .models import Identifier, Model
from .security import digest, json_text, now, require

MAX_BYTES = 8 * 1024 * 1024
MAX_ITEMS = 10000
Ref = Annotated[str, StringConstraints(strict=True, pattern=r"^[a-f0-9]{64}$")]
Prefix = Annotated[str, StringConstraints(strict=True, pattern=r"^[a-f0-9]{8,64}$")]
Source = Annotated[str, StringConstraints(strict=True, pattern=r"^[a-z][a-z0-9-]{0,39}$")]
State = Literal[
    "queued",
    "offered",
    "claimed",
    "running",
    "cancelling",
    "cancelled",
    "awaiting_approval",
    "awaiting_acceptance",
    "delivery_accepted",
    "failed",
    "hold_internal",
    "existing_execution_linked",
    "planning_reconcile",
    "coordination_answer",
    "blocked",
    "pending",
    "verified",
    "confirmed",
    "response",
    "error",
    "source_changed",
    "native_route",
    "connector_context",
    "superseded",
    "deferred",
    "pending_link",
    "pending_reciprocal_link",
    "needs_reconciliation",
    "observed",
    "manual",
    "coordinator",
    "linked",
    "backlog",
    "unstarted",
    "started",
    "reported_complete",
    "duplicate",
    "paused",
    "unobserved",
    "unknown",
    "overdue",
    "missing_owner",
    "stale",
    "unverified_session",
    "runtime_attention",
    "runtime_unobserved",
    "missing_runtime_owner",
    "checkpoint_pending",
    "checkpoint_verified",
    "progress_mismatch",
    "unmapped",
]
Binding = Literal[
    "executor",
    "reviewer",
    "artifact",
    "result",
    "comment",
    "receipt",
    "thread",
    "turn",
    "source_event",
    "delivery",
    "approval",
    "request",
    "original",
    "version",
    "remote_version",
    "native",
    "attempt",
    "notification",
]


class Observation(Model):
    ref: Ref
    kind: Literal[
        "request",
        "attempt",
        "receipt",
        "thread",
        "dependency",
        "notice",
        "issue",
        "reply",
        "approval",
        "link",
        "delivery",
        "handoff",
        "runtime",
        "finding",
        "checkpoint",
        "activity",
    ]
    state: State
    case_ref: Ref | None = None
    session_ref: Ref | None = None
    parent_ref: Ref | None = None
    bindings: dict[Binding, Ref] = {}


class Snapshot(Model):
    version: Literal[1]
    project_id: Identifier
    boundary: Literal["organization"]
    source: Source
    issuer: Ref
    captured_at: Annotated[StrictInt, Field(gt=0, le=2**53 - 1)]
    observed_at: Annotated[StrictInt, Field(gt=0, le=2**53 - 1)] | None = None
    items: list[Observation] = Field(max_length=MAX_ITEMS)


def unique(pairs):
    record = dict(pairs)
    if len(record) != len(pairs):
        raise ValueError("Duplicate field")
    return record


def parse(raw, *, batch=False):
    # In particular, never echo a field name, a private payload or a rejected row in stderr.
    try:
        if len(raw) > MAX_BYTES:
            raise ValueError
        doc = json.loads(raw.decode("utf-8"), object_pairs_hook=unique)
        if batch:
            if (
                not isinstance(doc, list)
                or not 1 <= len(doc) <= 64
                or not all(isinstance(v, dict) and type(v.get("version")) is int for v in doc)
            ):
                raise ValueError
            snapshots = [Snapshot.model_validate(v, strict=True) for v in doc]
            if (
                len(set(s.source for s in snapshots)) != len(snapshots)
                or len({(s.captured_at, s.project_id, s.issuer) for s in snapshots}) != 1
                or sum(len(s.items) for s in snapshots) > MAX_ITEMS
            ):
                raise ValueError
            return snapshots
        if not isinstance(doc, dict) or type(doc.get("version")) is not int:
            raise ValueError
        return Snapshot.model_validate(doc, strict=True)
    except (ValueError, ValidationError, RecursionError, UnicodeError):
        raise ValueError(
            "Expected a bounded version 1 organization inventory with opaque references only"
        ) from None


def summarize(items):
    return {
        "total": len(items),
        "cases": len({r["case_ref"] for r in items if r["case_ref"]}),
        "sessions": len({r["session_ref"] for r in items if r["session_ref"]}),
        "kinds": dict(sorted(Counter(r["kind"] for r in items).items())),
        "states": dict(sorted(Counter(r["state"] for r in items).items())),
    }


def compare(tx, actor, snapshot, *, stage=False, allow_empty=False):
    actor.need("founder")
    pid, source = actor.project, snapshot.source
    require(snapshot.project_id == pid, "Inventory belongs to a different project", 403)
    require(not tx.meta("fenced"), "Restored installation is fenced")
    received = now()
    captured = snapshot.captured_at
    require(captured <= received + 60, "Observation time is in the future")
    observed = snapshot.observed_at
    require(observed is None or observed <= captured, "Source observation is later than its export")
    previous = tx.one("SELECT * FROM shadow_sources WHERE project_id=? AND source=?", pid, source)
    if previous:
        require(
            previous["issuer"] == snapshot.issuer,
            "Source binding changed. Review the exporter before using a new namespace.",
        )
        require(captured >= previous["captured_at"], "Older inventory rejected")
        last = previous["data"].get("observed_at")
        require(
            last is None or (observed is not None and observed >= last),
            "Source observation is older or missing",
        )
        if captured == previous["captured_at"]:
            require(observed == last, "Source time changed for the same export")
    records = {r.ref: r.model_dump() for r in snapshot.items}
    require(len(records) == len(snapshot.items), "Duplicate observation reference", 422)
    ordered = [records[k] for k in sorted(records)]
    fingerprint = digest(
        json_text({"source": source, "project_id": pid, "issuer": snapshot.issuer, "items": ordered})
    )
    if previous and captured == previous["captured_at"]:
        require(
            fingerprint == previous["fingerprint"], "Conflicting observations at the same capture time"
        )
    old = {
        r["ref"]: r
        for r in tx.all("SELECT * FROM shadow_items WHERE project_id=? AND source=?", pid, source)
    }
    previous_live = {key for key, row in old.items() if row["present"]}
    absent = sorted(previous_live - records.keys())
    require(
        not stage or records or not absent or allow_empty,
        "An empty snapshot would mark every item missing. Check the source and explicitly allow an empty snapshot.",
    )
    changes = {}
    for item in ordered:
        ref = item["ref"]
        prior = old.get(ref)
        require(item["parent_ref"] != ref, "An observation cannot reference itself", 422)
        if not prior:
            changes[ref] = "added"
        else:
            require(item["kind"] == prior["kind"], "An observation changed kind")
            if not prior["present"]:
                changes[ref] = "returned"
            elif any(prior[k] != v for k, v in item.items()):
                changes[ref] = "changed"
    changes.update({ref: "missing" for ref in absent})
    stats = Counter(changes.values())
    delta = {k: stats[k] for k in ("added", "changed", "returned", "missing")}
    delta["unchanged"] = len(records) - len(changes) + len(absent)
    revision = (previous["revision"] if previous else 0) + int(bool(changes) or not previous)
    summary = {**summarize(ordered), "delta": delta, "observed_at": observed}
    result = {
        "source": source,
        "captured_at": captured,
        "revision": revision,
        "fingerprint": fingerprint,
        "mode": "stage" if stage else "diff",
        **summary,
    }
    if not stage or (previous and captured == previous["captured_at"]):
        return result
    tx.sql(
        """INSERT INTO shadow_sources(project_id,source,issuer,captured_at,received_at,fingerprint,revision,data)
              VALUES (?,?,?,?,?,?,?,?) ON CONFLICT(project_id,source) DO UPDATE SET
              captured_at=excluded.captured_at,received_at=excluded.received_at,
              fingerprint=excluded.fingerprint,revision=excluded.revision,data=excluded.data""",
        pid,
        source,
        snapshot.issuer,
        captured,
        received,
        fingerprint,
        revision,
        summary,
    )
    if not changes and previous:
        return result
    for ref, change in changes.items():
        history = records.get(ref) or {k: old[ref][k] for k in Observation.model_fields}
        tx.add(
            "shadow_history",
            project_id=pid,
            source=source,
            ref=ref,
            revision=revision,
            change=change,
            captured_at=captured,
            data=history,
        )
        if change == "missing":
            tx.sql(
                """UPDATE shadow_items SET present=0,prior_state=state,last_change=?,change='missing'
                       WHERE project_id=? AND source=? AND ref=?""",
                revision,
                pid,
                source,
                ref,
            )
            continue
        item = records[ref]
        tx.sql(
            """INSERT INTO shadow_items
                  (project_id,source,ref,kind,state,case_ref,session_ref,parent_ref,bindings,present,last_change,change)
                  VALUES (?,?,?,?,?,?,?,?,?,1,?,?) ON CONFLICT(project_id,source,ref) DO UPDATE SET
                  prior_state=shadow_items.state,state=excluded.state,case_ref=excluded.case_ref,
                  session_ref=excluded.session_ref,parent_ref=excluded.parent_ref,bindings=excluded.bindings,
                  present=1,last_change=excluded.last_change,change=excluded.change""",
            pid,
            source,
            ref,
            item["kind"],
            item["state"],
            item["case_ref"],
            item["session_ref"],
            item["parent_ref"],
            item["bindings"],
            revision,
            change,
        )
    tx.add(
        "shadow_checks",
        project_id=pid,
        source=source,
        revision=revision,
        captured_at=captured,
        received_at=received,
        fingerprint=fingerprint,
        data=summary,
    )
    return result


def reports(tx, pid):
    return [
        {
            "source": row["source"],
            "captured_at": row["captured_at"],
            "received_at": row["received_at"],
            "revision": row["revision"],
            "fingerprint": row["fingerprint"],
            **row["data"],
        }
        for row in tx.all(
            """SELECT source,captured_at,received_at,revision,fingerprint,data
                              FROM shadow_sources WHERE project_id=? ORDER BY source""",
            pid,
        )
    ]


def details(tx, pid, source, after=None, limit=100, *, state=None, prefix=None, present=None):
    info = tx.one("SELECT revision FROM shadow_sources WHERE project_id=? AND source=?", pid, source)
    require(info, "Unknown inventory", 404)
    pattern = f"{prefix}%" if prefix else None
    items = tx.all(
        """SELECT ref,case_ref,session_ref,parent_ref,bindings,kind,state,present,change,prior_state,last_change
                 FROM shadow_items WHERE project_id=? AND source=? AND (? IS NULL OR ref>?)
                 AND (? IS NULL OR state=?) AND (? IS NULL OR present=?)
                 AND (? IS NULL OR ref LIKE ? OR case_ref LIKE ? OR session_ref LIKE ?)
                 ORDER BY ref LIMIT ?""",
        pid,
        source,
        after,
        after,
        state,
        state,
        present,
        present,
        pattern,
        pattern,
        pattern,
        pattern,
        limit + 1,
    )
    for item in items:
        item["present"] = bool(item["present"])
    history = tx.all(
        """SELECT revision,captured_at,received_at,fingerprint,data FROM shadow_checks
                         WHERE project_id=? AND source=? ORDER BY revision DESC LIMIT 10""",
        pid,
        source,
    )
    return {
        "source": source,
        "revision": info["revision"],
        "items": items[:limit],
        "next": items[limit - 1]["ref"] if len(items) > limit else None,
        "history": history,
    }


def trace(tx, pid, source, ref, before=None):
    """Join only explicit case references, never titles or a guessed identity."""
    row = tx.one(
        "SELECT * FROM shadow_items WHERE project_id=? AND source=? AND ref=?", pid, source, ref
    )
    require(row, "Unknown observation", 404)
    history = tx.all(
        """SELECT revision,change,captured_at,data FROM shadow_history
        WHERE project_id=? AND source=? AND ref=? AND (? IS NULL OR revision<?)
        ORDER BY revision DESC LIMIT 26""",
        pid,
        source,
        ref,
        before,
        before,
    )
    cases = []
    if row["case_ref"]:
        cases = tx.all(
            """SELECT i.source,i.ref,i.kind,i.state,i.present FROM shadow_items i
            JOIN shadow_sources s ON s.project_id=i.project_id AND s.source=i.source
            WHERE i.project_id=? AND i.case_ref=? AND (i.source<>? OR i.ref<>?)
            AND s.issuer=(SELECT issuer FROM shadow_sources WHERE project_id=? AND source=?)
            ORDER BY i.source,i.ref LIMIT 101""",
            pid,
            row["case_ref"],
            source,
            ref,
            pid,
            source,
        )
        for related in cases:
            related["present"] = bool(related["present"])
    return {
        "history": history[:25],
        "before": history[24]["revision"] if len(history) > 25 else None,
        "related": cases[:100],
        "more_related": len(cases) > 100,
    }


def case_records(tx, pid, prefix, offset=0):
    """Resolve only one case in one exporter namespace. Never join by a similar title."""
    from pydantic import TypeAdapter

    TypeAdapter(Prefix).validate_python(prefix)
    require(0 <= offset <= 2**31 - 1, "Invalid page", 422)
    matches = tx.all(
        """SELECT DISTINCT i.case_ref,s.issuer FROM shadow_items i
           JOIN shadow_sources s ON s.project_id=i.project_id AND s.source=i.source
           WHERE i.project_id=? AND i.case_ref >= ? AND i.case_ref <= ? LIMIT 2""",
        pid,
        prefix,
        prefix.ljust(64, "f"),
    )
    require(matches, "No case matches this reference", 404)
    require(len(matches) == 1, "Multiple cases match. Check the exporter and use the full reference.")
    case = matches[0]
    rows = tx.all(
        """SELECT i.source,i.ref,i.kind,i.state,i.present,i.change,i.last_change,i.prior_state,
           i.case_ref,i.parent_ref,i.session_ref,i.bindings,s.captured_at,
           json_extract(s.data,'$.observed_at') AS observed_at
           FROM shadow_items i JOIN shadow_sources s ON s.project_id=i.project_id AND s.source=i.source
           WHERE i.project_id=? AND i.case_ref=? AND s.issuer=?
           ORDER BY i.present DESC,CASE i.kind WHEN 'issue' THEN 1 WHEN 'runtime' THEN 2
           WHEN 'finding' THEN 3 WHEN 'request' THEN 4 WHEN 'attempt' THEN 5 ELSE 6 END,
           i.source,i.ref LIMIT 101 OFFSET ?""",
        pid,
        case["case_ref"],
        case["issuer"],
        offset,
    )
    for row in rows:
        row["present"] = bool(row["present"])
    return {
        "case_ref": case["case_ref"],
        "items": rows[:100],
        "next": offset + 100 if len(rows) > 100 else None,
    }
