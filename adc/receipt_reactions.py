"""Optional low-noise receipt. Never derive an actor from a human's Slack session."""

from .adapters.base import AdapterError
from .events import emit
from .security import digest, now, require

OP = "receipt.reaction"
EVENT = "integration.context_received"


def eligible(tx, conn, row):
    cfg = conn["config"]
    agent = cfg.get("receipt_agent")
    src = row["source_json"]
    if not (
        agent
        and OP in cfg.get("operations", [])
        and conn["provider"] == "slack"
        and conn["boundary"] == "organization"
        and conn["identity"] == cfg.get("expected_identity")
        and conn["status"] == "connected"
        and conn["id"] == row["connection_id"]
        and conn["project_id"] == row["project_id"]
        and row["kind"] == "message"
        and row["decision"] == "context"
        and row["status"] == "context"
        and not row["task_id"]
        and not row["reply_action"]
        and cfg.get("channel")
        and src["channel"] == cfg["channel"]
        and src.get("text_digest")
        and src["team"] == conn["identity"].split(":", 1)[0]
        and src["user"] != conn["identity"].split(":", 1)[1]
        and cfg.get("route_agent") != agent
    ):
        return None
    grant = tx.one(
        "SELECT g.id,g.operations,a.permissions FROM tool_grants g JOIN agents a ON a.id=g.agent_id "
        "WHERE g.connection_id=? AND g.project_id=? AND g.agent_id=? AND g.revoked_at IS NULL "
        "AND a.enabled=1 AND a.project_id=g.project_id AND a.boundary='organization'",
        conn["id"],
        conn["project_id"],
        agent,
    )
    if (
        not grant
        or OP not in grant["operations"]
        or not {"inbox", "tools"}.issubset(grant["permissions"])
    ):
        return None
    return grant["id"]


def notice(tx, conn, row):
    grant = eligible(tx, conn, row)
    if grant:
        # No webhook delivery, no message text. The named non-owner must fetch and
        # acknowledge this specific inbox event before requesting the reaction.
        emit(
            tx,
            row["project_id"],
            conn["id"],
            EVENT,
            ledger_only=True,
            recipients=[conn["config"]["receipt_agent"]],
            incoming=row["id"],
            grant=grant,
            channel=row["source_json"]["channel"],
            ts=row["source_json"]["message_ts"],
        )


def resolve(tx, conn, sender, grant, event):
    if not (grant and sender == conn["config"].get("receipt_agent") and isinstance(event, str)):
        return None
    entry = tx.one(
        "SELECT e.data,e.at FROM events e JOIN receipts r ON r.event_id=e.id AND r.recipient=? "
        "WHERE e.id=? AND e.project_id=? AND e.type=? AND e.source=? "
        "AND json_extract(e.recipients,'$[0]')=?",
        sender,
        event,
        conn["project_id"],
        EVENT,
        conn["id"],
        sender,
    )
    if not entry or not 0 <= now() - entry["at"] <= 3600 or entry["data"].get("grant") != grant:
        return None
    item = tx.get("incoming", conn["project_id"], entry["data"]["incoming"])
    if eligible(tx, conn, item) != grant:
        return None
    src = item["source_json"]
    return dict(
        event=event,
        channel=src["channel"],
        ts=src["message_ts"],
        thread_ts=src["thread_ts"],
        source_user=src["user"],
        text_digest=src["text_digest"],
    )


def request(tx, actor, conn, grant, params):
    require(
        actor.kind == "agent"
        and actor.project == conn["project_id"]
        and grant
        and isinstance(params, dict)
        and set(params) == {"event"},
        "Request a reaction for your own acknowledged context event only",
        403,
    )
    resolved = resolve(tx, conn, actor.id, grant, params["event"])
    require(resolved, "This agent has no acknowledged context on this connection", 403)
    require(
        not tx.one(
            "SELECT 1 FROM actions a JOIN connections c ON a.connection_id=c.id "
            "WHERE a.project_id=? AND c.provider='slack' AND c.identity=? AND a.operation=? "
            "AND json_extract(a.params,'$.channel')=? AND json_extract(a.params,'$.ts')=?",
            actor.project,
            conn["identity"],
            OP,
            resolved["channel"],
            resolved["ts"],
        ),
        "Reconcile the original reaction. A second send is unavailable.",
    )
    return resolved


def valid(tx, conn, action):
    if action["operation"] != OP:
        return True
    current = resolve(tx, conn, action["requester"], action["grant_id"], action["params"].get("event"))
    return current is not None and current == action["params"]


def before_mutation(store, client, action):
    with store.tx(write=False) as tx:
        live = tx.get("actions", action["project_id"], action["id"])
        conn = tx.get("connections", action["project_id"], action["connection_id"])
        if (
            live["status"] != "sending"
            or live["params"] != action["params"]
            or conn["identity"] != client.record["identity"]
            or conn["encrypted"] != client.record["encrypted"]
            or conn["config"] != client.record["config"]
            or tx.meta("fenced")
            or not valid(tx, conn, live)
        ):
            raise AdapterError("The original Slack permission or receipt changed. Nothing sent.")


async def reacted(client, params):
    who = client.record["identity"].split(":", 1)[1]
    target = dict(channel=params["channel"], timestamp=params["ts"], full="true")
    result = await client.call("reactions.get", target)
    msg = result.get("message") or {}
    if (
        result.get("type") != "message"
        or result.get("channel") != params["channel"]
        or msg.get("user") != params["source_user"]
        or msg.get("ts") != params["ts"]
        or msg.get("thread_ts", msg.get("ts")) != params["thread_ts"]
        or not isinstance(msg.get("text"), str)
        or digest(msg["text"]) != params["text_digest"]
        or msg.get("edited")
        or msg.get("subtype")
        or msg.get("bot_id")
    ):
        raise AdapterError("Slack source no longer matches the received message.")
    for reaction in msg.get("reactions", []):
        if reaction.get("name") == "eyes":
            users = reaction.get("users") or []
            if who in users:
                return True
            if reaction.get("count") != len(users):
                raise AdapterError("Slack returned an incomplete reactor list. Reconcile first.")
    return False


async def perform(client, params):
    if await client.probe() != client.record["identity"]:
        raise AdapterError("Slack bot changed. No reaction sent.")
    if await reacted(client, params):
        raise AdapterError("This bot already reacted. Reconcile the prior reaction.", uncertain=True)
    if not getattr(client, "reaction_guard", None):
        raise AdapterError("Missing signed receipt binding.")
    client.reaction_guard()
    try:
        await client.call(
            "reactions.add", dict(channel=params["channel"], timestamp=params["ts"], name="eyes"), True
        )
        if not await reacted(client, params):
            raise AdapterError("Reaction not visible.")
    except AdapterError as exc:
        raise AdapterError(
            "Reaction outcome unknown. Check the original Slack message.", uncertain=True
        ) from exc
    return dict(
        channel=params["channel"],
        ts=params["ts"],
        thread_ts=params["thread_ts"],
        author=client.record["identity"],
        name="eyes",
        verified=True,
    )
