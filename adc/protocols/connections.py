"""Connector management, native events and manual routing."""

import sqlite3

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request
from fastapi.responses import RedirectResponse

from .. import (
    drafts,
    intake,
    intake_receipts,
    receipt_reactions,
    replies,
    reviewed_routing,
    tool_access,
    workspace,
)
from .. import integrations as service
from ..accounts import current_user
from ..adapters import ADAPTERS, read_action
from ..adapters.base import AdapterError
from ..adapters.catalog import AGENTS
from ..events import emit, record_once
from ..identity import Actor, manager, member, reader
from ..models import (
    Action,
    Connection,
    Decision,
    InboxDecision,
    InboxReply,
    InboxReview,
    IssueDraft,
    ReceiptPermission,
    ReceiptWindow,
    Reconciliation,
    Route,
    Routing,
    ToolGrant,
    WorkspaceCheck,
    WorkspaceConsent,
    WorkspaceReview,
    WorkspaceSelection,
)
from ..orchestrator import cancel, decide
from ..security import now, redact, require, uid
from .authorization import read_state

router = APIRouter()
P = "/api/v1/projects/{project_id}"


@router.get("/api/v1/catalog")
def catalog(request: Request, actor: Actor = Depends(current_user)):
    return {
        "agents": AGENTS,
        "connections": {k: v.describe() for k, v in ADAPTERS.items()},
        "oauth_callback": request.app.state.store.settings.origin + "/oauth/callback",
        "mcp_events": bool(request.app.state.store.settings.mcp_event_hosts),
    }


@router.get(P + "/connections")
def connections(request: Request, actor: Actor = Depends(reader)):
    store = request.app.state.store
    with store.tx(write=False) as tx:
        return [
            service.present(store, r)
            for r in tx.all(
                "SELECT * FROM connections WHERE project_id=? ORDER BY created_at DESC", actor.project
            )
        ]


@router.post(P + "/connections", status_code=201)
def create(body: Connection, request: Request, actor: Actor = Depends(manager)):
    store = request.app.state.store
    with store.tx() as tx:
        return service.setup_connection(store, tx, actor, body)


@router.put(P + "/connections/{key}/routing")
def edit_routing(key: str, body: Routing, request: Request, actor: Actor = Depends(manager)):
    store = request.app.state.store
    with store.tx() as tx:
        return service.update_routing(store, tx, actor, key, body)


@router.get(P + "/connections/{key}/diagnostics")
def connection_diagnostics(key: str, request: Request, actor: Actor = Depends(manager)):
    with request.app.state.store.tx(write=False) as tx:
        record = tx.get("connections", actor.project, key)
        latest = tx.one(
            "SELECT id,kind,status,at,task_id FROM incoming WHERE connection_id=? "
            "ORDER BY rowid DESC LIMIT 1",
            key,
        )
        success = tx.one(
            "SELECT id,operation,updated_at FROM actions WHERE connection_id=? AND status='succeeded' "
            "ORDER BY updated_at DESC,rowid DESC LIMIT 1",
            key,
        )
        reply = tx.one(
            "SELECT id,operation,status,updated_at,task_id FROM actions WHERE connection_id=? "
            "AND task_id IS NOT NULL ORDER BY rowid DESC LIMIT 1",
            key,
        )
        activity = tx.all(
            "SELECT operation, MAX(updated_at) AS last_attempt, "
            "MAX(CASE WHEN status='succeeded' THEN updated_at END) AS last_success "
            "FROM actions WHERE project_id=? AND connection_id=? GROUP BY operation ORDER BY operation",
            actor.project,
            key,
        )
        check = (
            workspace.last_check(tx, actor.project, key)
            if record["provider"] in {"google", "microsoft"}
            else None
        )
        verified = (
            tx.one(
                """SELECT data FROM events WHERE project_id=? AND type='connection.verified'
               AND json_extract(data,'$.connection_id')=? ORDER BY seq DESC LIMIT 1""",
                actor.project,
                key,
            )
            if record["provider"] == "google" and record["status"] == "connected"
            else None
        )
        return {
            "as_of": now(),
            "renew_by": verified["data"].get("renew_by") if verified else None,
            "service_check": check,
            "status": record["status"],
            "last_signed_event": latest,
            "last_successful_operation": success,
            "last_writeback": reply,
            "last_reply_check": replies.latest(tx, actor.project, connection=key)
            if record["provider"] in {"slack", "linear", "github"}
            else None,
            "operation_activity": activity,
        }


