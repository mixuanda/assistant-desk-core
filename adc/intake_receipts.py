"""Source-bound Linear receipt proposals. An acknowledgement never grants execution."""

import re
import time
from datetime import UTC, datetime

from . import receipt_windows as windows
from . import reviewed_routing
from .events import emit
from .security import now, require

QUESTION_DRAFT = "已收到你的问题。这条提问尚未派单，进度需要核对后再回复。"
NATIVE_TEXT = "已收到请求，正在等待开工审核。此回执不代表已接单或已开始执行。"


def valid_ref(value):
    return isinstance(value, str) and re.fullmatch(r"[a-zA-Z0-9_-]{1,128}", value) is not None


def minimal_kind(conn):
    """The only supported opt-in when result writeback is off."""
    cfg = conn["config"]
    if conn["provider"] != "linear" or cfg.get("writeback"):
        return None
    operations = set(cfg.get("operations", []))
    return next((kind for kind, (op, read, _) in KINDS.items() if operations == {op, read}), None)


def active(tx, conn):
    # pilots defines its offer using enterprise.Selection, which also imports this module.
    from .pilots import restricted

    cfg = conn["config"]
    project = tx.one("SELECT automation FROM projects WHERE id=?", conn["project_id"])
    if not (
        conn["provider"] == "linear"
        and conn["status"] == "connected"
        and conn["boundary"] == "organization"
        and conn.get("identity")
        and valid_ref(cfg.get("team"))
        and reviewed_routing.target(cfg)
        and (cfg.get("writeback") or minimal_kind(conn))
        and not restricted(tx, conn["project_id"])
        and project
        and project["automation"]
    ):
        return False
    agent = tx.one(
        "SELECT enabled,boundary,permissions FROM agents WHERE project_id=? AND id=?",
        conn["project_id"],
        reviewed_routing.target(cfg),
    )
    return bool(
        agent
        and agent["enabled"]
        and agent["boundary"] == conn["boundary"]
        and "execute" in agent["permissions"]
    )


def receipt_params(record):
    source = record["source_json"]
    if record["kind"] == "session.created":
        return {"session": source["session"], "text": NATIVE_TEXT}
    moment = datetime.fromtimestamp(record["at"], UTC).strftime("%Y-%m-%d %H:%M:%S UTC")
    return {
        "issue": source["issue"],
        "text": (
            f"已收到工单 {source['issue']}。\n\n收件时间 {moment}。来源为 Linear 新建工单事件"
            f"（{record['external_id'][:16]}）。收件时待分流，尚未确认接单或开工。"
        ),
    }


def prepare(tx, actor, conn, record):
    from .integrations import queue_action

    cfg = conn["config"]
    src = record["source_json"]
    if (
        not active(tx, conn)
        or src.get("team") != cfg["team"]
        or not src.get("confirmed_author")
        or src.get("superseded")
        or src.get("input_incomplete")
        or src.get("missing_scope")
        or not valid_ref(src.get("user"))
        or not valid_ref(src.get("issue"))
        or not {"issue.read", "issue.comment"}.issubset(cfg["operations"])
    ):
        return
    if record["kind"] == "issue.create":
        # A retry can change updatedAt or come through a second connection.
        # A previous proposal (even uncertain or declined) must be reconciled in place.
        org = conn["identity"].split(":", 1)[0]
        if tx.one(
            "SELECT 1 FROM incoming i JOIN connections c ON i.connection_id=c.id "
            "WHERE i.project_id=? AND i.kind='issue.create' AND i.first_action IS NOT NULL "
            "AND json_extract(i.source_json,'$.issue')=? AND c.provider='linear' "
            "AND substr(c.identity,1,instr(c.identity,':')-1)=?",
            actor.project,
            src["issue"],
            org,
        ):
            return
        action = queue_action(
            tx, actor, conn, "issue.comment", receipt_params(record), fixed_event=record["id"]
        )
        field = "first_action"
    elif (
        cfg.get("writeback")
        and record["kind"] in {"comment.create", "comment.update"}
        and record["decision"] == "question"
        and valid_ref(src.get("comment"))
        and (not src.get("parent") or valid_ref(src["parent"]))
    ):
        # Local editable proposal only. The owner submits the exact text for separate approval.
        action = queue_action(
            tx,
            actor,
            conn,
            "issue.comment",
            {
                "issue": src["issue"],
                "parent": src.get("parent") or src["comment"],
                "text": QUESTION_DRAFT,
            },
            question_draft=True,
        )
        field = "reply_action"
    else:
        return
    if action is None:
        return
    tx.edit("incoming", record["id"], **{field: action["id"]})
    emit(
        tx,
        actor.project,
        conn["id"],
        "incoming.receipt_prepared" if field == "first_action" else "incoming.answer_drafted",
        incoming=record["id"],
        action_id=action["id"],
    )


