"""Installation checks use only disposable state and offline provider fixtures."""

import hashlib
import json
import os
import sqlite3
import subprocess
import sys

import pytest
from conftest import external, post
from fastapi.testclient import TestClient

from adc import __version__, maintenance
from adc.config import Settings
from adc.db import Store, control_lock
from adc.events import emit
from adc.main import create_app
from adc.operations import offline_report
from adc.protocols import delivery
from adc.protocols.authorization import put_state
from adc.security import now, token

ROOT = "/api/v1/maintenance"
STATUS = ROOT + "/status"
VERIFY = ROOT + "/verify-backup"


def cli(home, *args, exit_code=0):
    result = subprocess.run(
        [sys.executable, "-m", "adc.cli", *map(str, args)],
        timeout=20,
        env={**{k: v for k, v in os.environ.items() if not k.startswith("ADC_")}, "ADC_HOME": str(home)},
        capture_output=True,
        text=True,
    )
    assert result.returncode == exit_code, (result.returncode, result.stderr)
    assert "Traceback" not in result.stderr
    return json.loads(result.stdout) if result.stdout else result.stderr


def test_admin_backup_and_rehearsal_are_distinct(client, tmp_path):
    c = client
    report = c.get(STATUS).json()
    assert report["checks"]["claimed"] and not report["ok"]
    assert report["backup"]["state"] == "none"
    assert c.post(VERIFY).status_code == 409
    snap = c.post(ROOT + "/backup").json()
    source = tmp_path / "backups" / snap["file"]
    assert source.stat().st_mode & 0o077 == 0
    assert hashlib.sha256(source.read_bytes()).hexdigest() == snap["sha256"]
    assert c.get(STATUS).json()["backup"]["state"] == "unverified"
    verified = c.post(VERIFY).json()
    assert verified["ok"] and verified["fenced"]
    assert verified["sha256"] == snap["sha256"] and verified["counts"]["projects"] == 1
    report = c.get(STATUS).json()
    assert report["ok"] and report["checks"]["snapshot"]
    assert report["backup"]["state"] == "verified" and "verified_at" in report["backup"]
    assert report["backup"] == offline_report(c.store.settings)["backup"]
    assert not list(tmp_path.glob(".adc-drill-*"))
    with c.store.tx(write=False) as tx:
        assert not tx.meta("fenced")
        assert tx.one("SELECT 1 FROM credentials WHERE revoked_at IS NULL")
        assert tx.one("SELECT 1 FROM events WHERE type='backup.verified'")
    assert c.post(ROOT + "/backup").json()["file"] != snap["file"]
    assert c.get(STATUS).json()["backup"]["state"] == "unverified"


def test_no_access_from_project_owner_or_agent(client):
    c = client
    _, key = external(c)
    auth = {"Authorization": "Bearer " + key}
    user = {"name": "projectowner", "password": "test owner passphrase"}
    assert c.put(c.p + "/members", json={**user, "role": "owner"}).is_success
    for path, method in [(STATUS, "get"), (ROOT + "/backup", "post"), (VERIFY, "post")]:
        assert getattr(c, method)(path, headers=auth).status_code == 403
    assert c.post("/api/v1/login", json=user).is_success
    assert c.get(c.p + "/members").is_success
    assert c.get(STATUS).status_code == 403
    assert c.post(VERIFY).status_code == 403
    assert c.post(ROOT + "/backup").status_code == 403


def test_changed_and_missing_snapshot_dismiss_previous_success(client, tmp_path):
    c = client
    snap = maintenance.snapshot(c.store)
    path = tmp_path / "backups" / snap["file"]
    maintenance.verify_latest(c.store)
    original = path.read_bytes()
    path.write_bytes(b"X" + original[1:])
    assert c.get(STATUS).json()["backup"]["state"] == "changed"
    assert c.post(VERIFY).status_code == 409
    assert c.get(STATUS).json()["backup"]["state"] == "failed"
    assert not list(tmp_path.glob(".adc-drill-*"))
    path.write_bytes(original)
    assert c.post(VERIFY).is_success
    path.chmod(0o644)
    assert c.get(STATUS).json()["backup"]["state"] == "unsafe"
    assert c.post(VERIFY).status_code == 409
    path.unlink()
    assert c.get(STATUS).json()["backup"]["state"] == "missing"
    target = tmp_path / "control.sqlite3"
    path.symlink_to(target)
    assert c.get(STATUS).json()["backup"]["state"] == "unsafe"
    assert c.post(VERIFY).status_code == 409
    assert c.get("/readyz").is_success


