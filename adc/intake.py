"""Conservative, local triage of untrusted messages. No operation grants here."""

import re

from .events import emit
from .security import now, redact, require

CONTEXT = re.compile(
    r"\b(?:do not|don['’]t|never|no need to|please avoid)\s+(?:assign|delegate|start|work|dispatch|create|implement|review|save|fix|check|investigate|send|open|file|do|act|take)\b"
    r"|\b(?:context only|for (?:your )?(?:information|reference) only|no action (?:needed|required)|just (?:discussing|sharing)|fyi only)\b"
    r"|(?:不要|不用|不必|別|别|暂不|暫不|无需|無需|先不|禁止|勿)(?:再|先|直接)?(?:派|指派|分配|安排|交办|交辦|处理|處理|开工|開工|执行|執行|建[卡单單]|发[布送]|發[布送])"
    r"|(?:仅供参考|僅供參考|仅讨论|僅討論|只是讨论|只是討論|仅同步|僅同步|只是同步)",
    re.I,
)
HANDOFF = re.compile(
    r"(?:^|[.!?]\s+)(?:(?:please|kindly|can you|could you|would you)\s+)*(?:assign|delegate|hand (?:this|it) (?:off|to)|dispatch|implement|review|save|check|investigate|fix|take (?:this|ownership)|create (?:an? |the )?(?:issue|ticket|task)|file (?:an? |the )?(?:issue|ticket|task))\b"
    r"|(?:请|請|麻烦|麻煩|帮我|幫我|交给|交給|指派|分配|派单|派單|委派|安排)(?:你|把|将|將|一下|尽快|儘快|来|來|去|直接|\s)*.{0,80}?(?:处理|處理|负责|負責|交给|交給|派单|派單|指派|分配|完成|落实|落實|修好|修复|修復|实现|實現|创建|建立|建卡|建单|建單|做|送审|送審|提交|交付|审核|審核|复核|複核|检查|檢查|保存)"
    r"|^(?:请|請)?(?:指派|委派|派单|派單|交给|交給)",
    re.I,
)
QUESTION = re.compile(
    r"[?？]|^(?:what|when|why|where|who|which|how|is|will|are|can|could|does|did|any update)\b"
    r"|(?:请问|請問|为什么|為什麼|什么时候|什麼時候|怎么样|怎麼樣|什么情况|什麼情況|进度如何|進度如何|吗$|嗎$)",
    re.I,
)


def classify(provider, event):
    # An ordinary message is never promoted to an automatic route by a text match.
    if not (
        (provider == "slack" and event.kind in {"message", "mention"})
        or (provider == "linear" and event.kind in {"comment.create", "comment.update"})
    ):
        return None, None
    text = re.sub(r"^(<@[^>]{1,100}>[,:，：\s]*)+", "", event.summary[:60000].strip())
    if CONTEXT.search(text):
        return "context", "The message asks for no action or supplies background only."
    if HANDOFF.search(text):
        return "handoff", "Assignment language detected. Confirm the scope and intended executor."
    if QUESTION.search(text):
        return "question", "Question detected. Check the source before answering."
    return "clarify", "Intent is uncertain. Check the source before routing."


def mark_superseded(tx, row):
    """Preserve the original evidence and stop only the exact local draft or task."""
    from .orchestrator import cancel_local

    project, conn, key = row["project_id"], row["connection_id"], row["id"]
    source = row["source_json"]
    if tx.get("incoming", project, key)["source_json"].get("superseded"):
        return
    tx.edit("incoming", key, source_json={**source, "superseded": True})
    task_id = None
    if row.get("task_id"):
        task = tx.get("tasks", project, row["task_id"])
        origin = task["source_json"] or {}
        # Never manipulate an imported task or work that has been handed back.
        if (
            task["ownership"] == "local"
            and origin.get("incoming") == key
            and origin.get("connection_id") == conn
        ):
            task_id = task["id"]
            if task["status"] in {
                "awaiting_approval",
                "blocked",
                "queued",
                "dispatched",
                "accepted",
                "running",
                "awaiting_review",
            }:
                cancel_local(tx, conn, task)
    # A send already in progress remains uncertain. Do not assume that it
    # was recalled, and never convert a finished delivery into a retry.
    waiting = tx.all(
        "SELECT id FROM actions WHERE project_id=? AND connection_id=? AND "
        "operation='issue.comment' AND (id=? OR task_id=?) "
        "AND status IN ('draft','awaiting_approval','queued')",
        project,
        conn,
        row.get("reply_action"),
        task_id,
    )
    for item in waiting:
        tx.sql(
            "UPDATE approvals SET status='withdrawn',decided_at=? "
            "WHERE action_id=? AND status='pending'",
            now(),
            item["id"],
        )
        tx.edit(
            "actions",
            item["id"],
            status="cancelled",
            updated_at=now(),
            error="Source comment changed or removed",
        )
    emit(tx, project, conn, "incoming.superseded", incoming=key, withdrawn_replies=len(waiting))


