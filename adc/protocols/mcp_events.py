"""Opt-in MCP Events over signed webhooks. Only emit addressed, content-free hints."""

import asyncio
import base64
import binascii
import hashlib
import hmac
import json
import re
import secrets
from dataclasses import replace
from datetime import UTC, datetime
from weakref import WeakValueDictionary

from .. import alerts
from ..events import emit, prune_mcp_events
from ..identity import grant
from ..security import digest, json_text, now, uid
from . import callbacks
from .inbox_stream import can_subscribe

METHODS = ("events/list", "events/subscribe", "events/unsubscribe")
NAME = "adc.inbox"
ALERT = "adc.alert"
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


def definitions(tx, actor):
    events = [DEFINITION] if tx.settings.mcp_event_hosts and can_subscribe(actor) else []
    if "inbox" not in actor.grants:
        return events
    choices = [
        p
        for p, ident in actor.mcp_identities
        if (route := alerts.route(tx, actor.project, ident)) and route["push"]
    ]
    if choices:
        events.append(
            {
                "name": ALERT,
                "description": "A new personal ADC reminder. Subscribe only as your assigned identity. The owner must allow the exact callback host.",
                "delivery": ["webhook"],
                "inputSchema": {
                    "type": "object",
                    "required": ["as_identity"],
                    "additionalProperties": False,
                    "properties": {"as_identity": {"type": "string", "enum": choices}},
                },
                "payloadSchema": {
                    "type": "object",
                    "required": ["as_identity", "event_id", "event_type"],
                    "additionalProperties": False,
                    "properties": {
                        "event_id": {"type": "string"},
                        "event_type": {"type": "string", "enum": [alerts.EVENT]},
                        "as_identity": {"type": "string", "enum": choices},
                    },
                },
            }
        )
    return events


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


def parse(method, params):
    subscribing = method == "events/subscribe"
    allowed = {"name", "arguments", "delivery", "_meta"}
    if subscribing:
        allowed.update(["cursor", "ttlMs"])
    check(
        set(params) <= allowed and params.get("cursor") is None and params.get("name") in (NAME, ALERT)
    )
    args = params.get("arguments", {})
    check(isinstance(args, dict))
    if params["name"] == ALERT:
        check(set(args) == {"as_identity"} and isinstance(args["as_identity"], str))
    else:
        check(set(args) <= {"event_type", "task_id"})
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
    host = callbacks.parse_host(delivery["url"], query=True)
    return args, delivery, host, seconds


def principal(tx, raw, args):
    actor = grant(tx, raw, mcp=True, touch=False)
    if "as_identity" in args:
        ident = dict(actor.mcp_identities).get(args["as_identity"])
        check(ident)
        route = alerts.route(tx, actor.project, ident)
        check(route and route["push"])
        # A subscription filter is never a default for tools or proof of reading.
        actor = replace(actor, kind="agent", id=ident)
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
            types=[alerts.EVENT]
            if "as_identity" in args
            else [args["event_type"]]
            if "event_type" in args
            else [],
            task_filter=args.get("task_id"),
            alert_provider=args.get("as_identity"),
            created_at=now(),
            principal=owner,
            endpoint_hash=endpoint_hash,
            protocol=PROTOCOL,
            **details,
        )
    if "as_identity" in args:
        tx.sql(
            "UPDATE alert_routes SET requested_host=NULL,requested_at=NULL WHERE agent_id=?", actor.id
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
        with store.tx(write=False) as tx:
            return {"events": definitions(tx, grant(tx, raw, mcp=True, touch=False))}
    args, delivery, host, seconds = parse(method, params)
    with store.tx() as tx:
        actor, owner = principal(tx, raw, args)
        allowed = host in tx.settings.mcp_event_hosts
        if not allowed and "as_identity" in args and method == "events/subscribe":
            # Enable a controlled first handshake without guessing the vendor's callback.
            # No path, query, credential, DNS lookup or outbound request here.
            tx.sql(
                "UPDATE alert_routes SET requested_host=?,requested_at=? WHERE agent_id=?",
                host,
                now(),
                actor.id,
            )
    if not allowed:
        raise callbacks.CallbackError("invalid_address" if "as_identity" in args else "invalid_url")
    fingerprint = digest(json_text([actor.project, actor.id, owner, delivery["url"]]))
    key = "sub_" + digest(json_text([fingerprint, params["name"], args]))
    async with pending.lock(fingerprint):
        with store.tx() as tx:
            confirmed_actor, confirmed = principal(tx, raw, args)
            check(owner == confirmed and confirmed_actor.id == actor.id)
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
            confirmed_actor, confirmed = principal(tx, raw, args)
            check(
                confirmed == owner
                and confirmed_actor.id == actor.id
                and host in tx.settings.mcp_event_hosts
            )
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
    if sub["alert_provider"]:
        if event["type"] != alerts.EVENT:
            raise callbacks.CallbackError("inactive")
        data["as_identity"] = sub["alert_provider"]
    for field in ("task_id", "session_id"):
        if event.get(field):
            data[field] = event[field]
    body = json_text(
        {
            "eventId": delivery_id,
            "name": ALERT if sub["alert_provider"] else NAME,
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