def test_lock_and_failure_never_publish_partial_snapshot(client, tmp_path, monkeypatch):
    c = client
    snap = maintenance.snapshot(c.store)
    folder = tmp_path / "backups"
    with control_lock(folder):
        assert c.post(ROOT + "/backup").status_code == 409
        assert c.post(VERIFY).status_code == 409

    def fail(*args):
        raise sqlite3.OperationalError("private diagnostic")

    monkeypatch.setattr("adc.db.verify", fail)
    reply = c.post(ROOT + "/backup")
    assert reply.status_code == 409 and "private diagnostic" not in reply.text
    assert [p.name for p in folder.glob("*.sqlite3")] == [snap["file"]]
    assert not list(folder.glob(".snapshot-*"))
    assert c.get(STATUS).json()["backup"]["file"] == snap["file"]


def test_private_backup_directory_and_snapshot_history(client, tmp_path):
    c = client
    directory = tmp_path / "backups"
    directory.mkdir()
    directory.chmod(0o755)
    assert c.post(ROOT + "/backup").status_code == 409
    directory.chmod(0o700)
    assert c.put(ROOT, json={"backup_hours": 1, "retain": 1}).is_success
    first = maintenance.snapshot(c.store)
    maintenance.snapshot(c.store, scheduled=True)
    last = maintenance.snapshot(c.store, scheduled=True)
    assert (directory / last["file"]).is_file()
    assert len(list(directory.glob("scheduled-*.sqlite3"))) == 1
    assert (directory / first["file"]).exists()
    with c.store.tx() as tx:
        tx.set_meta("last_backup", {**first, "at": now() - 3800})
    assert c.get(STATUS).json()["backup"]["overdue"]


def test_workers_report_expiry_login_and_version_without_credentials(client):
    c = client
    worker = post(c, "/workers", {"name": "Sample private worker"})
    assert c.get(STATUS).json()["workers"]["unpaired"] == 1
    paired = c.post("/api/v1/enroll", json={"code": worker["code"]}).json()
    payload = {
        "resources": {
            "platform": "test",
            "architecture": "test",
            "version": __version__,
            "cli_login": {"codex": True},
        },
        "adapters": ["codex"],
    }
    post(c, "/heartbeat", payload, paired["token"])
    response = c.get(STATUS)
    assert worker["name"] not in response.text
    assert paired["token"] not in response.text and paired["id"] not in response.text
    report = response.json()["workers"]
    assert report["earliest_expiry"] == paired["expires_at"]
    assert report["online"] == 1 and report["paired"] == 1 and not report["expiring"]
    assert c.get(c.p + "/workers").json()[0]["credential_expires_at"] == paired["expires_at"]
    with c.store.tx() as tx:
        tx.edit("credentials", paired["id"], expires_at=now() + 3600)
        tx.edit("workers", worker["id"], resources={"cli_login": {"codex": False}, "version": "old"})
    report = c.get(STATUS).json()
    assert report["workers"]["login_failed"] == report["workers"]["version_mismatch"] == 1
    assert not report["checks"]["workers"] and report["workers"]["expiring"] == 1
    with c.store.tx() as tx:
        tx.edit("credentials", paired["id"], revoked_at=now())
    assert c.get(STATUS).json()["workers"]["online"] == 0
    assert c.get(c.p + "/workers").json()[0]["credential_expires_at"] is None
    with c.store.tx() as tx:
        tx.edit("workers", worker["id"], enabled=False)
    assert c.get(STATUS).json()["checks"]["workers"]


def test_traffic_flag_for_active_sign_in_and_work(client):
    c = client
    agent, bearer = external(c)
    assert c.get(STATUS).json()["checks"]["quiet"]
    with c.store.tx() as tx:
        secret = put_state(tx, "consent", {"private": "hidden"})
    assert c.get(STATUS).json()["traffic"]["authorizations"] == 1
    assert secret not in c.get(STATUS).text and "hidden" not in c.get(STATUS).text
    post(c, "/tasks", {"title": "Review", "prompt": "test", "agent_id": agent})
    assert c.get(STATUS).json()["traffic"]["queued_tasks"] == 1
    post(c, "/claim", token=bearer)
    report = c.get(STATUS).json()
    assert report["traffic"]["active_runs"] == 1
    assert not report["checks"]["quiet"]
    maintenance.snapshot(c.store)
    assert maintenance.verify_latest(c.store)["counts"]["tasks"] == 1
    assert c.get(STATUS).json()["traffic"]["active_runs"] == 1