@router.get(P + "/connections/{key}/receipt-permission")
def read_one(key: str, request: Request, actor: Actor = Depends(manager)):
    with request.app.state.store.tx(write=False) as tx:
        return intake_receipts.describe(tx, actor, key)


@router.put(P + "/connections/{key}/receipt-permission")
def allow_one(
    key: str, body: ReceiptPermission | ReceiptWindow, request: Request, actor: Actor = Depends(manager)
):
    with request.app.state.store.tx() as tx:
        return intake_receipts.change(tx, actor, key, body)


@router.delete(P + "/connections/{key}/receipt-permission")
def withdraw_one(key: str, request: Request, actor: Actor = Depends(manager)):
    with request.app.state.store.tx() as tx:
        return intake_receipts.change(tx, actor, key)


@router.post(P + "/connections/{key}/test")
async def test(key: str, request: Request, actor: Actor = Depends(manager)):
    store = request.app.state.store
    client = await service.connected(store, actor.project, key, test=True, actor=actor.id)
    return service.present(store, client.record)


@router.post(P + "/connections/{key}/workspace-check")
async def check_workspace(
    key: str, body: WorkspaceCheck, request: Request, actor: Actor = Depends(manager)
):
    require(actor.interactive, "Use the owner dashboard to check Workspace services", 403)
    return await service.check_workspace(request.app.state.store, actor, key, body)


@router.post(P + "/connections/{key}/workspace-preview")
def workspace_preview(
    key: str, body: WorkspaceSelection, request: Request, actor: Actor = Depends(manager)
):
    store = request.app.state.store
    with store.tx() as tx:
        return service.workspace_preview(store, tx, actor, key, body)


@router.post(P + "/connections/{key}/workspace-change")
def workspace_change(key: str, body: WorkspaceReview, request: Request, actor: Actor = Depends(manager)):
    store = request.app.state.store
    with store.tx() as tx:
        return service.start_oauth(store, tx, actor, key, review=body.review)


@router.post(P + "/connections/{key}/workspace-consent")
def workspace_consent(
    key: str, body: WorkspaceConsent, request: Request, actor: Actor = Depends(manager)
):
    require(actor.interactive, "Use the owner dashboard to change Workspace permissions", 403)
    store = request.app.state.store
    with store.tx() as tx:
        return service.start_oauth(store, tx, actor, key, workspace=body)


@router.post(P + "/connections/{key}/authorize")
def authorize(key: str, request: Request, actor: Actor = Depends(manager)):
    store = request.app.state.store
    with store.tx() as tx:
        require(
            tx.one("SELECT kind FROM credentials WHERE id=?", actor.credential)["kind"] == "session",
            "Authorize from the Dashboard",
            403,
        )
        return service.start_oauth(store, tx, actor, key)


@router.get("/oauth/callback")
async def callback(
    request: Request, state: str, code: str | None = None, actor: Actor = Depends(current_user)
):
    store = request.app.state.store
    require(
        len(request.query_params.multi_items()) == len(request.query_params),
        "Ambiguous OAuth callback",
        400,
    )
    with store.tx() as tx:
        item = read_state(tx, "provider", state, True)
        require(
            item["actor"] == actor.id
            and item["session"] == actor.credential
            and tx.one(
                "SELECT 1 FROM members WHERE user_id=? AND project_id=? AND role='owner'",
                actor.id,
                item["project"],
            ),
            "OAuth session mismatch",
            403,
        )
    if code and "error" not in request.query_params:
        try:
            await service.connected(
                store,
                item["project"],
                item["connection"],
                test=True,
                actor=actor.id,
                authorization=(code, item["verifier"]),
                consent=item.get("consent"),
            )
        except AdapterError:
            pass
    else:
        with store.tx() as tx:
            current = tx.get("connections", item["project"], item["connection"])
            if current["status"] != "revoked" and service.matches_consent(current, item.get("consent")):
                hint = ADAPTERS[current["provider"]].oauth_declined(request.query_params.get("error"))
                if current["status"] == "connected":
                    hint += " ADC kept the previous authorization."
                tx.edit("connections", item["connection"], diagnostic=hint)
    with store.tx(write=False) as tx:
        record = tx.get("connections", item["project"], item["connection"])
        tab = "?tab=Workspace&connection=" + record["id"] if record["provider"] == "google" else ""
    return RedirectResponse(store.settings.origin + "/#/connections" + tab, 303)


@router.delete(P + "/connections/{key}")
def revoke(key: str, request: Request, actor: Actor = Depends(manager)):
    with request.app.state.store.tx() as tx:
        service.revoke(request.app.state.store, tx, actor, key)
        return {"ok": True}


