"""Host-only configuration. Never send the environment to agents."""

import os
import secrets
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit


def valid_origin(s: str) -> str:
    url = urlsplit(s)
    if (
        not url.hostname
        or url.username
        or url.password
        or url.query
        or url.fragment
        or any(c.isspace() or ord(c) < 32 or c in "\\\\?#" for c in s)
        or url.port == 0
        or url.path not in ("", "/")
        or url.scheme not in ("http", "https")
        or (url.scheme != "https" and url.hostname not in {"localhost", "127.0.0.1", "::1"})
    ):
        raise ValueError("Use an HTTPS origin or HTTP on loopback")
    return s.rstrip("/")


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

    @classmethod
    def load(cls, port: int = 8787):
        def csv(name):
            return tuple(x.strip() for x in os.getenv(name, "").split(",") if x.strip())

        return cls(
            home=Path(os.getenv("ADC_HOME", ".adc")).expanduser().resolve(),
            origin=valid_origin(os.getenv("ADC_ORIGIN", f"http://127.0.0.1:{port}")),
            webhook_hosts=csv("ADC_WEBHOOK_HOSTS"),
            oauth_redirects=csv("ADC_MCP_REDIRECTS"),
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
