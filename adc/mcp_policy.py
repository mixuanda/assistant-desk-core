"""Exact hosted callback profiles for an opt-in, personal MCP endpoint."""

from urllib.parse import parse_qsl, urlsplit

PERSONAL_CALLBACKS = {
    "chatgpt": "https://chatgpt.com/connector_platform_oauth_redirect",
    "cowork": "https://claude.ai/api/mcp/auth_callback",
}
PERSONAL_SCOPES = frozenset({"read", "inbox", "dispatch"})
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
    if cfg.personal_clients and len(redirects) != 1:
        return False
    return bool(redirects) and all(uri in cfg.mcp_redirects and valid_callback(uri) for uri in redirects)


def required_provider(cfg, callback):
    return next((p for p in cfg.personal_clients if PERSONAL_CALLBACKS[p] == callback), None)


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


def grant_allowed(cfg, redirects, agent, scopes):
    if not registration_allowed(cfg, redirects):
        return False
    # Generic grants still intersect current permissions on every call.
    return not cfg.personal_clients or eligible(agent, scopes, required_provider(cfg, redirects[0]))
