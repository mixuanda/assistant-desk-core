"""Host-only configuration. Never send the environment to agents."""

import os
import re
import secrets
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

from .mcp_policy import COMPANIONS, CONTACT_CALLBACKS, PERSONAL_CALLBACKS

LOOPBACK = {"localhost", "127.0.0.1", "::1"}
MODES = ("local", "tailscale", "cloudflare", "hybrid", "reverse-proxy")


def private_bridge():
    """Static stdio credentials must stay local, even with a partial host configuration."""
    return any(
        os.getenv(key)
        for key in (
            "ADC_MCP_PERSONAL_CLIENTS",
            "ADC_MCP_ORGANIZATION_PROJECT",
            "ADC_MCP_ORGANIZATION_DOT",
            "ADC_MCP_ORGANIZATION_DUET",
        )
    )


def callback_host(host):
    return (
        isinstance(host, str)
        and len(host) <= 253
        and "." in host
        and not host.split(".")[-1].isdigit()
        and all(
            re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label) for label in host.split(".")
        )
    )


def valid_origin(s: str) -> str:
    url = urlsplit(s)
    if (
        not url.hostname
        or url.username is not None
        or url.password is not None
        or url.query
        or url.fragment
        or not s.isascii()
        or any(c.isspace() or ord(c) < 32 or ord(c) == 127 or c in "\\?#%" for c in s)
        or url.netloc.endswith(":")
        or not re.fullmatch(r"[A-Za-z0-9.:\[\]-]+", url.netloc)
        or url.port == 0
        or url.path not in ("", "/")
        or url.scheme not in ("http", "https")
        or (url.scheme != "https" and url.hostname not in LOOPBACK)
    ):
        raise ValueError("Use an HTTPS origin or HTTP on loopback")
    host = f"[{url.hostname}]" if ":" in url.hostname else url.hostname
    if ":" not in host and any(
        not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label) for label in host.split(".")
    ):
        raise ValueError("Invalid origin hostname")
    port = url.port if url.port != {"http": 80, "https": 443}[url.scheme] else None
    normalized = host + (f":{url.port}" if url.port else "")
    if normalized != url.netloc.lower():
        raise ValueError("Invalid origin authority")
    return f"{url.scheme}://{host}" + (f":{port}" if port else "")


