"""Opt-in MCP Events over signed webhooks. Only emit addressed, content-free hints."""

import asyncio
import base64
import binascii
import hashlib
import hmac
import json
import re
import secrets
from datetime import UTC, datetime
from weakref import WeakValueDictionary

from ..events import emit, prune_mcp_events
from ..identity import grant
from ..security import digest, json_text, now, uid
from . import callbacks
from .inbox_stream import can_subscribe

METHODS = ("events/list", "events/subscribe", "events/unsubscribe")
NAME = "adc.inbox"
PROTOCOL = "mcp-events"
TTL_SECONDS = 7 * 86400
MIN_SECONDS = 60
ROTATION_SECONDS = 300
CACHE_SECONDS = 900
TYPE_PATTERN = r"^[a-z][a-z0-9_.-]{0,79}$"
TASK_PATTERN = r"^tsk_[a-f0-9]{32}$"
DEFINITION = {
    "name": NAME,
    "description": "An ADC inbox event addressed to this agent. Filter by exact event type or task. The payload contains identifiers only.",
    "delivery": ["webhook"],
    "inputSchema": {
        "type": "object",
        "properties": {
            "event_type": {
                "type": "string",
                "pattern": TYPE_PATTERN,
                "description": "Exact type such as task.queued or connection.probe.",
            },
            "task_id": {
                "type": "string",
                "pattern": TASK_PATTERN,
                "description": "Optional existing ADC task visible to this identity.",
            },
        },
        "additionalProperties": False,
    },
    "payloadSchema": {
        "type": "object",
        "properties": {
            "event_id": {"type": "string"},
            "event_type": {"type": "string"},
            "task_id": {"type": "string"},
            "session_id": {"type": "string"},
        },
        "required": ["event_id", "event_type"],
        "additionalProperties": False,
    },
}


class Pending:
    """Serialize verification and rotation by destination without holding a database lock."""

    def __init__(self):
        self.endpoints = WeakValueDictionary()
        self.slots = asyncio.Semaphore(8)

    def lock(self, key):
        return self.endpoints.setdefault(key, asyncio.Lock())


def supported(store, actor):
    return bool(store.settings.mcp_event_hosts) and can_subscribe(actor)


def apply_policy(store):
    """Retire callbacks removed from the allowlist before starting the delivery service."""
    approved = {"https://" + host for host in store.settings.mcp_event_hosts}
    with store.tx() as tx:
        prune_mcp_events(tx)
        for sub in tx.all(
            "SELECT id,url FROM subscriptions WHERE protocol=? AND status='active'", PROTOCOL
        ):
            if sub["url"] not in approved:
                tx.edit(
                    "subscriptions",
                    sub["id"],
                    status="expired",
                    last_error="Callback no longer approved",
                )


def iso(seconds):
    return datetime.fromtimestamp(seconds, UTC).isoformat().replace("+00:00", "Z")


class InvalidParams(Exception):
    pass


def check(ok):
    if not ok:
        raise InvalidParams()


def signing_key(value):
    check(isinstance(value, str) and value.startswith("whsec_") and len(value) <= 94)
    try:
        key = base64.b64decode(value[6:], validate=True)
    except (ValueError, binascii.Error):
        raise InvalidParams() from None
    check(24 <= len(key) <= 64 and base64.b64encode(key).decode() == value[6:])
    return key


def headers(identifier, subscription, body, keys):
    stamp = str(now())
    signed = identifier.encode() + b"." + stamp.encode() + b"." + body
    signatures = [
        "v1," + base64.b64encode(hmac.digest(key, signed, hashlib.sha256)).decode() for key in keys
    ]
    return {
        "Content-Type": "application/json",
        "webhook-id": identifier,
        "webhook-timestamp": stamp,
        "webhook-signature": " ".join(signatures),
        "X-MCP-Subscription-Id": subscription,
    }