def reconcile_comment(tx, row):
    """Match authenticated authors within one connector, issue and comment only."""
    from .adapters.collaboration import instant_ms

    src = row["source_json"]
    if not src.get("confirmed_author"):
        return
    candidates = tx.all(
        "SELECT * FROM incoming WHERE project_id=? AND connection_id=? "
        "AND kind IN ('comment.create','comment.update','comment.remove') AND id<>? "
        "AND json_extract(source_json,'$.issue')=? AND json_extract(source_json,'$.comment')=? "
        "AND json_extract(source_json,'$.user')=? AND json_extract(source_json,'$.confirmed_author')=1",
        row["project_id"],
        row["connection_id"],
        row["id"],
        src["issue"],
        src["comment"],
        src["user"],
    )
    # Identical redeliveries with a new edit time are evidence, never new work.
    # Do not stop the original task just because the platform refreshed metadata.
    if row["kind"] == "comment.update" and not any(r["kind"] == "comment.remove" for r in candidates):
        current = [r for r in candidates if not r["source_json"].get("superseded")]
        if (
            len(current) == 1
            and current[0]["summary"] == row["summary"]
            and not (src.get("input_incomplete") or current[0]["source_json"].get("input_incomplete"))
        ):
            mark_superseded(tx, row)
            return
    # Removal is final for this exact comment ID regardless of delivery order.
    # An edit outranks creation. Two edits need trusted provider timestamps.
    for other in candidates:
        if row["kind"] == "comment.remove":
            if other["kind"] != "comment.remove":
                mark_superseded(tx, other)
        elif other["kind"] == "comment.remove":
            mark_superseded(tx, row)
        elif row["kind"] == "comment.create":
            mark_superseded(tx, row)
        elif other["kind"] == "comment.create":
            mark_superseded(tx, other)
        else:
            a = instant_ms(src.get("updated_at_provider"))
            b = instant_ms(other["source_json"].get("updated_at_provider"))
            if a is None or b is None or a <= b:
                mark_superseded(tx, row)
            if a is None or b is None or b <= a:
                mark_superseded(tx, other)


def require_complete(record):
    source = record.get("source_json") or {}
    require(
        not source.get("superseded"),
        "Source comment changed or was removed. Check the current original before proceeding.",
        409,
    )
    require(
        not source.get("missing_scope"),
        "Scope unavailable. This connector cannot read the full issue. Check the original.",
        409,
    )
    require(
        not (record.get("source_json") or {}).get("input_incomplete"),
        "Incomplete input. Check the original Linear event before requesting new work.",
        409,
    )


def correct(tx, actor, record, body):
    from .intake_receipts import dismiss

    require_complete(record)
    require(
        record["status"] in {"pending", "context", "reviewed"}
        and record["decision"]
        and not record["task_id"],
        "This item cannot be reclassified",
    )
    status = "context" if body.decision == "context" else "pending"
    if body.decision != "question":
        dismiss(tx, record)
    tx.edit(
        "incoming",
        record["id"],
        status=status,
        decision=body.decision,
        decision_note=redact(body.note),
        decided_by=actor.id,
        decided_at=now(),
    )
    emit(
        tx,
        actor.project,
        actor.id,
        "incoming.classified",
        incoming=record["id"],
        previous=record["decision"],
        decision=body.decision,
        note=redact(body.note),
        status=status,
    )
    return tx.get("incoming", actor.project, record["id"])
