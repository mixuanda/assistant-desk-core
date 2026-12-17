"""Gemini Team OAuth with a pre-registered confidential client and local owner confirmation."""

import base64
import hashlib
import html
import logging
import re
import secrets
from urllib.parse import parse_qsl, urlencode

from starlette.exceptions import HTTPException
from starlette.responses import HTMLResponse, JSONResponse, RedirectResponse

from ..security import digest, now
from .policy import SCOPES
from .state import CALLBACK

COOKIE = "__Host-adc-flow"
log = logging.getLogger("uvicorn.error")


async def read(req, media, limit):
    if req.headers.get("content-type", "").split(";")[0].strip().lower() != media:
        raise HTTPException(415)
    buf = bytearray()
    async for chunk in req.stream():
        if len(buf) + len(chunk) > limit:
            raise HTTPException(413)
        buf.extend(chunk)
    return bytes(buf)


async def fields(req):
    raw = (
        req.scope["query_string"]
        if req.method == "GET"
        else await read(req, "application/x-www-form-urlencoded", 16384)
    )
    try:
        pairs = parse_qsl(raw.decode(), keep_blank_values=True, max_num_fields=24, errors="strict")
    except ValueError:
        raise HTTPException(400) from None
    values = dict(pairs)
    if len(values) != len(pairs):
        raise HTTPException(400)
    return values


def error(kind="invalid_request", code=400):
    return JSONResponse({"error": kind}, status_code=code)


