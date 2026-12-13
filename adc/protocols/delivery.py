"""Signed outbound event subscriptions. A 2xx is never an execution receipt."""

import asyncio
import hashlib
import hmac
import ipaddress
import socket
from urllib.parse import urlsplit

import httpx
from fastapi import APIRouter, Depends, Query, Request

from ..db import Store
from ..events import emit
from ..identity import Actor, manager, reader
from ..models import Renewal, Subscription
from ..security import json_text, now, require, token, uid

router = APIRouter(prefix="/api/v1/projects/{project_id}")
MAX_ATTEMPTS = 6


def destination(url, settings):
    try:
        parsed = urlsplit(url)
        port = parsed.port
    except ValueError:
        require(False, "Invalid webhook URL or port", 422)
    require(
        parsed.scheme == "https"
        and parsed.hostname in settings.webhook_hosts
        and port in (None, 443)
        and not parsed.username
        and not parsed.password
        and not parsed.fragment
        and not parsed.query
        and "\\" not in url
        and parsed.netloc in {parsed.hostname, f"{parsed.hostname}:443"},
        "Use an HTTPS endpoint on ADC_WEBHOOK_HOSTS without credentials or query parameters",
        422,
    )
    return parsed.hostname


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
            "SELECT id,agent_id,url,types,status,expires_at,created_at,last_success,last_error FROM "
            "subscriptions WHERE project_id=? ORDER BY created_at DESC",
            actor.project,
        )


@router.post("/subscriptions/{sub_id}/renew")
def renew(sub_id: str, body: Renewal, request: Request, actor: Actor = Depends(manager)):
    with request.app.state.store.tx() as tx:
        sub = tx.get("subscriptions", actor.project, sub_id)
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
        tx.edit("deliveries", delivery_id, status="pending", attempts=0, next_at=now())
        emit(tx, actor.project, actor.id, "delivery.retried", delivery_id=delivery_id)
        return {"ok": True}


def reserve(tx):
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
    host = destination(sub["url"], store.settings)
    addresses = await asyncio.get_running_loop().getaddrinfo(host, 443, type=socket.SOCK_STREAM)
    if not addresses or not all(ipaddress.ip_address(row[4][0]).is_global for row in addresses):
        return "Endpoint did not resolve exclusively to public addresses"
    secret = store.vault.open(sub["id"], sub["encrypted"])["secret"]
    data = json_text({"version": 1, "subscription_id": sub["id"], "event": event}).encode()
    timestamp = now()
    headers = {
        "Content-Type": "application/json",
        "X-ADC-Delivery": delivery_id,
        "X-ADC-Timestamp": str(timestamp),
        "X-ADC-Signature": sign(secret, timestamp, data),
    }
    async with httpx.AsyncClient(timeout=10, follow_redirects=False) as client:
        async with client.stream("POST", sub["url"], content=data, headers=headers) as response:
            if not response.is_success:
                return f"HTTP {response.status_code}"
    return None


async def deliver_one(store: Store):
    with store.tx() as tx:
        item = reserve(tx)
    if not item:
        return False
    row, sub, event = item
    try:
        async with asyncio.timeout(20):
            error = await send(store, sub, event, row["id"])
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
            state = "dead" if count >= MAX_ATTEMPTS else "retry"
            tx.edit(
                "deliveries",
                row["id"],
                status=state,
                next_at=now() + min(3600, 5 * 2**count),
                last_error=error,
            )
            tx.edit("subscriptions", sub["id"], last_error=error)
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
