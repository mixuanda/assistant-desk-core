# Upgrade and migration

## Upgrade a single installation

1. Read the [changelog](../CHANGELOG.md). Record the current revision, image digest, schema version, credential and worker expirations, callback configuration and release channel. Prefer a maintenance window. Pause incoming automation and finish or cancel active work.
2. Create a [verified snapshot](backup.md) and confirm the separate recovery key. Test the candidate in an isolated directory. Do not start an unfenced copy of the production database.
3. Stop the old process. Deploy one candidate. For a native checkout use `uv sync --locked` and rebuild the dashboard. For Compose build the new image and then use `docker compose up -d --no-build`. Preserve the original data volume.
4. On startup, ADC applies each numbered SQL migration transactionally. Current storage is schema 21. The second migration binds each attempt to its original session. The third adds per-agent tool grants and ties delegated action results to the original grant. The fourth builds a recipient index for inbox reads and live resource notifications, retaining original events and receipts. The fifth binds MCP OAuth grants to the exact resource URL. Previously unbound OAuth grants, pending MCP codes and outstanding consent prompts are invalidated. Sign in and authorize those clients again. Ordinary agent and worker credentials are retained. The sixth adds optional MCP Events, sealed callback details and key rotation. Existing webhooks retain the ADC envelope. Upgrading from schema 5 preserves current OAuth grants. An older binary refuses a newer schema. Check `adc doctor`, `/healthz`, one disposable task, a result, a return event and a read-only integration check. Re-enable routes one at a time.
5. To roll back, stop the new process and reconcile work committed after the snapshot. Restore the old matching snapshot and binary into a separate directory, verify it while fenced, then switch the one active owner. Do not run destructive down-migrations against the only copy.

## Moving from 0.13.0 to 0.14.0

Schema 21 is unchanged. Existing installations require no new configuration. [Organization contact](organization-mcp.md) is disabled by default and belongs on a separate pilot installation. Keep personal and generic OAuth hosts unchanged. To retire a trial, disconnect each client, verify revocation, disable the test coordinators, close external routing if enabled and remove the three host variables together. Keep the application and the matching state snapshot together when rolling back.

## Moving from 0.12.0 to 0.13.0

Schema 21 and existing operation lists are unchanged. The new version adds a reviewed OAuth flow and a new Google operation. No additional scope, agent grant or service permission is granted during startup. Leave the pilot isolated. Confirm the project ID, project type, selected operations and previously recorded service checks.

Drain actions, close authorization dialogs and complete or abandon consent exchanges before upgrading. Check `adc doctor`, `/readyz`, local access, a disposable owner permission review and the pilot write block after deployment. For rollback, stop the candidate and follow the matching snapshot procedure above. Do not open newly granted `drive.update` configurations with an older adapter. Reconcile post-snapshot token rotations, revocations and all possible external effects first. Provider-side grants survive a local restore.

## Moving from 0.11.0 to 0.12.0

Schema 21 adds four organization inventory tables, a pilot custody table and a nullable `tasks.pilot_id`. Existing projects keep their policy and ownership. Upgrading does not create a pilot, import any work, grant access or activate a connector.

1. Finish pending sign-ins, clear active calls and drain workers. Record outstanding alert receipts, credentials and provider settings. Save and verify a schema 20 backup and keep its key, gateway state, configuration and previous binaries separately.
2. With the old scheduler stopped and new requests paused, run `adc doctor` under the intended service account. Verify schema 21, all historical columns, integrity and foreign keys. Check the five empty tables, the null link on old tasks, existing Gemini binding, paired personal grants, inbox status and unchanged callback paths. Inspect an isolated restore before enabling writes.
3. Check every Microsoft connection. Reverify the tenant, identity, scopes and stable Graph user ID. Legacy Microsoft applications now default to **owner** access. Old delegated paths through an owner app are refused. Review queued requests, revoke obsolete grants and provision a distinct app and grant for each agent workflow. Google client reservations retain their original keys. An identity-only account can opt into read access with fresh consent. No provider permissions are added on upgrade.
4. To prepare a handoff, follow the [separate project procedure](enterprise.md). Do not apply a source snapshot as runnable work. After a restore, reconcile each paused reservation or active pilot against its own source generation. Global activation cannot unpause it.
5. For rollback, reconcile any new calls, handoffs, token rotations, receipts and revocations. Retire any superseded credentials. Stop the new binary and restore the matching schema 20 recovery set under 0.11.0. Do not direct the old binary at schema 21. Recheck the older Microsoft authorization behavior before restoring agent access.

