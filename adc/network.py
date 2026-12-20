"""Host and protocol boundaries for one ADC control plane.

Reverse proxies preserve the original Host. No forwarding header can select an
application, a user or a project. Cloudflare Access is an additional gate.
"""

import asyncio
import json
import re
from time import monotonic
from urllib.parse import urlsplit

import httpx
import jwt
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse

from .accounts import current_user
from .config import LOOPBACK, Settings
from .identity import Actor
from .models import DeploymentPlan
from .security import now, require

router = APIRouter()
RESOURCE = "/.well-known/oauth-protected-resource/mcp"
ISSUER = "/.well-known/oauth-authorization-server"
EVENTS = "/.well-known/adc-events"
WORKER = "/.well-known/adc-worker"
MCP_PATHS = {
    "/mcp": {"GET", "POST", "DELETE"},
    RESOURCE: {"GET"},
    "/.well-known/oauth-protected-resource": {"GET"},
    ISSUER: {"GET"},
    "/oauth/authorize": {"GET"},
    "/oauth/register": {"POST"},
    "/oauth/token": {"POST"},
}
NODE_API = re.compile(
    r"/api/v1/(?:enroll|projects/prj_[a-f0-9]{32}/(?:heartbeat|claim|runs/run_[a-f0-9]{32}/events))"
)
CALLBACK = re.compile(r"/hooks/con_[a-f0-9]{32}")


def role_for(cfg: Settings, host: str, method: str, path: str) -> str | None:
    """Return the policy name, or deny an unexpected path before router redirects."""
    hosts = {k: urlsplit(v).netloc for k, v in cfg.origins.items()}
    if path in MCP_PATHS:
        if (
            cfg.private_mcp
            and path == "/mcp"
            and host == hosts["dashboard"]
            and method in MCP_PATHS[path]
        ):
            return "dashboard"
        return "mcp" if host == hosts["mcp"] and method in MCP_PATHS[path] else None
    if path.startswith("/hooks/") or path == EVENTS:
        valid = (method == "POST" and CALLBACK.fullmatch(path)) or (method == "GET" and path == EVENTS)
        return "events" if host == hosts["events"] and valid else None
    if host == hosts["worker"] and (
        (method == "GET" and path == WORKER) or (method == "POST" and NODE_API.fullmatch(path))
    ):
        return "worker"
    if host == hosts["dashboard"] and path not in (WORKER, "/api/v1/enroll"):
        return "dashboard"
    return None


class AccessKeys:
    """Verify an Access application assertion against one configured team only."""

    def __init__(self, team: str):
        self.issuer = f"https://{team}.cloudflareaccess.com"
        self.keys = {}
        self.expires = 0.0
        self.retry_after = 0.0
        self.lock = asyncio.Lock()

    async def fetch(self):
        async with httpx.AsyncClient(timeout=5, follow_redirects=False) as client:
            response = await client.get(self.issuer + "/cdn-cgi/access/certs")
            response.raise_for_status()
            return response.json()["keys"]

    async def key(self, kid):
        async with self.lock:
            t = monotonic()
            if t < self.expires and kid in self.keys:
                return self.keys[kid]
            # One refresh for a rotation, never one request per unknown key.
            if t < self.retry_after:
                return None
            self.retry_after = t + 30
            keys = await self.fetch()
            self.keys = {
                item["kid"]: jwt.PyJWK.from_dict(item, algorithm="RS256").key
                for item in keys
                if item.get("kty") == "RSA"
                and item.get("use", "sig") == "sig"
                and item.get("alg", "RS256") == "RS256"
            }
            self.expires = t + 3600
            return self.keys.get(kid)

    async def verify(self, assertion: str, audience: str) -> bool:
        if not assertion or len(assertion) > 16384:
            return False
        try:
            header = jwt.get_unverified_header(assertion)
            kid = header.get("kid")
            if header.get("alg") != "RS256" or not isinstance(kid, str) or not 1 <= len(kid) <= 256:
                return False
            key = await self.key(kid)
            if not key:
                return False
            jwt.decode(
                assertion,
                key,
                algorithms=["RS256"],
                issuer=self.issuer,
                audience=audience,
                options={"require": ["exp", "iat", "aud", "iss"]},
                leeway=15,
            )
            return True
        except (
            httpx.HTTPError,
            jwt.PyJWTError,
            ValueError,
            TypeError,
            AttributeError,
            KeyError,
            OverflowError,
        ):
            return False


