"""Optional OAuth public clients for remote MCP. No provider tokens pass through."""

import base64
import hashlib
import re
import secrets
from urllib.parse import parse_qs, urlencode, urlsplit

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse, RedirectResponse
from pydantic import BaseModel, Field

from ..accounts import current_user
from ..events import emit, revoke_mcp_events
from ..identity import AGENT_GRANTS, Actor, issue
from ..models import Identifier, Model, Name
from ..security import digest, now, require, token, uid

router = APIRouter()


class PublicClient(BaseModel):
    client_name: Name = "MCP client"
    redirect_uris: list[str] = Field(min_length=1, max_length=12)
    token_endpoint_auth_method: str = "none"


class Consent(Model):
    project_id: Identifier
    agent_id: Identifier
    allow: bool


def pkce(verifier):
    return base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")


def put_state(tx, purpose, payload, ttl=600):
    key = token("oauth")
    tx.add("oauth_states", hash=digest(key), purpose=purpose, payload=payload, expires_at=now() + ttl)
    return key


def read_state(tx, purpose, key, consume=False):
    record = tx.one(
        "SELECT payload FROM oauth_states WHERE hash=? AND purpose=? AND expires_at>?",
        digest(key),
        purpose,
        now(),
    )
    require(record, "Expired or invalid authorization. Start again.", 400)
    if consume:
        tx.sql("DELETE FROM oauth_states WHERE hash=?", digest(key))
    return record["payload"]


@router.get("/.well-known/oauth-protected-resource")
@router.get("/.well-known/oauth-protected-resource/mcp")
def metadata(request: Request):
    cfg = request.app.state.store.settings
    return {
        "resource": cfg.mcp_base + "/mcp",
        "authorization_servers": [cfg.mcp_base] if cfg.oauth_redirects else [],
        "scopes_supported": sorted(AGENT_GRANTS),
        "bearer_methods_supported": ["header"],
    }


@router.get("/.well-known/oauth-authorization-server")
def server_metadata(request: Request):
    cfg = request.app.state.store.settings
    require(cfg.oauth_redirects, "MCP OAuth is not configured", 404)
    origin = cfg.mcp_base
    return {
        "issuer": origin,
        "authorization_endpoint": origin + "/oauth/authorize",
        "registration_endpoint": origin + "/oauth/register",
        "token_endpoint": origin + "/oauth/token",
        "response_types_supported": ["code"],
        "grant_types_supported": ["authorization_code", "refresh_token"],
        "code_challenge_methods_supported": ["S256"],
        "scopes_supported": sorted(AGENT_GRANTS),
        "token_endpoint_auth_methods_supported": ["none"],
    }


def allowed(cfg, uri):
    if uri not in cfg.oauth_redirects or len(uri) > 2048:
        return False
    try:
        url = urlsplit(uri)
        port = url.port
    except ValueError:
        return False
    return (
        url.hostname
        and port != 0
        and not any(c.isspace() or ord(c) < 32 or c == chr(92) for c in uri)
        and not url.fragment
        and url.username is None
        and url.password is None
        and (
            url.scheme == "https"
            or url.scheme == "http"
            and url.hostname in ("localhost", "127.0.0.1", "::1")
        )
    )


@router.post("/oauth/register", status_code=201)
def register(body: PublicClient, request: Request):
    store = request.app.state.store
    require(
        body.token_endpoint_auth_method == "none"
        and all(allowed(store.settings, u) for u in body.redirect_uris),
        "This redirect URI is not approved",
        400,
    )
    request.app.state.limits.check(request.client.host, "registration")
    with store.tx() as tx:
        client = tx.add(
            "oauth_clients",
            id=uid("client"),
            name=body.client_name,
            redirects=body.redirect_uris,
            created_at=now(),
        )
    return {
        "client_id": client["id"],
        "client_id_issued_at": client["created_at"],
        **body.model_dump(),
        "grant_types": ["authorization_code", "refresh_token"],
        "response_types": ["code"],
    }


@router.get("/oauth/authorize")
def authorize(
    request: Request,
    client_id: str,
    redirect_uri: str,
    resource: str,
    state: str,
    response_type: str,
    code_challenge_method: str,
    code_challenge: str,
    scope: str = "read inbox",
):
    store = request.app.state.store
    scopes = sorted(set(scope.split()))
    require(
        response_type == "code"
        and len(request.query_params.multi_items()) == len(request.query_params)
        and state
        and len(state) <= 2048
        and code_challenge_method == "S256"
        and re.fullmatch("[a-zA-Z0-9_-]{43}", code_challenge)
        and resource == store.settings.mcp_base + "/mcp"
        and scopes
        and set(scopes) <= AGENT_GRANTS,
        "Invalid authorization parameters",
        400,
    )
    request.app.state.limits.check(request.client.host, "oauth-consent")
    with store.tx() as tx:
        client = tx.one("SELECT * FROM oauth_clients WHERE id=?", client_id)
        require(
            client and redirect_uri in client["redirects"] and allowed(store.settings, redirect_uri),
            "Unregistered client or callback",
            400,
        )
        pending = put_state(
            tx,
            "consent",
            {
                "client_id": client_id,
                "name": client["name"],
                "redirect_uri": redirect_uri,
                "state": state,
                "challenge": code_challenge,
                "scopes": scopes,
                "resource": resource,
            },
        )
    return RedirectResponse(store.settings.origin + "/?consent=" + pending, 303)


