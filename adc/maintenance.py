"""Instance maintenance: consistent snapshots and a fenced restore path."""

import asyncio
import hashlib
import json
import os
import re
import sqlite3
import stat
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory

from fastapi import APIRouter, Depends, Request

from .accounts import current_user
from .adapters import interrupt_actions
from .config import Settings, private_write
from .db import SCHEMA_VERSION, Store, control_lock, verify
from .events import emit
from .identity import Actor
from .models import Maintenance
from .orchestrator import request_approval, transition
from .security import digest, now, require, uid

router = APIRouter(prefix="/api/v1/maintenance")
SNAPSHOT_NAME = re.compile(r"(?:manual|scheduled)-[0-9]{8}T[0-9]{6}Z-[a-f0-9]{8}\.sqlite3")


def audit(tx, source, event, **data):
    for p in tx.all("SELECT id FROM projects"):
        emit(tx, p["id"], source, event, **data)


def snapshot(store, actor="system", scheduled=False):
    path = store.settings.home / "backups"
    path.mkdir(mode=0o700, exist_ok=True)
    if path.is_symlink() or path.stat().st_mode & 0o077:
        raise ValueError("Protect the backups directory with mode 0700")
    with control_lock(path):
        return create_snapshot(store, path, actor, scheduled)


def create_snapshot(store, path, actor, scheduled):
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    prefix = "scheduled" if scheduled else "manual"
    target = path / f"{prefix}-{stamp}-{uid('db')[-8:]}.sqlite3"
    result = store.snapshot(target)
    with store.tx() as tx:
        tx.set_meta("last_backup", result)
        tx.sql("DELETE FROM meta WHERE key='backup_verification'")
        audit(tx, actor, "backup.completed", **result)
        keep = tx.meta("maintenance", {}).get("retain", 7)
    if scheduled:
        older = [
            f
            for f in path.glob("scheduled-*.sqlite3")
            if f != target and SNAPSHOT_NAME.fullmatch(f.name) and f.is_file() and not f.is_symlink()
        ]
        for old in sorted(older, key=lambda f: f.stat().st_mtime_ns, reverse=True)[keep - 1 :]:
            old.unlink()
    return result


async def due_backup(store):
    with store.tx(write=False) as tx:
        hours = tx.meta("maintenance", {}).get("backup_hours", 0)
        last = tx.meta("last_backup", {}).get("at", 0)
    if hours and last + hours * 3600 <= now():
        await asyncio.to_thread(snapshot, store, "system", True)


def restore(source: Path, keyfile: Path, target: Path, *, sha256=None):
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
        if sha256 is not None:
            source = checked_copy(source, sha256, staging)
        restore_staged(source, keyfile, staging)
        (target / "master.key").hardlink_to(staging / "master.key")
        (target / "control.sqlite3").hardlink_to(staging / "control.sqlite3")


def checked_copy(source, expected, staging):
    """Restore only the bytes checked against a trusted, independent digest."""
    if not re.fullmatch(r"[A-Fa-f0-9]{64}", expected):
        raise ValueError("Expected a SHA-256 digest of 64 hexadecimal characters")
    fd = os.open(source, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0))
    copy = staging / "checked.sqlite3"
    checksum = hashlib.sha256()
    with os.fdopen(fd, "rb") as stream:
        mode = os.fstat(stream.fileno()).st_mode
        if not stat.S_ISREG(mode) or mode & 0o077:
            raise ValueError("Use a private snapshot file with mode 0600")
        private_write(copy, b"")
        with copy.open("wb") as output:
            while chunk := stream.read(1024 * 1024):
                checksum.update(chunk)
                output.write(chunk)
    if checksum.hexdigest() != expected.lower():
        raise ValueError("Snapshot SHA-256 mismatch")
    return copy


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
        # A snapshot may predate a return to the source. Global activation must
        # never restore ownership of an open reservation by itself.
        tx.sql("UPDATE pilots SET paused_at=? WHERE status IN ('reserved','active')", now())
        tx.sql("UPDATE credentials SET revoked_at=? WHERE revoked_at IS NULL", now())
        tx.sql("DELETE FROM gemini_bindings")
        tx.sql("DELETE FROM oauth_states")
        tx.sql("UPDATE workers SET heartbeat=NULL")
        tx.sql("UPDATE agents SET last_seen=NULL")
        interrupt_actions(tx, restore=True)
        tx.sql(
            "UPDATE approvals SET status='withdrawn',decided_at=? "
            "WHERE action_id IS NOT NULL AND status='pending'",
            now(),
        )
        tx.sql(
            "UPDATE actions SET status='cancelled', updated_at=?, "
            "error='Restored snapshot. Review before requesting a new operation.' "
            "WHERE status='awaiting_approval'",
            now(),
        )
        # Renewing an ordinary webhook after activation must not replay an old outbox.
        tx.sql(
            "UPDATE deliveries SET status='cancelled',last_error='Restored snapshot' "
            "WHERE status IN ('pending','retry','sending')"
        )
        tx.sql("UPDATE subscriptions SET status='expired' WHERE status='active'")
        # Recovery needs a fresh route decision. Historical notes must not wake a client.
        tx.sql(
            "UPDATE alert_routes SET enabled=0,peers=0,decisions=0,blockers=0,completions=0,push=0,"
            "last_checked=NULL,requested_host=NULL,requested_at=NULL"
        )
        tx.sql("UPDATE alerts SET retired_at=? WHERE retired_at IS NULL", now())
        tx.sql("DELETE FROM meta WHERE key IN ('last_backup','backup_verification')")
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


