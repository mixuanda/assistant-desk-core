# Troubleshooting

Start with `adc doctor`, the server's `/healthz` response and **Overview**. Record the project, agent, worker, task, run and event IDs. Share only redacted diagnostics. Keep credentials, raw prompts and provider data private.

| Symptom | Check | Safe next step |
| --- | --- | --- |
| Setup code missing | `GET /api/v1/setup`, data directory, setup environment | If initialized, sign in with the local account. Otherwise read the private code file as the service user. |
| Host or Origin rejected | URL, reverse proxy Host, protocol and port | Use the exact `ADC_ORIGIN`. Restart after changes and sign in again. Preserve the external Host header. |
| Login rate limit | Repeated failures or shared proxy address | Pause for the indicated minute and verify username and keyboard settings. Do not expose the server directly to bypass protection. |
| Missing UI or 503 | `adc doctor` dashboard flag | Build `dashboard` with locked dependencies before packaging or starting the native service. |
| Offline or unknown worker | Heartbeat age, worker process, token expiry, network, node adapter list | Confirm the intended node is running, then re-pair only after draining. Never run duplicate node credentials. |
| Stuck in queue | Agent enabled, execute grant, environment, adapter, available slot, external poller | Inspect **Workers** and **Agents**. An external client must claim its own task. |
| Waiting for review or dependency | **Approvals**, blocked predecessor ID | Resolve the actual review, failed stage or internal dependency. Do not mark work complete to unblock it. |
| Deadline or interrupted run | Last heartbeat, local process, provider run ID and side effects | Confirm it stopped. Choose **Recover**. Resume only if a real checkpoint is still valid. Require owner review. |
| Cancel remains pending | Executor availability, stop list and provider activity | Wait for a stop receipt or expiry. Verify any remote action separately. An interrupted run is not a confirmed stop. |
| OAuth login error | Exact callback, workspace domain, issuer, consent, scopes, browser session | Repeat from the correct project as owner. Remove stale upstream grants if required. Never copy another account's token. |
| Event missing or 403 | Signed raw bytes, timestamp, proxy, team/app ID, channel, repository and event filters | Test a private provider event. Confirm it appears once in the incoming queue. Check clock synchronization. |
| Delivery failed | Host allowlist, public DNS, TLS and 2xx response | Repair the receiver, rotate credentials if necessary and retry from Subscriptions. Do not treat delivery as a task receipt. |
| No model cost | Provider usage metadata and priced-run count | Leave unknown values unchanged. Compare with the actual billing account. |
| Read operation missing | Approved operation list and provider scope | Create a new connection with the exact missing grant. Test in a sandbox. Never paste raw API tokens into task instructions. |
| External result uncertain | Original thread, provider history and independent write ID | Check upstream before any new action. Record the reconciliation decision under **Connections → Operations**. Avoid duplicate sends. |
| Cannot take the ADC control lock | Active server, offline migration or activation, local lock support | Use only one control-plane process. Stop the inspecting server before activation. Leave the lock file in place. The OS releases it when the process closes. |
| Database locked or read-only | Process count, filesystem locking, free space and UID | Stop duplicate processes, preserve a copy and run the integrity check. Use local durable storage. |
| Missing key or mismatched fingerprint | Key manager version and chosen backup | Restore the matching key. Do not generate a new key over an existing database. |
| HTTP 423 | Fenced recovery copy | Follow [activation and rollback](backup.md). Keep the old owner stopped before activating the replacement. |

For standard work use the dashboard, [REST](api.md), [MCP](mcp.md) and the [event inbox](events.md). Reserve host access for installation, diagnosing broken infrastructure and repairing the service itself.
