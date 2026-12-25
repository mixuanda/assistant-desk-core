"""Bootstrap, session management, membership and scoped credentials."""

import secrets
import threading
from collections import defaultdict, deque

from fastapi import APIRouter, Depends, Query, Request, Response

from .db import Tx
from .events import emit, revoke_mcp_events
from .identity import COOKIE, Actor, authenticated, issue, manager, member
from .models import Credential, Login, Maintenance, Member, Password, Policy, Project, Setup
from .security import digest, now, password_hash, password_ok, require, uid

router = APIRouter(prefix="/api/v1")
SESSION_TTL = 12 * 3600


class LoginLimits:
    def __init__(self):
        self.buckets = defaultdict(deque)
        self.lock = threading.Lock()

    def check(self, remote, name):
        with self.lock:
            for key, limit in [(remote, 60), (digest(name.casefold()), 12)]:
                bucket = self.buckets[key]
                while bucket and bucket[0] <= now() - 60:
                    bucket.popleft()
                require(len(bucket) < limit, "Too many attempts. Try again in one minute.", 429)
                bucket.append(now())
            if len(self.buckets) > 5000:
                self.buckets = defaultdict(
                    deque, {k: v for k, v in self.buckets.items() if v and v[-1] > now() - 60}
                )


def empty_project(tx: Tx, name):
    return tx.add(
        "projects",
        id=uid("prj"),
        name=name,
        created_at=now(),
        policy=Policy().model_dump(),
        automation=False,
    )


def new_project(tx: Tx, user_id, name, *, prepared=None):
    if prepared:
        project = tx.one("SELECT * FROM projects WHERE id=?", prepared)
        require(
            project
            and not tx.one("SELECT 1 FROM members WHERE project_id=?", prepared)
            and not project["automation"]
            and project["policy"] == Policy().model_dump(),
            "Review the prepared project on the host before setup.",
        )
        tx.edit("projects", prepared, name=name)
        project["name"] = name
        tx.sql("DELETE FROM meta WHERE key='setup_project'")
    else:
        project = empty_project(tx, name)
    tx.add("members", project_id=project["id"], user_id=user_id, role="owner")
    emit(tx, project["id"], user_id, "project.created", name=name)
    return project


def bootstrap(store, body, *, pilots_only=False):
    with store.tx() as tx:
        require(not tx.one("SELECT 1 FROM users"), "Instance already initialized")
        require(
            secrets.compare_digest(body.code.encode(), store.setup_code().encode()),
            "Invalid setup code",
            403,
        )
        user = tx.add(
            "users",
            id=uid("usr"),
            name=body.name,
            password_hash=password_hash(body.password),
            admin=True,
            created_at=now(),
        )
        if pilots_only:
            require(not tx.one("SELECT 1 FROM projects"), "Use a fresh installation for a pilot sandbox")
        project = new_project(tx, user["id"], body.project, prepared=tx.meta("setup_project"))
        if pilots_only:
            from .enterprise import initialize_sandbox

            initialize_sandbox(tx, project["id"])
    store.setup_file.unlink(missing_ok=True)
    return user["id"], project["id"]


def sign_in(request, response, user_id):
    store = request.app.state.store
    with store.tx() as tx:
        issued = issue(tx, "session", user_id, None, [], "Dashboard", SESSION_TTL)
        for r in tx.all("SELECT project_id FROM members WHERE user_id=?", user_id):
            emit(tx, r["project_id"], user_id, "session.login")
    response.set_cookie(
        COOKIE,
        issued["token"],
        secure=store.settings.origin.startswith("https:"),
        httponly=True,
        samesite="lax",
        max_age=SESSION_TTL,
    )
    return {"user_id": user_id}


@router.get("/setup")
def status(request: Request):
    store = request.app.state.store
    with store.tx(write=False) as tx:
        initialized = bool(tx.one("SELECT 1 FROM users LIMIT 1"))
        result = {"initialized": initialized}
        if not initialized and (pid := tx.meta("setup_project")):
            result["prepared"] = tx.one(
                "SELECT (SELECT count(*) FROM workers WHERE project_id=?) AS workers, "
                "(SELECT count(*) FROM agents WHERE project_id=?) AS agents",
                pid,
                pid,
            )
        return result


