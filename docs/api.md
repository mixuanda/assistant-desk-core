# REST v1 reference

Read the running server's `GET /api/v1/openapi.json` for request schemas, types, validation bounds and query parameters. `GET /healthz` returns version, schema, server time and whether a restored installation is fenced. All times are Unix seconds unless supplied as provider metadata. The server caps request bodies at 2 MiB.

Use HTTPS except for loopback. Send `Authorization: Bearer <scoped-token>` on every programmatic request and `Content-Type: application/json` when submitting JSON. The dashboard uses an HttpOnly SameSite cookie. Unsafe cookie requests need the exact Origin or an explicit `X-ADC-Client` header for a non-browser operator. Use the configured Host for [each role](networking.md). Dashboard and external REST clients use `ADC_ORIGIN`.

## Installation routes

| Method and path | Purpose |
| --- | --- |
| `GET /readyz` | Readiness for use or initial setup. HTTP 503 for a fenced installation, failed service cycle or stopped supervisor. |
| `GET /api/v1/setup` | Check whether initialization is complete and whether executors were prepared on the host |
| `POST /api/v1/setup` | First use only. Submit `code`, `name`, `password` and `project`. Returns the administrator and project IDs and a session cookie. |
| `POST /api/v1/login` | Local `name` and `password`. Interactive session lasts 12 hours. |
| `POST /api/v1/logout`, `POST /api/v1/password` | Revoke this session or submit `current` and `password` to rotate the password and other personal grants |
| `GET /api/v1/me`, `GET /api/v1/catalog` | Interactive profile, memberships, supported clients, connector operations, credentials required and scopes |
| `GET /api/v1/consent/{pending}` | Inspect an active MCP request in the private browser session, including the callback profile in `provider` and the eligible personal providers in `providers`. |
| `POST /api/v1/consent/{pending}` | Interactive project owner submits `project_id` and `allow`. An approval requires `agent_id`. Only an explicit [personal pair](personal-mcp.md#choose-the-connection) can use `alternate_agent_id`. The response contains the registered redirect with state, issuer and a one-use code or denial. |
| `POST /api/v1/projects` | Installation administrator creates a project with `name` |
| `GET /api/v1/network` | Installation administrator reads the active origins and Access flags |
| `POST /api/v1/network/plan` | Administrator validates a proposed layout without writing it or making network requests |
| `POST /api/v1/network/check` | Administrator checks the current origins anonymously without following redirects |
| `PUT /api/v1/maintenance` | Administrator sets `backup_hours`, `retain` and `upgrade_channel` |
| `GET /api/v1/maintenance/status` | Installation administrator only. Aggregate `workers`, `traffic`, `backup`, `follow_up` and `checks` across projects. See [maintenance checks](backup.md#read-the-maintenance-report). |
| `POST /api/v1/maintenance/backup` | Installation administrator creates a local snapshot after integrity and foreign key checks. Returns `file`, `bytes`, `sha256` and `at`. |
| `POST /api/v1/maintenance/verify-backup` | Installation administrator rehearses the latest restore and records its receipt. Empty request body. Returns `ok`, `fenced`, `schema`, `sha256`, `at` and `counts`. The host retains all key material and snapshot bytes. |
| `POST /api/v1/enroll` | Exchange a one-time `code` and `protocol: 1` for a worker credential |
| `POST /hooks/{connection_id}` | Signed provider event. Exact bytes and account identity are validated before ingestion. |

## Project routes

Prefix each path below with `/api/v1/projects/{project_id}`. A scoped token for another project is rejected. IDs are opaque. Obtain them from creation responses or dashboard copy controls. Unknown data is null or absent.

| Method and path | Purpose |
| --- | --- |
| `GET /alerts` | Interactive owner. [Routes and recent metadata](alerts.md), per-recipient pending counts and separate callback, fetch, withdrawal and acknowledgment times. Use the oldest `seq` as `before`, with `limit` from 1 to 100. No message bodies. |
| `PUT /alerts/routes/{agent_id}` | Interactive owner. Replace the settings. Required boolean `enabled` and optional booleans `peers`, `decisions`, `blockers`, `completions`, `push`. Omitted options default to false. Pass only `{"enabled":false}` to switch off. |
| `POST /alerts/messages` | Interactive owner. Address one enabled personal coordinator with `recipient_id`, `text` (1–2,000 characters) and a unique `request_id`. Retry unchanged. Returns the inbox event ID and creation time. |
| `GET /mcp/continuations` | Interactive owner only. Read [continuation outcomes](mcp.md#continuation-receipts) newest first. Optional `limit` or exact lowercase 16-character hexadecimal `receipt`. |
| `GET /overview`, `GET /monitor` | Dashboard data or a reduced node, queue, alert and usage snapshot for a `monitor`-only user credential |
| `GET /desk`, `GET /desk/capacity` | Project evidence and slot, usage and quota observations. Queue views include `open`, `progress`, `running`, `today`, `attention`, `watching`, `changes` and `all`. Use `zone`, `before`, `limit` and optional `task_id`. |
| `POST /desk/matches`, `PUT /tasks/{id}/plan` | Compare a goal and title. Update dates and estimate under the current plan version with a note. |
| `PUT /tasks/{id}/watch` | Personal `watching` boolean. Optionally mark changes read through a visible event sequence with `through`. |
| `PUT /tasks/{id}/source`, `POST /agents/{id}/quota` | Interactive owner can link a successful Linear read or independently verified creation by `action_id` or record an expiring quota sample with its reference. |
| `GET /plans`, `POST /plans`, `GET /plans/{id}` | Page plans as a project user, [propose a breakdown](workbench.md#example-request) or read a single authorized plan. |
| `POST /plans/launch`, `POST /plans/rebuild`, `POST /plans/withdraw` | Launch by `plan_id` and `revision`. Rebuild also needs `request_id`, `ref` and `note`. Withdraw an unlaunched proposal by ID and note. |
| `POST /tasks/{id}/plans` | Interactive owner. [Plan a confirmed request](workbench.md#plan-an-existing-request) with a plan proposal and a `reply` object containing `phase` set to `plan`, `responsibilities`, `dependencies` and `next_step`. Include a revised `reply` when rebuilding a linked plan. |
| `GET /tasks/{id}/thread`, `POST /tasks/{id}/thread` | Inspect or prepare the next eligible phase of an original-thread exchange. Require separate approval and readback for each write. |
| `POST /tasks/{id}/followups`, `GET /desk/followups`, `POST /desk/followups/{id}` | Create a hold or personal item, inspect permitted items, or apply a step with its version, note and applicable observation. |
| `GET /tasks/{id}/decisions`, `POST /tasks/{id}/decisions` | Read or record release decisions for the signed revision, purpose and target. This endpoint never performs external actions. |
| `GET /desk/daily`, `GET /desk/daily/channel`, `POST /desk/daily/channel` | [Daily preview](workbench.md#preview-the-local-day), separate owner preview of a pinned channel by connection and zone, then a request with that fingerprint and previous action ID if applicable. |
| `GET /agents`, `POST /agents` | List human-visible identities or register provider, adapter, account, boundary, capabilities, role, permissions, allowed models and optional worker or connection ID |
| `PUT /agents/{id}/profile` | Update `role`, `models` and `capabilities` while preserving the pinned client, account and environment |
| `GET /agents/{id}/diagnostics`, `POST /agents/{id}/observations` | Inspect actual evidence, optionally for a `probe_id`. A logged-in owner can record a separate `capability`, `finding`, `client_version` and `evidence`. |
| `PUT /agents/{id}/permissions`, `POST /agents/{id}/ping` | Update the maximum grants or place an inbox probe |
| `GET /workers`, `POST /workers`, `POST /workers/{id}/pair` | List nodes with `credential_expires_at` (null for managed or unpaired), register a node or replace its pending pairing code |
| `PUT /workers/{id}/profile` | Update `capacity` and `labels` without interrupting existing leases |
| `PUT /agents/{id}/enabled`, `PUT /workers/{id}/enabled` | Set `enabled`. Disabling revokes credentials. |
| `POST /heartbeat` | Worker-only resources, adapters and running run IDs. Returns capacity, lease duration and stop list. |
| `GET /tasks` | Filter `status` and `search`, page with `before` and `limit`. Agents see assigned or requested tasks. |
| `POST /tasks`, `POST /workflows` | Asynchronous task or atomic ordered `stages` array of 2–20 task requests. Returns HTTP 202 and tracked IDs. |
| `GET /tasks/{id}` | Read task details, dependencies, attempts, session, approval history and writeback evidence |
| `POST /tasks/{id}/cancel`, `POST /tasks/{id}/recover` | Stop or request `retry` or `resume` with `reason` and `confirmed_stopped` when required. Owner approval follows. |
| `POST /claim`, `GET /runs/active` | Reserve one compatible task or recover the caller's outstanding run references |
| `POST /runs/{id}/events` | Send an execution progress event |
| `GET /sessions`, `GET /sessions/{id}` | Session listing and authorized history, checkpoints and provider references |
| `GET /approvals?pending=true`, `GET /blockers` | Separate review requests from internal dependencies and failed execution |
| `POST /approvals/{id}` | Submit boolean `approve` and mandatory `note`. Plan, issue draft, delivery and sign-off decisions also require the exact [revision](delivery-reviews.md). Sensitive owner decisions need a logged-in browser user. |
| `GET /logs`, `GET /usage` | Redacted log tail, optional `run_id` and `before` sequence. Usage totals include counts of reporting and priced runs. |
| `GET /events`, `POST /events/{id}/ack` | Project audit or agent inbox. `after` is a sequence cursor. Add `pending=true` for unacknowledged addressed events. |
| `GET /subscriptions`, `POST /subscriptions`, `POST /subscriptions/{id}/renew`, `DELETE /subscriptions/{id}` | Manage target, HTTPS URL, event type list and expiration |
| `GET /deliveries`, `POST /deliveries/{id}/retry` | Inspect the last 150 attempts or explicitly retry an eligible failed delivery |
| `GET /connections`, `POST /connections`, `DELETE /connections/{id}` | Inspect redacted records, create a connector or revoke local credentials. For Google, `config.oauth_use` is `interactive` (default) for owner actions or `agent` for delegated tools. Use distinct OAuth client IDs. |
| `GET /connections/{id}/diagnostics`, `PUT /connections/{id}/routing` | Inspect real directional activity or replace `route_agent` and `writeback` as an interactive owner |
| `POST /connections/{id}/authorize`, `POST /connections/{id}/test` | Get the provider OAuth URL for the current browser session or verify the account |
| `POST /connections/{id}/workspace-check` | Interactive owner checks enabled Google Workspace read endpoints or Microsoft Graph lists on a standard client. Send `{}` or, for Google only, include any of `file_id`, `document_id` and `spreadsheet_id` for test objects. The response and diagnostics contain service status without file or message content. |
| `POST /connections/{id}/actions` | Queue an approved operation name and `params` object. `Idempotency-Key` required. Google requires an owner connection. |
| `GET /agents/{agent_id}/tools`, `PUT /agents/{agent_id}/tools/{connection_id}` | Inspect grants or, as a signed-in owner, replace the grant with an `operations` array. Google requires a dedicated agent connection. An empty array revokes a grant, including a retired one. |
| `GET /tools` | Agent-only list of explicitly granted connectors and operation parameters |
| `POST /tools/{connection_id}/actions` | Agent with `tools` permission requests an operation with `operation` and `params`. Requires `Idempotency-Key` and an interactive owner decision for reads and writes. |
| `GET /tools/actions/{action_id}` | Agent reads the result of its own request with its original active grant |
| `GET /actions`, `GET /actions/{id}` | Owner-only recent list and detailed read result or write receipt. Details include `read_only` and optional `reply_check` with `permission`, `available`, `reason` and `last`. A failed read needs a fresh request. |
| `PUT /incoming/{id}/decision` | Correct a classified item with `decision` (`context`, `question`, `handoff`, `clarify`) and `note`. No task or provider write. |
| `POST /incoming/{id}/reply` | Prepare `text` for an unanswered Slack or Linear question on the original thread. Separate owner approval and readback follow. |
| `POST /linear/drafts`, `GET /linear/drafts/{id}` | [Propose and inspect a Linear issue](integrations/linear.md#review-a-proposed-issue) through the author’s own active grant. The project owner can inspect proposals. |
| `POST /actions/{id}/verify-reply` | Interactive project owner only. Check a [supported reply or issue creation](reply-verification.md) using its existing read grant. No body or caller-supplied upstream ID. Returns `state`, `checks`, `action_id`, `connection_id`, `operation`, `at` and an optional `detail`. Each check appends a `reply.checked` event. Connection diagnostics include `last_reply_check`. |
| `POST /actions/{id}/reconcile` | For an unresolved write only, an interactive owner verifies the upstream object and records `confirmed` or `not_applied` and evidence. This never sends the request again. |
| `GET /incoming`, `POST /incoming/{id}/route` | Owner-only signed inbox and one-time routing with `agent_id` and optional `writeback` |
| `GET /incoming/{id}`, `PUT /incoming/{id}/reviewed` | Inspect the full signed entry or set `reviewed` to true or false on a pending or reviewed event. No dispatch or reply follows. |
| `PUT /policy` | An interactive owner can replace the dispatch policy. Include every value to avoid reverting omitted ones to defaults. |
| `GET /members`, `PUT /members`, `DELETE /members/{id}` | Inspect local project membership. Changes require an interactive owner. |
| `GET /credentials`, `POST /credentials`, `DELETE /credentials/{id}` | List metadata, issue a scoped credential once or revoke it. Use an interactive dashboard session to issue. |

The interactive catalog describes each client's primary `adapter`. A provider with `external_client: true` also accepts `adapter: "external"` without a worker. Keep a calling coordinator separate from a runner. For `local-model`, provide a non-managed `worker_id` and exactly one model ID. The paired worker reports `resources.local_model` and lists the adapter only when its server advertises that ID.

## Organization projects

The following routes use the same `/api/v1/projects/{project_id}` prefix. The enterprise report, inspections and setup require an interactive project owner. Reports and selection checks never initiate a provider request. See the [organization guide](enterprise.md).

| Route | Contract |
| --- | --- |
| `GET /enterprise` | Report private organization roles, operation evidence, current inventories and the latest 100 handoffs. |
| `POST /enterprise/prepare` | Submit `{"confirm":"disabled-only"}` to add missing disabled roles. No credentials issued. |
| `POST /enterprise/check` | Check `requester_id`, `executor_id`, `lead_id` and `acceptance`. A pilot requires medium or large. |
| `GET /enterprise/shadow/{source}` | Inspect records with optional `limit` (1–200), `after`, `state`, `present` and hexadecimal `prefix` (8–64). Missing records remain visible. |
| `GET /enterprise/shadow/{source}/{ref}` | Read up to 25 historical changes with optional `before` and up to 100 related references from the same exporter. |
| `GET /enterprise/cases/{prefix}` | Resolve an unambiguous case prefix and list 100 records per page. Pass `next` as `offset`. |
| `POST /enterprise/pilots/{pilot_id}/start` | Original private coordinator only. The exact `title` and `prompt` must match a previously reserved host offer. A successful replay returns the original task. |
| `POST /connections/{id}/workspace-preview` | Interactive organization owner, verified owner client. Send the full desired `operations` list and Google `file_access` (`selected` or `existing`). Returns old, new, added and removed operations and scopes, file modes, writes, pilot policy and a ten-minute review token. Empty operations request identity only. |
| `POST /connections/{id}/workspace-change` | Submit `{"review":"<single-use review>"}` in the same session. Follow the returned URL. No connection update occurs before a fresh, pinned OAuth exchange. Pilot writes, active or uncertain actions, changed policy, stale account state and replay are blocked. |
| `POST /connections/{id}/workspace-consent` | Interactive owner requests a nonempty list of distinct read `operations` on an identity-only organization connection. Google accepts `file_access`. Continue at the returned provider URL in the same browser session. |

`GET /api/v1/me` includes a boolean `pilots_only` on each visible project. A task's optional `pilot_id` identifies a held request. Authorization, ingestion of inventories, release, export and confirmation of custody stay on the host.

## Agent access and evidence

`GET /api/v1/catalog` includes a `suggested_role` for the dashboard. Existing v1 clients that omit `role` on registration still get `executor`. Set `role: "coordinator"` explicitly for a delegating client. With permissions omitted, this role starts with `read`, `dispatch` and `inbox`. Changing profile roles leaves permissions unchanged.

Human project readers receive an optional `client_access` object for external agents in `GET /agents` and `GET /overview`. It contains the [connection state](agents.md#read-an-external-clients-status), `last_contact_at` for current access and the flags `can_dispatch`, `can_acknowledge`, `can_execute`, `can_review` and `can_coordinate`. Each flag requires a single usable credential with the corresponding effective scopes. The last flag requires all three coordinator scopes together. Refresh grants alone cannot authorize a call. No raw credential data is returned. The legacy `availability` field uses `unknown` until contact and `disconnected` when access ends or requires renewal.

`GET /agents/{id}/diagnostics` includes the event sequence in `probe.seq`. A `probe_id` selects the matching inbox check. The independent `last_delegation` object tracks the newest locally owned task requested from a different executor, its current attempt and the requester's receipt for that exact success event. It is null when no matching task exists. A delivery or executor acknowledgment cannot populate `last_delegation.received_at`.

## Dispatch example

Use a project user key with `read dispatch`. Pass only the key file path through the environment. Use the project and agent IDs from your own sandbox.

```python
import os
from pathlib import Path
from uuid import uuid4
import httpx

base = os.environ["ADC_ORIGIN"] + "/api/v1/projects/" + os.environ["ADC_PROJECT"] + "/"
key = Path(os.environ["ADC_TOKEN_FILE"]).read_text().strip()
client = httpx.Client(base_url=base, headers={"Authorization": "Bearer " + key})
request_id = str(uuid4())
response = client.post(
    "tasks",
    headers={"Idempotency-Key": request_id},
    json={
        "title": "Count words",
        "prompt": "blue blue sky",
        "agent_id": os.environ["ADC_AGENT"],
        "priority": 3,
        "timeout": 300,
        "approval": "none",
    },
)
response.raise_for_status()
task_id = response.json()["id"]
print(task_id, client.get("tasks/" + task_id).json()["status"])
```

Keep the same idempotency key and request body for a retry of the same logical operation. A conflicting reuse returns HTTP 409. Submit a fresh key for a new task. Read `GET /tasks/{id}` for current status. A replay may return the original creation response.

See [delivery reviews](delivery-reviews.md) for acceptance policies, evidence, composite work and rework. For a bundled integration worker, explicitly set `text_artifact` on the composite task or the plan integration only if the final text itself is the deliverable. Other integrations need an external executor reporting a merged artifact.

To request automatic routing, omit `agent_id`, enable automation and provide `capability` and `boundary`. Optional `worker_id` and `model` constrain the match. Priority runs from −10 to 10. Use `depends_on` with existing task IDs, or `stages` for a sequential workflow. A continuation supplies the prior `session_id` and the same agent. Rejected or interrupted work cannot silently start again.

## Connector requests

Use [the delegated tool procedure](tools.md) to select a connection and exact operation. An owner can also queue a connector operation directly from Connections. A non-owner agent can only request operations on its own grant. Poll the returned action ID separately from an execution lease. If a tool requires human approval, keep a current lease only while the executor is actually running.

## Executor sequence

1. Call `POST /claim` with a worker or external-executor credential. An empty queue returns `{"job":null}` with the lease duration. If the response was lost, read `GET /runs/active` before attempting another claim.
2. Store the run ID, task ID, session ID, deadline and execution identity. Send `{"kind":"accept","event_id":"unique-1"}` to `POST /runs/{run_id}/events` only after local acceptance.
3. When execution really starts, send `start` with a new event ID. Attach `external_session` and a permanent HTTPS `link` when available. Session IDs are opaque and immutable once bound.
4. Renew with `heartbeat` well before expiry. Paired nodes also send `POST /heartbeat` listing only actual running run IDs. Stop on a cancellation or lost lease. Use `log` with `message`, or `checkpoint` with structured `checkpoint` data or a real provider session reference.
5. Send `complete` with a nonempty `message`, optional evidence references, checkpoint and available `usage`. Report `fail` with a sanitized diagnostic. Report `cancel` only after the requested stop is confirmed. Each distinct event needs a unique, stable ID. Retry the same event with the same body and ID.
6. A 409 after lease expiry is final for that attempt. Inspect the task, fence the old execution and use controlled recovery. A long task does not hold the original dispatch connection open.

The maximum page size is 200. Tasks, sessions, logs and events default to 50. Actions, incoming entries and deliveries default to 150 and support a `status` filter. Pass `preview=true` on incoming lists for short summaries. Approval and credential lists default to 200. For approval history use `decided=true`. All these lists except logs and events use the last `cursor` as `before`. For logs use `seq`. Events are ascending by default. When requesting `descending=true`, pass the oldest returned sequence as `after` to move backwards. A 401 indicates missing or expired authentication, 403 a boundary or permission mismatch, 404 a missing project resource, 409 a state conflict, 413 a payload limit, 422 invalid fields and 423 a fenced restore.
