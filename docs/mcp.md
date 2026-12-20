# MCP configuration and tool reference

ADC provides a Streamable HTTP endpoint at `/mcp` and an optional stdio bridge. It negotiates `2025-11-25`, `2025-06-18` or `2025-03-26`. The bridge sends JSON-RPC over HTTP and emits only newline-delimited JSON-RPC on stdout. ADC returns JSON responses to requests and HTTP 202 for notifications. Both transports expose scoped tools and, with an agent inbox grant, a readable inbox resource. Streamable HTTP clients can also subscribe to resource changes over an authenticated GET stream. ADC does not support the legacy HTTP+SSE transport.

The [Gemini Team gateway](gemini.md) has a separate authorization server, fixed organization identity and restricted tool set. Omit `as_identity` on that endpoint. Use `check_alerts` for pending reminders. This gateway offers neither event subscriptions nor an inbox stream.

## 1. Register each identity

Under **Agents**, register the actual client separately, even if it uses an existing provider account. Choose personal or organization boundary, account label, role and allowed scopes. Keep the client registration independent from any worker assigned to a different agent.

| Use | Minimum useful grants |
| --- | --- |
| Inspect assigned tasks | `read` |
| Poll, verify and acknowledge a targeted event | `inbox` |
| Coordinate work and get its result | `read dispatch inbox` |
| Claim and execute external tasks | `read execute inbox`, external adapter |
| Request selected connector operations | `tools` and an [explicit grant](tools.md), optionally `inbox` to receive outcomes |
| Review eligible independent tasks | `read approve`, separate review identity |

The client needs only the intersection of its credential and current agent grants. A CLI-bound agent executes through its paired worker. A tool call cannot claim a worker-bound task. Do not expose browser sessions, shell access or provider keys to MCP.

### Verify two organization contacts

A dedicated [organization endpoint](organization-mcp.md) exposes only `whoami`, `list_inbox` for the current contact check and `ack_event` for its receipt. The only scope is `org.contact`. General tool descriptions below apply to other endpoints.

### Receive a held request on a private project

