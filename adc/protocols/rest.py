"""API v1 bindings. No workflow decisions live in the transport layer."""

from fastapi import APIRouter, Depends, Header, Query, Request

from .. import alerts, continuations, queries
from ..events import acknowledge, feed, record_once, request_payload
from ..execution import active_runs, claim, report
from ..identity import Actor, manager, member, reader
from ..models import AlertRoute, Decision, Message, Progress, Recover, Task, Workflow
from ..orchestrator import cancel, create_task, decide, detail, recover, workflow
from ..security import require

router = APIRouter(prefix="/api/v1/projects/{project_id}")
key_header = Header(None, alias="Idempotency-Key", max_length=200)
page_size = Query(50, ge=1, le=200)


@router.get("/alerts")
def alert_overview(
    request: Request,
    actor: Actor = Depends(manager),
    before: int = Query(0, ge=0, le=2**63 - 1),
    limit: int = Query(30, ge=1, le=100),
):
    with request.app.state.store.tx(write=False) as tx:
        return alerts.dashboard(tx, actor, before, limit)


@router.put("/alerts/routes/{agent_id}")
def alert_route(agent_id: str, body: AlertRoute, request: Request, actor: Actor = Depends(manager)):
    with request.app.state.store.tx() as tx:
        return alerts.configure(tx, actor, agent_id, body)


@router.post("/alerts/messages", status_code=201)
def send_message(body: Message, request: Request, actor: Actor = Depends(manager)):
    with request.app.state.store.tx() as tx:
        return alerts.send(tx, actor, body)


@router.get("/mcp/continuations")
def continuation_checks(
    request: Request,
    actor: Actor = Depends(manager),
    limit: int = page_size,
    receipt: str | None = Query(None, pattern=r"^[0-9a-f]{16}$"),
):
    require(actor.interactive and actor.role == "owner", "Sign in as project owner", 403)
    with request.app.state.store.tx(write=False) as tx:
        return continuations.recent(tx, actor.project, limit, receipt)


@router.get("/overview")
def overview(request: Request, actor: Actor = Depends(reader)):
    store = request.app.state.store
    with store.tx(write=False) as tx:
        return queries.overview(tx, actor, store.settings.lease_seconds)


@router.get("/monitor")
def monitor(request: Request, actor: Actor = Depends(member)):
    actor.human()
    require("monitor" in actor.grants or "read" in actor.grants, "Monitoring permission required", 403)
    store = request.app.state.store
    with store.tx(write=False) as tx:
        data = queries.summary(tx, actor.project, store.settings.lease_seconds)
        for node in data["workers"]:
            node.pop("labels", None)
        return data


@router.get("/tasks")
def tasks(
    request: Request,
    actor: Actor = Depends(member),
    limit: int = page_size,
    before: int = 0,
    status: str | None = None,
    search: str | None = None,
):
    with request.app.state.store.tx(write=False) as tx:
        return queries.tasks(tx, actor, limit, before, status, search)


@router.post("/tasks", status_code=202)
def submit(body: Task, request: Request, actor: Actor = Depends(member), key: str | None = key_header):
    actor.need("dispatch")
    with request.app.state.store.tx() as tx:
        return record_once(
            tx, actor, key, "task", request_payload(body), lambda: create_task(tx, actor, body)
        )


@router.post("/workflows", status_code=202)
def submit_workflow(
    body: Workflow, request: Request, actor: Actor = Depends(member), key: str | None = key_header
):
    actor.need("dispatch")
    with request.app.state.store.tx() as tx:
        return record_once(
            tx, actor, key, "workflow", request_payload(body), lambda: workflow(tx, actor, body)
        )


@router.get("/tasks/{task_id}")
def task(task_id: str, request: Request, actor: Actor = Depends(member)):
    with request.app.state.store.tx(write=False) as tx:
        return detail(tx, actor, task_id)


@router.post("/tasks/{task_id}/cancel")
def stop(task_id: str, request: Request, actor: Actor = Depends(member)):
    with request.app.state.store.tx() as tx:
        return cancel(tx, actor, task_id)


@router.post("/tasks/{task_id}/recover", status_code=202)
def recovery(task_id: str, body: Recover, request: Request, actor: Actor = Depends(member)):
    with request.app.state.store.tx() as tx:
        return recover(tx, actor, task_id, body)