async def ingress(request: Request, cfg: Settings):
    def reject(status, detail):
        return JSONResponse({"detail": detail}, status, headers={"Cache-Control": "no-store"})

    hosts = request.headers.getlist("host")
    if len(hosts) != 1 or hosts[0].lower() not in {urlsplit(v).netloc for v in cfg.origins.values()}:
        return reject(400, "Host does not match a configured ADC origin")
    host = hosts[0].lower()
    path = request.scope["path"]
    role = role_for(cfg, host, request.method, path)
    if not role:
        return reject(404, "Route unavailable on this origin")
    request.state.network_role = role
    origins = request.headers.getlist("origin")
    if role != "events" and origins and origins != [cfg.origins[role]]:
        return reject(403, "Unexpected Origin")
    if len(request.headers.getlist("authorization")) > 1:
        return reject(400, "Ambiguous credentials")
    aud = cfg.audiences.get(role)
    if aud and not (path in {"/healthz", "/readyz"} and request.method == "GET"):
        assertions = request.headers.getlist("cf-access-jwt-assertion")
        if len(assertions) != 1 or not await request.app.state.access.verify(assertions[0], aud):
            return reject(403, "A verified Cloudflare Access assertion is required")
    return None


def describe(cfg: Settings):
    mode = cfg.network_mode
    if mode == "auto":
        mode = (
            "local"
            if all(urlsplit(v).hostname in LOOPBACK for v in cfg.origins.values())
            else "reverse-proxy"
        )
    return {
        "mode": mode,
        "origins": cfg.origins,
        "access": {k: bool(v) for k, v in cfg.audiences.items()},
        "oauth_redirects": len(cfg.mcp_redirects),
        "personal_clients": cfg.personal_clients,
        "organization_contact": bool(cfg.organization_project),
        "outbound_hosts": len(cfg.webhook_hosts),
        "mcp_event_hosts": len(cfg.mcp_event_hosts),
    }