def editable(tx, record):
    if not record.get("reply_action"):
        return None
    item = tx.get("actions", record["project_id"], record["reply_action"])
    require(
        item["status"] == "draft"
        and item["connection_id"] == record["connection_id"]
        and item["requester"] == record["connection_id"]
        and item["operation"] == "issue.comment"
        and not item["task_id"]
        and not item["grant_id"]
        and not tx.one("SELECT 1 FROM approvals WHERE action_id=?", item["id"]),
        "Only an unsubmitted question draft can be edited",
    )
    return item


def dismiss(tx, record):
    draft = editable(tx, record)
    if draft:
        tx.edit(
            "actions", draft["id"], status="cancelled", updated_at=now(), error="Question reclassified"
        )
        tx.edit("incoming", record["id"], reply_action=None)


# Fixed-template, prospective owner consent. One source per reservation. It cannot authorize a task,
# arbitrary parameters, an old/replayed event or an operation submitted by an agent.
KINDS = {
    "issue.create": ("issue.comment", "issue.read", 60),
    "session.created": ("session.progress", "session.read", 10),
}


def permit_key(key):
    return "linear.receipt.v1." + key


def live_login(tx, user, login):
    return bool(
        login
        and tx.one(
            "SELECT 1 FROM credentials WHERE kind='session' AND id=? AND subject=? "
            "AND revoked_at IS NULL AND expires_at>?",
            login,
            user,
            now(),
        )
    )


def invalidate(tx, pid=None, *, key=None, agent=None, member=None, login=None):
    """Retiring a grant is sticky even if the owner later restores the same settings."""
    for row in tx.all(
        "SELECT id,project_id FROM connections WHERE provider='linear' "
        "AND (? IS NULL OR project_id=?) AND (? IS NULL OR id=?)",
        pid,
        pid,
        key,
        key,
    ):
        ref = permit_key(row["id"])
        permit = tx.meta(ref)
        if (
            not permit
            or permit.get("withdrawn")
            or (agent and permit["route"] != agent)
            or (member and permit["owner"] != member)
            or (login and permit.get("login") != login)
        ):
            continue
        if windows.present(permit):
            windows.retire(tx, row, permit, ref, "system")
            continue
        action_id = permit.get("action")
        if action_id:
            action = tx.get("actions", row["project_id"], action_id)
            # Keep the link to outstanding or ambiguous provider effects. An owner
            # must still reconcile them before another permit may be reserved.
            if action["status"] == "receipt_ready":
                tx.edit(
                    "actions",
                    action_id,
                    status="cancelled",
                    updated_at=now(),
                    error="Receipt permission invalidated before sending.",
                )
                emit(tx, row["project_id"], "system", "action.cancelled", action_id=action_id)
            elif action["status"] not in {"sending", "uncertain", "confirmed"}:
                continue
        tx.set_meta(ref, {**permit, "withdrawn": True} if action_id else None)
        emit(
            tx,
            row["project_id"],
            "system",
            "linear.receipt_invalidated",
            connection_id=row["id"],
            consent_id=permit["id"],
        )


def interactive_only(tx, pid):
    return bool(tx.one("SELECT policy FROM projects WHERE id=?", pid)["policy"].get("approve_all"))


def describe(tx, actor, key):
    owner(tx, actor)
    conn = tx.get("connections", actor.project, key)
    permit = tx.meta(permit_key(key))
    data = {
        "available": bool(
            active(tx, conn)
            and not interactive_only(tx, actor.project)
            and conn["identity"] == conn["config"].get("expected_identity")
        )
    }
    if data["available"] and minimal_kind(conn):
        data["window_kind"] = minimal_kind(conn)
    if permit:
        data.update(
            {k: permit[k] for k in ("id", "kind", "team", "app", "author", "issue", "starts", "expires")}
        )
        if windows.present(permit):
            live = permit["expires"] > now() and live_login(tx, permit["owner"], permit.get("login"))
            return {**data, **windows.summary(tx, conn, permit, live)}
        data["state"] = (
            tx.get("actions", actor.project, permit["action"])["status"]
            if permit.get("action")
            else "expired"
            if permit["expires"] <= now() or not live_login(tx, permit["owner"], permit.get("login"))
            else "reserved"
        )
    return data


def owner(tx, actor):
    require(
        actor.interactive
        and tx.one(
            "SELECT 1 FROM members WHERE project_id=? AND user_id=? AND role='owner'",
            actor.project,
            actor.id,
        ),
        "An interactive project owner is required",
        403,
    )


