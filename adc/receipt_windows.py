"""A bounded alternative to single-use receipt consent. Never grants general writes."""

from .events import emit
from .security import now

# Old releases expect a source kind here. The incompatible marker denies reservation
# and the absence of a singular "action" denies dispatch when reading a newer grant.
MARKER = "window.v1"
BUSY = {"sending", "uncertain", "confirmed"}
NORMAL = {"receipt_ready", "sending", "succeeded"}


def present(permit):
    return bool(permit and ("max_receipts" in permit or permit.get("receipt_only") == MARKER))


def statuses(tx, conn, permit):
    return {key: tx.get("actions", conn["project_id"], key)["status"] for key in permit["actions"]}


def permits(tx, conn, permit, kind, action_id=None):
    ids = permit.get("actions", [])
    cap = permit.get("max_receipts")
    if (
        permit.get("receipt_only") != MARKER
        or permit.get("withdrawn")
        or permit["kind"] != kind
        or permit.get("action")
        or type(cap) is not int
        or not 2 <= cap <= 20
        or not isinstance(ids, list)
        or len(ids) > cap
        or len(ids) != len(set(ids))
        or (action_id is None and len(ids) >= cap)
        or (action_id is not None and ids.count(action_id) != 1)
    ):
        return False
    return set(statuses(tx, conn, permit).values()) <= NORMAL


def summary(tx, conn, permit, live):
    counts = list(statuses(tx, conn, permit).values())
    if permit.get("withdrawn"):
        state = "reconcile" if BUSY.intersection(counts) else "withdrawn"
    elif not set(counts) <= NORMAL:
        state = "paused"
    elif not live:
        state = "expired"
    elif len(counts) >= permit["max_receipts"]:
        state = "exhausted"
    else:
        state = "open"
    return dict(
        state=state,
        max_receipts=permit["max_receipts"],
        used=len(counts),
        succeeded=counts.count("succeeded"),
        pending=counts.count("receipt_ready"),
        sending=counts.count("sending"),
        uncertain=counts.count("uncertain"),
    )


def retire(tx, conn, permit, ref, actor):
    """Cancel pending slots together. An in-flight or ambiguous write stays traceable."""
    states = statuses(tx, conn, permit)
    for key, status in states.items():
        if status == "receipt_ready":
            tx.edit(
                "actions",
                key,
                status="cancelled",
                updated_at=now(),
                error="Receipt window closed before sending.",
            )
            emit(tx, conn["project_id"], actor, "action.cancelled", action_id=key)
    unresolved = bool(BUSY.intersection(states.values()))
    tx.set_meta(ref, {**permit, "withdrawn": True} if unresolved else None)
    emit(
        tx,
        conn["project_id"],
        actor,
        "linear.receipt_window_closed",
        connection_id=conn["id"],
        consent_id=permit["id"],
        used=len(states),
        reconcile=unresolved,
    )
    return {"enabled": False, "reconcile": unresolved}
