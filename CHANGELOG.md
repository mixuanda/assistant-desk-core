# Changelog

## 0.15.0rc6 · 2026-12-25 · release candidate

- Add optional [reviewed Linear routing](docs/reviewed-routing.md) for verified organization apps. The owner releases work, two independent service families review the delivered version and a designated coordinator signs it.
- Preserve the native first-receipt decision and deadline. Keep ordinary routing unchanged. Upgrading enables no route, consent, agent or authority. Database schema remains 21.

## 0.15.0rc5 · 2026-12-25 · release candidate

- Ignore native dispatch on issue-only receivers and suppress repeated native deliveries across connections for the same app, project and identity boundary. Keep the original ownership and stop channel.
- Offer an optional [bounded receipt window](docs/initial-receipts.md) on dedicated Linear receivers. A separate owner decision sets the source, a cap of 2–20 receipts and a duration of up to eight hours. Single-use permissions retain their old limits.
- Stop the window on failed, cancelled or uncertain effects. Keep unresolved sends attached to their authorization even when the owner withdraws pending receipts.
- No new permission on upgrade. Retain schema 21. Close each window and reconcile every external result before downgrade.

## 0.15.0rc4 · 2026-12-25 · release candidate

- Separate a single owner-approved Linear receipt from result writeback. A routed connection with exactly the corresponding two operations and writeback disabled can request this narrow permission. Without matching consent, no receipt action or draft is created on that path.
- Preserve the full reply permission check, project and team restrictions, login binding, review requirements, visibility deadlines and uncertainty handling. No new grants, schema changes or automatic sends on upgrade.

## 0.15.0rc3 · 2026-12-25 · release candidate

- Require a current heartbeat to claim work. At exact lease expiry the worker is offline, and reconnecting records one transition.
- Keep a slow request on another connection from blocking a time-sensitive receipt. Concurrent consumers still serialize actions for the same connection.
- Add [one-time Linear intake receipts and optional Slack acknowledgement](docs/initial-receipts.md). Owners can allow a single fixed receipt for a verified source. The permission cannot approve a task or be reused after an uncertain result.
- Improve context handling, question drafts, duplicate detection and review of originating identities.
- Fix cold imports for enterprise handoffs and keep the pilot write restrictions.
- Retain database schema 21. Reconcile work and outstanding actions before rollback. No connector is enabled by upgrading.

## 0.14.0 · 2026-12-20

- Added optional [organization contact](docs/organization-mcp.md) for pinned Dot and Duet identities on a separate pilot installation. Each OAuth grant permits one identity and only its pairing checks. The owner panel shows the destination, check status and expiry.
- Bound each receipt to its own OAuth family. Limited checks to ten minutes and refresh to the original eight-hour pairing. Owners can disconnect the two clients individually.
- Kept personal connections, local handoff keys, worker access, approval policy and office permissions separate. Retained schema 21. An upgrade alone grants no additional access.

## 0.13.0 · 2026-12-20