def change(tx, actor, key, body=None):
    from .security import uid

    owner(tx, actor)
    conn = tx.get("connections", actor.project, key)
    require(conn["provider"] == "linear", "Choose a Linear app", 422)
    current = tx.meta(permit_key(key))
    if current and not live_login(tx, current["owner"], current.get("login")):
        invalidate(tx, actor.project, key=key)
        current = tx.meta(permit_key(key))
    if windows.present(current):
        require(body is None, "Close and reconcile the previous receipt window first")
        return windows.retire(tx, conn, current, permit_key(key), actor.id)
    if current and current.get("action"):
        action = tx.get("actions", actor.project, current["action"])
        if action["status"] in {"receipt_ready", "sending", "uncertain", "confirmed"}:
            require(
                body is None and action["status"] == "receipt_ready",
                "Reconcile the previously reserved receipt first",
            )
            tx.edit(
                "actions",
                action["id"],
                status="cancelled",
                updated_at=now(),
                error="Owner withdrew consent before sending.",
            )
            emit(tx, actor.project, actor.id, "action.cancelled", action_id=action["id"])
    if body is None:
        tx.set_meta(permit_key(key), None)
        emit(
            tx,
            actor.project,
            actor.id,
            "linear.receipt_withdrawn",
            connection_id=key,
            consent_id=current["id"] if current else None,
        )
        return {"enabled": False}
    require(
        not current or current.get("action") or current["expires"] <= now(),
        "Withdraw the existing receipt permission before replacing it",
    )
    cfg = conn["config"]
    op, read, _ = KINDS[body.kind]
    if reviewed_routing.FIELD in cfg:
        require(body.kind == "session.created", "Choose a native session for this reviewed route.", 403)
        reviewed_routing.validate(tx, conn)
    window = hasattr(body, "max_receipts")
    if window:
        require(
            minimal_kind(conn) == body.kind,
            "Use a dedicated receipt-only app for this source",
            403,
        )
    require(
        live_login(tx, actor.id, actor.credential)
        and active(tx, conn)
        and not interactive_only(tx, actor.project)
        and body.app == conn["identity"] == cfg.get("expected_identity")
        and body.team == cfg["team"]
        and valid_ref(body.author)
        and body.author != body.app.split(":")[-1]
        and {op, read}.issubset(cfg["operations"])
        and (
            (body.kind == "issue.create" and body.issue is None)
            or (body.kind == "session.created" and valid_ref(body.issue))
        ),
        "Pin the organization app, team, creator, route, and source permissions first",
        403,
    )
    start = now() + 1  # no events from the second in which the owner decided
    permit = dict(
        id=uid("receipt"),
        owner=actor.id,
        route=reviewed_routing.target(cfg),
        **({"review_pin": reviewed_routing.seal(conn)} if reviewed_routing.FIELD in cfg else {}),
        starts=start,
        expires=start + body.seconds,
        **body.model_dump(exclude={"confirmation", "seconds"}),
    )
    # Internal reference only. A restore by an older version can leave the
    # new action status intact, but revokes every existing dashboard session.
    tx.set_meta(
        permit_key(key),
        {
            **permit,
            "login": actor.credential,
            "receipt_only": windows.MARKER if window else minimal_kind(conn),
            **({"actions": []} if window else {}),
        },
    )
    emit(
        tx,
        actor.project,
        actor.id,
        "linear.receipt_window_allowed" if window else "linear.receipt_allowed_once",
        max_receipts=body.max_receipts if window else 1,
        connection_id=key,
        consent_id=permit["id"],
        kind=body.kind,
        receipt_only=minimal_kind(conn),
        starts=start,
        expires=permit["expires"],
        source_actor=body.author,
        team=body.team,
        issue=body.issue,
        app=body.app,
    )
    return permit


