"""Gateway-only configuration and SQLite state. Never open an ADC control database here."""

import json
import os
import re
import secrets
import sqlite3
from contextlib import closing, contextmanager
from dataclasses import asdict, dataclass, field
from pathlib import Path
from urllib.parse import urlsplit

from ..config import LOOPBACK, private_write, valid_origin
from ..security import digest, json_text, now
from .policy import SCOPES, binding

CALLBACK = "https://vertexaisearch.cloud.google.com/oauth-redirect"
CONFIG = Path("/etc/adc-gemini-mcp")
STATE = Path("/var/lib/adc-gemini-mcp/authorization.db")


@dataclass(frozen=True)
class Profile:
    origin: str
    client_id: str
    secret_hash: str = field(repr=False)
    project: str
    coordinator: str
    executor: str

    def __post_init__(self):
        if (
            not valid_origin(self.origin).startswith("https://")
            or urlsplit(self.origin).hostname in LOOPBACK
            or not re.fullmatch("[A-Za-z0-9._~-]{1,200}", self.client_id)
            or not re.fullmatch("[a-f0-9]{64}", self.secret_hash)
            or not re.fullmatch("prj_[0-9a-f]{32}", self.project)
            or any(not re.fullmatch("agt_[0-9a-f]{32}", x) for x in (self.coordinator, self.executor))
            or self.coordinator == self.executor
        ):
            raise ValueError("Check the Gemini HTTPS origin, client and organization identifiers")

    @property
    def fingerprint(self):
        return digest(json_text([asdict(self), CALLBACK, SCOPES]))

    @property
    def pin(self):
        return binding(self.project, self.coordinator, self.executor)

    @classmethod
    def load(cls, directory):
        path = directory / "gateway.json"
        if path.stat().st_mode & 0o027:
            raise ValueError("Protect gateway.json with mode 0640 or 0600")
        return cls(**json.loads(path.read_bytes()))

    @classmethod
    def create(cls, directory, client_file, origin, project, coordinator, executor):
        secret = secrets.token_urlsafe(40)
        client_id = "gemini-" + secrets.token_hex(16)
        profile = cls(origin, client_id, digest(secret), project, coordinator, executor)
        dest = directory / "gateway.json"
        if client_file.exists() or dest.exists() or client_file.resolve() == dest.resolve():
            raise ValueError("Use new paths for the Gemini client and profile")
        private_write(client_file, json_text({"client_id": client_id, "client_secret": secret}).encode())
        private_write(dest, json_text(asdict(profile)).encode())
        return {
            "profile": str(dest),
            "client_file": str(client_file),
            "mcp": origin + "/mcp",
            "scopes": SCOPES,
        }


def read_key(directory):
    path = directory / "core.key"
    if path.stat().st_mode & 0o027:
        raise ValueError("Protect core.key with mode 0640 or 0600")
    key = path.read_text().strip()
    if not re.fullmatch(r"adc_agent_[A-Za-z0-9_-]{43}", key):
        raise ValueError("Use the dedicated ADC agent key")
    return key


# Keep the existing gateway's columns, SHA-256 format and absolute expirations.
TABLES = {
    "consent": "ref TEXT PRIMARY KEY, csrf TEXT NOT NULL, state TEXT NOT NULL, challenge TEXT NOT NULL, expires INTEGER NOT NULL, approved INTEGER NOT NULL DEFAULT 0",
    "codes": "hash TEXT PRIMARY KEY, challenge TEXT NOT NULL, expires INTEGER NOT NULL",
    "grants": "family TEXT PRIMARY KEY, access TEXT UNIQUE, refresh TEXT UNIQUE, access_until INTEGER, refresh_until INTEGER",
}
EXPIRES = {
    "consent": "expires",
    "codes": "expires",
    "grants": "refresh_until",
    "used_refresh": "expires",
}


class State:
    def __init__(self, path, profile, *, adopt=False):
        self.path = path
        self.profile = profile
        if path.is_symlink() or path.parent.stat().st_mode & 0o077:
            raise ValueError("Use a dedicated private Gemini state directory (0700)")
        if not path.exists():
            if adopt:
                raise ValueError("No legacy gateway state to adopt")
            private_write(path, b"")
        with self.transaction(initial=True) as db:
            tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if not tables:
                if adopt:
                    raise ValueError("No legacy gateway state to adopt")
                for name, ddl in TABLES.items():
                    db.execute(f"CREATE TABLE {name} ({ddl})")
            elif tables == set(TABLES):
                if not adopt:
                    raise ValueError("Confirm the previous gateway profile and adopt its database first")
            elif tables != set(TABLES) | {"binding", "used_refresh"} or adopt:
                raise ValueError("Unexpected gateway state or already adopted")
            for name, ddl in TABLES.items():
                columns = [x[1] for x in db.execute(f"PRAGMA table_info({name})")]
                if columns != [k.split()[0] for k in ddl.split(",")]:
                    raise ValueError("Incompatible Gemini state")
            if "binding" not in tables:
                if adopt and any(
                    db.execute(f"SELECT 1 FROM {t} WHERE expires>?", (now(),)).fetchone()
                    for t in ("codes", "consent")
                ):
                    raise ValueError("Complete the pending authorization before adopting")
                db.execute("CREATE TABLE binding (fingerprint TEXT PRIMARY KEY)")
                db.execute("INSERT INTO binding VALUES (?)", (profile.fingerprint,))
                db.execute(
                    "CREATE TABLE used_refresh (hash TEXT PRIMARY KEY, family TEXT NOT NULL, expires INTEGER NOT NULL)"
                )
            self.verify(db)
        os.chmod(path, 0o600)

    def verify(self, db):
        if db.execute("SELECT fingerprint FROM binding").fetchall() != [(self.profile.fingerprint,)]:
            raise ValueError("Gemini authorization state belongs to a different client or binding")

    @contextmanager
    def transaction(self, *, initial=False, write=True):
        with (
            closing(
                sqlite3.connect(self.path.resolve().as_uri() + "?mode=rw", uri=True, timeout=4)
            ) as db,
            db,
        ):
            db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            if not initial:
                self.verify(db)
                if write:
                    for name, column in EXPIRES.items():
                        db.execute(f"DELETE FROM {name} WHERE {column}<=?", (now(),))
            yield db

    def valid(self, bearer):
        with self.transaction(write=False) as db:
            return bool(
                db.execute(
                    "SELECT 1 FROM grants WHERE access=? AND access_until>? AND refresh_until>?",
                    (digest(bearer), now(), now()),
                ).fetchone()
            )

    def manage(self, operation, ref=None):
        with self.transaction(write=operation != "status") as db:
            if operation == "status":
                return {
                    "requests": [
                        dict(ref=r, expires=t, approved=bool(a))
                        for r, t, a in db.execute(
                            "SELECT ref,expires,approved FROM consent WHERE expires>?", (now(),)
                        )
                    ],
                    "grants": [
                        dict(family=f, access_until=a, refresh_until=r)
                        for f, a, r in db.execute(
                            "SELECT family,access_until,refresh_until FROM grants WHERE refresh_until>?",
                            (now(),),
                        )
                    ],
                }
            if operation == "approve":
                changed = db.execute(
                    "UPDATE consent SET approved=1 WHERE ref=? AND expires>? AND approved=0",
                    (ref, now()),
                )
            elif operation == "revoke":
                changed = db.execute("DELETE FROM grants WHERE family=?", (ref,))
            else:
                raise ValueError("Unknown operation")
            if not changed.rowcount:
                raise ValueError("No matching live request or grant")
            return {"operation": operation, "changed": True}