def page(ref, proof, profile, *, waiting=False):
    title = "Waiting for the owner" if waiting else "Connect Gemini Agent?"
    help_text = (
        "After approval, choose Authorize again in this window."
        if waiting
        else "Ask the ADC operator to approve this request on the host. Keep this window open."
    )
    return HTMLResponse(f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{title} · Assistant Desk Core</title>
<style>
*{{box-sizing:border-box}}body{{margin:0;background:#f4f6fb;color:#18203a;font:16px/1.5 system-ui,sans-serif;padding:6vh 14px}}
main{{max-width:31rem;margin:auto;background:white;padding:clamp(16px,5vw,32px);border:1px solid #d9e0ef;border-radius:18px}}
small,b{{color:#4656d9;font-weight:650}}h1{{font-size:1.55rem;line-height:1.2;letter-spacing:-.035em}}
p{{color:#495778}}section{{background:#f2f5fd;padding:1em;border-radius:12px}}code{{font-size:1.12rem;letter-spacing:.05em;display:block;overflow-wrap:anywhere}}
button{{margin:1.2rem .3rem 0 0;border:1px solid #d4dced;cursor:pointer;border-radius:.6rem;padding:11px 16px;background:white;color:inherit;font:600 .93rem system-ui}}
button:first-of-type{{background:#4152d6;color:white;border-color:#4152d6}}
</style></head><body><main><small>Assistant Desk Core · Organization</small><h1>{title}</h1>
<p>Project · {profile.project[-8:]} &nbsp; Agent · {profile.coordinator[-8:]}</p>
<ul><li>Read this agent’s tasks and organization inbox, including owner notes.</li>
<li>Confirm individual receipts and request offline text analysis under ADC approval rules.</li></ul>
<p>Every connection approved for this agent shares its inbox. Personal workers, email, files and administrator tools are excluded.</p>
<section><small>Request number</small><code>{html.escape(ref)}</code>{help_text}</section>
<form method="post" action="/oauth/authorize"><input type="hidden" name="ref" value="{html.escape(ref)}">
<input type="hidden" name="proof" value="{html.escape(proof)}"><button name="choice" value="allow">Authorize</button>
<button name="choice" value="deny">Cancel</button></form></main></body></html>""")


def start(req, q):
    store = req.app.state.store
    cfg = store.profile
    if not (
        q.get("client_id") == cfg.client_id
        and q.get("redirect_uri") == CALLBACK
        and q.get("response_type") == "code"
        and 0 < len(q.get("state", "")) <= 4096
        and q.get("code_challenge_method") == "S256"
        and re.fullmatch("[A-Za-z0-9_-]{43}", q.get("code_challenge", ""))
        and set(q.get("scope", "").split()) == set(SCOPES)
        and q.get("resource", cfg.origin + "/mcp") == cfg.origin + "/mcp"
    ):
        return error()
    ref, proof = secrets.token_hex(8), secrets.token_urlsafe(32)
    with store.transaction() as db:
        if db.execute("SELECT count(*) FROM consent").fetchone()[0] >= 64:
            return error("temporarily_unavailable", 429)
        db.execute(
            "INSERT INTO consent VALUES (?,?,?,?,?,0)",
            (ref, digest(proof), q["state"], q["code_challenge"], now() + 600),
        )
    response = page(ref, proof, cfg)
    response.set_cookie(COOKIE, proof, max_age=600, secure=True, httponly=True, samesite="lax", path="/")
    return response


async def authorize(req):
    p = await fields(req)
    if req.method == "GET":
        return start(req, p)
    store = req.app.state.store
    cfg = store.profile
    ref, proof = p.get("ref", ""), p.get("proof", "")
    if not (
        req.headers.get("origin") == cfg.origin
        and p.get("choice") in ("allow", "deny")
        and re.fullmatch("[a-f0-9]{16}", ref)
        and re.fullmatch("[A-Za-z0-9_-]{43}", proof)
        and secrets.compare_digest(proof.encode(), req.cookies.get(COOKIE, "").encode())
    ):
        return error("access_denied", 403)
    with store.transaction() as db:
        consent = db.execute(
            "SELECT state,challenge,approved FROM consent WHERE ref=? AND csrf=? AND expires>?",
            (ref, digest(proof), now()),
        ).fetchone()
        if not consent:
            return error("access_denied", 403)
        state, challenge, approved = consent
        if p["choice"] == "allow":
            if not approved:
                return page(ref, proof, cfg, waiting=True)
            code = secrets.token_urlsafe(36)
            db.execute("INSERT INTO codes VALUES (?,?,?)", (digest(code), challenge, now() + 90))
            params = {"code": code, "state": state}
        else:
            params = {"error": "access_denied", "state": state}
        db.execute("DELETE FROM consent WHERE ref=?", (ref,))
    response = RedirectResponse(CALLBACK + "?" + urlencode(params), status_code=303)
    response.delete_cookie(COOKIE, secure=True, httponly=True, samesite="lax")
    return response


def client_ok(req, p, cfg):
    client, secret = p.get("client_id"), p.get("client_secret", "")
    auth = req.headers.get("authorization")
    if auth is not None:
        if "client_secret" in p or not auth.startswith("Basic "):
            return False
        try:
            ident, secret = base64.b64decode(auth[6:], validate=True).decode().split(":", 1)
        except ValueError:
            return False
        if client is not None and client != ident:
            return False
        client = ident
    return (
        client == cfg.client_id
        and bool(secret)
        and secrets.compare_digest(digest(secret), cfg.secret_hash)
    )


def exchange(db, p):
    verifier = p.get("code_verifier", "")
    if p.get("redirect_uri") != CALLBACK or not re.fullmatch("[A-Za-z0-9._~-]{43,128}", verifier):
        return None
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    consumed = db.execute(
        "DELETE FROM codes WHERE hash=? AND challenge=? AND expires>?",
        (digest(p.get("code", "")), challenge, now()),
    )
    return secrets.token_hex(8) if consumed.rowcount else None


def rotate(db, p):
    previous = digest(p.get("refresh_token", ""))
    found = db.execute(
        "SELECT family FROM grants WHERE refresh=? AND refresh_until>?", (previous, now())
    ).fetchone()
    if not found:
        db.execute(
            "DELETE FROM grants WHERE family IN (SELECT family FROM used_refresh WHERE hash=?)",
            (previous,),
        )
        return None
    family = found[0]
    db.execute("INSERT INTO used_refresh VALUES (?,?,?)", (previous, family, now() + 2592000))
    db.execute("DELETE FROM grants WHERE family=?", (family,))
    return family


async def token(req):
    p = await fields(req)
    store = req.app.state.store
    cfg = store.profile
    if not client_ok(req, p, cfg):
        return error("invalid_client", 401)
    if "scope" in p and set(p["scope"].split()) != set(SCOPES):
        return error("invalid_scope")
    if p.get("resource", cfg.origin + "/mcp") != cfg.origin + "/mcp":
        return error("invalid_target")
    kind = p.get("grant_type")
    handler = {"authorization_code": exchange, "refresh_token": rotate}.get(kind)
    if not handler:
        return error("unsupported_grant_type")
    with store.transaction() as db:
        family = handler(db, p)
        if not family:
            return error("invalid_grant")
        access, refresh = secrets.token_urlsafe(40), secrets.token_urlsafe(48)
        db.execute(
            "INSERT INTO grants VALUES (?,?,?,?,?)",
            (family, digest(access), digest(refresh), now() + 3600, now() + 2592000),
        )
    log.info("Gemini OAuth %s succeeded", kind)
    return JSONResponse(
        dict(
            access_token=access,
            refresh_token=refresh,
            token_type="Bearer",
            expires_in=3600,
            scope=" ".join(SCOPES),
        )
    )


async def metadata(req):
    origin = req.app.state.store.profile.origin
    if req.scope["path"].endswith("oauth-authorization-server"):
        return JSONResponse(
            dict(
                issuer=origin,
                authorization_endpoint=origin + "/oauth/authorize",
                token_endpoint=origin + "/oauth/token",
                response_types_supported=["code"],
                grant_types_supported=["authorization_code", "refresh_token"],
                code_challenge_methods_supported=["S256"],
                token_endpoint_auth_methods_supported=["client_secret_post", "client_secret_basic"],
                scopes_supported=SCOPES,
            )
        )
    return JSONResponse(
        dict(
            resource=origin + "/mcp",
            authorization_servers=[origin],
            scopes_supported=SCOPES,
            bearer_methods_supported=["header"],
        )
    )
