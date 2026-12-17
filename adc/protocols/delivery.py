"""Signed outbound event subscriptions. A 2xx is never an execution receipt."""

import asyncio
import hashlib
import hmac

from fastapi import APIRouter, Depends, Query, Request

from ..db import Store
from ..events import emit, prune_mcp_events
from ..identity import Actor, manager, reader
from ..models import Renewal, Subscription
from ..security import json_text, now, require, token, uid
from . import callbacks, mcp_events

router = APIRouter(prefix="/api/v1/projects/{project_id}")
MAX_ATTEMPTS = 6


def destination(url, settings):
    try:
        return callbacks.endpoint(url, settings.webhook_hosts)
    except callbacks.CallbackError:
        require(
            False,
            "Use an HTTPS endpoint on ADC_WEBHOOK_HOSTS without credentials or query parameters",
            422,
        )


def sign(secret, timestamp, content):
    message = str(timestamp).encode() + b"." + content
    return "v1=" + hmac.new(secret.encode(), message, hashlib.sha256).hexdigest()


def create(store, tx, actor, body):
    destination(body.url, store.settings)
    agent = tx.get("agents", actor.project, body.agent_id)
    require(agent["enabled"] and "inbox" in agent["permissions"], "Agent needs inbox permission")
    key = uid("sub")
    secret = token("sign")
    item = tx.add(
        "subscriptions",
        id=key,
        project_id=actor.project,
        agent_id=body.agent_id,
        url=body.url,
        types=body.types,
        status="active",
        encrypted=store.vault.seal(key, {"secret": secret}),
        expires_at=now() + body.days * 86400,
        created_at=now(),
    )
    emit(
        tx,
        actor.project,
        actor.id,
        "subscription.created",
        recipients=[body.agent_id],
        subscription_id=key,
    )
    item.pop("encrypted")
    return {**item, "secret": secret}


@router.post("/subscriptions", status_code=201)
def subscribe(body: Subscription, request: Request, actor: Actor = Depends(manager)):
    store = request.app.state.store
    with store.tx() as tx:
        return create(store, tx, actor, body)


@router.get("/subscriptions")
def subscriptions(request: Request, actor: Actor = Depends(reader)):
    with request.app.state.store.tx(write=False) as tx:
        return tx.all(
            "SELECT id,agent_id,url,types,status,expires_at,created_at,last_success,last_error,protocol,"
            "task_filter,verified_at,alert_provider FROM "
            "subscriptions WHERE project_id=? ORDER BY created_at DESC",
            actor.project,
        )


@router.post("/subscriptions/{sub_id}/renew")
def renew(sub_id: str, body: Renewal, request: Request, actor: Actor = Depends(manager)):
    with request.app.state.store.tx() as tx:
        sub = tx.get("subscriptions", actor.project, sub_id)
        require(
            sub["protocol"] != mcp_events.PROTOCOL,
            "The connected MCP client must renew this subscription",
        )
        require(sub["status"] != "revoked", "Create a new subscription after revocation")
        expires = max(now(), sub["expires_at"]) + body.days * 86400
        tx.edit("subscriptions", sub_id, status="active", expires_at=expires)
        emit(
            tx,
            actor.project,
            actor.id,
            "subscription.renewed",
            subscription_id=sub_id,
            expires_at=expires,
        )
        return {"expires_at": expires}


@router.delete("/subscriptions/{sub_id}")
def unsubscribe(sub_id: str, request: Request, actor: Actor = Depends(manager)):
    with request.app.state.store.tx() as tx:
        tx.get("subscriptions", actor.project, sub_id)
        tx.edit("subscriptions", sub_id, status="revoked", encrypted=None)
        tx.sql(
            "UPDATE deliveries SET status='cancelled' WHERE subscription_id=? AND status!='delivered'",
            sub_id,
        )
        emit(tx, actor.project, actor.id, "subscription.revoked", subscription_id=sub_id)
        return {"ok": True}


@router.get("/deliveries")
def deliveries(
    request: Request,
    actor: Actor = Depends(reader),
    before: int = 0,
    limit: int = Query(150, ge=1, le=200),
    status: str | None = None,
):
    with request.app.state.store.tx(write=False) as tx:
        return tx.all(
            "SELECT d.rowid AS cursor,d.*,e.type,e.task_id FROM deliveries d JOIN events e ON e.id=d.event_id "
            "WHERE d.project_id=? AND (?=0 OR d.rowid<?) AND (? IS NULL OR d.status=?) "
            "ORDER BY d.rowid DESC LIMIT ?",
            actor.project,
            before,
            before,
            status,
            status,
            limit,
        )


