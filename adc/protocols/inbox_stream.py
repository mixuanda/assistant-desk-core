"""MCP resources and scoped notifications for connected HTTP clients.

Subscriptions are ephemeral. The durable inbox and explicit receipts survive reconnects.
Session IDs are never bearer credentials. Only the original grant can access a stream.
"""

import asyncio
import secrets
from dataclasses import dataclass, field
from time import monotonic

from fastapi import HTTPException
from fastapi.responses import StreamingResponse

from ..events import emit, feed
from ..identity import Actor, grant
from ..security import json_text, require

URI = "adc://inbox/pending"
MIME = "application/json"
RESOURCE = {
    "uri": URI,
    "name": "Pending ADC events",
    "mimeType": MIME,
    "description": "Only events for this identity. Use list_inbox to page and ack_event to acknowledge.",
}
UPDATE = json_text(
    {"jsonrpc": "2.0", "method": "notifications/resources/updated", "params": {"uri": URI}}
)
IDLE_SECONDS = 1800


def can_subscribe(actor):
    return actor.kind == "agent" and "inbox" in actor.grants


def revision(tx, actor):
    # Agent IDs are unique across projects. Both queries are indexed.
    row = tx.one(
        "SELECT (SELECT max(seq) FROM event_targets WHERE project_id=? AND recipient=?) AS event, "
        "(SELECT max(rowid) FROM receipts WHERE recipient=?) AS receipt",
        actor.project,
        actor.id,
        actor.id,
    )
    return row["event"], row["receipt"]


def resource(tx, actor):
    actor.need("inbox")
    events = feed(tx, actor, limit=51, pending=True)
    page = {
        "pending": [
            {k: e[k] for k in ("id", "type", "seq", "at", "task_id", "session_id")} for e in events[:50]
        ],
        "has_more": len(events) > 50,
    }
    return {"contents": [{"uri": URI, "mimeType": MIME, "text": json_text(page)}]}


@dataclass
class Session:
    credential: str
    version: str
    expires: float = field(default_factory=lambda: monotonic() + IDLE_SECONDS)
    cursor: tuple | None = None
    connected: bool = False
    changed: asyncio.Event = field(default_factory=asyncio.Event)

    def subscribe(self, tx, actor: Actor, on):
        actor.need("inbox")
        if on == (self.cursor is not None):
            return
        self.cursor = revision(tx, actor) if on else None
        self.changed.set()
        emit(tx, actor.project, actor.id, "mcp.inbox_subscribed" if on else "mcp.inbox_unsubscribed")


class Streams:
    """The single ASGI event loop owns these records. No token or message body is cached."""

    def __init__(self):
        self.sessions: dict[str, Session] = {}

    def remove(self, key):
        if session := self.sessions.pop(key, None):
            session.changed.set()

    def start(self, actor, version):
        for key, session in list(self.sessions.items()):
            if session.expires <= monotonic():
                self.remove(key)
        # Degrade to read-only resources and normal tools if there are no stream slots.
        if (
            len(self.sessions) >= 256
            or sum(s.credential == actor.credential for s in self.sessions.values()) >= 8
        ):
            return None
        key = secrets.token_urlsafe(32)
        self.sessions[key] = Session(actor.credential, version)
        return key

    def find(self, key, actor, version):
        session = self.sessions.get(key)
        require(
            session
            and session.credential == actor.credential
            and session.expires > monotonic()
            and can_subscribe(actor),
            "Unknown or expired MCP session. Initialize again.",
            404,
        )
        require(not version or version == session.version, "Session protocol version mismatch", 400)
        session.expires = monotonic() + IDLE_SECONDS
        return session

    def stream(self, store, key, session, raw):
        require(not session.connected, "This session already has a notification stream")
        session.connected = True

        async def messages():
            try:
                yield ": connected\n\n"
                keepalive = monotonic() + 12
                while self.sessions.get(key) is session and session.expires > monotonic():
                    try:
                        with store.tx(write=False) as tx:
                            actor = grant(tx, raw, mcp=True, touch=False)
                            actor.need("inbox")
                            current = revision(tx, actor) if session.cursor is not None else None
                    except HTTPException:
                        self.remove(key)
                        break
                    # A notification is a hint. Clients always read the ledger for the actual data.
                    if current is not None and current != session.cursor:
                        session.cursor = current
                        yield "event: message\ndata: " + UPDATE + "\n\n"
                    if monotonic() >= keepalive:
                        yield ": keep-alive\n\n"
                        keepalive = monotonic() + 12
                    try:
                        await asyncio.wait_for(session.changed.wait(), 1 if current is not None else 12)
                        session.changed.clear()
                    except TimeoutError:
                        pass
            finally:
                session.connected = False

        return StreamingResponse(
            messages(), media_type="text/event-stream", headers={"X-Accel-Buffering": "no"}
        )
