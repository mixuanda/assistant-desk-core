# Backup, restore and fencing

An ADC snapshot contains task text, results, audit records, account data, password hashes and encrypted integration credentials. Encrypt backups at rest and in transit. The 32-byte master key is **not** part of the snapshot. Keep a protected key copy in a separate recovery system. Without the matching key the store refuses to start.

The ADC snapshot includes the organization's sealed alerts and binding metadata. The [Gemini Team](gemini.md) gateway has separate private files and an authorization database. Quiesce the gateway and key renewal before copying them. Store verified, encrypted copies separately from general release files. A fenced restore invalidates the binding. Reconnect with fresh credentials and state after activation.

## Make a consistent snapshot

Use **Settings → Maintenance → Back up now** as the installation administrator or run `adc backup` with the same ADC_HOME and key as the service. For Compose use `docker compose exec adc adc backup`. The command returns a filename, byte count, SHA-256 digest and timestamp. The file is in `$ADC_HOME/backups`. This uses the SQLite online backup API followed by integrity and foreign-key checks. Do not copy only a live WAL database file.

1. Copy the named snapshot into protected off-host storage. For example, use `docker compose cp adc:/var/lib/adc/backups/FILENAME ./private-backup/` from a private directory. Make the destination readable only to its owner. Record a SHA-256 digest privately.
2. Back up the matching key from your key manager or `$ADC_HOME/master.key` through a separate encrypted channel. Never put it in the snapshot archive or ordinary application logs.
3. Back up the release revision, host settings, provider app configuration, worker directory references, callback policies and node-local session stores separately. A database snapshot cannot capture a provider session that has expired or a deleted worker directory.
4. Configure automatic backups with **Settings → Maintenance**. Zero hours means manual only. Retention applies to scheduled snapshots. Manual snapshots require operator-managed retention. Scheduled snapshots live on the server until copied off-host.

## Read the maintenance report

Open **Settings → Maintenance** as the installation administrator, or run `adc status` on the host with the service's environment and file permissions. Use `docker compose exec adc adc status` for Compose. The read-only command requires an existing, matching schema and does not initialize or migrate an installation.

![Maintenance report with a verified snapshot and worker health](images/maintenance.png)

The report covers all projects. `adc status --check` exits nonzero when any check needs attention. Check `/readyz` for serving readiness. A busy server can be ready to serve while unsuitable for an upgrade.

| Check | What to review |
| --- | --- |
| `claimed`, `active` | An owner has completed setup and the installation is outside recovery fencing. |
| `quiet` | Inspect open runs, queued local work, external operations, pending deliveries on live routes and active authorization flows. A quiet report is a point-in-time observation. Pause new traffic separately. |
| `snapshot` | The latest snapshot passed a restore check and is within the configured interval, allowing a minute of scheduling delay. Manual-only installations have no age threshold. |
| `workers` | Enabled nodes should have a recent heartbeat, valid credentials where required, no pairing within 14 days of expiry, no reported version mismatch and no reported CLI login failure. A heartbeat alone cannot prove a provider session is usable. |
| `decisions`, `receipts`, `subscriptions` | Look for pending approvals, uncertain external operations, failed deliveries in the dead queue and active subscriptions expiring in the next 24 hours. |

## Verify a restore

Select **Verify restore** or run `adc verify-backup` after creating each snapshot. Allow space for a checked copy, a restored database and SQLite working files. ADC verifies the recorded digest, matching key, database integrity and foreign keys. It checks for a fenced copy with old credentials revoked, subscriptions inactive, workers offline and no runnable work. The temporary directory is removed after the check. No worker or server starts there. A new snapshot clears the last receipt.

The report distinguishes `none`, `missing`, `unsafe` permissions or type, `changed`, `unverified`, `failed` and `verified`. Reading the report checks size and file metadata against the last receipt. Run verification again to read and hash the bytes. Keep a trusted digest outside the host and test the actual off-host copy with the separate recovery key.

## Encrypt an export