@router.post(P + "/connections/{key}/actions", status_code=202)
def action(
    key: str,
    body: Action,
    request: Request,
    actor: Actor = Depends(manager),
    operation_id: str = Header(alias="Idempotency-Key", min_length=1, max_length=200),
):
    with request.app.state.store.tx() as tx:
        connection = tx.get("connections", actor.project, key)
        return record_once(
            tx,
            actor,
            operation_id,
            "action." + key,
            body.model_dump(),
            lambda: service.queue_action(tx, actor, connection, body.operation, body.params),
        )


@router.get(P + "/agents/{agent_id}/tools")
def agent_tools(agent_id: str, request: Request, actor: Actor = Depends(manager)):
    with request.app.state.store.tx(write=False) as tx:
        return tool_access.grants(tx, actor, agent_id)


@router.put(P + "/agents/{agent_id}/tools/{connection_id}")
def assign_tools(
    agent_id: str, connection_id: str, body: ToolGrant, request: Request, actor: Actor = Depends(manager)
):
    with request.app.state.store.tx() as tx:
        return tool_access.set_grant(tx, actor, agent_id, connection_id, body.operations)


@router.post(P + "/linear/drafts", status_code=201)
def propose_issue(body: IssueDraft, request: Request, actor: Actor = Depends(member)):
    with request.app.state.store.tx() as tx:
        return drafts.propose(tx, actor, body)


@router.get(P + "/linear/drafts/{key}")
def issue_draft(key: str, request: Request, actor: Actor = Depends(member)):
    with request.app.state.store.tx(write=False) as tx:
        return drafts.view(tx, actor, key)


@router.get(P + "/tools")
def allowed_tools(request: Request, actor: Actor = Depends(member)):
    with request.app.state.store.tx(write=False) as tx:
        return tool_access.grants(tx, actor)


@router.post(P + "/tools/{connection_id}/actions", status_code=202)
def tool_request(
    connection_id: str,
    body: Action,
    request: Request,
    actor: Actor = Depends(member),
    request_id: str = Header(alias="Idempotency-Key", min_length=1, max_length=200),
):
    with request.app.state.store.tx() as tx:
        return tool_access.request_operation(
            tx, actor, connection_id, body.operation, body.params, request_id
        )


@router.get(P + "/tools/actions/{action_id}")
def tool_result(action_id: str, request: Request, actor: Actor = Depends(member)):
    with request.app.state.store.tx(write=False) as tx:
        return tool_access.result(tx, actor, action_id)


@router.get(P + "/actions")
def list_actions(
    request: Request,
    actor: Actor = Depends(manager),
    before: int = 0,
    limit: int = Query(150, ge=1, le=200),
    status: str | None = None,
):
    with request.app.state.store.tx(write=False) as tx:
        return tx.all(
            "SELECT rowid AS cursor,id,connection_id,operation,status,error,COALESCE(task_id,update_task_id) AS task_id,phase,created_at,updated_at "
            "FROM actions WHERE project_id=? AND (?=0 OR rowid<?) AND (? IS NULL OR status=?) "
            "ORDER BY rowid DESC LIMIT ?",
            actor.project,
            before,
            before,
            status,
            status,
            limit,
        )


@router.get(P + "/actions/{key}")
def action_detail(key: str, request: Request, actor: Actor = Depends(manager)):
    with request.app.state.store.tx(write=False) as tx:
        item = tx.get("actions", actor.project, key)
        return {**item, "read_only": read_action(tx, item), "reply_check": replies.describe(tx, item)}


@router.post(P + "/actions/{key}/verify-reply")
async def verify_reply(key: str, request: Request, actor: Actor = Depends(manager)):
    return await replies.verify(request.app.state.store, actor, key)


@router.post(P + "/actions/{key}/reconcile")
def reconcile_action(key: str, body: Reconciliation, request: Request, actor: Actor = Depends(manager)):
    require(actor.interactive, "Reconciliation needs an interactive owner", 403)
    with request.app.state.store.tx() as tx:
        item = tx.get("actions", actor.project, key)
        require(not read_action(tx, item), "Reads cannot be marked as applied. Request a fresh read.")
        require(
            item["status"] in {"uncertain", "failed"}, "Only unresolved outcomes need reconciliation"
        )
        task_id = item["task_id"] or item["update_task_id"]
        task = tx.get("tasks", actor.project, task_id) if task_id else None
        proof = {"operator": actor.id, "evidence": redact(body.evidence), "at": now()}
        tx.edit("actions", key, status=body.outcome, result=proof, updated_at=now())
        emit(
            tx,
            actor.project,
            actor.id,
            "action.reconciled",
            task=task,
            action_id=key,
            outcome=body.outcome,
            evidence=[proof["evidence"]],
            recipients=[item["requester"]] if item["grant_id"] else [],
        )
        return tx.get("actions", actor.project, key)