@dataclass(frozen=True)
class Settings:
    home: Path
    origin: str = "http://127.0.0.1:8787"
    webhook_hosts: tuple[str, ...] = ()
    oauth_redirects: tuple[str, ...] = ()
    lease_seconds: int = 45
    run_background: bool = True
    local_worker: bool = True
    setup_code: str | None = None
    key_file: Path | None = None
    mcp_origin: str = ""
    events_origin: str = ""
    worker_origin: str = ""
    network_mode: str = "auto"
    access_team: str = ""
    access_aud: str = ""
    mcp_aud: str = ""
    worker_aud: str = ""
    mcp_event_hosts: tuple[str, ...] = ()
    personal_clients: tuple[str, ...] = ()
    organization_project: str = ""
    organization_dot: str = ""
    organization_duet: str = ""

    def __post_init__(self):
        if not all(callback_host(host) for host in self.mcp_event_hosts):
            raise ValueError("Use exact lowercase receiver hostnames for ADC_MCP_EVENT_HOSTS")
        for name in ("origin", "mcp_origin", "events_origin", "worker_origin"):
            value = getattr(self, name)
            if value or name == "origin":
                object.__setattr__(self, name, valid_origin(value))
        # A request's Host field has no scheme. Ambiguity must fail at startup.
        routes = set(self.origins.values())
        if len({urlsplit(url).netloc for url in routes}) != len(routes):
            raise ValueError("Use distinct hostnames or ports for different origins")
        if self.network_mode not in (*MODES, "auto"):
            raise ValueError("Invalid ADC_NETWORK_MODE")
        if self.network_mode == "local" and any(urlsplit(o).hostname not in LOOPBACK for o in routes):
            raise ValueError("Local mode only accepts loopback origins")
        if self.network_mode == "hybrid" and (
            self.origin == self.mcp_base
            or not self.mcp_base.startswith("https://")
            or self.events_base != self.origin
            and not self.events_base.startswith("https://")
        ):
            raise ValueError("Hybrid mode needs separate HTTPS MCP and HTTPS for any remote events")
        if any((self.organization_project, self.organization_dot, self.organization_duet)):
            if (
                not re.fullmatch("prj_[0-9a-f]{32}", self.organization_project)
                or not all(
                    re.fullmatch("agt_[0-9a-f]{32}", x) for x in self.organization_contacts.values()
                )
                or self.organization_dot == self.organization_duet
                or self.personal_clients
                or self.oauth_redirects
                or self.mcp_event_hosts
                or self.network_mode != "hybrid"
                or urlsplit(self.origin).hostname not in LOOPBACK
                or urlsplit(self.mcp_base).hostname in LOOPBACK
                or self.worker_base != self.origin
                or self.events_base != self.origin
            ):
                raise ValueError(
                    "Organization contact requires one pilot project, two distinct agent IDs, "
                    "a loopback control origin and a dedicated hybrid HTTPS MCP origin. "
                    "Clear personal clients, additional redirects and event receiver hosts."
                )
        if self.personal_clients:
            if (
                self.oauth_redirects
                or len(set(self.personal_clients)) != len(self.personal_clients)
                or not set(self.personal_clients) <= PERSONAL_CALLBACKS.keys() | set(COMPANIONS.values())
                or any(
                    extra in self.personal_clients and vendor not in self.personal_clients
                    for vendor, extra in COMPANIONS.items()
                )
            ):
                raise ValueError(
                    "Use chatgpt (optionally dot) and/or cowork (optionally duet) once in "
                    "ADC_MCP_PERSONAL_CLIENTS. Clear ADC_MCP_REDIRECTS."
                )
            if (
                self.mcp_base in {self.origin, self.events_base, self.worker_base}
                or not self.mcp_base.startswith("https://")
                or urlsplit(self.mcp_base).hostname in LOOPBACK
            ):
                raise ValueError("Personal clients require a dedicated HTTPS MCP origin")
        if self.network_mode == "cloudflare" and (
            not self.origin.startswith("https://") or not self.access_aud
        ):
            raise ValueError("A Cloudflare dashboard needs an HTTPS origin and an Access audience")
        if (
            self.access_team == "replace-with-team-slug"
            or self.access_aud == "replace-with-dashboard-audience"
        ):
            raise ValueError("Replace both Cloudflare Access placeholders before startup")
        if self.worker_base != self.origin and self.worker_base in (self.mcp_base, self.events_base):
            raise ValueError("A dedicated worker origin cannot also serve MCP or callbacks")
        if self.access_team and not re.fullmatch(
            r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", self.access_team
        ):
            raise ValueError("ADC_CF_ACCESS_TEAM must be the team slug only")
        if bool(self.access_team) != bool(self.access_aud or self.mcp_aud or self.worker_aud):
            raise ValueError(
                "Configure the Cloudflare team and at least one application audience together"
            )
        for role, aud in self.audiences.items():
            if aud and (
                not re.fullmatch(r"[A-Za-z0-9_-]{1,256}", aud)
                or not self.origins[role].startswith("https://")
            ):
                raise ValueError("Cloudflare Access requires an HTTPS origin and a valid audience")
        if self.mcp_aud and self.mcp_base == self.origin and self.mcp_aud != self.access_aud:
            raise ValueError("Use a dedicated MCP origin for a separate Access policy")
        if self.worker_aud and self.worker_base == self.origin and self.worker_aud != self.access_aud:
            raise ValueError("Use a dedicated worker origin for a separate Access policy")

    @property
    def mcp_base(self):
        return self.mcp_origin or self.origin

    @property
    def organization_contacts(self):
        return {"dot": self.organization_dot, "duet": self.organization_duet}

    @property
    def mcp_redirects(self):
        if self.organization_project:
            return tuple(CONTACT_CALLBACKS.values())
        return (
            tuple(PERSONAL_CALLBACKS[p] for p in self.personal_clients if p in PERSONAL_CALLBACKS)
            or self.oauth_redirects
        )

    @property
    def private_mcp(self):
        return bool(
            (self.personal_clients or self.organization_project)
            and urlsplit(self.origin).hostname in LOOPBACK
        )

    @property
    def events_base(self):
        return self.events_origin or self.origin

    @property
    def worker_base(self):
        return self.worker_origin or self.origin

    @property
    def origins(self):
        return {
            "dashboard": self.origin,
            "mcp": self.mcp_base,
            "events": self.events_base,
            "worker": self.worker_base,
        }

    @property
    def audiences(self):
        return {
            "dashboard": self.access_aud,
            "mcp": self.mcp_aud or (self.access_aud if self.mcp_base == self.origin else ""),
            "worker": self.worker_aud or (self.access_aud if self.worker_base == self.origin else ""),
        }

    @classmethod
    def load(cls, port: int = 8787):
        def csv(name):
            return tuple(x.strip() for x in os.getenv(name, "").split(",") if x.strip())

        return cls(
            home=Path(os.getenv("ADC_HOME", ".adc")).expanduser().resolve(),
            origin=valid_origin(os.getenv("ADC_ORIGIN", f"http://127.0.0.1:{port}")),
            mcp_origin=os.getenv("ADC_MCP_ORIGIN", ""),
            events_origin=os.getenv("ADC_EVENTS_ORIGIN", ""),
            worker_origin=os.getenv("ADC_WORKER_ORIGIN", ""),
            network_mode=os.getenv("ADC_NETWORK_MODE", "auto"),
            access_team=os.getenv("ADC_CF_ACCESS_TEAM", ""),
            access_aud=os.getenv("ADC_CF_ACCESS_AUD", ""),
            mcp_aud=os.getenv("ADC_CF_MCP_AUD", ""),
            worker_aud=os.getenv("ADC_CF_WORKER_AUD", ""),
            webhook_hosts=csv("ADC_WEBHOOK_HOSTS"),
            mcp_event_hosts=csv("ADC_MCP_EVENT_HOSTS"),
            oauth_redirects=csv("ADC_MCP_REDIRECTS"),
            personal_clients=csv("ADC_MCP_PERSONAL_CLIENTS"),
            organization_project=os.getenv("ADC_MCP_ORGANIZATION_PROJECT", ""),
            organization_dot=os.getenv("ADC_MCP_ORGANIZATION_DOT", ""),
            organization_duet=os.getenv("ADC_MCP_ORGANIZATION_DUET", ""),
            local_worker=os.getenv("ADC_LOCAL_WORKER", "true").lower() == "true",
            setup_code=os.getenv("ADC_SETUP_CODE") or None,
            key_file=Path(os.environ["ADC_KEY_FILE"]).expanduser()
            if os.getenv("ADC_KEY_FILE")
            else None,
        )

    def prepare(self):
        self.home.mkdir(mode=0o700, parents=True, exist_ok=True)
        if self.home.stat().st_mode & 0o077:
            raise PermissionError("Use a private ADC_HOME directory (mode 0700)")
        key_path = self.key_file or self.home / "master.key"
        if not key_path.exists():
            if self.database.exists() or self.key_file:
                raise FileNotFoundError("Missing master key. Restore the matching key before startup.")
            private_write(key_path, secrets.token_bytes(32))
        key = key_path.read_bytes()
        if len(key) != 32 or key_path.stat().st_mode & 0o077:
            raise PermissionError("Expected a private 32-byte key file (mode 0600)")
        return key

    @property
    def database(self):
        return self.home / "control.sqlite3"


def private_write(path: Path, data: bytes):
    with os.fdopen(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