The optional [age CLI](https://github.com/FiloSottile/age) is an operator-installed host dependency. ADC accepts a single native X25519 or hybrid public recipient. Version 1.4.0 was tested on Linux. Use a compatible version on both ends. The ADC wheel and default image do not bundle this tool.

On a trusted recovery machine, create a new identity in a protected, encrypted location or use an existing one. Keep the private identity here. Send only `recipient.txt` to the server and independently confirm its fingerprint.

```sh
umask 077
set -C
age-keygen -o recovery.agekey
age-keygen -y recovery.agekey > recipient.txt
```

On the ADC host run these commands using the service environment. Replace the digest below with the 64 hexadecimal characters from the successful verification and your independent record. Choose a new private destination.

```sh
umask 077
adc backup
adc verify-backup
digest='REPLACE_WITH_VERIFIED_SHA256'
adc export-backup --recipient-file /private/recipient.txt --sha256 "$digest" \
  --output /private/snapshot.sqlite3.age
```

The exporter checks the latest receipt and hashes a private copy before encryption. It refuses a mismatched digest, an existing destination or an unverified snapshot. Use `--recipient-file -` to read a public recipient from standard input and `--output -` to stream ciphertext through a private pipe. Check the command exit status and the received bytes. The audit event records encryption on the host. It cannot attest that a remote copy was stored successfully.

Transfer the ciphertext to protected off-host storage. Keep the **age private identity** and the **ADC master key** secure and separate from the archive. Both are needed for recovery. ADC never uploads files or copies the master key into the export.

On the isolated recovery machine, use a fresh private directory and trusted digest. Decrypt on encrypted local storage. The external check runs offline without an existing ADC home.

```sh
set -euC
umask 077
digest='REPLACE_WITH_VERIFIED_SHA256'
age --decrypt --identity /private/recovery.agekey /archive/snapshot.sqlite3.age > snapshot.sqlite3
adc verify-backup snapshot.sqlite3 --key /recovery-key/master.key --sha256 "$digest"
```

Verify the expected counts. Dispose of the temporary plaintext under your data retention policy. The check confirms recoverability at this checkpoint. It cannot establish the provenance of a digest supplied alongside an untrusted snapshot.

## Restore into a separate installation

Use a trusted snapshot and the corresponding binary. Verify the off-host digest first. Use a mode 0600 key and a local filesystem with hard link support. ADC publishes the database only after the restore safeguards have been committed. A restore must use an empty, private destination. Keep network egress and public routing disabled for the drill.

```sh
umask 077
digest='REPLACE_WITH_VERIFIED_SHA256'
adc restore /recovery/snapshot.sqlite3 --key /recovery-key/master.key \
  --sha256 "$digest" --to /srv/adc-restored
export ADC_HOME=/srv/adc-restored
export ADC_ORIGIN=http://127.0.0.1:9797
adc doctor
adc serve --port 9797
```

If using a separately mounted `ADC_KEY_FILE`, point it to the same verified key or unset it when using the restored key copy. The CLI validates the key fingerprint, schema, SQLite integrity and foreign keys. The restored copy starts **fenced**. Background processing is off, broker writes are locked and old sessions, machine credentials and pending OAuth exchanges are invalidated. Sign in with an existing local account to inspect the copy. Prior unfinished runs are interrupted. Previously queued, dependency-blocked or approval-pending work gets a new owner gate. Earlier pending task decisions are withdrawn, including external review links. Automatic routing is disabled and existing subscriptions expire until explicitly renewed. Pending notifications and unapproved external requests are cancelled. Earlier backup receipts are discarded. Queued or unconfirmed writes require reconciliation. Interrupted reads are marked failed and can be requested again after review. No connector request is automatically replayed by a restore.

For Docker, restore with the image's `adc restore` command into a fresh, private bind mount or a new volume owned by the container user. Mount the source snapshot and key read-only and separately. For example, with a compatible host UID mapping and the same image revision:

```sh
docker run --rm --network none \
  -v /recovery/snapshot.sqlite3:/in/state:ro \
  -v /recovery-key/master.key:/in/key:ro \
  -v /srv/adc-restored:/out \
  assistant-desk-core:local restore /in/state --key /in/key --to /out
```

Verify the target volume and key mapping before starting a replacement service. Do not mount the original live volume as the restore destination.

## Activate or discard

1. Compare project IDs, original task IDs, ownership, statuses, evidence links, approvals, last event sequence and session references against the chosen checkpoint. Verify that API writes return 423 while fenced.
2. For a rehearsal, stop here. Keep the production owner running. Destroy the isolated recovery copy only under your retention policy.
3. For an approved replacement, stop **both** servers and fence the old scheduler and executors. Reconcile provider actions, subscriptions, messages, pending tasks and remote side effects since the snapshot. Check for any queued work that would duplicate a live run. Keep outbound routes closed until reconciled.
4. Run `adc activate --source-stopped "private change reference"` on the restored directory while offline. The command records the operator's attestation. It cannot stop a different system. Restart only the replacement with its canonical origin. Reissue scoped keys, pair remote workers and confirm provider authorization before enabling external routes.
5. Monitor leases, outstanding deliveries and uncertain actions. If activation fails, fence the replacement first, export any new authoritative changes, reconcile side effects, then restart the prior owner. Never run both as active writers.
## Organization inventory and custody

The database snapshot includes the opaque inventory, pilot state, work and recorded returns. Back up the adapter's key, source-side custody journal, configuration and in-flight transfer files separately under the source owner's control. A restored installation pauses every open pilot. After global activation, the host still has to [reconcile each exact paused offer](enterprise.md#hand-over-one-new-request). A restored backup may predate a release or a receipt. Check the latest state on both sides before proceeding.
