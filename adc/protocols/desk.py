"""Project views over ADC evidence. Read endpoints never contact providers."""

from fastapi import APIRouter, Depends, Query, Request

from .. import desk, planning
from ..identity import Actor, manager, reader
from ..models import MatchGoal, PlanChange, QuotaSample, SourceLink, Watch

router = APIRouter(prefix="/api/v1/projects/{project_id}")


@router.get("/desk")
def board(
    request: Request,
    actor: Actor = Depends(reader),
    view: str = "open",
    zone: str = "UTC",
    before: int = Query(0, ge=0, le=2**63 - 1),
    limit: int = Query(50, ge=1, le=200),
    task_id: str | None = None,
):
    with request.app.state.store.tx(write=False) as tx:
        return desk.board(tx, actor, view, zone, before, limit, task_id)


@router.get("/desk/capacity")
def slots(request: Request, actor: Actor = Depends(reader)):
    with request.app.state.store.tx(write=False) as tx:
        return planning.capacity(tx, actor)


@router.post("/desk/matches")
def matches(request: Request, body: MatchGoal, actor: Actor = Depends(reader)):
    with request.app.state.store.tx(write=False) as tx:
        return planning.matches(tx, actor, body.goal, body.boundary, body.session_id, body.title)


@router.post("/agents/{agent_id}/quota", status_code=201)
def quota(request: Request, agent_id: str, body: QuotaSample, actor: Actor = Depends(manager)):
    with request.app.state.store.tx() as tx:
        return planning.save_quota(tx, actor, agent_id, body)


@router.put("/tasks/{task_id}/source")
def source(request: Request, task_id: str, body: SourceLink, actor: Actor = Depends(manager)):
    with request.app.state.store.tx() as tx:
        return desk.bind_source(tx, actor, task_id, body.action_id)


@router.put("/tasks/{task_id}/plan")
def plan(request: Request, task_id: str, body: PlanChange, actor: Actor = Depends(reader)):
    with request.app.state.store.tx() as tx:
        return planning.amend(tx, actor, task_id, body)


@router.put("/tasks/{task_id}/watch")
def watch(request: Request, task_id: str, body: Watch, actor: Actor = Depends(reader)):
    with request.app.state.store.tx() as tx:
        return planning.watch(tx, actor, task_id, body)