def test_restore_cancels_undelivered_webhooks_and_pending_writes(client, tmp_path):
    c = client
    agent, _ = external(c)
    sub = post(c, "/subscriptions", {"url": "https://events.example.org/sample", "agent_id": agent})
    conn = post(
        c,
        "/connections",
        {
            "name": "Demo",
            "provider": "slack",
            "auth": "bot",
            "boundary": "personal",
            "config": {"channel": "TEST", "operations": ["message.post"]},
            "secrets": {"access_token": token(), "signing_secret": token()},
        },
    )
    with c.store.tx() as tx:
        tx.edit("connections", conn["id"], status="connected")
        for state in ["sending", "pending", "retry", "dead", "delivered"]:
            event = emit(tx, c.pid, "test", "before.restore", recipients=[agent])
            tx.sql("UPDATE deliveries SET status=? WHERE event_id=?", state, event["id"])
    op = post(
        c,
        "/connections/" + conn["id"] + "/actions",
        {"operation": "message.post", "params": {"channel": "TEST", "text": "Sample"}},
        **{"Idempotency-Key": "before"},
    )
    assert op["status"] == "awaiting_approval"
    snapshot = maintenance.snapshot(c.store)
    dest = tmp_path / "restore"
    maintenance.restore(
        tmp_path / "backups" / snapshot["file"], tmp_path / "master.key", dest, sha256=snapshot["sha256"]
    )
    cfg = Settings(dest, run_background=False)
    copy = Store(cfg)
    with copy.tx() as tx:
        assert tx.get("actions", c.pid, op["id"])["status"] == "cancelled"
        assert (
            tx.one("SELECT status FROM approvals WHERE action_id=?", op["id"])["status"] == "withdrawn"
        )
        assert not tx.one("SELECT 1 FROM deliveries WHERE status IN ('pending','retry','sending')")
        assert tx.one("SELECT 1 FROM deliveries WHERE status='dead'")
        assert tx.one("SELECT 1 FROM deliveries WHERE status='delivered'")
        assert tx.get("subscriptions", c.pid, sub["id"])["status"] == "expired"
        assert tx.meta("last_backup") is None
    with TestClient(create_app(cfg), base_url=cfg.origin, headers={"X-ADC-Client": "test"}) as api:
        assert api.post(VERIFY).status_code == 423
    maintenance.activate(copy, "Disposable recovery drill")
    with TestClient(create_app(cfg), base_url=cfg.origin, headers={"X-ADC-Client": "test"}) as api:
        assert api.post(
            "/api/v1/login", json={"name": "owner", "password": "sample local passphrase"}
        ).is_success
        assert api.post(c.p + "/subscriptions/" + sub["id"] + "/renew", json={"days": 1}).is_success
        with copy.tx() as tx:
            assert delivery.reserve(tx) is None
            after = emit(tx, c.pid, "test", "after.restore", recipients=[agent])
            assert delivery.reserve(tx)[2]["id"] == after["id"]
    with c.store.tx(write=False) as tx:
        assert tx.get("actions", c.pid, op["id"])["status"] == "awaiting_approval"
        assert tx.get("subscriptions", c.pid, sub["id"])["status"] == "active"
        assert tx.one("SELECT 1 FROM deliveries WHERE status='pending'")


def test_cli_status_and_external_drill_are_isolated(client, tmp_path):
    c = client
    other = tmp_path / "absent"
    for command in ["status", "verify-backup", "backup"]:
        assert "No ADC database" in cli(other, command, exit_code=1)
        assert not other.exists()
    assert not cli(tmp_path, "status")["ok"]
    assert not cli(tmp_path, "status", "--check", exit_code=1)["checks"]["snapshot"]
    snap = cli(tmp_path, "backup")
    assert cli(tmp_path, "verify-backup")["sha256"] == snap["sha256"]
    assert cli(tmp_path, "status", "--check")["ok"]
    path = tmp_path / "backups" / snap["file"]
    key = tmp_path / "master.key"
    result = cli(other, "verify-backup", path, "--key", key, "--sha256", snap["sha256"])
    assert result["ok"] and result["fenced"] and not other.exists()
    assert "SHA-256 mismatch" in cli(
        other, "verify-backup", path, "--key", key, "--sha256", "0" * 64, exit_code=1
    )
    assert "together" in cli(other, "verify-backup", path, exit_code=1)
    assert not other.exists()
    wrong = tmp_path / "wrong"
    wrong.write_bytes(os.urandom(32))
    wrong.chmod(0o600)
    with pytest.raises(ValueError, match="do not match"):
        maintenance.rehearse(path, wrong, snap["sha256"])
    dest = tmp_path / "reject"
    with pytest.raises(ValueError, match="SHA-256"):
        maintenance.restore(path, key, dest, sha256="invalid")
    assert not list(dest.iterdir())
    assert c.get("/readyz").is_success


