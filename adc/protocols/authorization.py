"""Optional OAuth public clients for remote MCP. No provider tokens pass through."""

import base64
import hashlib
import re
import secrets
from urllib.parse import parse_qs, urlencode

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse, RedirectResponse
from pydantic import BaseModel, Field

from .. import organization
from ..accounts import current_user
from ..events import emit, revoke_mcp_events
from ..identity import AGENT_GRANTS, Actor, issue
from ..mcp_policy import (
    CONTACT_SCOPE,
    PERSONAL_SCOPES,
    eligible,
    grant_allowed,
    providers_for,
    registration_allowed,
    required_provider,
)
from ..models import Identifier, Model, Name
from ..security import digest, now, require, token, uid

router = APIRouter()


class PublicClient(BaseModel):
    client_name: Name = "MCP client"
    redirect_uris: list[str] = Field(min_length=1, max_length=12)
    token_endpoint_auth_method: str = "none"


class Consent(Model):
    project_id: Identifier
    agent_id: Identifier | None = None
    alternate_agent_id: Identifier | None = None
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
        "authorization_servers": [cfg.mcp_base] if cfg.mcp_redirects else [],
        "scopes_supported": sorted(scopes_for(cfg)),
        "bearer_methods_supported": ["header"],
    }


@router.get("/.well-known/oauth-authorization-server")
def server_metadata(request: Request):
    cfg = request.app.state.store.settings
    require(cfg.mcp_redirects, "MCP OAuth is not configured", 404)
    origin = cfg.mcp_base
    return {
        "issuer": origin,
        "authorization_response_iss_parameter_supported": True,
        "authorization_endpoint": origin + "/oauth/authorize",
        "registration_endpoint": origin + "/oauth/register",
        "token_endpoint": origin + "/oauth/token",
        "response_types_supported": ["code"],
        "grant_types_supported": ["authorization_code", "refresh_token"],
        "code_challenge_methods_supported": ["S256"],
        "scopes_supported": sorted(scopes_for(cfg)),
        "token_endpoint_auth_methods_supported": ["none"],
    }


def scopes_for(cfg):
    if cfg.organization_project:
        return frozenset({CONTACT_SCOPE})
    return PERSONAL_SCOPES if cfg.personal_clients else AGENT_GRANTS


def callback(cfg, data, **response):
    uri = data["redirect_uri"]
    query = urlencode({"state": data["state"], "iss": cfg.mcp_base, **response})
    return uri + ("&" if "?" in uri else "?") + query


def validate_pending(tx, data):
    record = tx.one("SELECT redirects FROM oauth_clients WHERE id=?", data["client_id"])
    # Pending requests from older releases only offered the original single provider.
    offered = data.get("providers", [data["provider"]] if data.get("provider") else [])
    require(
        record
        and data["redirect_uri"] in record["redirects"]
        and registration_allowed(tx.settings, record["redirects"])
        and data["resource"] == tx.mcp_resource
        and set(data["scopes"]) <= scopes_for(tx.settings)
        and data.get("provider") == required_provider(tx.settings, data["redirect_uri"])
        and tuple(offered) == providers_for(tx.settings, data["redirect_uri"])
        and data.get("contact") == organization.target(tx.settings, data.get("provider")),
        "MCP configuration changed. Start again.",
        400,
    )


@router.post("/oauth/register", status_code=201)
def register(body: PublicClient, request: Request):
    store = request.app.state.store
    require(
        body.token_endpoint_auth_method == "none"
        and registration_allowed(store.settings, body.redirect_uris),
        "This redirect URI is not approved",
        400,
    )
    request.app.state.oauth_limits.check(request.client.host, "registration")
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
    scope: str | None = None,
):
    store = request.app.state.store
    cfg = store.settings
    if scope is None:
        scope = CONTACT_SCOPE if cfg.organization_project else "read inbox"
    scopes = sorted(set(scope.split()))
    require(
        len(request.query_params.multi_items()) == len(request.query_params)
        and state
        and len(state) <= 2048,
        "Invalid authorization parameters",
        400,
    )
    request.app.state.oauth_limits.check(request.client.host, "oauth-consent")
    with store.tx() as tx:
        client = tx.one("SELECT * FROM oauth_clients WHERE id=?", client_id)
        require(
            client
            and redirect_uri in client["redirects"]
            and registration_allowed(cfg, client["redirects"]),
            "Unregistered client or callback",
            400,
        )
        data = {
            "client_id": client_id,
            "name": client["name"],
            "redirect_uri": redirect_uri,
            "state": state,
            "challenge": code_challenge,
            "scopes": scopes,
            "resource": resource,
            "provider": required_provider(cfg, redirect_uri),
            "providers": list(providers_for(cfg, redirect_uri)),
        }
        if cfg.organization_project:
            data["contact"] = organization.target(cfg, data["provider"])
        # Only redirect after verifying the exact registered return address.
        error = None
        if response_type != "code":
            error = "unsupported_response_type"
        elif code_challenge_method != "S256" or not re.fullmatch("[a-zA-Z0-9_-]{43}", code_challenge):
            error = "invalid_request"
        elif resource != tx.mcp_resource:
            error = "invalid_target"
        elif not scopes or not set(scopes) <= scopes_for(cfg):
            error = "invalid_scope"
        if error:
            return RedirectResponse(callback(cfg, data, error=error), 303)
        pending = put_state(tx, "consent", data)
    return RedirectResponse(cfg.origin + "/?consent=" + pending, 303)


