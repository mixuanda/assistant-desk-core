"""Project views over ADC evidence. Read endpoints never contact providers."""

from fastapi import APIRouter, Depends, Query, Request

from .. import daily, desk, followup, planning, threads, workplans
from ..identity import Actor, manager, member, reader
from ..models import (
    ChannelReport,
    Followup,
    FollowupStep,
    MatchGoal,
    PlanChange,
    PlanLaunch,
    PlanProposal,
    PlanWithdrawal,
    QuotaSample,
    Rebuild,
    ReleaseDecision,
    SourceLink,
    ThreadMessage,
    ThreadPlan,
    Watch,
)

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


@router.get("/desk/followups")
def items(
    request: Request,
    actor: Actor = Depends(member),
    view: str = "internal",
    task_id: str | None = None,
    before: int = Query(0, ge=0, le=2**63 - 1),
    limit: int = Query(40, ge=1, le=100),
):
    with request.app.state.store.tx(write=False) as tx:
        return followup.listing(tx, actor, view, task_id, before, limit)


@router.post("/tasks/{task_id}/followups", status_code=201)
def start(request: Request, task_id: str, body: Followup, actor: Actor = Depends(member)):
    with request.app.state.store.tx() as tx:
        return followup.create(tx, actor, task_id, body)


@router.post("/desk/followups/{item_id}")
def update(request: Request, item_id: str, body: FollowupStep, actor: Actor = Depends(member)):
    with request.app.state.store.tx() as tx:
        return followup.change(tx, actor, item_id, body)


@router.get("/tasks/{task_id}/decisions")
def decisions(request: Request, task_id: str, actor: Actor = Depends(reader)):
    with request.app.state.store.tx(write=False) as tx:
        return followup.decisions(tx, actor, task_id)


@router.post("/tasks/{task_id}/decisions", status_code=201)
def decide(request: Request, task_id: str, body: ReleaseDecision, actor: Actor = Depends(manager)):
    with request.app.state.store.tx() as tx:
        return followup.record_decision(tx, actor, task_id, body)


@router.get("/desk/daily")
def daily_view(
    request: Request,
    actor: Actor = Depends(reader),
    zone: str = "UTC",
    view: str = "planned",
    before: int = Query(0, ge=0, le=2**63 - 1),
    limit: int = Query(40, ge=1, le=100),
):
    with request.app.state.store.tx(write=False) as tx:
        return daily.preview(tx, actor, zone, view, before, limit)


@router.get("/desk/daily/channel")
def review_channel(
    request: Request, connection_id: str, zone: str = "UTC", actor: Actor = Depends(manager)
):
    with request.app.state.store.tx(write=False) as tx:
        return daily.channel(tx, actor, connection_id, zone)


@router.post("/desk/daily/channel", status_code=202)
def request_channel(request: Request, body: ChannelReport, actor: Actor = Depends(manager)):
    with request.app.state.store.tx() as tx:
        return daily.request_channel(tx, actor, body)


@router.get("/tasks/{task_id}/thread")
def progress(request: Request, task_id: str, actor: Actor = Depends(reader)):
    with request.app.state.store.tx(write=False) as tx:
        return threads.describe(tx, actor, task_id)


@router.post("/tasks/{task_id}/thread", status_code=202)
def prepare(request: Request, task_id: str, body: ThreadMessage, actor: Actor = Depends(manager)):
    with request.app.state.store.tx() as tx:
        return threads.queue(tx, actor, task_id, body)


@router.post("/tasks/{task_id}/plans", status_code=201)
def propose_on_thread(request: Request, task_id: str, body: ThreadPlan, actor: Actor = Depends(manager)):
    with request.app.state.store.tx() as tx:
        return workplans.propose(tx, actor, body, thread_task=task_id)


@router.get("/plans")
def plans(
    request: Request,
    actor: Actor = Depends(reader),
    before: int = Query(0, ge=0, le=2**63 - 1),
    limit: int = Query(20, ge=1, le=100),
):
    with request.app.state.store.tx(write=False) as tx:
        return workplans.page(tx, actor, before, limit)


@router.get("/plans/{plan_id}")
def breakdown(request: Request, plan_id: str, actor: Actor = Depends(member)):
    with request.app.state.store.tx(write=False) as tx:
        return workplans.read(tx, actor, plan_id)


@router.post("/plans", status_code=201)
def propose(request: Request, body: PlanProposal, actor: Actor = Depends(member)):
    with request.app.state.store.tx() as tx:
        return workplans.propose(tx, actor, body)


@router.post("/plans/launch", status_code=202)
def launch(request: Request, body: PlanLaunch, actor: Actor = Depends(member)):
    with request.app.state.store.tx() as tx:
        return workplans.launch(tx, actor, body)


@router.post("/plans/rebuild", status_code=201)
def rebuild(request: Request, body: Rebuild, actor: Actor = Depends(member)):
    with request.app.state.store.tx() as tx:
        return workplans.rebuild(tx, actor, body)


@router.post("/plans/withdraw")
def withdraw(request: Request, body: PlanWithdrawal, actor: Actor = Depends(member)):
    with request.app.state.store.tx() as tx:
        return workplans.withdraw(tx, actor, body)
