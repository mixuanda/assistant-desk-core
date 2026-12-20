# Organization access and one-item handoffs

Open **Enterprise** as an interactive project owner. Start with **Connections**, verify the **Review team**, then inspect **Handoffs**. The checks use local records. Opening a report does not contact a provider, read a mailbox, enroll a worker, send a reminder or claim a job.

## Choose an installation

For a sensitive deployment, run a separate installation under its intended service account. Give it a separate home, database, key, backup set, port, browser host, workers and upstream grants. Use a private, authenticated network. Keep the developer and test homes out of the production process. Leave the live source under its current owner.

For a new development installation, create a private empty directory, choose an unused loopback port and create a mode 0600 password file outside the checkout. With a matching [installed wheel](installation.md#install-a-prebuilt-wheel), run the following as the intended service user. Set `PASSWORD_FILE` to the absolute path of the new password file. Use the same environment for all commands.

```sh
umask 077
export ADC_HOME="$HOME/.local/state/example-desk/dev/core"
export ADC_ORIGIN=http://localhost:8788
export ADC_NETWORK_MODE=local
adc init --name owner --project "Organization rehearsal" --pilot-only --password-file "$PASSWORD_FILE"
adc doctor
adc serve --host 127.0.0.1 --port 8788
```

Save the returned project ID as `PROJECT`. Open `http://localhost:8788/#/enterprise` on the same machine or through a private forward preserving the exact browser origin. Cookies can be shared across ports on one hostname. Keep a separate browser profile or use different hosts for different installations.

On an existing instance, `adc enterprise "$PROJECT" sandbox --name "Organization rehearsal" --disabled-only` creates a new project for the same sole owner. Use the returned **new** project ID for subsequent commands. Repeating this command returns the same project if the name and owner still match. Projects share the host and recovery key. Use separate installations for independent trust domains.

Both setup paths give the new project six disabled organization identities. They create no provider authorizations. The project requires owner approval for each pilot turn, keeps automatic dispatch off and refuses unrelated task submissions, imported execution, personal agents, connection writes and automatic routes. It allows external organization agents and local text execution. Verify the actual external runner's permissions independently. Review memberships before adding any provider data. Project administrators still control their own infrastructure and can create other projects.

## Check the two original clients

For a separate empty pilot installation, [pair Dot and Duet](organization-mcp.md) using a dedicated HTTPS origin. Confirm a different probe on each row of **Enterprise → Connections**. These checks have no bearing on the execution or review rights shown under **Review team**. Verify the actual vendor accounts and private task credentials separately.

## Choose the correct project for office access

The project picker identifies **Pilot sandbox** and **Standard project**. Each pilot permits organization reads only. Keep its source controls and credentials isolated. For office writes, open the intended standard project as owner and verify the organization connection there. A host administrator can create a separate standard project with **New project**. When trust domains differ, use a separate installation, key and service account. Review permissions, authorize, then approve each exact write in **Approvals**. A granted write, a successful identity check and a prior approval are distinct evidence.

See [Google](integrations/google.md#review-organization-permissions) and [Microsoft](integrations/microsoft.md#organization-verification). An unselected operation has no grant in ADC. Untested operations have no matching check under the current selection. A failed check reports only the attempted endpoint. The application cannot infer API enablement from an unchecked operation.

## Verify organization access

```sh
adc enterprise "$PROJECT" report
adc enterprise "$PROJECT" check --requester "$REQUESTER" --executor "$EXECUTOR" --lead "$LEAD" --acceptance large
```

The first command includes five provider groups, organization roles, observations, aggregate delivery evidence and the latest 100 pilot records. The second checks the three identities and independent review coverage. Use the exact agent IDs in the current project.

- **Connections** shows the selected operations, local connection state and expiry, past access checks, prior successful calls, incoming activity, unresolved effects and reply evidence. Historical success does not establish current access, correct authorship or a new delivery. Check upstream objects independently. A delegated operation requires an active matching grant and a contacted key with `tools`. Use separate owner and agent apps for [Google](integrations/google.md) and [Microsoft](integrations/microsoft.md). The personal MCP endpoint and the dedicated Gemini Agent gateway grant no organization review privileges.
- **Review team** can create missing, disabled templates in a regular project. The host equivalent is `adc enterprise "$PROJECT" prepare --disabled-only`. A matching name never overwrites a live identity. Inspect conflicts and intentionally enable or create the intended identities. Issue separate keys and verify each client. Do not reuse test or personal credentials.
- **Handoffs** lets an owner inspect opaque inventories by state, presence, record, case or session prefix. Use **Find a case** to group exact cross-source matches. Copy 8 to 64 hexadecimal characters from a case reference. Ambiguous prefixes and mixed exporter namespaces are refused. Source observation time, export time and the last content change can differ. A missing record stays in history.

| Responsibility | Example template | Required evidence |
| --- | --- | --- |
| Original requester | Duet coordinator | One used private key with `read`, `inbox` and `dispatch` |
| Review lead | Dot coordinator | Separate used key with `read` and `approve` |
| Implementation | External Codex executor | Dedicated `execute` key with recorded contact, or an online managed text executor for offline exercises |
| Independent review | Claude Code and Gemini reviewers | A used `read approve` key for each participating identity, with distinct known service families independent of the implementation |
| Approved office requests | Custom coordinator | A dedicated `tools` key, an agent-purpose connection, a matching operation grant and an owner decision per request |

A contact is historical. Check the current client, session, resource budget and account before releasing work. A live key must have all necessary permissions by itself. Medium delivery requires one independent service, large requires two. The lead signs off on the same submitted revision. Each new revision requires fresh review. [Delivery reviews](delivery-reviews.md) explain how verdicts are bound. A dashboard count of observed local tasks excludes imported and released work.

## Compare source records

Run a separate private adapter under the data owner's control. Select only reviewed columns in read-only transactions. Use stable, secret-keyed, namespace-specific references to encode IDs before they leave the adapter. Keep the secret and reverse mapping outside ADC. A random 64-character hexadecimal value also works for a synthetic fixture if retained across exports. Never submit titles, file paths, transcripts, message bodies, raw account IDs, tokens, unhashed work IDs or URLs. Treat the resulting pseudonymous records as private. A format check cannot prevent a malicious exporter from encoding sensitive data.

Version 1 expects `project_id`, `boundary` equal to `organization`, a short lower-case `source`, a stable exporter `issuer`, `captured_at` in Unix seconds and an array of `items`. Cached sources should also provide `observed_at`, the actual time of the source check. It cannot be later than export, regress or disappear once supplied. Each record has an opaque `ref`, an enumerated `kind` and `state` and optional `case_ref`, `session_ref`, `parent_ref` and named opaque `bindings`. Use `unmapped` for unrecognized states. Keep work progress, runtime and delivery acceptance distinct. See the complete [versioned vocabulary](../adc/shadow.py) and [synthetic tests](../tests/test_shadow.py).

```sh
adc shadow "$PROJECT" diff /private/snapshot.json
adc shadow "$PROJECT" stage /private/snapshot.json
adc shadow "$PROJECT" batch /private/all-sources.json
adc shadow "$PROJECT" batch /private/all-sources.json --stage
adc shadow "$PROJECT" report
adc shadow "$PROJECT" items "$SOURCE" --state awaiting_acceptance --presence current
adc shadow "$PROJECT" case "$CASE_PREFIX"
adc shadow "$PROJECT" trace "$SOURCE" "$REFERENCE"
```

Use `-` for standard input. The single source form accepts a JSON object. The batch form accepts an array with a shared project, issuer and capture time. Limits are 8 MiB, 64 sources and 10,000 items per input. The adapter must check the expected set of sources. Omitted streams remain untouched. Each supplied stream is a complete snapshot. A missing item is retained and marked absent. A previously nonempty stream cannot be cleared by a batch. Verify an intentionally empty stream before a single-source `stage --allow-empty`.

Diff and batch preview open an existing matching database read-only. Staging updates only inventory tables in one transaction. An older export, duplicate ID, changed exporter or conflicting content at the same export time fails. Replay does not create another content revision. Rows are ordered by reference. Use `items --after`, `items --prefix`, `case --offset` and `trace --before` for further inspection. No source state can be converted into an execution request through this interface.

## Hand over one new request

Use new, disposable read-only work. The source adapter must first hold the request durably so that no source queue, restart, callback or worker will run it. Host confirmation records a trust decision. ADC cannot stop a remote scheduler or independently verify a source owner's assertion. Do not transfer historical sessions through this path.

1. Verify a dedicated sandbox, real independent identities, read-only execution, host capacity, a recent verified backup and an available source-side recovery process. Save the original, unsent work as `{"title":"Sample","prompt":"Count these words"}`. Normalize with `adc.pilots.Work`. The source uses `digest(json_text(work.model_dump()))` from `adc.security` for `content_hash`. Keep the work private.
2. Prepare a mode 0600 [offer](../adc/pilots.py) from an authenticated source with `version` 1, project ID, short source label, stable opaque `source_ref`, unique opaque `generation`, the content hash, organization boundary, acceptance criteria, selection (`requester_id`, `executor_id`, `lead_id`, `acceptance` medium or large) and `expires_at` in Unix seconds within the next day. The offer expiry limits the first start. Expiry never returns ownership automatically. Hold the source throughout reconciliation.
3. Reserve the exact offer on the host. Retain the returned pilot ID. The original coordinator checks its private `pilot.reserved` notice and uses [`list_assigned_pilots` and `start_pilot`](mcp.md#receive-a-held-request-on-a-private-project) with the original work. The same coordinator can also send the matching title and prompt to `POST /api/v1/projects/{project_id}/enterprise/pilots/{pilot_id}/start` using its own bearer key. Identical retries return the original task. Another requester or changed content is refused. Confirm the pending owner decision and absence of runs.
4. Approve explicitly, then verify one real run, matching artifact, independent reviews, lead signoff, result and original requester receipt. Use the normal [MCP continuation](mcp.md) from the same private coordinator for another turn. Verify the same session, executor, criteria and approval. Keep business writes and source notifications off.
5. Before return, stop and reconcile every attempt and external effect. Close open blockers. Release freezes the group and withdraws pending approvals and deliveries. Verify the immutable exported delta against the recorded return hash and the original offer. The source must import it durably, deduplicate by source, generation and hash, verify the readback and issue a matching receipt. Preserve a hold on uncertain outcomes. Repeating the receipt must not cause a second run.

```sh
adc pilot "$PROJECT" reserve /private/offer.json --source-stopped
adc pilot "$PROJECT" release "$PILOT" --evidence "$RECONCILIATION_REFERENCE"
adc pilot "$PROJECT" export "$PILOT" --output /private/return.json
adc pilot "$PROJECT" confirm /private/receipt.json
```

For interrupted or timed-out tasks, verify the executor has actually stopped before adding `--confirmed-stopped`. Never put credentials or private text into the evidence argument. The output contains private task records, delivery evidence and receipts. The receipt includes `version` 1, project ID, source, source reference, generation, pilot ID, return hash and `status` equal to `received`. Transfer files over an authenticated private channel. A checksum detects a mismatch, it does not authenticate a sender.

A [fenced restore](backup.md) pauses reserved and active handoffs. Global activation alone leaves them paused. Confirm the old ADC instance and source are both stopped for this exact generation. Reconcile any work since the backup, including completed returns. Re-establish private grants. Run `adc pilot "$PROJECT" reconcile /private/offer.json --source-stopped --evidence "$RECONCILIATION_REFERENCE"` only when it is safe for this copy to hold that generation. If the original has already returned the item, keep the restored copy isolated.

## Acceptance boundaries

Verify the same team, project and connection after restart, revocation, expiry and backup recovery. Test the local source implementation separately from ADC. An opaque inventory, a simulated handoff, an upstream login or a successful list probe each covers only that specific step. Require independent client and provider evidence before assigning live work. See [acceptance](acceptance.md) and the [migration matrix](coverage.md).
