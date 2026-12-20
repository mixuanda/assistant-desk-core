"""Exact hosted callback profiles for dedicated personal and organization endpoints."""

from urllib.parse import parse_qsl, urlsplit

PERSONAL_CALLBACKS = {
    "chatgpt": "https://chatgpt.com/connector_platform_oauth_redirect",
    "cowork": "https://claude.ai/api/mcp/auth_callback",
}
# A callback authenticates a vendor route. Only the owner can select the actual
# registered identities at consent. Names supplied by a client are never evidence.
COMPANIONS = {"chatgpt": "dot", "cowork": "duet"}
PERSONAL_SCOPES = frozenset({"read", "inbox", "dispatch"})
CONTACT_SCOPE = "org.contact"
CONTACT_CALLBACKS = {COMPANIONS[v]: uri for v, uri in PERSONAL_CALLBACKS.items()}

RESERVED = {"code", "state", "iss", "error", "error_description", "error_uri"}


def valid_callback(uri):
    try:
        url = urlsplit(uri)
        port = url.port
        query = parse_qsl(url.query, keep_blank_values=True, max_num_fields=64)
    except ValueError:
        return False
    return bool(
        url.hostname
        and port != 0
        and len(uri) <= 2048
        and not any(c.isspace() or ord(c) < 32 or c == chr(92) for c in uri)
        and "#" not in uri
        and not any(key in RESERVED for key, _ in query)
        and url.username is None
        and url.password is None
        and (
            url.scheme == "https"
            or url.scheme == "http"
            and url.hostname in ("localhost", "127.0.0.1", "::1")
        )
    )


def registration_allowed(cfg, redirects):
    if (cfg.personal_clients or cfg.organization_project) and len(redirects) != 1:
        return False
    return bool(redirects) and all(uri in cfg.mcp_redirects and valid_callback(uri) for uri in redirects)


def required_provider(cfg, callback):
    if cfg.organization_project:
        return next((p for p, uri in CONTACT_CALLBACKS.items() if callback == uri), None)
    return next(
        (p for p, uri in PERSONAL_CALLBACKS.items() if uri == callback and p in cfg.personal_clients),
        None,
    )


def providers_for(cfg, callback):
    provider = required_provider(cfg, callback)
    if not provider:
        return ()
    if cfg.organization_project:
        return (provider,)
    companion = COMPANIONS[provider]
    return (provider, companion) if companion in cfg.personal_clients else (provider,)


def eligible(agent, scopes, provider):
    return bool(
        agent["enabled"]
        and set(scopes) <= set(agent["permissions"])
        and (
            not provider
            or (
                agent["provider"] == provider
                and agent["role"] == "coordinator"
                and agent["adapter"] == "external"
                and agent["boundary"] == "personal"
                and not agent["worker_id"]
                and not agent["connection_id"]
                and set(scopes) <= PERSONAL_SCOPES
            )
        )
    )


def grant_allowed(cfg, redirects, agent, scopes, alternate=None):
    if not registration_allowed(cfg, redirects):
        return False
    if cfg.organization_project:
        provider = required_provider(cfg, redirects[0])
        return bool(
            provider
            and alternate is None
            and list(scopes) == [CONTACT_SCOPE]
            and agent["project_id"] == cfg.organization_project
            and agent["id"] == cfg.organization_contacts[provider]
            and agent["enabled"]
            and agent["boundary"] == "organization"
            and agent["role"] == "coordinator"
            and agent["provider"] == provider
            and agent["adapter"] == "external"
            and not agent["worker_id"]
            and not agent["connection_id"]
            and "inbox" in agent["permissions"]
        )
    if CONTACT_SCOPE in scopes:
        return False
    if not cfg.personal_clients:
        # Generic grants still intersect current permissions on every call.
        return alternate is None
    allowed = providers_for(cfg, redirects[0])
    if agent["provider"] not in allowed or not eligible(agent, scopes, agent["provider"]):
        return False
    return alternate is None or (
        alternate["project_id"] == agent["project_id"]
        and alternate["provider"] != agent["provider"]
        and alternate["provider"] in allowed
        and eligible(alternate, scopes, alternate["provider"])
    )