@pytest.mark.parametrize(
    "content",
    [b"age1bad", b"age1" + b"q" * 2049, b"private-example", b"age1" + b"a" * 58 + b"\nextra", b"\xff"],
)
def test_export_rejects_non_public_input_without_reflecting_it(tmp_path, content):
    from adc.backup_export import read_recipient

    path = tmp_path / "recipient"
    path.write_bytes(content)
    with pytest.raises(ValueError, match="native age public") as raised:
        read_recipient(path)
    assert "private-example" not in str(raised.value)


def test_export_needs_fresh_proof_and_will_not_overwrite(client, tmp_path, monkeypatch):
    from fastapi import HTTPException

    from adc import backup_export

    c = client
    recipient = tmp_path / "recipient"
    recipient.write_text("age1" + "q" * 58 + "\n")
    assert len(backup_export.read_recipient(recipient)) == 62
    recipient.write_text("age1pq1" + "q" * 1952 + "\n")
    assert len(backup_export.read_recipient(recipient)) == 1959
    target = tmp_path / "new.age"
    snap = maintenance.snapshot(c.store)

    def publish(checksum=snap["sha256"]):
        return backup_export.export_backup(c.store, recipient, checksum, target)

    with pytest.raises(HTTPException, match="verify-backup"):
        publish()
    maintenance.verify_latest(c.store)
    with pytest.raises(HTTPException, match="digest"):
        publish("0" * 64)
    monkeypatch.setattr("adc.backup_export.shutil.which", lambda binary: None)
    with pytest.raises(ValueError, match="Install the age"):
        publish()
    assert not target.exists()

    def encode(source, ciphertext, public):
        assert source.read_bytes() == (tmp_path / "backups" / snap["file"]).read_bytes()
        assert source.stat().st_mode & 0o077 == 0 and public == recipient.read_text().strip()
        ciphertext.write_bytes(b"synthetic cipher stream")
        ciphertext.chmod(0o600)
        return hashlib.sha256(ciphertext.read_bytes()).hexdigest()

    monkeypatch.setattr(backup_export, "encrypt", encode)
    result = publish()
    assert result["snapshot_sha256"] == snap["sha256"]
    assert result["encrypted_sha256"] == hashlib.sha256(target.read_bytes()).hexdigest()
    assert not list(tmp_path.glob(".export-*")) and not list(tmp_path.glob(".cipher-*"))
    assert target.stat().st_mode & 0o077 == 0
    with pytest.raises(ValueError, match="new output"):
        publish()
    target.unlink()
    maintenance.snapshot(c.store)
    with pytest.raises(HTTPException, match="verify-backup"):
        publish()


def test_wrong_export_output_never_reaches_destination(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from adc.backup_export import encrypt

    data = tmp_path / "snapshot"
    data.write_text("synthetic backup bytes")
    monkeypatch.setattr("adc.backup_export.shutil.which", lambda name: "sample-age")

    def bad_binary(command, **kwargs):
        assert command == ["sample-age", "--encrypt", "--recipient", "sample-recipient"]
        kwargs["stdout"].write(b"not an age file")
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr("adc.backup_export.subprocess.run", bad_binary)
    with pytest.raises(ValueError, match="Unexpected age"):
        encrypt(data, tmp_path / "temporary-output", "sample-recipient")


def test_unpaired_node_cannot_receive_new_automatic_routes(client):
    c = client
    w = post(c, "/workers", {"name": "Analyst node"})
    post(
        c,
        "/agents",
        {
            "name": "Counter",
            "provider": "text",
            "adapter": "text",
            "account": "test",
            "worker_id": w["id"],
            "capabilities": ["count"],
        },
    )
    assert c.put(c.p + "/policy", json={"automation": True}).is_success
    cred = c.post("/api/v1/enroll", json={"code": w["code"]}).json()
    payload = {
        "resources": {"platform": "test", "architecture": "x64", "version": __version__},
        "adapters": ["text"],
    }
    post(c, "/heartbeat", payload, cred["token"])
    task = {"title": "Check capacity", "prompt": "sample", "boundary": "personal", "capability": "count"}
    assert post(c, "/tasks", task)["status"] == "queued"
    assert c.delete(c.p + "/credentials/" + cred["id"]).is_success
    assert c.get(c.p + "/workers").json()[0]["availability"] == "disconnected"
    assert c.get(c.p + "/agents").json()[0]["availability"] == "disconnected"
    assert c.post(c.p + "/tasks", json=task).status_code == 422
    assert (
        c.post(c.p + "/claim", headers={"Authorization": "Bearer " + cred["token"]}).status_code == 401
    )