@router.get(P + "/incoming")
def inbox(
    request: Request,
    actor: Actor = Depends(manager),
    before: int = 0,
    limit: int = Query(150, ge=1, le=200),
    status: str | None = None,
    preview: bool = False,
):
    with request.app.state.store.tx(write=False) as tx:
        fields = (
            "id,connection_id,kind,status,at,task_id,decision,first_action,substr(summary,1,240) AS summary"
            if preview
            else "*"
        )
        return tx.all(
            f"SELECT rowid AS cursor,{fields} FROM incoming WHERE project_id=? AND (?=0 OR rowid<?) "
            "AND (? IS NULL OR status=?) ORDER BY rowid DESC LIMIT ?",
            actor.project,
            before,
            before,
            status,
            status,
            limit,
        )


@router.get(P + "/incoming/{key}")
def incoming_event(key: str, request: Request, actor: Actor = Depends(manager)):
    with request.app.state.store.tx(write=False) as tx:
        item = tx.get("incoming", actor.project, key)
        for key in ("first_action", "reply_action"):
            if item[key]:
                action = tx.get("actions", actor.project, item[key])
                item[key + "_status"] = action["status"]
                if key == "reply_action" and action["status"] == "draft":
                    item["draft_reply"] = action["params"]["text"]
                item[key + "_check"] = replies.latest(tx, actor.project, action=item[key])
        return item


@router.post(P + "/incoming/{key}/reply", status_code=202)
def reply_to_question(key: str, body: InboxReply, request: Request, actor: Actor = Depends(manager)):
    require(actor.interactive, "Sign in to prepare a reply", 403)
    with request.app.state.store.tx() as tx:
        return service.answer(tx, actor, tx.get("incoming", actor.project, key), body.text)


@router.put(P + "/incoming/{key}/decision")
def triage_event(key: str, body: InboxDecision, request: Request, actor: Actor = Depends(manager)):
    with request.app.state.store.tx() as tx:
        return intake.correct(tx, actor, tx.get("incoming", actor.project, key), body)


@router.put(P + "/incoming/{key}/reviewed")
def review_event(key: str, body: InboxReview, request: Request, actor: Actor = Depends(manager)):
    with request.app.state.store.tx() as tx:
        entry = tx.get("incoming", actor.project, key)
        require(entry["status"] in {"pending", "reviewed"}, "This event already has an outcome")
        status = "reviewed" if body.reviewed else "pending"
        if entry["status"] != status:
            if status == "reviewed":
                intake_receipts.dismiss(tx, entry)
            tx.edit("incoming", key, status=status)
            emit(
                tx,
                actor.project,
                actor.id,
                "incoming." + status,
                incoming=key,
                connection_id=entry["connection_id"],
            )
        return {"id": key, "status": status}


@router.post(P + "/incoming/{key}/route", status_code=202)
def route(key: str, body: Route, request: Request, actor: Actor = Depends(manager)):
    with request.app.state.store.tx() as tx:
        entry = tx.get("incoming", actor.project, key)
        return service.route(tx, actor, entry, **body.model_dump())


def review(tx, connection, source):
    pid = connection["project_id"]
    user = connection["config"].get("reviewer_user")
    require(
        user
        and tx.one(
            "SELECT 1 FROM members WHERE project_id=? AND user_id=? AND role IN ('owner','reviewer')",
            pid,
            user,
        ),
        "Review assignment revoked",
        403,
    )
    require(
        tx.one(
            "SELECT 1 FROM actions WHERE connection_id=? AND operation='review.notify' "
            "AND status='succeeded' AND json_extract(params,'$.approval_id')=? AND "
            "json_extract(result,'$.ts')=? AND json_extract(result,'$.channel')=?",
            connection["id"],
            source["approval_id"],
            source["message_ts"],
            source["channel"],
        ),
        "Review message does not match",
        403,
    )
    reviewer = Actor(user, "slack", pid, frozenset({"approve"}))
    decide(
        tx,
        reviewer,
        source["approval_id"],
        Decision(approve=source["decision"], note="Signed Slack review by " + source["user"]),
    )


