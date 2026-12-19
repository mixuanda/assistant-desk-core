"""Narrow adapter contract. Only adapters choose upstream hosts, paths and verbs."""

import json
import re
from dataclasses import asdict, dataclass, field
from urllib.parse import quote

import httpx

from ..security import json_text, redact


class AdapterError(Exception):
    """Message must be safe to persist. Never include credentials or raw responses."""

    def __init__(self, message, *, auth=False, uncertain=False):
        super().__init__(message)
        self.auth = auth
        self.uncertain = uncertain


@dataclass(frozen=True)
class Operation:
    description: str
    required: tuple[str, ...] = ()
    optional: tuple[str, ...] = ()
    write: bool = False
    scopes: tuple[str, ...] = ()

    def validate(self, params):
        if not isinstance(params, dict) or any(
            k not in params or params[k] in ("", None) for k in self.required
        ):
            raise AdapterError("Provide the required fields: " + ", ".join(self.required))
        if set(params) - set(self.required) - set(self.optional):
            raise AdapterError("Unexpected operation parameters")
        if len(json_text(params)) > 100000 or redact(params) != params:
            raise AdapterError("Remove secrets or reduce the size of this request.")
        for k, v in params.items():
            if k == "values":
                if not (
                    isinstance(v, list)
                    and v
                    and all(
                        isinstance(r, list) and all(isinstance(x, str | int | float | bool) for x in r)
                        for r in v
                    )
                ):
                    raise AdapterError("values must be a two-dimensional array of scalar values")
            elif not isinstance(v, str) or not v.strip() or len(v) > 64000:
                raise AdapterError(f"Expected a nonempty string for {k}")


def read(label, required="", optional="", scope=""):
    return Operation(
        label, tuple(required.split()), tuple(optional.split()), False, tuple(scope.split())
    )


def write(label, required="", optional="", scope=""):
    return Operation(label, tuple(required.split()), tuple(optional.split()), True, tuple(scope.split()))


@dataclass
class Incoming:
    external_id: str
    kind: str
    summary: str
    source: dict = field(default_factory=dict)
    dispatch: bool = False


def component(value):
    if not isinstance(value, str) or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._:@~-]{0,511}", value):
        raise AdapterError("Invalid remote object ID")
    return quote(value, safe="")


async def request(method, url, *, headers=None, plain_text=False, with_etag=False, **kwargs):
    try:
        async with httpx.AsyncClient(timeout=20, follow_redirects=False) as client:
            async with client.stream(method, url, headers=headers, **kwargs) as response:
                if response.is_error or response.is_redirect:
                    code = response.status_code
                    hint = {
                        401: "Verify or renew the credential",
                        403: "Check account and scopes",
                        404: "Verify the remote object and access",
                        412: "The provider precondition failed. Review the current version",
                        429: "Retry after the provider rate limit",
                    }.get(code, "Inspect the provider and parameters")
                    raise AdapterError(
                        f"Upstream HTTP {code}. {hint}.",
                        auth=code == 401,
                        uncertain=code >= 500 or code in (408, 504),
                    )
                if plain_text and not response.headers.get("content-type", "").lower().startswith(
                    "text/"
                ):
                    raise AdapterError("This operation reads UTF-8 text files only.")
                data = bytearray()
                async for chunk in response.aiter_bytes():
                    data.extend(chunk)
                    if plain_text and len(data) > 128 * 1024:
                        raise AdapterError("Text file exceeds 128 KiB. Choose a smaller file.")
                    if len(data) > 4 * 1024 * 1024:
                        raise AdapterError("Response exceeds 4 MiB. Narrow the request.", uncertain=True)
                if plain_text:
                    return {"text": data.decode("utf-8-sig")}
                body = json.loads(data) if data else {}
                if with_etag:
                    return body, response.headers.get("etag")
                return body
    except httpx.HTTPError as exc:
        raise AdapterError(
            f"Connection problem ({type(exc).__name__}). Check DNS, TLS and egress.", uncertain=True
        ) from None
    except (UnicodeError, ValueError):
        raise AdapterError("Invalid response from provider", uncertain=True) from None