Use the loopback control origin and a dedicated short-lived organization agent key. Verify the expected project, agent ID, `pilots_only: true` and `read inbox dispatch` using `whoami`. Only the original external coordinator can start a [reserved pilot](enterprise.md#hand-over-one-new-request). Personal OAuth clients and the Gemini Team gateway do not receive this access.

1. Inspect `list_inbox` for `pilot.reserved`. It includes the pilot ID and the offer expiry. Cross-check the ID using `list_assigned_pilots`. Use the returned `before` cursor to page through additional assignments. These tools omit the original work, source references and acceptance text.
2. Acknowledge only the matching notice with `ack_event`. This records receipt. It does not start the work. ADC queues the notice in the private ledger without a remote callback. A client must poll or listen for inbox changes.
3. Submit the exact original `title` and `prompt` from the trusted source with the `pilot_id` to `start_pilot`. Identical retries while active return the same initial task across HTTP and MCP. Stop if the offer is missing, expired, paused, returned or different. Check the owner approval and run count.
4. Use `get_task`, verify the result and acknowledge only its matching completion. Use `continue_session` with a fresh request ID for a new turn. Each turn needs owner approval, independent review and lead signoff. Ordinary `submit_task` and workflow submissions are unavailable in this project.

### Generate a client configuration

In **Connections → MCP**, select **MCP JSON**, **Codex CLI** or **Streamable HTTP**. The generator uses the running instance's canonical origin. For a local bridge, enter a unique server name, the absolute ADC executable path on the client and a private file path. The browser generates the configuration locally. Never enter a token into the path field. Copy only the new entry into the intended client, preserving existing servers. A path on the control plane may differ from the path on the client.

Use **Verify a client** to select the expected agent or start from **Agents → Set up**. The default server name and example token file use separate identifiers for each client. Switching identities resets the configuration fields. An unavailable identity stops setup. An owner can issue a credential here. Selection alone never binds a token or changes grants. Compare `whoami` with the displayed identity before sending a probe. An HTTP client needs the full endpoint URL and its own authentication setup.

![Client configuration and verification on a disposable loopback instance](images/mcp.png)

## 2A. Local stdio

1. Select **Agents → View identity → Issue scoped credential**. Use a short lifetime. Save it to a private file outside the repository, mode 0600. Alternatively, use the host-side `adc token` command from [configuration](configuration.md).
2. Resolve the absolute path of the installed executable using `command -v adc` or the checkout's `.venv/bin/adc`. Copy the relevant entry from [mcp-stdio.json](../examples/mcp-stdio.json) into your client's local MCP configuration. Adjust the executable, URL and credential file path. Preserve unrelated entries. On a remote machine use its reachable HTTPS URL.
3. Restart the client and explicitly enable the ADC server. If the client can inject a secret but cannot mount a file, pass `ADC_TOKEN` using its secret store instead. Never paste the raw token into command arguments or tracked JSON.

For Codex CLI versions supporting `codex mcp add`, use a unique server name and verify flags with `codex mcp add --help` first.

```sh
codex mcp add adc-studio --env ADC_TOKEN_FILE=/private/adc-studio.key -- /absolute/path/to/adc mcp --origin http://127.0.0.1:8787
codex mcp list
```

To configure Codex with a file, merge [the TOML entry](../examples/codex-mcp.toml) into the intended user's Codex configuration, normally `~/.codex/config.toml`. Preserve all existing tables, correct the executable and token paths, and use a unique table name. Choose one configuration method to avoid duplicate registrations. Check `codex mcp get adc-studio` and restart the client before the first call.

For Claude Code or Gemini CLI versions that support local stdio, use [the JSON entry](../examples/mcp-stdio.json) with a separate key and name per client. For Claude Code use a reviewed local project configuration or the supported user-level MCP registration command. Do not commit a machine-specific `.mcp.json`. For Gemini CLI merge the entry into the user-level `~/.gemini/settings.json` only if that version supports `mcpServers`. Run `claude mcp list` or `gemini mcp list` as the corresponding account, review the client trust prompt, then call `whoami`. If flags or configuration differ, consult the installed client's `mcp --help` before making changes. Remove only the entry you added and revoke the matching key.

To remove the local entry use `codex mcp remove adc-studio`. Revoke its ADC credential separately.

## 2B. Streamable HTTP with an explicit bearer

The examples below use a shared hostname. When [routes are separate](networking.md), replace the entire MCP origin with `ADC_MCP_ORIGIN` for the endpoint, issuer, discovery, resource indicator and stdio bridge. Owner consent still uses the dashboard. The approving browser needs access to both origins.

Use `https://desk.example.org/mcp` and secret-store injection for `Authorization: Bearer <scoped-credential>`. Never append the token to a URL. For Codex CLI, inject the secret into the client environment under `STUDIO_ADC_TOKEN`, then register only its variable name.

```sh
codex mcp add adc-studio --url https://desk.example.org/mcp --bearer-token-env-var STUDIO_ADC_TOKEN
```

Set `Accept: application/json, text/event-stream`, `Content-Type: application/json` and, after initialization, `MCP-Protocol-Version` to the negotiated version. Pass a bearer with **every** request. If an Origin header is supplied it must match the configured MCP origin. Cross-origin browser JavaScript is not enabled. For Cloudflare machine authentication, use the [Access instructions](cloudflare.md). The local bridge can supply both Access headers and the ADC bearer.

## 2C. Remote OAuth with PKCE

For hosted [ChatGPT, Dot, Claude Cowork and Duet](personal-mcp.md), follow the dedicated profile instructions. Those profiles restrict public access to OAuth, advertise each tool’s `securitySchemes`, and retain a private static-key bridge on a loopback dashboard.

Use the generic path below for compatible public clients that cannot accept static headers. Confirm support for dynamic client registration, S256 and resource indicators on the exact account and client.

1. Configure a reachable HTTPS origin and [protect the machine and browser routes separately](cloudflare.md). Verify the dashboard operator can complete login. Sign into the project that will own the grant.
2. Obtain the **exact callback URI from the MCP client**. Do not guess it or substitute the office integration callback. Add it to `ADC_MCP_REDIRECTS` and restart ADC. Use an exact allowlist. The only HTTP exception is a loopback callback.
3. Point the client at `https://desk.example.org/mcp`. A missing bearer returns HTTP 401 with the protected resource metadata location. Confirm the issuer at `/.well-known/oauth-authorization-server`. Client registration at `/oauth/register` accepts public clients with `token_endpoint_auth_method=none`.
4. The client sends a random state, `response_type=code`, the exact callback, a `code_challenge` with method `S256`, space-separated scopes and `resource=https://desk.example.org/mcp` to `/oauth/authorize`. The default request is `read inbox`. Review client ID, callback, resource, project and scopes in the dashboard. Select a single eligible agent. Grant only requests you initiated. Choose **Deny** to refuse. Every return to the client includes `iss` matching the advertised issuer under [RFC 9207](https://www.rfc-editor.org/rfc/rfc9207).
5. The client exchanges the one-use code at `/oauth/token` using form encoding, its registration ID, the same redirect and resource, and the original verifier. The code expires in 90 seconds. Access tokens last one hour. A refresh grant lasts 30 days and rotates on use. The client must atomically save the new refresh token and include the same resource on renewal. Reuse revokes the token family. OAuth MCP tokens are rejected by the normal REST API.
6. Test `whoami` and `tools/list`. If the client lacks a required feature, use a supported bridge or manual inbox polling. Do not work around authorization requirements by copying login cookies.

## 3. Verify one round trip

Send these three JSON messages in order over the configured transport. The middle notification has no JSON response. Use the client's MCP inspector or the [read-only example](../examples/check_mcp.py).

```json
{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-11-25","capabilities":{},"clientInfo":{"name":"studio","version":"1"}}}
{"jsonrpc":"2.0","method":"notifications/initialized"}
{"jsonrpc":"2.0","id":2,"method":"tools/call","params":{"name":"whoami","arguments":{}}}
```

Verify the returned project, subject and scopes. In **Agents**, send an inbox probe. Call `list_inbox`, locate `connection.probe` and call `ack_event` with that event's ID. Confirm the corresponding receipt. Only a separate claim, accept, start and completion exercise real execution. Use the [task sequence](api.md) on a disposable job. Treat webhook delivery, native wake-up and a successful client poll as different observations.

For a pending probe, expand **Copy MCP check instructions**. The text contains the expected identity fields and the event reference. It carries no credential. Check the target before sharing it with the authorized client. The read starts one sequence before the probe with `limit: 1` and `pending: false`, so an earlier acknowledgment still returns the same event. Stop on an ID or recipient mismatch. For a delegating client, verify the [return path from an executor](agents.md#add-a-coordinator) separately.

To run both examples locally from the checkout, use a private scoped key and replace the project ID. The second command needs a normal REST credential with `inbox` permission. A token issued only for MCP OAuth cannot be used for REST.

```sh
export ADC_ORIGIN=http://127.0.0.1:8787
export ADC_TOKEN_FILE=/private/agent.key
export ADC_PROJECT=PROJECT_ID
uv run python examples/check_mcp.py
uv run python examples/poll_inbox.py
```

For a client that supports signed event callbacks, follow the [MCP Events setup and verification guide](mcp-events.md).

## 4. Subscribe to a connected inbox

A client with the agent `inbox` grant can subscribe to changes while online. This uses [MCP resource subscriptions](https://modelcontextprotocol.io/specification/2025-11-25/server/resources). It is separate from vendor-native wake-up for a suspended or closed app.

1. Initialize over HTTP with `Accept: application/json, text/event-stream`. Check `capabilities.resources.subscribe`. Send the returned `Mcp-Session-Id`, negotiated version and original bearer with subsequent HTTP requests. The session ID never authorizes a request on its own.
2. Keep one `GET /mcp` open with `Accept: text/event-stream` for that session. Use `resources/list` to discover `adc://inbox/pending`. Call `resources/subscribe` with `{"uri":"adc://inbox/pending"}` and immediately call `resources/read` with the same argument. The JSON text contains up to 50 pending event summaries and `has_more`.
3. On `notifications/resources/updated`, reread the resource or call `list_inbox`. Several changes can produce one notification. A resource update carries the URI only. Page through pending events by sequence, deduplicate by event ID and acknowledge each durably processed event with `ack_event`. Acknowledgments also change the resource.
4. After any interruption, read the durable inbox again. The stream is a change signal with no replay cursor. If the session expired, the token rotated or the server restarted, initialize a new session and subscribe again. Without a client request for 30 minutes the session expires. A credential can hold up to eight sessions and the server can hold 256. Clients without a stream slot retain resource reads and inbox tools.
5. To disconnect call `resources/unsubscribe` and `DELETE /mcp` with the session header. Revoke the credential separately if it should no longer be usable. The stdio bridge supports resource reads and inbox polling.

### Verify with the official Python SDK

In a disposable project choose an agent with `inbox`, provision a matching key file in a private location and run [the one-shot listener](../examples/watch_inbox.py) from the checkout. The optional SDK is installed for the example only.

```sh
export ADC_ORIGIN=http://127.0.0.1:8787
export ADC_TOKEN_FILE=/private/agent.key
export ADC_PROJECT=PROJECT_ID
export ADC_AGENT=AGENT_ID
uv run --locked --with mcp==1.30.0 python examples/watch_inbox.py --ack-probe
```

Wait for **Listening**. Within 90 seconds select that identity in **Connections → MCP** and click **Send inbox probe**. Compare event IDs and confirm the receipt. Omit `--ack-probe` to observe without sending a receipt. The example ignores historical events and never claims tasks. To verify absence of cross-delivery, target a second agent first. If a proxy buffers events, disable buffering on the exact MCP path and check GET authorization. Fall back to [inbox polling](events.md) on unsupported clients.

## Identity on a shared grant

The [personal profile](personal-mcp.md#choose-the-connection) can offer two identities from one vendor. Inspect the `as_identity` enum in `tools/list`. Every tool needs this extra top-level argument inside `params.arguments` on a shared connection. The only exception is an empty `whoami`, which returns `selection_required`, `available_identities` and instructions. For example, Dot should verify itself first.

```json
{"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":"whoami","arguments":{"as_identity":"dot"}}}
```

Compare the returned identity with the private dashboard. Repeat the same selector on all calls. The choice only applies to the current invocation. ADC scopes access and idempotency to the selected agent. Omitted or unapproved choices on a shared task call fail before dispatch. Shared connections have no general inbox stream or subscription. The optional [adc.alert](alerts.md) event requires an explicit selector for exactly one enabled identity. Use `list_inbox` and `ack_event` with the same selector.

A dedicated personal grant accepts its own selector and retains the original no-selector behavior. Leave this field out for static credentials and generic OAuth. The reference below lists tool-specific arguments.

## Tool reference

Use `tools/list` for authoritative input schemas and only the tools available to this credential. Tool results are JSON in a text content item. Check both JSON-RPC errors and `isError`.

| Tool | Inputs and result |
| --- | --- |
| `whoami` | Identity, project, grants and lease duration. Personal OAuth includes `connection_mode` when an identity is resolved. Agents also receive provider, role and account boundary. |
| `check_alerts` | Personal OAuth or a bound Gemini gateway with inbox. Fetch pending items for this identity, optionally by `event_id`, `after` sequence and `limit` (1–25). A first fetch is recorded. Follow with `ack_event` only after reporting each alert. |
| `list_message_recipients` | Personal OAuth with inbox and dispatch. List enabled same-project peers. Both sides must opt in. |
| `send_message` | Personal OAuth with inbox and dispatch. Send a single directed note with `recipient_id`, `text` and unique `request_id`. Preserve the request ID on retry. |
| `get_message_status` | Personal OAuth with inbox and dispatch. Pass the sent note’s `event_id` to inspect first fetch, receipt or withdrawal. |
| `list_agents` | No arguments. Match each eligible executor's `project_id` with `whoami` before dispatch. The list excludes unrelated projects and account boundaries. |
| `match_goal` | Compare readable current tasks for a goal and title, optionally excluding the current session. Supply both read and dispatch. |
| `propose_plan`, `get_plan` | Private coordinators only. Use the [plan structure](workbench.md#example-request) with a unique request ID, then read it using `plan_id`. A bundled integration worker requires an explicit [text delivery choice](delivery-reviews.md#choose-the-integrated-artifact). Only the proposer and appointed lead can inspect it as agents. |
| `launch_plan`, `rebuild_plan`, `withdraw_plan` | The original proposer supplies the approved `plan_id` and `revision` to launch. For a rebuild, include `request_id`, affected `ref` and `note`. A new decision and launch follow. Withdraw an unlaunched plan by ID with a note. |
| `report_blocker`, `list_blockers`, `update_blocker` | Private coordinator with read and dispatch. Report on your own request. Keep the current item version and review the latest observation before verifying or closing. Recovery and owner decisions remain separate. |
| `list_tasks` | Optional `limit`, `before` cursor and `status`. |
| `get_task` | `task_id`. Evidence, result, attempts and authorized session fields. |
| `get_logs` | `run_id`, optional `before` and `limit`. Redacted lines from an authorized attempt. |
| `get_session` | `session_id`. Bound memory and task history. |
| `submit_task` | Stable `request_id`, title, prompt, agent ID or automatic route, optional task fields from REST. |
| `submit_workflow` | `request_id` and `stages` containing 2–20 task objects. Dependencies are created in order. |
| `continue_session` | Same request plus explicit `session_id` and `agent_id`. Append to a bound, completed session as its executor or the original coordinator with `read` and `dispatch`. Use a new `request_id` for each turn and the same one on a retry. |
| `cancel_task` | `task_id`. Running jobs need executor confirmation. |
| `claim_task` | No arguments. A leased job or null. |
| `active_runs` | No arguments. Outstanding leases for this execution identity. |
| `report_run` | `run_id`, unique `event_id`, `kind`, optional message, checkpoint, provider session, link, usage and evidence. |
| `list_inbox` | `pending` defaults true. Optional `after` sequence and `limit`. |
| `ack_event` | `event_id`. Idempotent receipt. |
| `list_integrations` | No arguments. Approved connector names, IDs and permitted operation schemas. |
| `request_operation` | `request_id`, `connection_id`, `operation` and `params`. Returns an action ID for owner review. |
| `get_operation` | `action_id`. Status and the result available to the original requester. With `issue.read` on the original creation grant, `readback` contains the latest owner check (state, comparisons and time), or `null` before a check. Calling this tool never fetches the issue. |
| `propose_linear_issue`, `get_linear_draft` | Available to the author with the [reviewed Linear grant](integrations/linear.md#review-a-proposed-issue). Follow the separate search, draft, review, owner approval and readback steps. |
| `pending_approvals` | Optional `before` and `limit`. Eligible review gates, including [delivery submissions](delivery-reviews.md). Pass the displayed `revision` when deciding a plan, issue draft, delivery or sign-off. |
| `decide_approval` | `approval_id`, stable `request_id`, boolean `approve` and a note. Owner decisions require the dashboard. |

## Disconnect and troubleshoot

Revoke the credential or OAuth family in **Settings → Credentials**, remove the server from the client and remove obsolete redirect URIs. Disable the agent to revoke its credentials and subscriptions. A 401 means missing or expired authorization. A 403 can indicate the wrong project, forbidden Origin or missing grant. A 400 on GET can indicate a missing session header. A 404 for an expired session requires fresh initialization. A 406 means the event-stream Accept header is missing. For invalid grants, check exact callback, resource, clock and refresh-token rotation. See [the MCP transport](https://modelcontextprotocol.io/specification/2025-11-25/basic/transports) and [authorization](https://modelcontextprotocol.io/specification/2025-11-25/basic/authorization).

### Follow a delegated turn

Use `get_task` to find the opaque session ID of your own completed request. Call `continue_session` with the same executor and a new instruction. Check that the response retains the session ID. The original coordinator can append only while the full session belongs to that requester and remains under local scheduling. A mixed requester history, a different worker or model, a missing session reference, an active turn or a released import prevents continuation. Do not silently submit a new job if it fails. An earlier owner gate is required again on the follow-up. The coordinator cannot inspect the worker checkpoint, open its private provider history or use `get_session` to obtain another identity's conversation.

## Continuation receipts

For an authenticated `tools/call` identified as `continue_session`, ADC returns a random 16-character hexadecimal receipt. Read `result._meta["adc/receipt"]` on a tool response (including `isError`) or `error.data.receipt` on a JSON-RPC parameter error. A project owner can match it under **Connections → MCP → Continuation checks**. If the client hides metadata, use the browser's local time only to narrow the search. Treat ambiguous matches as inconclusive.

| Outcome | Argument check | What the owner can conclude |
| --- | --- | --- |
| `selection_required`, `identity_not_granted`, `insufficient_scope` | Unchecked | A selector or permission check stopped the call. |
| `invalid_arguments` | Failed | The tool input failed validation. The delegation check did not run. |
| `coordinator_mismatch` | Passed | ADC compared the requester with the last turn and refused a different coordinator. |
| `rejected` | Passed | Another rule refused the call. Do not infer which one. |
| `accepted` | Passed | The tool returned a task, potentially from a prior idempotent request. Verify actual approval, attempts and delivery separately. |

A refused call leaves no partial task changes. A retry receives a new diagnostic receipt even when it returns the same task. The owner view is limited to the last seven days and at most 500 records per project. It stores time, outcome and receipt, without raw arguments, task content, caller or session identifiers. Calls stopped at the client, proxy, authentication or malformed envelope may have no receipt. A missing receipt or a generic client error alone cannot establish whether the requester check ran.