- Added [reviewed permission changes](docs/integrations/google.md#review-organization-permissions) for the same Google Workspace or Microsoft 365 organization owner connection. Preview operations, scopes and file access. A fresh owner session, verified account and complete consent must match before replacement. Resolve pending actions first.
- Distinguished blocked pilot writes, unselected services, individual service checks and historical operation results. Added a low-content Drive ID check. Google access token expiry and any reported time limit on the offline grant are shown separately.
- Added approval-gated [plain-text replacement](docs/integrations/google.md#replace-a-plain-text-file) with preflight, an original-ID check and checksum readback. It requires exclusive editing. Google does not guarantee an atomic version check for this upload. An optional [Google Picker companion](examples/google_picker/README.md) runs outside ADC.
- Retained schema 21, the original first-read consent route, separate agent clients and pilot write restrictions. An upgrade alone enables no new operation. Tenant authorization, Picker access, provider writes and renewal require independent acceptance.

## 0.12.0 · 2026-12-19

- Added an owner-only [Enterprise](docs/enterprise.md) view of organization connections, operation evidence, review access, source differences and pilot custody. Owners can prepare disabled identities without copying credentials.
- Added host commands for atomic inventory comparisons, case and revision lookup and explicitly held new requests. A pilot project enforces the coordinator, organization boundary, owner gate, independent delivery review and return procedure. Assigned coordinators can discover and start held requests through private MCP and acknowledge a targeted reservation. Restored pilots stay paused until reconciled individually.
- Added fresh read consent on verified identity-only Google Workspace and Microsoft 365 organization connections. Microsoft Graph now separates owner and agent clients, validates the delegated scopes, pins the user object and supports three list checks. Existing Microsoft clients default to owner access.
- Improved transfer checks for missing evidence, dependencies and unmapped review policy. Release now preserves attempt, approval, session and receipt history and blocks unresolved effects. See the [schema 21 migration procedure](docs/migration.md#moving-from-0110-to-0120).
- The release includes generic interfaces. Real tenant permissions, production adapters, external execution and end-user notification behavior require independent verification.

## 0.11.0 · 2026-12-17

- Shipped [the Gemini Team gateway](docs/gemini.md) in the ADC wheel with its own loopback listener, operator-confirmed OAuth, rotating grants, a fixed organization coordinator and a managed text executor. The host can adopt a compatible standalone database and renew the pinned key in place.
- Extended **Agent alerts** to sealed organization notes and reminders for that coordinator's own local tasks. The dashboard separates binding, retrieval and acknowledgment. Background checks and mobile notifications need account-specific verification in Gemini Team.
- Added schema 20, a [migration guide](docs/migration.md), an isolated systemd example and a [two-process acceptance check](scripts/check_gemini.py). Existing personal routes and grants keep their own behavior.

## 0.10.0 · 2026-12-17

- Added [Agent alerts](docs/alerts.md) with encrypted owner notes, opt-in personal coordinator messaging and recipient-specific approval, blocker and completion reminders. Shared and dedicated personal connections can fetch, acknowledge and check their own messages.
- Added a filtered `adc.alert` [MCP event](docs/mcp-events.md) with an explicit identity, signed callbacks and an operator-approved receiver. A shared grant still cannot subscribe to the unrestricted inbox.
- Added separate transport, fetch and receipt evidence, client instructions and optional browser notifications in an open dashboard. Verify background wake-up in each vendor app.
- [Schema 19](docs/migration.md) starts with no routes or historical alerts and preserves existing grants. Fenced recovery disables routes and retires pending alerts.

## 0.9.0 · 2026-12-15

- Added [personal OAuth choices](docs/personal-mcp.md) for Dot and Duet on the existing endpoints. Use a dedicated grant or let a trusted ChatGPT/Dot or Cowork/Duet pair select an identity on each tool call. Any holder of a shared credential can act as either approved identity.
- Added separate contact evidence and identity checks on the dashboard. Shared grants require explicit selection for work and use inbox polling. Existing credentials stay single on [schema 18](docs/migration.md).
- Added [private continuation receipts](docs/mcp.md#continuation-receipts) so an owner can distinguish invalid arguments, missing access and a different requester. Earlier calls have no retrospective evidence.
- Extended the [offline SDK check](docs/acceptance.md#independent-coordinator-check) for both shared connections. Verify each real client separately before relying on it.

## 0.8.1 · 2026-12-14

- Fixed an integration that could run on a bundled worker but could never receive final sign-off. Explicitly select [final text as the deliverable](docs/delivery-reviews.md#choose-the-integrated-artifact) when appropriate. Download and check the exact recorded UTF-8 text. File and build integrations require an external executor that reports the artifact.
- Check compatibility when proposing a plan or requesting a combined delivery, before creating unreviewable work. Existing evidence, version checks, independent votes and dependency rules still apply.
- [Schema 17](docs/migration.md) preserves existing decisions. Older incomplete submissions never gain a fabricated artifact on upgrade.

## 0.8.0 · 2026-12-14

- An owner can turn a confirmed incoming request into a [reviewed plan](docs/workbench.md#plan-an-existing-request). Its existing task receives the integrated delivery. Each part waits for the signed plan, the applicable owner decisions and the first two confirmed replies. A replacement retains the original acknowledgment and requires a reviewed update on the same thread.
- A stop on that request also withdraws pending proposals and stops outstanding work on its current plan. Check active workers for cancellation confirmation. A Slack mention alone cannot convert a question or ambiguous text into an assignment.
- An independent [Linear creation check](docs/integrations/linear.md#review-a-proposed-issue) compares the original issue with its approved content, creator, team and parent. Link a matching creation to work while keeping upstream status evidence separate.
- Recorded Linear activity time, owner approval delay and verified read time now appear separately when available. Measure actual first display in the original client.
- [Upgrade](docs/migration.md) to schema 16 from a verified backup. Recheck real providers and hosted clients on the target build before relying on any route.

## 0.7.0 · 2026-12-14

- Added the [Workbench](docs/workbench.md) for due dates, forecasts, verified starts, source evidence, private watches, usage estimates, manual quota samples and local daily reports. Optional Slack summaries contain only counts for the pinned boundary and require separate owner approval.
- A reviewed plan can include parallel parts, prerequisites and an integration step. Approval and launch are distinct. A rebuild preserves unaffected accepted work, requests fresh decisions and links previous deliveries to their replacements.
- Goal comparisons, holds, clearance evidence, owner reminders and separate release decisions support follow-up. A release decision records intent and executes no action.
- Eligible incoming tasks can use three separately approved replies with original-thread readback. Private coordinators can propose plans and track assigned blockers. Public personal clients keep their existing permission ceiling.
- Storage advances to schema 14. Read [migration guidance](docs/migration.md) and qualify each live account and route separately.

## 0.6.0 · 2026-12-13

- Original coordinators can continue a completed, exclusively delegated session with the same executor, model and safeguards. MCP executor listings include the project ID.
- Added [delivery reviews](docs/delivery-reviews.md), recorded revisions, independent service checks, coordinator sign-off and local rework. Dependencies and final replies wait for acceptance. New direct tasks using `approval=review` now require an independent check after completion.
- Signed messages have local handling decisions and corrections. Linear comments retain the original issue and thread. A first progress activity can be prepared for a new session under separate owner approval.
- [Linear proposals](docs/integrations/linear.md#review-a-proposed-issue) bind the original app, search, parent and coordinator decision. Only the originating agent may submit an approved version. The owner separately approves each provider write.
- Migrations 7–9 retain old tasks and grants. Review [upgrade guidance](docs/migration.md) and repeat client checks before relying on a new route. The 0.5.1 personal-client results remain scoped to the previously tested flow. New provider operations and activity timing need live qualification.

## 0.5.1 · 2026-12-13

- The tab bar keeps its selected tab in view when the dashboard changes width. This covers the MCP client setup and network settings on small displays. The authorization policy, routing, storage and runtime requirements stay unchanged.

## 0.5.0 · 2026-12-13

- Added opt-in [personal MCP profiles](docs/personal-mcp.md) for ChatGPT chat and Claude Cowork. Each exact callback can authorize a matching personal external coordinator. Discovery and tool metadata cover at most `read`, `dispatch` and `inbox`. A public personal endpoint accepts ADC OAuth access tokens only.
- Hybrid mode supports a single dedicated HTTPS MCP origin with private events, workers, management and office callbacks. A loopback dashboard retains a private MCP route for existing static-key clients in personal mode.
- OAuth redirects identify the issuer on success and denial. ADC revalidates the registration and callback at consent, exchange, renewal, authenticated access and event delivery. Public registration has a separate rate limit from private login.
- The dashboard includes hosted setup instructions, an explicit denial action, full account details and a scoped identity check. A new optional manifest registers both profiles without credentials. The [SDK exercise](docs/acceptance.md#independent-coordinator-check) covers four isolated coordinators. Account entitlements and vendor-specific notification behavior require separate acceptance.
- Schema 6 and runtime dependencies are unchanged. Review [migration notes](docs/migration.md#moving-from-040-to-050) before changing an existing MCP deployment.

## 0.4.0 · 2026-12-13

- **Agents** groups coordinators, executors and reviewers. [Add a coordinator](docs/agents.md#add-a-coordinator) from the dashboard or register Dot and Duet with an optional post-setup manifest. The dashboard suggests coordinator permissions for Dot, Duet, Work and Gemini. An owner still chooses every grant.
- External clients distinguish registration, an unused credential, recorded contact, required renewal and lost access. A single current credential must cover all three coordinator scopes for the full check. Old requests remain historical after revocation.
- MCP setup opens on the selected identity and resets configuration fields on a switch. Agent `whoami` includes provider, boundary and role. Generated instructions target one inbox probe, even with older unread messages.
- Diagnostics follow the latest delegated task and its current attempt. A success acknowledgment belongs to the requester and exact completion event. Task details identify the requester and executor.
- Added [independent SDK checks](docs/acceptance.md#independent-coordinator-check) for two disposable clients. Real account entitlements and native wake-up remain separate [acceptance items](docs/compatibility.md). Existing permissions, schema 6, REST v1 defaults and runtime dependencies are unchanged.

## 0.3.0 · 2026-12-13

- Project owners can [verify a reply](docs/reply-verification.md) from a task or operation receipt. ADC reads the original GitHub comment, Slack message or Linear activity or comment. It compares the object, destination, author and exact text, and records a separate audit event. Checks require the matching read permission and never replay a write.
- GitHub App access uses a token limited to the selected operation for each request. ADC verifies the app and installation IDs, retains bot-generated CI evidence, ignores bot comments and matches complete mentions. Follow-up comments can reuse a successful session for the same agent, connection, repository, issue and sender.
- Slack checks use a bounded timestamp window. Resolved reviews and revoked reviewer assignments withdraw unsent buttons. Linear checks the owning agent and original session, team, issue and parent when applicable.
- Added offline coverage for all 21 operations across these three adapters, including approval, identity loss, repeated events, readback and cancellation. Real accounts and native notification behavior require [separate acceptance](docs/acceptance.md#optional-platform-checks).
- No new runtime dependency or storage migration. The release uses schema 6 and protocol v1. Review [upgrade guidance](docs/migration.md) for existing connections.

## 0.2.0 · 2026-12-13

- Review installation health under **Settings → Maintenance** or with `adc status`. See outstanding work, worker logins and versions, expiring credentials and callback subscriptions, pending decisions and unresolved receipts. `adc status --check` exits nonzero when operator review is needed. Readiness probes remain independent.
- Create a private, atomically published snapshot and use **Verify restore** or `adc verify-backup` to rehearse recovery with the matching key. Each new snapshot needs its own check. A verified snapshot can be exported with a native [age recipient](docs/backup.md#encrypt-an-export) and a pinned digest.
- Verify a separate snapshot offline or supply `--sha256` during a permanent restore. Restored copies cancel pending webhook deliveries and unapproved connector requests, withdraw obsolete decisions and discard inherited backup receipts. Review external effects before activation.
- Show pairing expiration in the worker list. Automatic routing skips revoked or expired worker credentials and adapters reporting a failed CLI sign-in.
- Storage remains at schema 6. Follow the [upgrade checklist](docs/migration.md) and restart paired workers on the same version.

## 0.1.1 · 2026-12-13

- Separated Google OAuth clients for direct owner actions and approved agent requests. Existing Google connections are owner-only. **Recreate affected agent access** with a dedicated Google AI client. Read the [upgrade instructions](docs/migration.md#upgrade-google-connections-from-010-and-earlier) before deploying.
- Added links to Google project setup, explicit client selection, identity-only confirmation and help for common authorization failures. A cancelled reauthorization makes the previous connection status clear.
- Prevented Google client IDs from switching roles across projects and local revocation. Check the role again when executing queued operations and returning results to agents. Protocol v1 and schema 6 remain in use.

## 0.1.0 · 2026-12-13

First self-hosted release for a single Linux control plane. Protocol v1 and database schema 6.

- Use the dashboard, CLI, REST API and MCP gateway for project-scoped work, approvals, worker leases, session continuation and receipts.
- Run locally or use paired workers. The [compatibility matrix](docs/compatibility.md) records the exact Linux, client and protocol checks.
- Connect Google Workspace independently of AI accounts. Qualify each tenant, grant and operation before using office data. Other optional adapters and native client wake-up have individual acceptance requirements.
- Download the wheel with its dashboard, hashed requirements, source archive, runtime inventory and checksum manifest. See [installation](docs/installation.md) and [backup and recovery](docs/backup.md).

Back up before upgrading from a preview. Review [migration](docs/migration.md) before changing ownership of any active workflow. Upgrading ADC does not transfer work from another system.

## 0.1.0-rc.2 · 2026-12-13

- Separated read failures from unresolved external writes during execution, restart and restore. A read cannot be reconciled as a completed write. Owners can review a failed read before making a new request.
- Refreshed pending operation receipts until a result arrives and expanded credential redaction.
- Added clean Git tree builds, wheel and license checks, a runtime CycloneDX inventory and a byte comparison across independent builds. Added an installed-wheel test for a prepared project, approval, continuation, backup and fenced recovery.

## 0.1.0-rc.1 · 2026-12-13

- Added optional host-side preparation of first-project workers without an administrator password. The owner claims the prepared project with the one-time setup code.
- Added minimal Google Workspace service checks and readable mail, file, calendar, document and spreadsheet receipts. Further requests require an explicit action.
- Added a readiness endpoint and container health check that distinguish a running web server from a fenced or unavailable control plane.
- Rehearsed a native upgrade with enrolled Linux ARM64 workers and a fenced rollback snapshot. Verified the resulting project, browser session and completed task.

## 0.1.0-beta.4 · 2026-12-13

- Added optional [MCP Events](docs/mcp-events.md) for scoped inbox notifications, with signed callback verification, durable leases, renewal and key rotation.
- Added exact callback policy, public address pinning with TLS hostname checks and retry rules. Dashboard subscriptions show the origin and verification status without exposing the native callback URL.
- Schema 6 keeps existing ADC webhook subscriptions intact. MCP event delivery is disabled until the operator configures trusted hosts. A hosted chat's wake-up remains a separate acceptance test.

## 0.1.0-beta.3 · 2026-12-13

- Added a dedicated [Google Workspace](docs/integrations/google.md) page, web client import, scope previews, read presets and operation receipts.
- Expanded Gmail, Drive, Calendar, Docs and Sheets to 27 operations. Existing-file reads require a separate choice. Writes and agent requests require approval.
- Pinned verified Google accounts by subject, checked scopes and offline access, and enforced organization boundaries during authorization and refresh.
- Added synthetic provider tests and exercised setup and scope selection on desktop and mobile-width Chromium.

## 0.1.0-beta.2 · 2026-12-13

- Added an independent Antigravity CLI worker for eligible Google AI accounts. Existing external Antigravity identities remain external.
- Added optional sign-in checks, service-manager credential input and a two-turn `adc check-cli` command. Tightened final result, session, size and cancellation handling.
- Verified paired Codex, Claude Code and Antigravity CLI execution on Linux ARM64. Each completed two approved synthetic tasks with a matched session, correct recall and usage evidence. See [compatibility](docs/compatibility.md).

## 0.1.0-beta.1 · 2026-12-13

- Added five network layouts, a dashboard planner, anonymous route checks and the `adc network` command.
- Separated dashboard, MCP, signed callbacks and paired worker hosts. Added optional origin-side Cloudflare Access verification and private owner consent.
- Bound MCP OAuth credentials to their resource. Schema 5 requires a new consent for earlier OAuth clients. See [upgrade notes](docs/migration.md).
- Added [deployment recipes](docs/networking.md) for Tailscale, Cloudflare Tunnel, combined deployments and existing HTTPS proxies.

## 0.1.0-alpha.1 · 2026-12-13

Initial development build of Assistant Desk Core under the [MIT License](LICENSE).

- Added local setup, project membership, independent agent identities, optional managed execution and paired outbound nodes.
- Added manual and capability-based assignment, dependency handoff, ordered workflows, interactive owner gates, execution leases, evidence, continuation, cancellation and recovery.
- Added the project dashboard, MCP client configuration generator, connection tests, worker resources, audit events, cost reporting and setup guide.
- Added REST v1 with a separate monitoring scope, MCP Streamable HTTP and stdio, limited public-client OAuth, live inbox resource notifications, inbox receipts, signed events, retries and dead delivery inspection.
- Added an opt-in, text-only loopback model adapter with worker-side model pinning and bounded conversation checkpoints.
- Added experimental AI, CLI, collaboration and office adapters. See [verification status](docs/compatibility.md).
- Added versioned SQLite storage, verified backups, fenced restore, read-only inventory, explicit transfer and rollback. Schema 2 records the session for each execution attempt. Schema 3 binds each delegated connector request to one revocable tool grant. Schema 4 indexes recipients for scoped notifications.
- Added Docker and native installation, configuration manifests, operator documentation and synthetic acceptance cases.

No production workload, vendor account, DNS zone or external approval policy is automatically adopted.
