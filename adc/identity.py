"""Identity checks shared by HTTP, MCP, and node polling."""

from dataclasses import dataclass, field

from fastapi import Request

from .db import Tx
from .gemini import policy as gemini
from .mcp_policy import grant_allowed
from .security import digest, now, require, token, uid

ROLES = {
    "owner": {"read", "dispatch", "approve", "manage", "founder", "monitor"},
    "operator": {"read", "dispatch", "monitor"},
    "reviewer": {"read", "approve", "monitor"},
    "viewer": {"read", "monitor"},
}
AGENT_GRANTS = {"read", "execute", "dispatch", "approve", "inbox", "tools"}
NODE_GRANTS = {"execute", "heartbeat"}
COOKIE = "adc_session"


@dataclass(frozen=True)
class Actor:
    id: str
    kind: str
    project: str = ""
    grants: frozenset[str] = field(default_factory=frozenset)
    admin: bool = False
    credential: str = ""
    role: str = ""
    interactive: bool = False
    # Ordered pairs of (provider, immutable agent ID) approved on this exact grant.
    mcp_identities: tuple[tuple[str, str], ...] = ()
    gateway_executor: str = ""

    def need(self, *grants):
        require(set(grants).issubset(self.grants), "Permission denied", 403)

    def human(self):
        require(self.kind == "user", "A human account is required", 403)

    def can_read_task(self, task):
        return self.project == task["project_id"] and (
            self.kind == "user"
            or self.id in {task["agent_id"], task["requester"]}
            or (
                self.kind == "connection"
                and (task.get("source_json") or {}).get("connection_id") == self.id
            )
        )


def issue(tx: Tx, kind, subject, project, scopes, label, ttl, family=None):
    value = token(kind)
    item = tx.add(
        "credentials",
        id=uid("cred"),
        hash=digest(value),
        kind=kind,
        subject=subject,
        project_id=project,
        scopes=sorted(scopes),
        label=label,
        expires_at=now() + ttl,
        created_at=now(),
        family=family,
    )
    item.pop("hash")
    return {**item, "token": value}


def grant(
    tx: Tx,
    raw: str,
    project: str = "",
    *,
    allow_cookie=False,
    mcp=False,
    touch=True,
    oauth_only=False,
    gateway=None,
):
    record = tx.one(
        "SELECT * FROM credentials WHERE hash=? AND revoked_at IS NULL AND expires_at>?",
        digest(raw),
        now(),
    )
    require(record, "Missing, revoked or expired credential", 401)
    kind, ident, cid = record["kind"], record["subject"], record["id"]
    if gateway is not None:
        require(kind == "agent" and gateway, "Dedicated gateway credential required", 401)
    require(not oauth_only or kind == "mcp", "An MCP OAuth credential is required", 401)
    if kind == "mcp" and mcp:
        require(record["resource"] == tx.mcp_resource, "MCP resource changed", 401)
        kind = "agent"
    require(kind in {"agent", "user", "worker", "session"}, "Invalid credential type", 401)
    require(allow_cookie or kind != "session", "Session must use a cookie", 401)
    if (
        touch
        and not record["alternate_subject"]
        and (not record["last_used"] or record["last_used"] < now() - 30)
    ):
        tx.edit("credentials", cid, last_used=now())
    if record["project_id"]:
        require(
            not project or project == record["project_id"], "Credential belongs to another project", 403
        )
        project = record["project_id"]
    if kind in {"session", "user"}:
        user = tx.one("SELECT * FROM users WHERE id=?", ident)
        require(user, "User no longer exists", 401)
        role = ""
        if project:
            membership = tx.one(
                "SELECT role FROM members WHERE project_id=? AND user_id=?", project, ident
            )
            require(membership, "No project membership", 403)
            role = membership["role"]
        rights = ROLES.get(role, set())
        if kind == "user":
            rights = rights.intersection(record["scopes"])
        return Actor(
            ident,
            "user",
            project,
            frozenset(rights),
            bool(user["admin"] and kind == "session"),
            cid,
            role,
            kind == "session",
        )
    subject = tx.get("agents" if kind == "agent" else "workers", project, ident)
    executor = ""
    if gateway is not None or (kind == "agent" and gemini.lookup(tx, subject)):
        pin = gemini.active(tx, subject)
        require(
            pin
            and cid == pin["credential_id"]
            and gateway == gemini.binding(project, ident, pin["executor_id"]),
            "Gemini binding unavailable",
            401,
        )
        executor = pin["executor_id"]
    choices = ()
    if record["kind"] == "mcp":
        client = tx.one("SELECT redirects FROM oauth_clients WHERE id=?", record["client_id"])
        alternate = (
            tx.get("agents", project, record["alternate_subject"])
            if record["alternate_subject"]
            else None
        )
        require(
            client
            and grant_allowed(tx.settings, client["redirects"], subject, record["scopes"], alternate),
            "MCP client access changed",
            401,
        )
        if tx.settings.personal_clients:
            choices = ((subject["provider"], ident),)
        if alternate:
            # There is no implicit actor for discovery, resources or event subscriptions.
            choices += ((alternate["provider"], alternate["id"]),)
            return Actor(
                "",
                "choice",
                project,
                frozenset(record["scopes"]),
                credential=cid,
                mcp_identities=choices,
            )
    require(subject["enabled"], "Identity disabled", 403)
    scopes = set(record["scopes"])
    if kind == "agent":
        scopes.intersection_update(subject["permissions"])
        if touch and (not subject["last_seen"] or subject["last_seen"] < now() - 30):
            tx.edit("agents", ident, last_seen=now())
    return Actor(
        ident,
        kind,
        project,
        frozenset(scopes),
        credential=cid,
        mcp_identities=choices,
        gateway_executor=executor,
    )