def stop_session(tx, pid, key, session):
    """Handle one verified stop for a provider session, including queued follow-ups."""
    require(isinstance(session, str) and session.strip(), "Invalid provider session", 400)
    actor = Actor(key, "connection", pid, frozenset({"dispatch"}))
    tasks = tx.all(
        "SELECT id FROM tasks WHERE project_id=? AND ownership='local' "
        "AND json_extract(source_json,'$.connection_id')=? AND json_extract(source_json,'$.session')=? "
        "AND status IN ('blocked','awaiting_approval','queued','dispatched','accepted','running','awaiting_review') "
        "ORDER BY rowid DESC",
        pid,
        key,
        session,
    )
    for task in tasks:
        cancel(tx, actor, task["id"])
    # A stop can also arrive while a failed integration is awaiting a replacement decision.
    from ..threadplans import stop_plan

    for root in tx.all(
        "SELECT t.* FROM tasks t JOIN work_plans p ON p.thread_task=t.id "
        "WHERE p.status IN ('pending','approved') AND t.project_id=? "
        "AND json_extract(t.source_json,'$.connection_id')=? AND json_extract(t.source_json,'$.session')=?",
        pid,
        key,
        session,
    ):
        stop_plan(tx, root)
    # A stop can arrive after the run has finished and before a human drafts the last reply.
    tx.sql(
        "UPDATE coordination SET stopped=1,ready=0 WHERE project_id=? AND connection_id=? "
        "AND task_id IN (SELECT id FROM tasks WHERE json_extract(source_json,'$.session')=?)",
        pid,
        key,
        session,
    )
    withdrawn = tx.sql(
        "UPDATE incoming SET status='handled' WHERE project_id=? AND connection_id=? "
        "AND json_extract(source_json,'$.session')=? AND kind IN ('session.created','session.prompted') "
        "AND status IN ('pending','reviewed')",
        pid,
        key,
        session,
    ).rowcount
    # Never interrupt an in-flight provider write, which might already have committed.
    replies = tx.all(
        "SELECT id,COALESCE(task_id,update_task_id) AS task_id FROM actions WHERE project_id=? AND connection_id=? "
        "AND operation IN ('session.progress','session.response','session.error') "
        "AND json_extract(params,'$.session')=? AND status IN ('queued','receipt_ready','awaiting_approval')",
        pid,
        key,
        session,
    )
    for reply in replies:
        tx.sql(
            "UPDATE approvals SET status='withdrawn',decided_at=? WHERE action_id=? AND status='pending'",
            now(),
            reply["id"],
        )
        tx.edit(
            "actions",
            reply["id"],
            status="cancelled",
            updated_at=now(),
            error="Provider requested a stop",
        )
        task = tx.get("tasks", pid, reply["task_id"]) if reply["task_id"] else None
        emit(
            tx,
            pid,
            key,
            "writeback.cancelled" if task else "action.cancelled",
            task=task,
            action_id=reply["id"],
        )
    emit(
        tx,
        pid,
        key,
        "integration.stop_requested",
        provider_session=session,
        task_count=len(tasks),
        withdrawn_events=withdrawn,
        withdrawn_actions=len(replies),
    )