def eligible(tx, conn, record, permit, op, params, task, *, action_id=None):
    src = record["source_json"]
    cfg = conn["config"]
    expected, read, seconds = KINDS[permit["kind"]]
    now_ms = time.time_ns() // 1_000_000
    event = src.get("event_ms")
    session = record["kind"] == "session.created"
    created = src.get("session_created_ms" if session else "created_ms")
    return bool(
        not permit.get("withdrawn")
        and live_login(tx, permit["owner"], permit.get("login"))
        and record["kind"] == permit["kind"]
        and (
            windows.permits(tx, conn, permit, minimal_kind(conn), action_id)
            if windows.present(permit)
            else permit.get("receipt_only") == minimal_kind(conn)
        )
        and (cfg.get("writeback") or minimal_kind(conn) == record["kind"])
        and op == expected
        and record["project_id"] == conn["project_id"]
        and record["connection_id"] == conn["id"]
        and not tx.meta("fenced")
        and active(tx, conn)
        and not interactive_only(tx, conn["project_id"])
        and {op, read}.issubset(cfg["operations"])
        and conn["identity"] == cfg.get("expected_identity") == permit["app"]
        and reviewed_routing.target(cfg) == permit["route"]
        and reviewed_routing.seal(conn) == permit.get("review_pin") == src.get("review_pin")
        and src.get("team") == cfg["team"] == permit["team"]
        and src.get("user") == permit["author"]
        and src.get("confirmed_author")
        and valid_ref(src.get("issue"))
        and not any(src.get(k) for k in ("superseded", "input_incomplete", "missing_scope"))
        and src.get("issue_state") in {"triage", "backlog", "unstarted", "started"}
        and type(created) is int
        and type(event) is int
        and permit["starts"] * 1000 <= created <= event <= now_ms < permit["expires"] * 1000
        and now_ms - created < seconds * 1000
        and tx.one(
            "SELECT 1 FROM members WHERE project_id=? AND user_id=? AND role='owner'",
            conn["project_id"],
            permit["owner"],
        )
        and (
            not session
            and task is None
            and record["status"] == "pending"
            or session
            and valid_ref(src.get("session"))
            and src["issue"] == permit["issue"]
            and task
            and task["id"] == record["task_id"]
            and task["status"] == "awaiting_approval"
            and task["agent_id"] == permit["route"]
            and task["ownership"] == "local"
            and bool(task["writeback"]) == bool(cfg.get("writeback"))
            and not task["current_run"]
            and not task["superseded_by"]
            and (task["source_json"] or {}).get("incoming") == record["id"]
        )
        and params == receipt_params(record)
    )


def reserve(tx, actor, conn, op, params, task, incoming, action_id):
    if actor.kind != "connection" or actor.id != conn["id"] or actor.project != conn["project_id"]:
        return False
    permit = tx.meta(permit_key(conn["id"]))
    if not permit or permit.get("action"):
        return False
    record = tx.get("incoming", actor.project, incoming)
    if record["first_action"] or not eligible(tx, conn, record, permit, op, params, task):
        return False
    # tx runs under BEGIN IMMEDIATE. This budget is never refilled, even after a timeout.
    slot = (
        {"actions": [*permit["actions"], action_id]}
        if windows.present(permit)
        else {"action": action_id}
    )
    tx.set_meta(permit_key(conn["id"]), {**permit, **slot})
    tx.set_meta("linear.fixed." + action_id, {"incoming": incoming, "permit": permit["id"]})
    emit(
        tx,
        actor.project,
        "system",
        "linear.receipt_reserved",
        connection_id=conn["id"],
        consent_id=permit["id"],
        action_id=action_id,
        incoming=incoming,
    )
    return True


def allowed(tx, conn, action):
    stamp = tx.meta("linear.fixed." + action["id"])
    if not stamp:
        return action["status"] != "receipt_ready" and not action["id"].startswith("act_fixed_")
    permit = tx.meta(permit_key(conn["id"]))
    if (
        not permit
        or permit["id"] != stamp["permit"]
        or action["status"] not in {"receipt_ready", "sending"}
        or (not windows.present(permit) and permit.get("action") != action["id"])
    ):
        return False
    pid = conn["project_id"]
    item = tx.get("incoming", pid, stamp["incoming"])
    task = tx.get("tasks", pid, action["task_id"]) if action["task_id"] else None
    return (
        item["first_action"] == action["id"]
        and action["requester"] == conn["id"]
        and not action["grant_id"]
        and not action["phase"]
        and eligible(
            tx, conn, item, permit, action["operation"], action["params"], task, action_id=action["id"]
        )
    )


def before_mutation(store, client, action, issue, session):
    from .adapters.base import AdapterError
    from .adapters.collaboration import instant_ms

    with store.tx(write=False) as tx:
        current = tx.get("connections", action["project_id"], action["connection_id"])
        live = tx.get("actions", action["project_id"], action["id"])
        stamp = tx.meta("linear.fixed." + action["id"])
        source = (
            tx.get("incoming", action["project_id"], stamp["incoming"])["source_json"] if stamp else {}
        )
        remote = session or issue
        created = source.get("session_created_ms" if session else "created_ms")
        if (
            not stamp
            or live["status"] != "sending"
            or live["params"] != action["params"]
            or source.get("issue") != issue.get("id")
            or issue.get("archivedAt", "missing") is not None
            or (issue.get("state") or {}).get("type")
            not in {"triage", "backlog", "unstarted", "started"}
            or (remote.get("creator") or {}).get("id") != source.get("user")
            or instant_ms(remote.get("createdAt")) != created
            or current["encrypted"] != client.record["encrypted"]
            or current["identity"] != client.record["identity"]
            or current["config"] != client.record["config"]
            or not allowed(tx, current, live)
        ):
            raise AdapterError("Receipt consent or source changed. No operation sent.")
