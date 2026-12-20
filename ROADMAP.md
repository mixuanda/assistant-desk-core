# Roadmap

## 0.1.0 · Self-hosted core

Operate one control-plane instance with a private dashboard, a persistent queue, project roles, independent agent identities and supervised workers. Start with local analysis, review requests before they run, continue an existing session and keep evidence for recovery. The release includes REST v1, an MCP gateway, a connected inbox and opt-in delivery adapters.

The [compatibility matrix](docs/compatibility.md) records the tested platforms and clients. Each deployment chooses its own providers, credentials and network layout. A release of the core leaves source-system handoff and live platform qualification with each operator.

## 0.2.0 · Operations and recovery

Check worker readiness, rehearse a fenced restore and encrypt a verified snapshot for off-host storage. A two-machine test covered outbound pairing, continued work after restarting the worker and recovery on a different CPU architecture. Every deployment still needs its own recovery key custody and off-host drill.

## 0.3.0 · Collaboration receipts

An owner can check an acknowledged reply against its original object in GitHub, Linear or Slack. The audit history preserves both the write receipt and subsequent checks. Synthetic coverage includes each supported operation, changed authors and destinations, unavailable reads, approval boundaries and continuation.

## 0.4.0 · Independent coordinators

Register coordinating clients separately from workers. Check the permissions of current credentials, verify an individual inbox and follow a delegated task back to its requester. The [SDK check](docs/acceptance.md#independent-coordinator-check) uses disposable identities. Each live client still needs a supported connection path and account-specific validation.

## 0.5.0 · Personal MCP

Connect [hosted coordinators](docs/personal-mcp.md) through a single MCP hostname. Authorize each matching personal identity in the private dashboard. Preserve private local clients and keep the worker protocol, office callbacks and operator routes off the public hostname. Verify the web and Cowork account paths separately before relying on them.

## 0.6.0 · Reviewed handoffs

Keep the original session when adding work, classify signed input, review [the delivered version](docs/delivery-reviews.md) and authorize [Linear proposals](docs/integrations/linear.md) with the original app. Check provider coverage and response time on each deployed route.

## 0.7.0 · Workbench

Plan and [review complex work](docs/workbench.md), recover blocked work and compare upstream activity with execution records. Validate case-by-case authority, team replies, actual quota data and daily reports in each intended environment.

## 0.8.0 · Original requests and verified issues

Carry an incoming request through an independently reviewed breakdown, integrated delivery and original-thread readback. Verify approved Linear issue creation against the saved draft and check first-activity timing on each authorized installation.

## 0.9.0 · Personal coordinator selection

Authorize one registered coordinator or explicitly approve two from the same vendor. Verify each tool call, project, task and receipt against the selected identity.

## 0.10.0 · Personal alerts

Route [private notes and new task reminders](docs/alerts.md) to selected coordinators. Track delivery, retrieval and acknowledgment separately. Qualify background checks and event subscriptions on each actual client.

## 0.11.0 · Gemini Team

Bind [Gemini Agent](docs/gemini.md) to a dedicated organization gateway, receive private owner notes and follow the agent's own local text tasks. Verify scheduled connector access, closed-app delivery and device notifications with each intended tenant.

## 0.12.0 · Organization access and handoffs

The [organization guide](docs/enterprise.md) covers private project setup, inventory comparisons, independent review checks and release of a single pilot. Verify each source's ownership lock, account authorization, native delivery and recovery independently before expanding the trial.

## 0.13.0 · Office permissions and file verification

Review the operation and scope changes for an existing organization owner. Test individual Drive IDs and verify an approved plain-text replacement under the original ID. Keep file selection separate from the control plane. See [Google Workspace](docs/integrations/google.md) and [Microsoft 365](docs/integrations/microsoft.md).

## 0.14.0 · Organization contact

Verify two separate coordinator pairings on a dedicated pilot installation. Owners can issue an expiring challenge and check its receipt or revoke one client. Retain the separate private handoff procedure for actual work.

## Next integration work

1. **Google Workspace.** Qualify Gmail, Drive, Calendar, Docs and Sheets in an authorized test tenant. Check the hosted domain, operation-level consent, existing-file visibility and original-object readback. Verify Workspace Agent separately wherever the organization makes it available.
2. **Microsoft 365.** Extend the experimental delegated Graph adapter from Outlook, calendar and OneDrive operations. Validate tenant policy, identities and write receipts before broadening access.
3. **Team workflows.** Qualify Linear and Slack against dedicated sandbox objects. Require the original thread or issue, independent author, approval, writeback receipt and revocation.
4. **Native notifications.** Check callback registration, idle wake-up, delivery, renewal and expiry for each supported client. Keep polling available where subscriptions are unavailable.

## Operations and migration

- Rehearse a fenced restore and rollback with an off-host copy of the installation's backup and a separately stored key. Evaluate signed artifacts and update channels before introducing unattended upgrades.
- Compare live workflows against [the migration matrix](docs/coverage.md). Keep production ownership with the existing system until the operator authorizes the specific transfer.
- Evaluate audit export, retention, more platforms and additional storage backends against observed workloads. Preserve the v1 contract where possible.
