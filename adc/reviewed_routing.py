"""An opt-in Linear route that retains both independent delivery reviews.

Keep the legacy automatic target absent on disk. Older releases then leave
new events in the inbox instead of creating tasks without delivery gates.
"""

from .models import ReviewedRoute
from .security import digest, json_text, redact, require

FIELD = "reviewed_route"
NATIVE = {"session.created", "session.prompted"}


def target(config):
    if FIELD not in config:
        return config.get("route_agent")
    route = config[FIELD]
    return route.get("agent_id") if isinstance(route, dict) and "route_agent" not in config else None


def seal(conn):
    cfg = conn["config"]
    if FIELD not in cfg:
        return None
    return digest(
        json_text(
            [conn["id"], conn["identity"], cfg.get("team"), cfg[FIELD], cfg.get("writeback", False)]
        )
    )


def pin(tx, conn, kind, source):
    """A later prompt cannot silently move a reviewed session to another route."""
    if conn["provider"] != "linear" or kind not in NATIVE:
        return source
    mark = seal(conn)
    if kind == "session.prompted":
        earlier = tx.one(
            """SELECT json_extract(i.source_json,'$.review_pin') AS pin FROM incoming i
            JOIN connections c ON c.id=i.connection_id AND c.project_id=i.project_id
            WHERE i.project_id=? AND c.provider='linear' AND c.identity=? AND c.boundary=?
            AND i.kind IN ('session.created','session.prompted')
            AND json_extract(i.source_json,'$.session')=?
            AND json_extract(i.source_json,'$.review_pin') IS NOT NULL LIMIT 1""",
            conn["project_id"],
            conn["identity"],
            conn["boundary"],
            source.get("session"),
        )
        if earlier:
            mark = earlier["pin"]
    return {**source, "review_pin": mark} if mark else source


def validate(tx, conn):
    from .enterprise import private_grants, roster
    from .pilots import restricted

    cfg = conn["config"]
    project = conn["project_id"]
    route = ReviewedRoute.model_validate(cfg[FIELD])
    require(
        conn["provider"] == "linear"
        and conn["boundary"] == "organization"
        and not restricted(tx, project)
        and conn["status"] == "connected"
        and conn["identity"]
        and conn["identity"] == cfg.get("expected_identity")
        and cfg.get("team")
        and "route_agent" not in cfg
        and {"session.read", "session.progress"}.issubset(cfg.get("operations", []))
        and (cfg.get("writeback") or set(cfg["operations"]) == {"session.read", "session.progress"})
        and redact(route.criteria) == route.criteria,
        "Use one verified organization app, one team and a native session route without sensitive criteria.",
        403,
    )
    agents = roster(tx, project, private_grants(tx, project))
    executor = next(
        (
            r
            for r in agents
            if r["id"] == route.agent_id and r["adapter"] == "external" and "executor" in r["eligible"]
        ),
        None,
    )
    require(
        executor
        and executor["family"]
        and route.lead_id != route.agent_id
        and any(a["id"] == route.lead_id and "lead" in a["eligible"] for a in agents),
        "Verify separate organization executor and coordinator access.",
        403,
    )
    independent = {
        a["family"]
        for a in agents
        if "reviewer" in a["eligible"]
        and a["family"]
        and a["family"] != executor["family"]
        and a["id"] not in {route.agent_id, route.lead_id}
    }
    require(len(independent) >= 2, "Verify two independent organization review services.", 403)
    return route


def enforce(tx, actor, conn, record, agent_id, approval, writeback, delivery):
    src = record["source_json"]
    if conn["provider"] != "linear" or record["kind"] not in NATIVE:
        return approval, delivery
    if "review_pin" not in src and FIELD not in conn["config"]:
        return approval, delivery
    require(
        src.get("review_pin") and src["review_pin"] == seal(conn),
        "The source review route changed. Keep this request in reconciliation.",
        409,
    )
    route = validate(tx, conn)
    require(
        src.get("user") and src.get("user") != conn["identity"].split(":")[-1],
        "Verify the originating user on the native session.",
        403,
    )
    if record["kind"] == "session.created":
        require(src.get("confirmed_author"), "Verify the native author before routing.", 403)
    else:
        require(
            tx.one(
                """SELECT 1 FROM incoming WHERE project_id=? AND connection_id=?
            AND kind='session.created' AND task_id IS NOT NULL AND status='routed'
            AND json_extract(source_json,'$.review_pin')=?
            AND json_extract(source_json,'$.session')=? AND json_extract(source_json,'$.issue')=?
            AND json_extract(source_json,'$.user')=?""",
                conn["project_id"],
                conn["id"],
                src["review_pin"],
                src.get("session"),
                src.get("issue"),
                src["user"],
            ),
            "Verify the original reviewed request before continuing.",
            409,
        )
    require(
        agent_id == route.agent_id
        and src.get("team") == conn["config"]["team"]
        and src.get("issue")
        and src.get("session")
        and bool(writeback) == bool(conn["config"].get("writeback")),
        "Match the verified native source and executor.",
        403,
    )
    policy = dict(acceptance="large", criteria=route.criteria, lead_id=route.lead_id, composite=False)
    if actor.kind != "connection":
        require(
            approval == "founder" and delivery == policy,
            "Keep owner approval and the original delivery policy.",
            409,
        )
    return "founder", policy