@router.post("/setup", status_code=201)
def setup(body: Setup, request: Request, response: Response):
    request.app.state.limits.check(request.client.host, body.name)
    user_id, project_id = bootstrap(request.app.state.store, body)
    return {**sign_in(request, response, user_id), "project_id": project_id}


@router.post("/login")
def login(body: Login, request: Request, response: Response):
    request.app.state.limits.check(request.client.host, body.name)
    with request.app.state.store.tx(write=False) as tx:
        user = tx.one("SELECT * FROM users WHERE name=?", body.name)
    encoded = user["password_hash"] if user else "00" * 16 + "."
    require(password_ok(body.password, encoded) and user, "Incorrect username or password", 401)
    return sign_in(request, response, user["id"])


def current_user(request: Request):
    user = authenticated(request)
    user.human()
    require(not user.project, "Use an interactive login", 403)
    return user


@router.post("/logout")
def logout(request: Request, response: Response, user: Actor = Depends(current_user)):
    with request.app.state.store.tx() as tx:
        from .intake_receipts import invalidate

        tx.edit("credentials", user.credential, revoked_at=now())
        invalidate(tx, member=user.id, login=user.credential)
    response.delete_cookie(COOKIE)
    return {"ok": True}


@router.post("/password")
def change_password(body: Password, request: Request, user: Actor = Depends(current_user)):
    with request.app.state.store.tx() as tx:
        row = tx.one("SELECT password_hash FROM users WHERE id=?", user.id)
        require(password_ok(body.current, row["password_hash"]), "Invalid current password", 403)
        tx.edit("users", user.id, password_hash=password_hash(body.password))
        tx.sql(
            "UPDATE credentials SET revoked_at=? WHERE subject=? AND id<>?",
            now(),
            user.id,
            user.credential,
        )
    return {"ok": True}


@router.get("/me")
def me(request: Request, user: Actor = Depends(current_user)):
    with request.app.state.store.tx(write=False) as tx:
        settings = request.app.state.store.settings
        projects = tx.all(
            """SELECT p.*,m.role,EXISTS(SELECT 1 FROM meta
                       WHERE key='enterprise.pilots_only.'||p.id AND value='true') AS pilots_only
               FROM projects p JOIN members m ON p.id=m.project_id
               WHERE m.user_id=? ORDER BY p.created_at,p.name""",
            user.id,
        )
        for project in projects:
            project["pilots_only"] = bool(project["pilots_only"])
            if (
                project["pilots_only"]
                and project["role"] == "owner"
                and project["id"] == settings.organization_project
            ):
                project["organization_contacts"] = settings.organization_contacts
        return {
            **tx.one("SELECT id,name,admin FROM users WHERE id=?", user.id),
            "projects": projects,
            "origin": settings.origin,
            "mcp_origin": settings.mcp_base,
            "personal_clients": settings.personal_clients,
            "private_mcp": settings.private_mcp,
            "worker_origin": settings.worker_base,
            "local_worker": settings.local_worker,
            "maintenance": tx.meta("maintenance", Maintenance().model_dump()) if user.admin else None,
        }


@router.post("/projects", status_code=201)
def add_project(body: Project, request: Request, user: Actor = Depends(current_user)):
    require(user.admin, "Installation administrator required", 403)
    with request.app.state.store.tx() as tx:
        return new_project(tx, user.id, body.name)


@router.put("/projects/{project_id}/policy")
def update_policy(body: Policy, request: Request, user: Actor = Depends(manager)):
    require(user.interactive, "Use an interactive owner login to modify policy", 403)
    with request.app.state.store.tx() as tx:
        from .pilots import check_policy

        check_policy(tx, user.project, body)
        if not body.automation or body.approve_all:
            from .intake_receipts import invalidate

            invalidate(tx, user.project)
        tx.edit("projects", user.project, policy=body.model_dump(), automation=body.automation)
        emit(tx, user.project, user.id, "policy.updated", settings=body.model_dump())
    return body


@router.get("/projects/{project_id}/members")
def members(request: Request, actor: Actor = Depends(manager)):
    with request.app.state.store.tx(write=False) as tx:
        return tx.all(
            "SELECT u.id,u.name,m.role FROM members m JOIN users u ON m.user_id=u.id "
            "WHERE m.project_id=? ORDER BY u.name",
            actor.project,
        )