async def probe(cfg: Settings, *, transport=None):
    """Only contact deployment-owned origins. Never forward cookies, tokens or redirects."""

    async def check(label, origin, path, status, matches, method="GET"):
        url = origin + path
        result = {"name": label, "url": url, "status": "failed"}
        try:
            # One client per check also isolates any Set-Cookie response from the other probes.
            async with (
                asyncio.timeout(7),
                httpx.AsyncClient(
                    timeout=5, follow_redirects=False, trust_env=False, transport=transport
                ) as client,
                client.stream(method, url, json={} if method == "POST" else None) as response,
            ):
                result["http"] = response.status_code
                if response.status_code == status:
                    raw = bytearray()
                    async for chunk in response.aiter_bytes():
                        raw.extend(chunk)
                        if len(raw) > 65536:
                            raise ValueError("Excess response")
                    if matches(response, raw):
                        result.update(status="passed", detail="Expected response")
                    else:
                        result["detail"] = "Unexpected response. Verify the origin and proxy rules."
                elif response.status_code in (301, 302, 303, 307, 308, 401, 403):
                    result.update(
                        status="blocked",
                        detail="Access challenge or redirect. Test with the intended client.",
                    )
                else:
                    result["detail"] = f"Expected HTTP {status}. Check the hostname and routing."
        except (httpx.HTTPError, TimeoutError, OSError):
            result["detail"] = "Unreachable. Check DNS, TLS, the tunnel and local routing."
        except (ValueError, AttributeError, TypeError, RecursionError):
            result["detail"] = "Unexpected payload. Verify the proxy target."
        return result

    checks = [
        check(
            "Dashboard health",
            cfg.origin,
            "/healthz",
            200,
            lambda _, b: json.loads(b).get("status") == "ok",
        ),
        check(
            "MCP resource",
            cfg.mcp_base,
            RESOURCE,
            200,
            lambda _, b: json.loads(b).get("resource") == cfg.mcp_base + "/mcp",
        ),
        check(
            "MCP credential challenge",
            cfg.mcp_base,
            "/mcp",
            401,
            lambda r, _: cfg.mcp_base + RESOURCE in r.headers.get("www-authenticate", ""),
            "POST",
        ),
        check(
            "Signed event route",
            cfg.events_base,
            EVENTS,
            200,
            lambda _, b: json.loads(b).get("protocol") == "adc-events-v1",
        ),
        check(
            "Worker route",
            cfg.worker_base,
            WORKER,
            200,
            lambda _, b: json.loads(b).get("protocol") == "adc-worker-v1",
        ),
    ]
    if cfg.mcp_redirects:
        checks.append(
            check(
                "OAuth discovery",
                cfg.mcp_base,
                ISSUER,
                200,
                lambda _, b: (
                    json.loads(b).get("issuer") == cfg.mcp_base
                    and "S256" in json.loads(b).get("code_challenge_methods_supported", [])
                ),
            )
        )
    for remote in sorted(set(cfg.origins.values()) - {cfg.origin}):
        checks.append(check("Dashboard isolation", remote, "/", 404, lambda *_: True))
    results = await asyncio.gather(*checks)
    return {"at": now(), "checks": results, "ok": all(row["status"] == "passed" for row in results)}


@router.get(EVENTS, include_in_schema=False)
def event_route():
    return {"protocol": "adc-events-v1"}


@router.get(WORKER, include_in_schema=False)
def worker_route():
    return {"protocol": "adc-worker-v1"}


@router.get("/api/v1/network")
def configuration(request: Request, actor: Actor = Depends(current_user)):
    require(actor.admin, "Installation administrator required", 403)
    return describe(request.app.state.store.settings)


@router.post("/api/v1/network/check")
async def diagnostics(request: Request, actor: Actor = Depends(current_user)):
    require(actor.admin, "Installation administrator required", 403)
    request.app.state.limits.check(request.client.host, "network-check")
    return await probe(request.app.state.store.settings)


@router.post("/api/v1/network/plan")
def preview(body: DeploymentPlan, request: Request, actor: Actor = Depends(current_user)):
    """Validate a proposed config without writing it, looking up DNS or sending a probe."""
    require(actor.admin, "Installation administrator required", 403)
    try:
        template = (
            {"access_team": "preview", "access_aud": "preview"}
            if body.network_mode == "cloudflare"
            else {}
        )
        cfg = Settings(request.app.state.store.settings.home, **body.model_dump(), **template)
    except ValueError as exc:
        raise HTTPException(422, "Invalid network plan. " + str(exc)) from None
    rows = [
        f"ADC_NETWORK_MODE={cfg.network_mode}",
        f"ADC_ORIGIN={cfg.origin}",
        f"ADC_MCP_ORIGIN={cfg.mcp_origin}",
        f"ADC_EVENTS_ORIGIN={cfg.events_origin}",
        f"ADC_WORKER_ORIGIN={cfg.worker_origin}",
    ]
    if cfg.network_mode == "cloudflare":
        rows += [
            "ADC_CF_ACCESS_TEAM=replace-with-team-slug",
            "ADC_CF_ACCESS_AUD=replace-with-dashboard-audience",
        ]
    return {"environment": "\n".join(rows), "origins": cfg.origins}