@router.post("/deliveries/{delivery_id}/retry")
def retry(delivery_id: str, request: Request, actor: Actor = Depends(manager)):
    with request.app.state.store.tx() as tx:
        item = tx.get("deliveries", actor.project, delivery_id)
        require(item["status"] in {"retry", "dead"}, "Only failed deliveries can be retried")
        require(
            item["last_error"] not in ("HTTP 410", "HTTP 413"),
            "This endpoint rejected the event permanently",
        )
        sub = tx.get("subscriptions", actor.project, item["subscription_id"])
        require(sub["status"] == "active" and sub["expires_at"] > now(), "Subscription is inactive")
        if sub["alert_provider"]:
            require(
                tx.one(
                    "SELECT 1 FROM alerts n LEFT JOIN receipts r ON r.event_id=n.event_id AND r.recipient=n.recipient "
                    "WHERE n.event_id=? AND n.recipient=? AND n.retired_at IS NULL AND r.at IS NULL",
                    item["event_id"],
                    sub["agent_id"],
                ),
                "Alert is no longer pending",
            )
        tx.edit("deliveries", delivery_id, status="pending", attempts=0, next_at=now())
        emit(tx, actor.project, actor.id, "delivery.retried", delivery_id=delivery_id)
        return {"ok": True}


def reserve(tx):
    prune_mcp_events(tx)
    row = tx.one(
        """SELECT d.* FROM deliveries d JOIN subscriptions s ON d.subscription_id=s.id
        JOIN agents a ON a.id=s.agent_id WHERE d.status IN ('pending','retry','sending')
        AND s.status='active' AND s.expires_at>? AND d.next_at<=? AND a.enabled=1
        AND EXISTS(SELECT 1 FROM json_each(a.permissions) WHERE value='inbox')
        ORDER BY d.next_at,d.rowid LIMIT 1""",
        now(),
        now(),
    )
    if not row:
        return None
    tx.edit("deliveries", row["id"], status="sending", next_at=now() + 60, attempts=row["attempts"] + 1)
    return (
        row,
        tx.get("subscriptions", row["project_id"], row["subscription_id"]),
        tx.get("events", row["project_id"], row["event_id"]),
    )


async def send(store, sub, event, delivery_id):
    if sub["protocol"] == mcp_events.PROTOCOL:
        return await mcp_events.send(store, sub, event, delivery_id)
    secret = store.vault.open(sub["id"], sub["encrypted"])["secret"]
    data = json_text({"version": 1, "subscription_id": sub["id"], "event": event}).encode()
    timestamp = now()
    headers = {
        "Content-Type": "application/json",
        "X-ADC-Delivery": delivery_id,
        "X-ADC-Timestamp": str(timestamp),
        "X-ADC-Signature": sign(secret, timestamp, data),
    }
    status, _ = await callbacks.post(sub["url"], store.settings.webhook_hosts, data, headers)
    return None if 200 <= status < 300 else f"HTTP {status}"


async def deliver_one(store: Store):
    with store.tx() as tx:
        item = reserve(tx)
    if not item:
        return False
    row, sub, event = item
    try:
        async with asyncio.timeout(20):
            error = await send(store, sub, event, row["id"])
    except callbacks.CallbackError as exc:
        error = "Callback " + exc.reason
    except Exception as exc:
        error = f"Endpoint unavailable ({type(exc).__name__})"
    with store.tx() as tx:
        if tx.get("deliveries", row["project_id"], row["id"])["status"] != "sending":
            return True
        count = row["attempts"] + 1
        if not error:
            tx.edit("deliveries", row["id"], status="delivered", delivered_at=now(), last_error=None)
            tx.edit("subscriptions", sub["id"], last_success=now(), last_error=None)
        else:
            permanent = error in {"HTTP 410", "HTTP 413"}
            if sub["protocol"] == mcp_events.PROTOCOL and error.startswith("HTTP "):
                code = int(error.removeprefix("HTTP "))
                permanent = code < 500 and code not in (408, 425, 429)
            state = "dead" if permanent or count >= MAX_ATTEMPTS else "retry"
            tx.edit(
                "deliveries",
                row["id"],
                status=state,
                next_at=now() + min(3600, 5 * 2**count),
                last_error=error,
            )
            tx.edit("subscriptions", sub["id"], last_error=error)
            if error == "HTTP 410" and sub["protocol"] == mcp_events.PROTOCOL:
                tx.edit("subscriptions", sub["id"], status="expired")
            if state == "dead":
                emit(
                    tx,
                    row["project_id"],
                    "system",
                    "delivery.dead",
                    delivery_id=row["id"],
                    diagnostic=error,
                )
    return True