def ingest(tx, connection, event):
    pid = connection["project_id"]
    key = connection["id"]
    require(
        isinstance(event.external_id, str)
        and 1 <= len(event.external_id) <= 256
        and isinstance(event.kind, str)
        and 1 <= len(event.kind) <= 128
        and isinstance(event.summary, str),
        "Invalid event fields",
        400,
    )
    saved = tx.one(
        "SELECT id FROM incoming WHERE connection_id=? AND external_id=?", key, event.external_id
    )
    if saved:
        return {"id": saved["id"], "duplicate": True}
    if connection["provider"] == "linear" and event.kind in {"session.created", "session.prompted"}:
        # An issue-only app must never turn an unexpected native payload into a task.
        # Verified stops still go through the original stop handler.
        if intake_receipts.minimal_kind(connection) == "issue.create":
            return {"ignored": True}
        # The same verified app may deliver through a replacement connection.
        # Keep the original binding, never disclose its IDs to the second receiver.
        if connection["identity"] and tx.one(
            "SELECT 1 FROM connections c JOIN incoming i ON i.connection_id=c.id "
            "WHERE c.project_id=? AND c.boundary=? AND c.provider='linear' AND c.identity=? "
            "AND i.project_id=c.project_id AND i.external_id=? AND i.kind=? "
            "AND json_extract(i.source_json,'$.session')=? LIMIT 1",
            pid,
            connection["boundary"],
            connection["identity"],
            event.external_id,
            event.kind,
            event.source.get("session"),
        ):
            return {"duplicate": True}
    # An authenticated delivery can be larger than a routable task. The source
    # owns the original. Never promote a prefix into the work instructions.
    limit = 60_000
    partial = connection["provider"] == "linear" and event.kind != "stop" and len(event.summary) > limit
    source = reviewed_routing.pin(tx, connection, event.kind, redact(event.source))
    if partial:
        source = {**source, "input_incomplete": True, "source_characters": len(event.summary)}
        summary = "Linear input exceeds the task intake limit. No task or reply was prepared."
        decision, note = (
            "clarify",
            (
                f"The original contains {len(event.summary):,} characters. "
                "Read it on Linear. Request a complete, shorter reference before dispatch."
            ),
        )
    else:
        summary = redact(event.summary[:limit])
        decision, note = intake.classify(connection["provider"], event)
    record = tx.add(
        "incoming",
        id=uid("in"),
        project_id=pid,
        connection_id=key,
        external_id=event.external_id,
        kind=event.kind,
        source_json=source,
        summary=summary,
        status="context"
        if decision == "context"
        else (
            "handled"
            if connection["provider"] == "linear" and event.kind == "comment.remove"
            else "pending"
        ),
        decision=decision,
        decision_note=note,
        decided_at=now() if decision else None,
        decided_by="system" if decision else None,
        at=now(),
    )
    emit(
        tx,
        pid,
        key,
        "integration.received",
        incoming=record["id"],
        kind=event.kind,
        decision=decision,
        status=record["status"],
    )
    if connection["provider"] == "linear" and event.kind in {
        "comment.create",
        "comment.update",
        "comment.remove",
    }:
        intake.reconcile_comment(tx, record)
    if partial or source.get("missing_scope"):
        emit(
            tx,
            pid,
            key,
            "integration.route_blocked",
            incoming=record["id"],
            reason="input_incomplete",
        )
        return {"id": record["id"], "duplicate": False}
    config = connection["config"]
    if connection["provider"] == "slack" and event.kind == "review":
        review(tx, connection, event.source)
        tx.edit("incoming", record["id"], status="handled")
    elif connection["provider"] == "slack" and event.kind == "message" and decision == "context":
        receipt_reactions.notice(tx, connection, tx.get("incoming", pid, record["id"]))
    elif connection["provider"] == "linear" and event.kind == "stop":
        stop_session(tx, pid, key, event.source["session"])
        tx.edit("incoming", record["id"], status="handled")
    elif connection["provider"] == "linear" and event.kind in {
        "issue.create",
        "comment.create",
        "comment.update",
    }:
        # Re-read after edit/removal reconciliation to avoid preparing a superseded draft.
        intake_receipts.prepare(
            tx, Actor(key, "connection", pid), connection, tx.get("incoming", pid, record["id"])
        )
    elif (
        reviewed_routing.target(config)
        and (reviewed_routing.FIELD not in config or event.kind in reviewed_routing.NATIVE)
        and event.dispatch
        and decision in {None, "handoff"}
        and tx.one("SELECT automation FROM projects WHERE id=?", pid)["automation"]
    ):
        actor = Actor(key, "connection", pid, frozenset({"dispatch"}))
        tx.sql("SAVEPOINT route")
        try:
            service.route(
                tx,
                actor,
                record,
                reviewed_routing.target(config),
                config.get("writeback", False),
                "review",
            )
        except (HTTPException, ValueError, AdapterError, sqlite3.IntegrityError):
            tx.sql("ROLLBACK TO route")
            emit(tx, pid, key, "integration.route_blocked", incoming=record["id"])
    return {"id": record["id"], "duplicate": False}


@router.post("/hooks/{key}")
async def receive(key: str, request: Request):
    store = request.app.state.store
    raw = await request.body()
    with store.tx() as tx:
        connection = tx.one("SELECT * FROM connections WHERE id=? AND status='connected'", key)
        require(connection, "Unknown or unavailable callback", 404)
        client = service.adapter(store, connection)
        try:
            client.verify(request.headers, raw)
            event = client.normalize(request.headers, raw)
        except (ValueError, TypeError, KeyError, IndexError, AttributeError, AdapterError):
            raise HTTPException(403, "Invalid signature, identity or event") from None
        if isinstance(event, dict):
            return event
        return ingest(tx, connection, event)
