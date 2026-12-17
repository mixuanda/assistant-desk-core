"""Host-only renewal. The gateway never needs the ADC database or the vault key."""

import json
import os
import sqlite3
from contextlib import closing, contextmanager

from ..config import private_write
from ..db import SCHEMA_VERSION, Tx, row_factory
from ..events import emit
from ..identity import grant, issue
from ..security import digest, now, require
from ..transfer import host_owner
from .policy import SCOPES, active, bind, binding
from .state import read_key

DAY = 86400


@contextmanager
def transaction(cfg):
    # Avoid Store startup, migrations and access to the installation key from a restricted service.
    with closing(sqlite3.connect(cfg.database.as_uri() + "?mode=rw", uri=True, timeout=10)) as db, db:
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("PRAGMA synchronous=FULL")
        db.execute("BEGIN IMMEDIATE")
        require(db.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION, "Check ADC version")
        db.row_factory = row_factory
        tx = Tx(db, cfg)
        require(not tx.meta("fenced"), "Restored installation is fenced")
        yield tx


def sync(root):
    for path in (root / "private", root):
        fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


def reconcile(tx, root, spec):
    pid, agent, executor = (spec[k] for k in ("project", "coordinator", "executor"))
    pin = active(tx, tx.get("agents", pid, agent))
    require(pin and pin["executor_id"] == executor, "No matching live Gemini binding")
    key = tx.get("credentials", pid, pin["credential_id"])
    # A crash can leave the new file in place before SQLite commits. Trust only the live pin.
    previous = root / "private/adc.previous"
    if digest(read_key(root)) != key["hash"]:
        require(
            previous.is_file() and digest(previous.read_text().strip()) == key["hash"],
            "Core key does not match the active binding",
        )
        os.replace(previous, root / "core.key")
        sync(root)
    grant(tx, read_key(root), pid, gateway=binding(pid, agent, executor), touch=False)
    previous.unlink(missing_ok=True)
    (root / "private/adc.candidate").unlink(missing_ok=True)
    return key


def renew(cfg, profile, root, *, force=False):
    import fcntl

    spec = json.loads(profile.read_bytes())
    require(
        isinstance(spec, dict)
        and set(spec) == {"project", "coordinator", "executor"}
        and all(isinstance(v, str) for v in spec.values()),
        "Expected three Gemini identifiers",
    )
    private = root / "private"
    current = root / "core.key"
    candidate, previous = private / "adc.candidate", private / "adc.previous"
    require(
        not root.stat().st_mode & 0o027
        and not private.stat().st_mode & 0o077
        and all(not p.is_symlink() and p.stat().st_uid == os.geteuid() for p in (root, private, current))
        and all(not p.is_symlink() for p in (candidate, previous, private / "rotate.lock")),
        "Use a dedicated key directory owned by ADC and a private staging directory",
    )
    pid, agent, executor = (spec[k] for k in ("project", "coordinator", "executor"))
    with (private / "rotate.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        try:
            with transaction(cfg) as tx:
                old = reconcile(tx, root, spec)
                if not force and old["expires_at"] > now() + 14 * DAY:
                    return {"rotated": False, "expires_at": old["expires_at"]}
                owner = host_owner(tx, pid)
                new = issue(tx, "agent", agent, pid, SCOPES, "Gemini gateway", 90 * DAY)
                emit(
                    tx,
                    pid,
                    owner.id,
                    "credential.issued",
                    subject=agent,
                    credential=new["id"],
                    scopes=list(SCOPES),
                )
                bind(tx, owner, agent, executor, new["id"], old["id"])
                private_write(candidate, new["token"].encode())
                mode = current.stat().st_mode & 0o640
                if mode & 0o040:
                    require(
                        candidate.stat().st_gid == current.stat().st_gid,
                        "Check key directory group inheritance",
                    )
                candidate.chmod(mode)
                os.link(current, previous)
                sync(root)
                os.replace(candidate, current)
                sync(root)
                grant(tx, read_key(root), pid, gateway=binding(pid, agent, executor), touch=False)
        finally:
            if previous.exists() or candidate.exists():
                with transaction(cfg) as tx:
                    reconcile(tx, root, spec)
                sync(root)
    return {"rotated": True, "expires_at": new["expires_at"]}