def parse(store, method, params):
    subscribing = method == "events/subscribe"
    allowed = {"name", "arguments", "delivery", "_meta"}
    if subscribing:
        allowed.update(["cursor", "ttlMs"])
    check(set(params) <= allowed and params.get("cursor") is None and params.get("name") == NAME)
    args = params.get("arguments", {})
    check(isinstance(args, dict) and set(args) <= {"event_type", "task_id"})
    for name, pattern in (("event_type", TYPE_PATTERN), ("task_id", TASK_PATTERN)):
        if name in args:
            check(isinstance(args[name], str) and re.fullmatch(pattern, args[name]))
    delivery = params.get("delivery")
    fields = {"mode", "url", "secret"} if subscribing else {"mode", "url"}
    check(isinstance(delivery, dict) and set(delivery) == fields and delivery["mode"] == "webhook")
    if subscribing:
        signing_key(delivery["secret"])
    ttl = params.get("ttlMs")
    check(ttl is None or type(ttl) is int and ttl > 0)
    seconds = TTL_SECONDS if ttl is None else max(MIN_SECONDS, min(TTL_SECONDS, ttl // 1000))
    host = callbacks.endpoint(delivery["url"], store.settings.mcp_event_hosts, query=True)
    return args, delivery, host, seconds


def principal(tx, raw):
    actor = grant(tx, raw, mcp=True, touch=False)
    check(can_subscribe(actor))
    grant_id = tx.get("credentials", actor.project, actor.credential)
    return actor, grant_id["family"] or actor.credential


def validate_filter(tx, actor, args):
    if "task_id" in args:
        task = tx.one("SELECT * FROM tasks WHERE project_id=? AND id=?", actor.project, args["task_id"])
        check(task and actor.can_read_task(task))


async def verify(store, delivery, key):
    challenge = secrets.token_urlsafe(32)
    body = json_text({"type": "verification", "challenge": challenge}).encode()
    signed = headers(uid("msg"), key, body, [signing_key(delivery["secret"])])
    status, data = await callbacks.post(
        delivery["url"], store.settings.mcp_event_hosts, body, signed, query=True, verify=True
    )
    if 200 <= status < 300:
        try:
            value = json.loads(data)
            if (
                isinstance(value, dict)
                and isinstance(value.get("challenge"), str)
                and secrets.compare_digest(value["challenge"], challenge)
            ):
                return
        except (ValueError, TypeError, RecursionError):
            pass
    raise callbacks.CallbackError("challenge_failed")


def check_limits(tx, actor, key):
    count = tx.one(
        "SELECT count(*) AS n FROM subscriptions WHERE agent_id=? AND protocol=? "
        "AND status='active' AND expires_at>? AND id<>?",
        actor.id,
        PROTOCOL,
        now(),
        key,
    )["n"]
    check(count < 64)


def save(store, tx, actor, owner, key, args, endpoint_hash, host, delivery, expires, verified_at):
    current = tx.one("SELECT * FROM subscriptions WHERE id=?", key)
    previous = None
    until = None
    if current:
        check(current["principal"] == owner and current["status"] != "revoked")
        if current["status"] == "active" and current["expires_at"] > now():
            old = store.vault.open(key, current["encrypted"])
            if old["secret"] != delivery["secret"]:
                previous = current["encrypted"]
                until = now() + ROTATION_SECONDS
            elif (current["rotate_until"] or 0) > now():
                previous = current["previous_encrypted"]
                until = current["rotate_until"]
        else:
            # A new lease has no replay. Retire work queued before an interruption.
            tx.sql(
                "UPDATE deliveries SET status='cancelled' WHERE subscription_id=? AND status IN ('pending','retry','sending')",
                key,
            )
    details = {
        "status": "active",
        "expires_at": expires,
        "verified_at": verified_at,
        "encrypted": store.vault.seal(key, {"secret": delivery["secret"], "url": delivery["url"]}),
        "previous_encrypted": previous,
        "rotate_until": until,
    }
    if current:
        tx.edit("subscriptions", key, **details)
    else:
        tx.add(
            "subscriptions",
            id=key,
            project_id=actor.project,
            agent_id=actor.id,
            url="https://" + host,
            types=[args["event_type"]] if "event_type" in args else [],
            task_filter=args.get("task_id"),
            created_at=now(),
            principal=owner,
            endpoint_hash=endpoint_hash,
            protocol=PROTOCOL,
            **details,
        )
    emit(
        tx,
        actor.project,
        actor.id,
        "subscription.renewed" if current else "subscription.created",
        subscription_id=key,
        protocol=PROTOCOL,
        expires_at=expires,
    )
    return {"id": key, "refreshBefore": iso(expires), "cursor": None, "truncated": False}


async def handle(store, pending, raw, method, params):
    if method == "events/list":
        check(set(params) <= {"cursor", "_meta"} and params.get("cursor") is None)
        return {"events": [DEFINITION]}
    args, delivery, host, seconds = parse(store, method, params)
    with store.tx(write=False) as tx:
        actor, owner = principal(tx, raw)
    fingerprint = digest(json_text([actor.project, actor.id, owner, delivery["url"]]))
    key = "sub_" + digest(json_text([fingerprint, NAME, args]))
    async with pending.lock(fingerprint):
        with store.tx() as tx:
            actor, confirmed = principal(tx, raw)
            check(owner == confirmed)
            if method == "events/unsubscribe":
                if tx.sql(
                    "UPDATE subscriptions SET status='unsubscribed' WHERE id=? AND principal=? "
                    "AND agent_id=? AND project_id=? AND status IN ('active','expired')",
                    key,
                    owner,
                    actor.id,
                    actor.project,
                ).rowcount:
                    emit(
                        tx,
                        actor.project,
                        actor.id,
                        "subscription.stopped",
                        subscription_id=key,
                        protocol=PROTOCOL,
                    )
                return {}
            validate_filter(tx, actor, args)
            check_limits(tx, actor, key)
            current = tx.one("SELECT status FROM subscriptions WHERE id=?", key)
            check(not current or current["status"] != "revoked")
            cached = tx.one(
                "SELECT verified_at FROM subscriptions WHERE principal=? AND endpoint_hash=? "
                "AND status='active' AND expires_at>? AND verified_at>? ORDER BY verified_at DESC LIMIT 1",
                owner,
                fingerprint,
                now(),
                now() - CACHE_SECONDS,
            )
        if not cached:
            async with pending.slots:
                await verify(store, delivery, key)
        verified_at = cached["verified_at"] if cached else now()
        with store.tx() as tx:
            actor, confirmed = principal(tx, raw)
            check(confirmed == owner)
            check_limits(tx, actor, key)
            validate_filter(tx, actor, args)
            return save(
                store,
                tx,
                actor,
                owner,
                key,
                args,
                fingerprint,
                host,
                delivery,
                now() + seconds,
                verified_at,
            )


async def send(store, sub, event, delivery_id):
    key = sub["id"]
    if sub["agent_id"] not in event["recipients"] or sub["project_id"] != event["project_id"]:
        raise callbacks.CallbackError("inactive")
    private = store.vault.open(key, sub["encrypted"])
    keys = [signing_key(private["secret"])]
    if (sub["rotate_until"] or 0) > now() and sub["previous_encrypted"]:
        keys.append(signing_key(store.vault.open(key, sub["previous_encrypted"])["secret"]))
    data = {"event_id": event["id"], "event_type": event["type"]}
    for field in ("task_id", "session_id"):
        if event.get(field):
            data[field] = event[field]
    body = json_text(
        {
            "eventId": delivery_id,
            "name": NAME,
            "timestamp": iso(event["at"]),
            "cursor": None,
            "data": data,
        }
    ).encode()
    if len(body) > 262144:
        return "HTTP 413"

    def active():
        with store.tx() as tx:
            prune_mcp_events(tx)
            return tx.one(
                "SELECT 1 FROM subscriptions s JOIN deliveries d ON d.subscription_id=s.id "
                "WHERE s.id=? AND s.status='active' AND s.expires_at>? AND s.encrypted=? "
                "AND d.id=? AND d.status='sending'",
                key,
                now(),
                sub["encrypted"],
                delivery_id,
            )

    status, _ = await callbacks.post(
        private["url"],
        store.settings.mcp_event_hosts,
        body,
        headers(delivery_id, key, body, keys),
        query=True,
        guard=active,
    )
    return None if 200 <= status < 300 else f"HTTP {status}"