@router.post("/claim")
def pull(request: Request, actor: Actor = Depends(member)):
    store = request.app.state.store
    with store.tx() as tx:
        return {
            "job": claim(tx, actor, store.settings.lease_seconds),
            "lease_seconds": store.settings.lease_seconds,
        }


@router.get("/runs/active")
def active(request: Request, actor: Actor = Depends(member)):
    with request.app.state.store.tx(write=False) as tx:
        return active_runs(tx, actor)


@router.post("/runs/{run_id}/events")
def progress(run_id: str, body: Progress, request: Request, actor: Actor = Depends(member)):
    store = request.app.state.store
    with store.tx() as tx:
        return report(tx, actor, run_id, body, store.settings.lease_seconds)


@router.get("/sessions")
def sessions(request: Request, actor: Actor = Depends(member), limit: int = page_size, before: int = 0):
    actor.need("read")
    with request.app.state.store.tx(write=False) as tx:
        return tx.all(
            "SELECT rowid AS cursor,id,agent_id,worker_id,status,external_id,link,updated_at,created_at "
            "FROM sessions WHERE project_id=? AND (? OR agent_id=?) AND (?=0 OR rowid<?) "
            "ORDER BY rowid DESC LIMIT ?",
            actor.project,
            actor.kind == "user",
            actor.id,
            before,
            before,
            limit,
        )


@router.get("/sessions/{session_id}")
def session(session_id: str, request: Request, actor: Actor = Depends(member)):
    with request.app.state.store.tx(write=False) as tx:
        return queries.session_detail(tx, actor, session_id)


@router.get("/approvals")
def approvals(
    request: Request,
    pending: bool = True,
    actor: Actor = Depends(member),
    before: int = 0,
    limit: int = Query(200, ge=1, le=200),
    decided: bool = False,
):
    with request.app.state.store.tx(write=False) as tx:
        return queries.approvals(tx, actor, pending, before, limit, decided)


@router.post("/approvals/{approval_id}")
def decision(
    approval_id: str,
    body: Decision,
    request: Request,
    actor: Actor = Depends(member),
    key: str | None = key_header,
):
    actor.need("approve")
    with request.app.state.store.tx() as tx:
        return record_once(
            tx,
            actor,
            key,
            "decide." + approval_id,
            request_payload(body),
            lambda: decide(tx, actor, approval_id, body),
        )


@router.get("/blockers")
def blockers(request: Request, actor: Actor = Depends(reader)):
    with request.app.state.store.tx(write=False) as tx:
        return tx.all(
            "SELECT t.id,t.title,t.status,t.reason,p.id AS parent_id,p.title AS parent,p.status AS parent_status "
            "FROM tasks t LEFT JOIN dependencies d ON t.id=d.task_id LEFT JOIN tasks p ON d.depends_on=p.id "
            "WHERE t.project_id=? AND t.ownership='local' AND (t.status IN ('timed_out','interrupted','failed','changes_requested') OR "
            "(t.status='blocked' AND p.status<>'succeeded')) ORDER BY t.updated_at DESC LIMIT 200",
            actor.project,
        )


@router.get("/events")
def events(
    request: Request,
    actor: Actor = Depends(member),
    limit: int = page_size,
    after: int = 0,
    pending: bool = False,
    task_id: str | None = None,
    descending: bool = False,
):
    with request.app.state.store.tx(write=False) as tx:
        return feed(tx, actor, after, limit, pending, task_id, descending)


@router.post("/events/{event_id}/ack")
def ack(event_id: str, request: Request, actor: Actor = Depends(member)):
    with request.app.state.store.tx() as tx:
        return acknowledge(tx, actor, event_id)


@router.get("/logs")
def logs(
    request: Request,
    actor: Actor = Depends(member),
    run_id: str | None = None,
    limit: int = page_size,
    before: int = 0,
):
    with request.app.state.store.tx(write=False) as tx:
        return queries.logs(tx, actor, run_id, limit, before)


@router.get("/usage")
def usage(request: Request, actor: Actor = Depends(reader)):
    with request.app.state.store.tx(write=False) as tx:
        return queries.usage(tx, actor.project)