## Moving from 0.10.0 to 0.11.0

Schema 20 adds only `gemini_bindings`. It starts empty. No agent gains new rights or receives a historical alert during migration.

1. Drain work and pause incoming requests. Keep the matching 0.10.0 executable, configuration, keys and a verified schema 19 snapshot. Back up any separate Gemini gateway before upgrading.
2. Start the new binary privately, run `adc doctor` and check schema 20, database integrity and foreign keys. Compare existing tasks, sessions, OAuth grants, alert routes and outstanding receipts. Verify that the new table is empty before any explicit binding.
3. For Gemini Team follow the [adoption procedure](gemini.md#adopt-an-existing-gateway) or [new installation](gemini.md#new-installation). Check the gateway in isolation, then enable the intended alerts. Verify the original personal identities separately.
4. For rollback, stop both services and reconcile work, receipts and token changes since the snapshot. Use the matching schema 19 state with 0.10.0. Only return to the previous gateway state if it has no superseded or revoked grants. Otherwise use fresh authorization.

## Moving from 0.9.0 to 0.10.0

Schema 19 adds personal alert routes and sealed notes, a nullable subscription selector and indexes and triggers for withdrawal and delivery. Existing rows, inbox subscriptions, OAuth subjects and scopes are preserved. No old task creates alerts.

1. Keep the 0.9.0 binary, configuration, key and a verified schema 18 snapshot. Drain active work and pause incoming requests and client checks.
2. Upgrade and confirm schema 19. Compare all previous columns in the original tables, run integrity and foreign-key checks, then verify a new fenced snapshot. Confirm the expected workers, old identities and private ingress restrictions.
3. Refresh the client's tool catalog. Set up [personal alerts](alerts.md) for each chosen identity. Recheck both sides of each existing grant. Keep real client checks separate from SDK results.
4. Before rollback, reconcile new notes, receipts, operations and token rotations. Use the matching schema 18 snapshot with 0.9.0. Never point the prior binary at schema 19. A fenced restore retires old alerts, revokes credentials and requires fresh opt-in before any new notifications.

## Moving from 0.8.1 to 0.9.0

Schema 18 adds an optional second OAuth subject, its contact time and a bounded record of authenticated MCP continuation attempts. Existing identities, permissions, tasks, approvals and access and refresh grants keep their original scope. No earlier call receives a generated receipt.

1. Save the configuration, executable, key and verified schema 17 snapshot together as a recovery set. Keep the key separate from the database in storage. Pause new requests and stop the old server.
2. Upgrade and compare the existing rows before opening ingress. The existing `chatgpt,cowork` setup remains valid. To offer both companions, set `ADC_MCP_PERSONAL_CLIENTS=chatgpt,cowork,dot,duet`. Keep the existing exact origins, tunnel and callback policy. Restart sign-ins in progress when the offered choices change.
3. Verify current access. Only a fresh owner approval can add a [shared connection](personal-mcp.md#choose-the-connection). Refreshing an old grant preserves its original subject. Test the new identities individually.
4. For rollback, close ingress, reconcile any intervening work, then restore the matching old binary, schema 17 state, key and previous configuration. Reconcile credentials rotated or revoked since the snapshot before reconnecting clients.

## Moving from 0.8.0 to 0.8.1

Schema 17 records an explicit text delivery choice on tasks. Existing plan and task requests keep their previous idempotency keys, evidence and signed format. No existing delivery is reclassified. If an earlier unlaunched plan names a bundled integration worker, withdraw it and submit the correct format for fresh review. For already submitted work with a missing artifact, return the delivery, reconcile effects and obtain a new reviewed plan for the correct executor and format. Preserve the old history. A retry by itself cannot change the delivery contract.

## Moving from 0.7.x to 0.8.0

Schema 15 adds links between original requests, reviewed plans and retained acknowledgments. Schema 16 keeps the creating action for an issue linked by a verified creation. Existing read links, standalone plans, receipts and historical approvals stay in place. Older receipts may lack activity timing. No external write or new grant is scheduled by the migrations.

For an older installation, include the intervening changes below in the rehearsal. After upgrading a disposable copy, compare task and session identifiers, approval history and per-recipient receipts. Check one new sample from receipt through delivery. Roll back with the previous binary and its own pre-upgrade snapshot in a separate state directory. Never start another writer for the same work.

## Moving from 0.5.x or 0.6.x to 0.7.0

First follow the backup and restore procedure above. An upgrade from 0.5.x also applies the changes below for 0.6.0. Schema 10 adds schedules, source links, measurements and personal watch cursors. Schema 11 records follow-ups and release decisions. Schema 12 binds optional daily report drafts to the channel. Schema 13 tracks coordinated thread replies. Schema 14 stores reviewed plans, their steps and links to replacements. No new provider permission, watch, plan or scheduled message is created for historical tasks.

After starting the new binary, verify the snapshot again. Recheck a prior task, a pending owner gate, the requester receipt and an idempotent retry. Try a new [disposable plan](workbench.md#example-request) in an isolated project. A rollback needs the old binary and its matching pre-upgrade backup, with all later actions reconciled before reactivation. Do not run an older binary against upgraded storage.

## Moving from 0.5.x to 0.6.0

Schema 7 adds revision-bound reviews and service attribution. Schema 8 adds message decisions and activity tracking. Schema 9 stores reviewed Linear proposals. Existing tasks, requests, grants and approvals retain their prior policy. A retry with the same idempotency key and the old default fields returns its original receipt. Fresh direct tasks requesting `approval=review` now also require [post-execution review](delivery-reviews.md). New tasks with only a founder gate keep the one-run flow. Reviewers of custom services should review the service attribution requirements before dispatch.

Check the existing installation with its own `adc status` before switching. With the old service stopped and a verified backup, start the new binary or run its `adc doctor` to apply migrations. The new read-only `adc status` requires a matching schema and cannot migrate an old database.

Check the inbox filters and review any pending external messages. New Linear sessions with automatic replies and `session.progress` permission can create two approval requests. The first-activity request expires when the pre-run decision is resolved. Existing credentials are never upgraded to include tools or approvals. Rehearse backup validation and rollback with the matching prior binary. Repeat the client acceptance checks before transferring work.

## Moving from 0.4.0 to 0.5.0

Schema 6 and REST defaults stay in place. No profiles or credentials are created automatically. OAuth callbacks now include the issuer identifier. ADC checks the client's continued registration and callback allowlist even for active access grants. Review older callback query parameters for reserved OAuth response names. Update client settings and reconnect if the callback or issuer changed.

[Personal clients](personal-mcp.md) are optional. A dedicated origin in this mode rejects generic static MCP credentials. Move local bridges to the private loopback route first. Leave `ADC_MCP_REDIRECTS` empty and set only the supported profile names. With a private non-loopback dashboard, use an authorized private REST connection for other clients. When rolling back, close the public route first, revoke obsolete grants, restore the previous origin settings and binary together and verify the private endpoints before reopening any routes.

## Moving from 0.3.0 to 0.4.0

The storage schema remains at 6. No identities, grants or credentials are added or rewritten during the upgrade. The Agents page groups existing identities by their saved roles. Review permissions separately before changing a role. Use [Add coordinator](agents.md#add-a-coordinator) only for missing clients. A new registration needs its own authorization. Recheck the current credential and a fresh probe if contact is historical.

## Moving from 0.2.0 to 0.3.0

Schema 6 is unchanged. Existing credentials and scopes are retained. [Reply checks](reply-verification.md) require an interactive owner and the original connection's matching read permission. They run only on request. Verify existing routes after upgrading. GitHub grants are narrowed per operation, comment matching uses complete mentions and subsequent comments with matching origin and sender can continue a successful session. Slack withdraws unsent review notices for resolved gates or lost reviewer eligibility. Linear enforces the current app user on session operations. Confirm any older uncertain actions at the provider before requesting another write.

## Moving from 0.1.1 to 0.2.0

Both versions use schema 6. A 0.1.1 snapshot can be tested offline with the 0.2.0 `adc verify-backup` command, the separate key and its original digest. A 0.1.1 installation has no verification receipt. Check the latest private snapshot again after upgrading. Update each paired worker and check its next heartbeat. Run `adc status` and review any failed checks before reopening traffic. A new restore discards earlier verification receipts and cancels old pending notifications and unapproved external writes. Investigate missing receipts before deliberately requesting another operation.

## Upgrade Google connections from 0.1.0 and earlier

Version 0.1.1 keeps schema 6. All existing Google connections default to owner use. **Earlier Google agent grants stop working on upgrade.** Agents lose access to prior results through those grants. Previously queued requests with a mismatched client fail before the Google call. Revoke these grants in **Agents → View identity → Manage tool access**. Revocation cancels pending requests. Review any operation already in progress directly with the provider.

Check the client declaration in Google Cloud. Retire a mismatched client. To restore delegation use a [dedicated AI client](integrations/google.md#choose-a-google-client), create a separately named connection and repeat authorization and grants. Back up first. Do not run older binaries against the upgraded state because they lack the new access checks.

## Reconcile another system without taking control

The portable format is independent of any one company, vendor or source scheduler. Use a separately authorized **read-only export**. Do not import a private database, login profile, policies, user tokens or raw production logs into this repository. Stage only sanitized data on a private host. A representative [version 1 bundle](../examples/migration.json) contains no real tenant identifiers.

1. Create destination identities, approvals, connection scopes and workers independently. Map every source identity to a specific ADC agent ID, account alias, boundary and current permissions. Preserve original source IDs, timestamps, dependencies, evidence and notification rules. Edit a private copy of the sample. `external_key` must be unique per project. Namespace it by source and stable object ID.
2. Run `adc migrate PROJECT_ID diff private-bundle.json`. This reads without staging. Check the fingerprint and differences. Run `adc migrate PROJECT_ID stage private-bundle.json` to store a shadow snapshot. No work is scheduled. Repeat diff against a fresh source export. Compare with [the coverage checklist](coverage.md).
3. Rehearse rollback with synthetic records. Confirm a changed fingerprint, non-equivalent permissions, different boundary, unsupported status or missing predecessor prevents transfer. Complete or stop all in-flight source work. Resolve any source backlog or unconfirmed vendor writes.
4. Before actual adoption, obtain a source-side release record and disable the original scheduler, notifications and write authority **for that task**. Ensure operator approval includes this specific transfer. Import dependencies first. Run `adc migrate PROJECT_ID adopt SOURCE_KEY --fingerprint SHA256 --evidence "release record reference"`. This command is a local owner assertion, not a distributed lock on an external platform.
5. The original key is retained alongside the new ADC task ID. Bind an external session only once per agent. Include earlier turns for the same source session in `history`. Keep signed links and secrets out of the bundle. Completed records require a source result and evidence. They are never passed to the execution queue. Queued records require owner review before work starts. Historical records and notification rules are preserved in the source snapshot. Recreate approved notifications and validate harmless delivery explicitly. No private integration is auto-enabled.
6. Audit the result with `adc migrate PROJECT_ID export SOURCE_KEY --output /private/review.json`. Check the original snapshot, history, session and checkpoint against live state, permissions, dependencies, notification routing, and evidence. Check canonical upstream IDs after any separately authorized write.
7. To return authority, stop active work and resolve outstanding replies. Release dependents before their parents. Run `adc migrate PROJECT_ID release SOURCE_KEY --evidence "rollback decision" --output /private/rollback.json`. ADC records released ownership and stops scheduling the item and its follow-up turns. The export includes the current and prior attempt sessions and any `continuations`. Check every turn before returning write access. Apply and verify any delta with the source system's authorized importer. Restore source ownership only after this check.

## Limits

ADC cannot remotely guarantee that a third-party scheduler is off. The source operator owns fencing and external reconciliation. New records are adopted only from stable `queued` or `succeeded` states. Other states remain shadow-only until reconciled. Unknown source fields belong in the original `source` or `history` objects. Do not silently coerce a running job into a fresh start, assume an old session is resumable, or reactivate an archived notification rule. If a transferred item is released, use a distinct generation key for a later approved transfer and keep the original identity in the source metadata.