@router.get("/api/v1/consent/{pending}")
def consent_info(pending: str, request: Request, actor: Actor = Depends(current_user)):
    with request.app.state.store.tx(write=False) as tx:
        data = read_state(tx, "consent", pending)
        return {key: data[key] for key in ("name", "client_id", "redirect_uri", "scopes", "resource")}


@router.post("/api/v1/consent/{pending}")
def consent(pending: str, body: Consent, request: Request, actor: Actor = Depends(current_user)):
    with request.app.state.store.tx() as tx:
        data = read_state(tx, "consent", pending, True)
        require(
            tx.one(
                "SELECT 1 FROM members WHERE project_id=? AND user_id=? AND role='owner'",
                body.project_id,
                actor.id,
            ),
            "Project owner required",
            403,
        )
        result = {"state": data["state"]}
        if body.allow:
            agent = tx.get("agents", body.project_id, body.agent_id)
            require(
                agent["enabled"] and set(data["scopes"]) <= set(agent["permissions"]),
                "The selected agent lacks the requested permissions",
                403,
            )
            data.update(project=body.project_id, subject=body.agent_id, family=uid("family"))
            result["code"] = put_state(tx, "code", data, 90)
            emit(
                tx,
                body.project_id,
                actor.id,
                "mcp.authorized",
                client_id=data["client_id"],
                agent_id=body.agent_id,
                scopes=data["scopes"],
            )
        else:
            result["error"] = "access_denied"
        uri = data["redirect_uri"]
        return {"redirect": uri + ("&" if "?" in uri else "?") + urlencode(result)}


def exchange(store, params):
    client = params.get("client_id")
    resource = store.settings.mcp_base + "/mcp"
    require(client and params.get("resource") == resource, "invalid_target", 400)
    with store.tx() as tx:
        if params.get("grant_type") == "authorization_code":
            data = read_state(tx, "code", params.get("code", ""), True)
            verifier = params.get("code_verifier", "")
            require(
                data["client_id"] == client
                and data["resource"] == resource
                and data["redirect_uri"] == params.get("redirect_uri")
                and allowed(store.settings, data["redirect_uri"])
                and re.fullmatch("[a-zA-Z0-9._~-]{43,128}", verifier)
                and secrets.compare_digest(data["challenge"], pkce(verifier)),
                "invalid_grant",
                400,
            )
            pid, subject, scopes, family = (
                data["project"],
                data["subject"],
                data["scopes"],
                data["family"],
            )
        elif params.get("grant_type") == "refresh_token":
            entry = tx.one(
                "SELECT * FROM credentials WHERE hash=? AND kind='refresh' AND client_id=? "
                "AND expires_at>?",
                digest(params.get("refresh_token", "")),
                client,
                now(),
            )
            registered = tx.one("SELECT redirects FROM oauth_clients WHERE id=?", client)
            require(
                entry
                and entry["resource"] == resource
                and registered
                and all(allowed(store.settings, uri) for uri in registered["redirects"]),
                "invalid_grant",
                400,
            )
            pid, subject, scopes, family = (
                entry["project_id"],
                entry["subject"],
                entry["scopes"],
                entry["family"],
            )
            tx.sql(
                "UPDATE credentials SET revoked_at=? WHERE family=? AND revoked_at IS NULL",
                now(),
                family,
            )
            if entry["revoked_at"]:
                revoke_mcp_events(tx, family)
                emit(tx, pid, "system", "mcp.refresh_reused", client_id=client)
                return {"error": "invalid_grant"}
        else:
            raise HTTPException(400, "unsupported_grant_type")
        agent = tx.get("agents", pid, subject)
        require(agent["enabled"] and set(scopes) <= set(agent["permissions"]), "invalid_grant", 400)
        access = issue(tx, "mcp", subject, pid, scopes, "MCP access", 3600, family)
        refresh = issue(tx, "refresh", subject, pid, scopes, "MCP refresh", 30 * 86400, family)
        tx.sql(
            "UPDATE credentials SET client_id=?,resource=? WHERE family=? AND revoked_at IS NULL",
            client,
            resource,
            family,
        )
        return {
            "access_token": access["token"],
            "refresh_token": refresh["token"],
            "token_type": "Bearer",
            "scope": " ".join(scopes),
            "expires_in": 3600,
        }


@router.post("/oauth/token")
async def token_endpoint(request: Request):
    require(
        request.headers.get("content-type", "").startswith("application/x-www-form-urlencoded"),
        "Form body required",
        415,
    )
    try:
        raw = parse_qs((await request.body()).decode(), max_num_fields=24, keep_blank_values=True)
        require(all(len(v) == 1 for v in raw.values()), "invalid_request", 400)
        result = exchange(request.app.state.store, {k: v[0] for k, v in raw.items()})
    except (HTTPException, ValueError):
        result = {"error": "invalid_grant"}
    return JSONResponse(result, 400 if "error" in result else 200, headers={"Cache-Control": "no-store"})
