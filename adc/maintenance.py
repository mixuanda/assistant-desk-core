"""Instance maintenance: consistent snapshots and a fenced restore path."""

import asyncio
import json
import sqlite3
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory

from fastapi import APIRouter, Depends, Request

from .accounts import current_user
from .config import Settings, private_write
from .db import Store, control_lock, verify
from .events import emit
from .identity import Actor
from .models import Maintenance
from .orchestrator import request_approval, transition
from .security import digest, now, require, uid

router = APIRouter(prefix="/api/v1/maintenance")


def audit(tx, source, event, **data):
    for p in tx.all("SELECT id FROM projects"):
        emit(tx, p["id"], source, event, **data)


def snapshot(store, actor="system", scheduled=False):
    path = store.settings.home / "backups"
    path.mkdir(mode=0o700, exist_ok=True)
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    prefix = "scheduled" if scheduled else "manual"
    target = path / f"{prefix}-{stamp}-{uid('db')[-8:]}.sqlite3"
    result = store.snapshot(target)
    with store.tx() as tx:
        tx.set_meta("last_backup", result)
        audit(tx, actor, "backup.completed", **result)
        keep = tx.meta("maintenance", {}).get("retain", 7)
    if scheduled:
        for old in sorted(path.glob("scheduled-*.sqlite3"), reverse=True)[keep:]:
            old.unlink()
    return result


async def due_backup(store):
    with store.tx(write=False) as tx:
        hours = tx.meta("maintenance", {}).get("backup_hours", 0)
        last = tx.meta("last_backup", {}).get("at", 0)
    if hours and last + hours * 3600 <= now():
        await asyncio.to_thread(snapshot, store, "system", True)


def restore(source: Path, keyfile: Path, target: Path):
    if target.exists() and any(target.iterdir()):
        raise ValueError("Restore to a new or empty directory only")
    target.mkdir(mode=0o700, exist_ok=True, parents=True)
    if target.stat().st_mode & 0o077:
        raise ValueError("Use mode 0700 on the restore directory")
    if keyfile.stat().st_mode & 0o077:
        raise ValueError("Use a private recovery key with mode 0600")
    # Publish the database only after fencing, even if the process dies mid-restore.
    with TemporaryDirectory(prefix=".restoring-", dir=target) as work:
        staging = Path(work)
        restore_staged(source, keyfile, staging)
        (target / "master.key").hardlink_to(staging / "master.key")
        (target / "control.sqlite3").hardlink_to(staging / "control.sqlite3")


def restore_staged(source, keyfile, target):
    key = keyfile.read_bytes()
    if len(key) != 32 or not source.is_file():
        raise ValueError("Expected a matching backup file and key")
    original = sqlite3.connect(source.resolve().as_uri() + "?mode=ro", uri=True)
    try:
        verify(original)
        fingerprint = json.loads(
            original.execute("SELECT value FROM meta WHERE key='key_fingerprint'").fetchone()[0]
        )
        if fingerprint != digest(key):
            raise ValueError("Backup and key do not match")
        private_write(target / "master.key", key)
        private_write(target / "control.sqlite3", b"")
        out = sqlite3.connect(target / "control.sqlite3")
        try:
            original.backup(out)
            verify(out)
        finally:
            out.close()
    finally:
        original.close()
    store = Store(Settings(target))
    with store.tx() as tx:
        tx.set_meta("fenced", True)
        tx.sql("UPDATE credentials SET revoked_at=? WHERE revoked_at IS NULL", now())
        tx.sql("DELETE FROM oauth_states")
        tx.sql("UPDATE workers SET heartbeat=NULL")
        tx.sql("UPDATE agents SET last_seen=NULL")
        tx.sql(
            "UPDATE actions SET status='uncertain',error='Restored snapshot. Verify upstream before replay.' "
            "WHERE status IN ('sending','queued')"
        )
        tx.sql("UPDATE subscriptions SET status='expired' WHERE status='active'")
        tx.sql("UPDATE projects SET automation=0,policy=json_set(policy,'$.automation',json('false'))")
        for task in tx.all(
            "SELECT * FROM tasks WHERE status IN ('queued','blocked','awaiting_approval') "
            "AND ownership='local'"
        ):
            # A restored review link must not bypass the post-restore owner decision.
            tx.sql(
                "UPDATE approvals SET status='withdrawn',decided_at=? WHERE task_id=? "
                "AND action_id IS NULL AND status='pending'",
                now(),
                task["id"],
            )
            request_approval(
                tx,
                Actor("system", "system", task["project_id"]),
                "founder",
                "Restored queue. Verify no later attempt exists on the prior owner.",
                task,
            )
            transition(
                tx, task, "system", "awaiting_approval", reason="Review restored work before dispatch."
            )
        for run in tx.all("SELECT * FROM runs WHERE ended_at IS NULL"):
            task = tx.get("tasks", run["project_id"], run["task_id"])
            tx.edit("runs", run["id"], ended_at=now(), status="interrupted", reason="Restored snapshot")
            transition(
                tx,
                task,
                "system",
                "interrupted",
                reason="Restored snapshot. Confirm the prior executor stopped.",
            )
        audit(tx, "system", "restore.fenced")
    with store.connection() as db:
        db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    with sqlite3.connect(store.path) as db:
        verify(db)
        if not json.loads(db.execute("SELECT value FROM meta WHERE key='fenced'").fetchone()[0]):
            raise ValueError("Restored database must be fenced")


def activate(store, note):
    with control_lock(store.settings.home), store.tx() as tx:
        if not tx.meta("fenced"):
            raise ValueError("This installation is already active")
        tx.set_meta("fenced", False)
        audit(tx, "host", "restore.activated", note=note)


@router.put("")
def configure(body: Maintenance, request: Request, actor: Actor = Depends(current_user)):
    require(actor.admin, "Administrator required", 403)
    with request.app.state.store.tx() as tx:
        tx.set_meta("maintenance", body.model_dump())
        audit(tx, actor.id, "maintenance.configured", settings=body.model_dump())
    return body


@router.post("/backup")
def backup(request: Request, actor: Actor = Depends(current_user)):
    require(actor.admin, "Administrator required", 403)
    return snapshot(request.app.state.store, actor.id)
