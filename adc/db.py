"""Small SQLite unit of work. Dynamic SQL identifiers are internal constants only."""

import hashlib
import json
import os
import secrets
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

from .config import Settings, private_write
from .security import Vault, digest, json_text, now, require

SCHEMA_VERSION = 21
JSON_FIELDS = set(
    """policy scopes labels resources adapters config capabilities models permissions
checkpoint source_json result evidence usage recipients data types params response payload redirects
snapshot operations material estimate bindings""".split()
)


def encode(value):
    if isinstance(value, dict | list):
        return json_text(value)
    return value


def row_factory(cursor, row):
    record = {}
    for (name, *_), value in zip(cursor.description, row, strict=True):
        if value is not None and name in JSON_FIELDS:
            value = json.loads(value)
        record[name] = value
    return record


class Tx:
    def __init__(self, db: sqlite3.Connection, settings: Settings, vault: Vault | None = None):
        self.db = db
        self.vault = vault
        self.settings = settings
        self.lease_seconds = settings.lease_seconds
        self.mcp_resource = settings.mcp_base + "/mcp"

    def sql(self, statement: str, *params):
        return self.db.execute(statement, tuple(map(encode, params)))

    def one(self, statement: str, *params):
        return self.sql(statement, *params).fetchone()

    def all(self, statement: str, *params):
        return self.sql(statement, *params).fetchall()

    def get(self, table: str, project: str, key: str):
        record = self.one(f"SELECT * FROM {table} WHERE project_id=? AND id=?", project, key)
        require(record, "Resource not found in this project", 404)
        return record

    def add(self, table: str, **fields):
        self.sql(
            f"INSERT INTO {table} ({','.join(fields)}) VALUES ({','.join('?' for _ in fields)})",
            *fields.values(),
        )
        return fields

    def edit(self, table: str, key: str, **fields):
        self.sql(
            f"UPDATE {table} SET {','.join(f'{name}=?' for name in fields)} WHERE id=?",
            *fields.values(),
            key,
        )

    def meta(self, key: str, default=None):
        r = self.one("SELECT value FROM meta WHERE key=?", key)
        return json.loads(r["value"]) if r else default

    def set_meta(self, key: str, value):
        self.sql("INSERT OR REPLACE INTO meta VALUES (?,?)", key, json_text(value))


@contextmanager
def control_lock(home: Path):
    """Keep one live scheduler, schema upgrade or activation per state directory."""
    fd = os.open(home / "control.lock", os.O_RDWR | os.O_CREAT, 0o600)
    try:
        try:
            if os.name == "nt":
                import msvcrt

                msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise ValueError(
                "Cannot take the ADC control lock. Stop the other server or verify local filesystem locks."
            ) from None
        yield
    finally:
        os.close(fd)


class Store:
    def __init__(self, settings: Settings):
        self.settings = settings
        key = settings.prepare()
        self.vault = Vault(key)
        self.path = settings.database
        with self.connection() as db:
            db.execute("PRAGMA journal_mode=WAL")
            version = db.execute("PRAGMA user_version").fetchone()["user_version"]
            if version > SCHEMA_VERSION:
                raise ValueError("Database needs newer ADC software")
            if version and Tx(db, settings).meta("key_fingerprint") not in (
                None,
                digest(key),
            ):
                raise ValueError("The supplied master key does not match this database")
            if version < SCHEMA_VERSION:
                with control_lock(settings.home):
                    version = db.execute("PRAGMA user_version").fetchone()["user_version"]
                    for i in range(version + 1, SCHEMA_VERSION + 1):
                        migration = Path(__file__).parent / "migrations" / f"{i:03}.sql"
                        db.executescript("BEGIN IMMEDIATE;\n" + migration.read_text() + "\nCOMMIT;")
        with self.tx() as tx:
            if tx.meta("key_fingerprint") not in (None, digest(key)):
                raise ValueError("The supplied master key does not match this database")
            tx.set_meta("key_fingerprint", digest(key))
            if not tx.one("SELECT 1 FROM users LIMIT 1"):
                if settings.setup_code:
                    if len(settings.setup_code) < 16:
                        raise ValueError("ADC_SETUP_CODE must have at least 16 characters")
                elif not self.setup_file.exists():
                    private_write(self.setup_file, secrets.token_urlsafe(24).encode())

    @property
    def setup_file(self):
        return self.settings.home / "setup-code"

    def setup_code(self):
        return self.settings.setup_code or self.setup_file.read_text().strip()

    @contextmanager
    def connection(self):
        db = sqlite3.connect(self.path, timeout=10, isolation_level=None)
        try:
            db.row_factory = row_factory
            db.execute("PRAGMA foreign_keys=ON")
            db.execute("PRAGMA synchronous=FULL")
            yield db
        finally:
            db.close()

    @contextmanager
    def tx(self, *, write=True):
        with self.connection() as db:
            db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            try:
                yield Tx(db, self.settings, self.vault)
                db.commit()
            except BaseException:
                db.rollback()
                raise

    def snapshot(self, destination: Path):
        # Only publish a complete standalone file. Never replace an earlier snapshot.
        with TemporaryDirectory(prefix=".snapshot-", dir=destination.parent) as directory:
            staged = Path(directory) / "snapshot.sqlite3"
            private_write(staged, b"")
            with self.connection() as db:
                out = sqlite3.connect(staged)
                try:
                    db.backup(out)
                    out.execute("PRAGMA journal_mode=DELETE")
                    verify(out)
                finally:
                    out.close()
            with staged.open("rb") as stream:
                checksum = hashlib.file_digest(stream, "sha256").hexdigest()
                os.fsync(stream.fileno())
            destination.hardlink_to(staged)
            if os.name == "posix":
                fd = os.open(destination.parent, os.O_RDONLY | os.O_DIRECTORY)
                try:
                    os.fsync(fd)
                finally:
                    os.close(fd)
        return {
            "file": destination.name,
            "bytes": destination.stat().st_size,
            "sha256": checksum,
            "at": now(),
        }


def verify(db):
    if (
        db.execute("PRAGMA integrity_check").fetchone()[0] != "ok"
        or db.execute("PRAGMA foreign_key_check").fetchone()
        or not (0 < db.execute("PRAGMA user_version").fetchone()[0] <= SCHEMA_VERSION)
    ):
        raise ValueError("Invalid or incompatible ADC snapshot")
