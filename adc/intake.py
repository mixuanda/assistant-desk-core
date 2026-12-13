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


def correct(tx, actor, record, body):
    require(
        record["status"] in {"pending", "context", "reviewed"}
        and record["decision"]
        and not record["task_id"],
        "This item cannot be reclassified",
    )
    status = "context" if body.decision == "context" else "pending"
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