def backup_state(home, latest, receipt):
    """Fast inventory only. Check the digest and rehearse restore on explicit request."""
    if not latest:
        return {"state": "none"}
    if not SNAPSHOT_NAME.fullmatch(latest["file"]):
        return {"state": "unsafe"}
    item = home / "backups" / latest["file"]
    result = {**latest, "state": "unsafe"}
    try:
        directory = item.parent.lstat()
        if not stat.S_ISDIR(directory.st_mode) or directory.st_mode & 0o077:
            return result
        current = item.lstat()
        if not stat.S_ISREG(current.st_mode) or current.st_mode & 0o077:
            return result
    except FileNotFoundError:
        return {**result, "state": "missing"}
    except OSError:
        return result
    if current.st_size != latest["bytes"]:
        return {**result, "state": "changed"}
    result["state"] = "unverified"
    if receipt and receipt.get("sha256") == latest["sha256"]:
        if not receipt["ok"]:
            result["state"] = "failed"
        elif receipt["ctime_ns"] != current.st_ctime_ns:
            result["state"] = "changed"
        else:
            result.update(state="verified", verified_at=receipt["at"])
    return result


def rehearse(source, keyfile, sha256, *, directory=None):
    """Prove a particular snapshot can be restored. Never start a worker or socket."""
    with TemporaryDirectory(prefix=".adc-drill-", dir=directory) as work:
        target = Path(work) / "recovery"
        restore(source, keyfile, target, sha256=sha256)
        restored = Store(Settings(target, run_background=False))
        with restored.tx(write=False) as tx:
            checks = [
                "SELECT 1 FROM credentials WHERE revoked_at IS NULL",
                "SELECT 1 FROM oauth_states",
                "SELECT 1 FROM workers WHERE heartbeat IS NOT NULL",
                "SELECT 1 FROM projects WHERE automation=1",
                "SELECT 1 FROM pilots WHERE status IN ('reserved','active') AND paused_at IS NULL",
                "SELECT 1 FROM subscriptions WHERE status='active'",
                "SELECT 1 FROM deliveries WHERE status IN ('pending','retry','sending')",
                "SELECT 1 FROM actions WHERE status IN ('queued','sending','receipt_ready','awaiting_approval')",
                "SELECT 1 FROM runs WHERE ended_at IS NULL",
                "SELECT 1 FROM tasks WHERE ownership='local' AND status IN "
                "('queued','blocked','dispatched','accepted','running','cancelling')",
            ]
            if not tx.meta("fenced") or any(tx.one(sql) for sql in checks):
                raise ValueError("Restore checks failed. Keep the replacement offline.")
            return {
                "ok": True,
                "fenced": True,
                "schema": SCHEMA_VERSION,
                "sha256": sha256.lower(),
                "at": now(),
                "counts": {
                    table: tx.one(f"SELECT count(*) AS n FROM {table}")["n"]
                    for table in ("projects", "tasks", "sessions", "workers")
                },
            }


def verify_latest(store, actor="host"):
    home = store.settings.home
    with store.tx(write=False) as tx:
        require(not tx.meta("fenced"), "A restored instance is fenced", 423)
        latest = tx.meta("last_backup")
    state = backup_state(home, latest, None)["state"]
    require(state not in {"none", "unsafe", "missing"}, "Create a private local snapshot first")
    source = home / "backups" / latest["file"]
    key = store.settings.key_file or home / "master.key"
    with control_lock(source.parent):
        try:
            before = source.lstat().st_ctime_ns
            report = rehearse(source, key, latest["sha256"], directory=home)
            if before != source.lstat().st_ctime_ns:
                raise ValueError("Snapshot changed during verification")
            receipt = {**report, "ctime_ns": before}
        except (OSError, sqlite3.Error, ValueError, KeyError, TypeError, IndexError):
            report = receipt = {"ok": False, "sha256": latest["sha256"], "at": now()}
        with store.tx() as tx:
            require(tx.meta("last_backup") == latest, "A new snapshot is available. Verify it instead.")
            tx.set_meta("backup_verification", receipt)
            audit(
                tx,
                actor,
                "backup.verified" if report["ok"] else "backup.verification_failed",
                file=latest["file"],
                sha256=latest["sha256"],
            )
        require(report["ok"], "Could not verify the snapshot. Check its digest, key and free space.")
        return report


@router.get("/status")
def status(request: Request, actor: Actor = Depends(current_user)):
    from .operations import report

    require(actor.admin, "Administrator required", 403)
    store = request.app.state.store
    with store.tx(write=False) as tx:
        return report(store.settings, tx)


@router.post("/verify-backup")
def verify_backup(request: Request, actor: Actor = Depends(current_user)):
    require(actor.admin, "Administrator required", 403)
    try:
        return verify_latest(request.app.state.store, actor.id)
    except (ValueError, OSError):
        require(False, "Snapshot operation unavailable. Check the backup directory or try later.")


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
    try:
        return snapshot(request.app.state.store, actor.id)
    except (ValueError, OSError, sqlite3.Error):
        require(False, "Snapshot unavailable. Check permissions, disk space or other maintenance.")
