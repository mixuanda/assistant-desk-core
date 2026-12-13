"""Local operator export. Only ciphertext leaves the private state directory."""

import hashlib
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from .config import private_write
from .db import control_lock
from .maintenance import audit, backup_state, checked_copy
from .security import digest, require

# Only native age recipients. Never invoke a recipient plugin or accept an identity.
NATIVE = re.compile(r"age1(?:[ac-hj-np-z02-9]{58}|pq1[ac-hj-np-z02-9]{1952})")


def read_recipient(path):
    if path == Path("-"):
        raw = sys.stdin.buffer.read(2049)
    else:
        with path.open("rb") as file:
            raw = file.read(2049)
    if len(raw) > 2048 or not raw.isascii() or not NATIVE.fullmatch(raw.strip().decode()):
        raise ValueError("Provide a single native age public recipient from age-keygen -y")
    return raw.strip().decode()


def encrypt(source, target, recipient):
    binary = shutil.which("age")
    if not binary:
        raise ValueError("Install the age CLI on the exporting host")
    private_write(target, b"")
    with source.open("rb") as clear, target.open("wb") as encrypted:
        result = subprocess.run(
            [binary, "--encrypt", "--recipient", recipient],
            stdin=clear,
            stdout=encrypted,
            stderr=subprocess.DEVNULL,
            check=False,
        )
        if result.returncode:
            raise ValueError("age encryption failed. Check the recipient, age version and free space.")
        encrypted.flush()
        os.fsync(encrypted.fileno())
    with target.open("rb") as encrypted:
        if encrypted.readline(32) != b"age-encryption.org/v1\n":
            raise ValueError("Unexpected age output")
        encrypted.seek(0)
        return hashlib.file_digest(encrypted, "sha256").hexdigest()


def export_backup(store, recipient_file, sha256, output):
    stream = output == Path("-")
    if stream and sys.stdout.isatty():
        raise ValueError("Redirect encrypted output to a new private file")
    if not stream and (output.exists() or output.is_symlink()):
        raise ValueError("Choose a new output file")
    recipient = read_recipient(recipient_file)
    with store.tx(write=False) as tx:
        require(not tx.meta("fenced"), "Restored installation is fenced", 423)
        latest = tx.meta("last_backup")
        receipt = tx.meta("backup_verification")
    home = store.settings.home
    state = backup_state(home, latest, receipt)
    require(state["state"] == "verified", "Run adc verify-backup on the latest local snapshot first")
    require(sha256.lower() == latest["sha256"], "The selected digest does not match the latest snapshot")
    private = home / "backups"
    with control_lock(private), TemporaryDirectory(prefix=".export-", dir=home) as staging:
        # Pin a private copy to the operator's digest before any output is published.
        clear = checked_copy(private / latest["file"], sha256, Path(staging))
        with TemporaryDirectory(prefix=".cipher-", dir=home if stream else output.parent) as work:
            ciphertext = Path(work) / "snapshot.age"
            checksum = encrypt(clear, ciphertext, recipient)
            result = {
                "snapshot_sha256": latest["sha256"],
                "encrypted_sha256": checksum,
                "bytes": ciphertext.stat().st_size,
                "recipient_sha256": digest(recipient),
            }
            with store.tx() as tx:
                require(latest == tx.meta("last_backup"), "The latest snapshot has changed")
                audit(tx, "host", "backup.encrypted", **result)
            if stream:
                with ciphertext.open("rb") as source:
                    shutil.copyfileobj(source, sys.stdout.buffer, 1024 * 1024)
                sys.stdout.buffer.flush()
                return None
            output.hardlink_to(ciphertext)
            return result
