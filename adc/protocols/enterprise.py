"""Owner-only organization setup and read-only inventory views on the control origin."""

from typing import Literal

from fastapi import APIRouter, Depends, Query, Request

from .. import enterprise, organization, pilots, shadow
from ..identity import Actor, manager, member
from ..models import Identifier, Model
from ..security import require

router = APIRouter(prefix="/api/v1/projects/{project_id}/enterprise")


def owner(actor: Actor = Depends(manager)):
    require(actor.interactive, "Sign in as a project owner", 403)
    return actor


class ContactAction(Model):
    action: Literal["probe", "disconnect"]
    binding: Identifier


@router.post("/contact/{provider}")
def contact(
    provider: Literal["dot", "duet"],
    body: ContactAction,
    request: Request,
    actor: Actor = Depends(owner),
):
    with request.app.state.store.tx() as tx:
        return organization.action(tx, actor, provider, body.action, body.binding)


class Prepare(Model):
    confirm: Literal["disabled-only"]


@router.get("")
def report(request: Request, actor: Actor = Depends(owner)):
    with request.app.state.store.tx(write=False) as tx:
        return enterprise.report(tx, actor)


@router.post("/prepare")
def prepare(body: Prepare, request: Request, actor: Actor = Depends(owner)):
    with request.app.state.store.tx() as tx:
        return enterprise.templates(tx, actor, create=True)


@router.post("/check")
def check(body: enterprise.Selection, request: Request, actor: Actor = Depends(owner)):
    with request.app.state.store.tx(write=False) as tx:
        return enterprise.evaluate(tx, actor.project, body)


@router.get("/shadow/{source}")
def inventory(
    source: shadow.Source,
    request: Request,
    actor: Actor = Depends(owner),
    after: shadow.Ref | None = None,
    limit: int = Query(100, ge=1, le=200),
    state: shadow.State | None = None,
    prefix: shadow.Prefix | None = None,
    present: bool | None = None,
):
    with request.app.state.store.tx(write=False) as tx:
        return shadow.details(
            tx, actor.project, source, after, limit, state=state, prefix=prefix, present=present
        )


@router.get("/shadow/{source}/{ref}")
def trace(
    source: shadow.Source,
    ref: shadow.Ref,
    request: Request,
    actor: Actor = Depends(owner),
    before: int | None = Query(None, ge=1, le=2**63 - 1),
):
    with request.app.state.store.tx(write=False) as tx:
        return shadow.trace(tx, actor.project, source, ref, before)


@router.post("/pilots/{pilot_id}/start")
def start_pilot(pilot_id: str, body: pilots.Work, request: Request, actor: Actor = Depends(member)):
    with request.app.state.store.tx() as tx:
        return pilots.start(tx, actor, pilot_id, body)


@router.get("/cases/{prefix}")
def case_records(
    prefix: shadow.Prefix,
    request: Request,
    actor: Actor = Depends(owner),
    offset: int = Query(0, ge=0, le=2**31 - 1),
):
    with request.app.state.store.tx(write=False) as tx:
        return shadow.case_records(tx, actor.project, prefix, offset)