@router.put("/projects/{project_id}/members")
def set_member(body: Member, request: Request, actor: Actor = Depends(manager)):
    require(actor.interactive, "Use an interactive owner login to change membership", 403)
    with request.app.state.store.tx() as tx:
        user = tx.one("SELECT id FROM users WHERE name=?", body.name)
        if not user:
            require(body.password, "New users require an initial password", 422)
            user = tx.add(
                "users",
                id=uid("usr"),
                name=body.name,
                password_hash=password_hash(body.password),
                created_at=now(),
            )
        else:
            require(body.password is None, "Existing user. Leave the initial password empty.")
        require(actor.id != user["id"], "Another owner must change your own role")
        if body.role != "owner":
            from .intake_receipts import invalidate

            invalidate(tx, actor.project, member=user["id"])
        tx.sql("INSERT OR REPLACE INTO members VALUES(?,?,?)", actor.project, user["id"], body.role)
        emit(tx, actor.project, actor.id, "member.updated", user=user["id"], role=body.role)
        return {"id": user["id"], "role": body.role}


@router.delete("/projects/{project_id}/members/{user_id}")
def remove_member(user_id: str, request: Request, actor: Actor = Depends(manager)):
    require(actor.interactive, "Use an interactive owner login to change membership", 403)
    require(actor.id != user_id, "Another owner must remove your membership")
    with request.app.state.store.tx() as tx:
        from .intake_receipts import invalidate

        invalidate(tx, actor.project, member=user_id)
        require(
            tx.sql(
                "DELETE FROM members WHERE project_id=? AND user_id=?", actor.project, user_id
            ).rowcount,
            "Member not found",
            404,
        )
        tx.sql(
            "UPDATE credentials SET revoked_at=? WHERE project_id=? AND subject=?",
            now(),
            actor.project,
            user_id,
        )
        emit(tx, actor.project, actor.id, "member.removed", user=user_id)
    return {"ok": True}


@router.get("/projects/{project_id}/credentials")
def credentials(
    request: Request,
    actor: Actor = Depends(manager),
    before: int = 0,
    limit: int = Query(200, ge=1, le=200),
):
    with request.app.state.store.tx(write=False) as tx:
        return tx.all(
            "SELECT rowid AS cursor,id,label,kind,subject,alternate_subject,scopes,created_at,expires_at,revoked_at,"
            "CASE WHEN alternate_last_used>coalesce(last_used,0) THEN alternate_last_used ELSE last_used END AS last_used "
            "FROM credentials WHERE project_id=? AND (?=0 OR rowid<?) "
            "ORDER BY rowid DESC LIMIT ?",
            actor.project,
            before,
            before,
            limit,
        )


@router.post("/projects/{project_id}/credentials", status_code=201)
def create_credential(body: Credential, request: Request, actor: Actor = Depends(member)):
    actor.human()
    with request.app.state.store.tx() as tx:
        require(
            tx.one("SELECT kind FROM credentials WHERE id=?", actor.credential)["kind"] == "session",
            "Use an interactive login to issue credentials",
            403,
        )
        grants = actor.grants - {"founder"}
        kind, subject = "user", actor.id
        if body.agent_id:
            actor.need("manage")
            agent = tx.get("agents", actor.project, body.agent_id)
            require(agent["enabled"], "Agent disabled")
            grants = agent["permissions"]
            kind, subject = "agent", agent["id"]
        require(
            body.permissions and set(body.permissions).issubset(grants), "Invalid permission set", 403
        )
        result = issue(tx, kind, subject, actor.project, body.permissions, body.label, body.days * 86400)
        emit(
            tx,
            actor.project,
            actor.id,
            "credential.issued",
            credential=result["id"],
            subject=subject,
            scopes=result["scopes"],
            expires_at=result["expires_at"],
        )
        return result


@router.delete("/projects/{project_id}/credentials/{credential_id}")
def revoke(credential_id: str, request: Request, actor: Actor = Depends(manager)):
    with request.app.state.store.tx() as tx:
        cred = tx.get("credentials", actor.project, credential_id)
        if cred["family"]:
            tx.sql("UPDATE credentials SET revoked_at=? WHERE family=?", now(), cred["family"])
        else:
            tx.edit("credentials", credential_id, revoked_at=now())
        revoke_mcp_events(tx, cred["family"] or credential_id)
        emit(tx, actor.project, actor.id, "credential.revoked", credential=credential_id)
    return {"ok": True}