def selected_actor(tx: Tx, connection: Actor, provider: str) -> Actor:
    """Resolve a single tool call. Never store the selection on a token or a session."""
    ident = dict(connection.mcp_identities).get(provider)
    require(ident, "This identity was not approved for this connection", 403)
    if connection.kind != "choice":
        return connection
    used = "last_used" if ident == connection.mcp_identities[0][1] else "alternate_last_used"
    at = now()
    tx.sql(
        f"UPDATE credentials SET {used}=? WHERE id=? AND ({used} IS NULL OR {used}<?)",
        at,
        connection.credential,
        at - 30,
    )
    tx.sql(
        "UPDATE agents SET last_seen=? WHERE id=? AND (last_seen IS NULL OR last_seen<?)",
        at,
        ident,
        at - 30,
    )
    return Actor(
        ident,
        "agent",
        connection.project,
        connection.grants,
        credential=connection.credential,
        mcp_identities=connection.mcp_identities,
    )


def authenticated(request: Request, project="") -> Actor:
    auth = request.headers.get("authorization", "")
    via_cookie = not auth
    raw = request.cookies.get(COOKIE) if via_cookie else auth.removeprefix("Bearer ")
    require(raw and (via_cookie or auth.startswith("Bearer ")), "Authentication required", 401)
    with request.app.state.store.tx() as tx:
        actor = grant(tx, raw, project, allow_cookie=via_cookie)
        require(not via_cookie or actor.kind == "user", "Invalid session", 401)
        cfg = request.app.state.store.settings
        if cfg.worker_base != cfg.origin:
            # External agents share claim and report paths with paired workers.
            # Keep each type of credential on its own side of a split deployment.
            require(
                (actor.kind == "worker") == (request.state.network_role == "worker"),
                "Credential is not valid on this origin",
                403,
            )
        return actor


def member(request: Request, project_id: str):
    return authenticated(request, project_id)


def manager(request: Request, project_id: str):
    actor = member(request, project_id)
    actor.human()
    actor.need("manage")
    return actor


def reader(request: Request, project_id: str):
    actor = member(request, project_id)
    actor.human()
    actor.need("read")
    return actor