@router.get("/api/v1/consent/{pending}")
def consent_info(pending: str, request: Request, actor: Actor = Depends(current_user)):
    require(actor.interactive, "Sign in to review the request", 403)
    with request.app.state.store.tx(write=False) as tx:
        data = read_state(tx, "consent", pending)
        validate_pending(tx, data)
        if data.get("contact"):
            pid = data["contact"]["project_id"]
            require(
                organization.isolated(tx, pid)
                and tx.one(
                    "SELECT 1 FROM members WHERE project_id=? AND user_id=? AND role='owner'",
                    pid,
                    actor.id,
                ),
                "Pilot owner required",
                403,
            )
        return {
            key: data.get(key)
            for key in (
                "name",
                "client_id",
                "redirect_uri",
                "scopes",
                "resource",
                "provider",
                "providers",
                *(["contact"] if data.get("contact") else []),
            )
        }


def check_selection(tx, pid, subject, alternate_id, scopes, redirects):
    agent = tx.get("agents", pid, subject)
    alternate = tx.get("agents", pid, alternate_id) if alternate_id else None
    require(
        (
            organization.isolated(tx, pid)
            if tx.settings.organization_project
            else eligible(agent, scopes, None)
        )
        and grant_allowed(tx.settings, redirects, agent, scopes, alternate),
        "The selected identities are not eligible for this callback and these permissions",
        403,
    )


@router.post("/api/v1/consent/{pending}")
def consent(pending: str, body: Consent, request: Request, actor: Actor = Depends(current_user)):
    require(actor.interactive, "Sign in to review the request", 403)
    with request.app.state.store.tx() as tx:
        data = read_state(tx, "consent", pending, True)
        validate_pending(tx, data)
        require(
            tx.one(
                "SELECT 1 FROM members WHERE project_id=? AND user_id=? AND role='owner'",
                body.project_id,
                actor.id,
            ),
            "Project owner required",
            403,
        )
        if not body.allow:
            return {"redirect": callback(tx.settings, data, error="access_denied")}
        require(body.agent_id, "Choose an agent", 422)
        check_selection(
            tx,
            body.project_id,
            body.agent_id,
            body.alternate_agent_id,
            data["scopes"],
            [data["redirect_uri"]],
        )
        if data.get("contact"):
            require(
                not organization.active(tx, body.project_id, body.agent_id),
                "Disconnect the existing organization contact first",
            )
            # Only the latest owner-approved code may be exchanged. An active session
            # cannot leave an unused second code behind for use after disconnection.
            tx.sql(
                "DELETE FROM oauth_states WHERE purpose='code' AND json_extract(payload,'$.subject')=? "
                "AND json_extract(payload,'$.contact.agent_id')=?",
                body.agent_id,
                body.agent_id,
            )
        data.update(
            project=body.project_id,
            subject=body.agent_id,
            alternate_subject=body.alternate_agent_id,
            family=uid("family"),
        )
        code = put_state(tx, "code", data, 90)
        emit(
            tx,
            body.project_id,
            actor.id,
            "mcp.authorized",
            client_id=data["client_id"],
            agent_id=body.agent_id,
            scopes=data["scopes"],
            **({"alternate_agent_id": body.alternate_agent_id} if body.alternate_agent_id else {}),
        )
        return {"redirect": callback(tx.settings, data, code=code)}


def exchange(store, params):
    client = params.get("client_id")
    resource = store.settings.mcp_base + "/mcp"
    require(client and params.get("resource") == resource, "invalid_target", 400)
    if store.settings.organization_project and "scope" in params:
        require(params["scope"].split() == [CONTACT_SCOPE], "invalid_scope", 400)
    with store.tx() as tx:
        if params.get("grant_type") == "authorization_code":
            data = read_state(tx, "code", params.get("code", ""), True)
            validate_pending(tx, data)
            redirects = [data["redirect_uri"]]
            alternate = data.get("alternate_subject")
            verifier = params.get("code_verifier", "")
            require(
                data["client_id"] == client
                and data["resource"] == resource
                and data["redirect_uri"] == params.get("redirect_uri")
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
                and registration_allowed(store.settings, registered["redirects"]),
                "invalid_grant",
                400,
            )
            redirects = registered["redirects"]
            alternate = entry["alternate_subject"]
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
        check_selection(tx, pid, subject, alternate, scopes, redirects)
        access_ttl, refresh_ttl = 3600, 30 * 86400
        if store.settings.organization_project:
            access_ttl, refresh_ttl = organization.limits(
                tx, pid, subject, family, params["grant_type"] == "refresh_token"
            )
        access = issue(tx, "mcp", subject, pid, scopes, "MCP access", access_ttl, family)
        refresh = issue(tx, "refresh", subject, pid, scopes, "MCP refresh", refresh_ttl, family)
        tx.sql(
            "UPDATE credentials SET client_id=?,resource=?,alternate_subject=? "
            "WHERE family=? AND revoked_at IS NULL",
            client,
            resource,
            alternate,
            family,
        )
        return {
            "access_token": access["token"],
            "refresh_token": refresh["token"],
            "token_type": "Bearer",
            "scope": " ".join(scopes),
            "expires_in": access_ttl,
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