class Adapter:
    name = ""
    auth = ("oauth",)
    operations: dict[str, Operation] = {}
    requirements: dict[str, tuple[str, ...]] = {"oauth": ("client_id", "client_secret")}
    config_fields: tuple[str, ...] = ()
    optional_secrets: tuple[str, ...] = ()
    authorize_url = ""
    token_url = ""
    base_scopes: tuple[str, ...] = ()
    pkce = True
    inbound = False
    automatic_reply = None
    note = ""
    api_base = ""
    status = "experimental"

    def __init__(self, connection, secrets):
        self.record = connection
        self.config = connection["config"]
        self.secrets = secrets

    @classmethod
    def describe(cls):
        return {
            "name": cls.name,
            "auth": cls.auth,
            "requirements": cls.requirements,
            "optional_secrets": cls.optional_secrets,
            "config_fields": cls.config_fields,
            "operations": {k: asdict(v) for k, v in cls.operations.items()},
            "inbound": cls.inbound,
            "automatic_reply": cls.automatic_reply,
            "note": cls.note,
            "status": cls.status,
            "base_scopes": cls.base_scopes,
            "protocol": "HTTPS",
        }

    def validate(self):
        if self.record["auth"] not in self.auth:
            raise AdapterError("Unsupported authorization method")
        required = self.requirements[self.record["auth"]]
        if any(not self.secrets.get(k) for k in required):
            raise AdapterError("Required credential fields: " + ", ".join(required))
        if set(self.secrets) - set(required) - set(self.optional_secrets):
            raise AdapterError("Unexpected credential fields")
        if set(self.config) - {
            "operations",
            "route_agent",
            "writeback",
            "expected_identity",
            *self.config_fields,
        }:
            raise AdapterError("Unknown connection options")
        if redact(self.config) != self.config:
            raise AdapterError("Credentials must go in the encrypted fields")
        for k, v in self.config.items():
            if k == "operations":
                if not isinstance(v, list) or not all(
                    isinstance(x, str) and x in self.operations for x in v
                ):
                    raise AdapterError("Unknown operation in connection permissions")
            elif k == "writeback":
                if type(v) is not bool:
                    raise AdapterError("Invalid writeback setting")
            elif not isinstance(v, str) or not v.strip() or len(v) > 512:
                raise AdapterError("Invalid configuration value")

    def scopes(self):
        result = set(self.base_scopes)
        for action in self.config.get("operations", []):
            result.update(self.operations[action].scopes)
        return sorted(result)

    def authorization(self):
        return {}

    @staticmethod
    def oauth_declined(error):
        """Return safe guidance without reflecting a provider's raw callback."""
        return "Authorization declined"

    def oauth_data(self, data):
        if not data.get("access_token"):
            raise AdapterError("No access token returned. Check OAuth settings.", auth=True)
        return {
            k: data[k] for k in ("access_token", "refresh_token", "expires_in", "scope") if k in data
        }

    def headers(self):
        token = self.secrets.get("access_token")
        if not token:
            raise AdapterError("Complete authorization first", auth=True)
        return {"Authorization": "Bearer " + token}

    async def api(self, method, path, **kw):
        return await request(method, self.api_base + path, headers=self.headers(), **kw)

    def check_operation(self, operation, params):
        if operation not in self.config.get("operations", []) or operation not in self.operations:
            raise AdapterError("Operation not granted to this connection")
        self.operations[operation].validate(params)
        return self.operations[operation]

    async def probe(self):
        raise AdapterError("Connection test not implemented")

    async def perform(self, operation, params):
        raise AdapterError("Unsupported operation")

    def verify(self, headers, body):
        raise AdapterError("No inbound event handler configured")

    def normalize(self, headers, body):
        raise AdapterError("No inbound mapping")

    def writeback(self, source, text):
        raise AdapterError("No writeback mapping for this event")

    def reply_permission(self, operation, params):
        """The existing read grant needed to inspect this kind of reply."""
        return None

    async def check_reply(self, action):
        """Compare the saved receipt with the original object, without returning its body."""
        raise AdapterError("Reply verification is unavailable for this operation")
