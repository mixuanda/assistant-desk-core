# Configuration

ADC has one database-backed source of state. Host settings select the installation and network boundary. Project configuration is stored by the API or the local operator CLI. A manifest adds resources once. It is not a continuously reconciled file.

## Host environment

| Variable | Default | Meaning |
| --- | --- | --- |
| `ADC_HOME` | `.adc` in the current directory | Private directory, mode 0700, for `control.sqlite3`, `master.key`, the first-run setup code and local backups |
| `ADC_ORIGIN` | `http://127.0.0.1:8787` | Exact dashboard scheme and authority, no path. HTTP is allowed on loopback only. The CLI defaults to its selected port. |
| `ADC_NETWORK_MODE` | `auto` | [Network layout](networking.md). Choose `local`, `tailscale`, `cloudflare`, `hybrid` or `reverse-proxy`. Auto infers local or reverse proxy. |
| `ADC_MCP_ORIGIN` | Dashboard origin | MCP endpoint, public-client OAuth issuer and resource. The CLI bridge also uses this if set. |
| `ADC_EVENTS_ORIGIN` | Dashboard origin | Signed inbound callbacks and event marker. Outbound destinations are configured separately. |
| `ADC_WORKER_ORIGIN` | Dashboard origin | Enrollment and paired worker traffic. Republish the node configuration when changing it. |
| `ADC_CF_ACCESS_TEAM` | Empty | Cloudflare Access team slug. Set only with at least one Access audience. |
| `ADC_CF_ACCESS_AUD` | Empty | Dashboard application audience. Required in Cloudflare mode. Shared MCP and worker routes inherit it. |
| `ADC_CF_MCP_AUD`, `ADC_CF_WORKER_AUD` | Empty | Application audiences for separate HTTPS MCP or worker hosts protected by Access. |
| `ADC_KEY_FILE` | `$ADC_HOME/master.key` | Optional existing private 32-byte binary key, mode 0600. Mount the same file on every restart. |
| `ADC_SETUP_CODE` | Generated once | Optional high-entropy bootstrap value of at least 16 characters. The value is unusable after initialization. Remove it from the environment afterward. |
| `ADC_LOCAL_WORKER` | `true` | Allow the managed worker for text and model APIs. Set `false` for a remote-only installation. |
| `ADC_WEBHOOK_HOSTS` | Empty | Comma-separated, lowercase exact hostnames approved for outbound deliveries. No wildcards, schemes or ports. |
| `ADC_MCP_EVENT_HOSTS` | Empty | Exact trusted callback hostnames for [MCP Events](mcp-events.md). Disabled when empty. Independent of the owner webhook list. |
| `ADC_MCP_REDIRECTS` | Empty | Comma-separated, exact trusted MCP client callback URIs. Empty disables remote OAuth registration. |
| `ADC_TOKEN_FILE` or `ADC_TOKEN` | Empty | Scoped bearer for the stdio bridge only. A private file takes precedence. |
| `CF_ACCESS_CLIENT_ID` and `CF_ACCESS_CLIENT_SECRET` | Empty | Optional machine credentials for a worker or bridge behind Access. Set both on that client, never in the ADC server image. |

Compose reads [the example environment](../.env.example) when copied to `.env`. Native processes inherit exported variables. If adding a secret file to Compose, mount only that file in the relevant service and ensure UID 10001 can read it. Never enable shell tracing on an installation terminal.

## Projects and roles

The installation administrator can create projects and manage backups. Each new project grants the creator owner access. Add or remove local accounts under **Settings → Members**. Enter an initial password only for a new user. Deliver it privately and have the recipient change it in **My account**. Existing accounts can join multiple projects without sharing project credentials.

| Role | Read project activity | Dispatch and recover | Independent task reviews | Sensitive owner decisions | Manage connections and identities |
| --- | --- | --- | --- | --- | --- |
| Viewer | Yes | No | No | No | No |
| Operator | Yes | Yes | No | No | No |
| Reviewer | Yes | No | Yes | No | No |
| Owner | Yes | Yes | Yes | Interactive login | Yes |

**Use distinct projects whenever human readers must be isolated.** Project members can inspect project task instructions, results, approvals and logs. Agents see only their assigned or requested work. An agent cannot access another executor's session memory. A machine credential cannot decide a founder gate. For a separate monitoring client issue a user credential with only `monitor` and a short expiry. This credential cannot read tasks, results, event content or logs.

For personal and organization workflows, use separate identities, connection IDs and authorizations. Select the correct boundary at creation. The registry does not combine clients by provider. Match assignment, dependency, model API and incoming routing boundaries. A local account label is an operator assertion. Google also validates the hosted domain against the actual login. Keep distinct CLI users and worker credentials for distinct accounts.

## Dispatch policy

In **Settings → Edit policy**, configure automatic routing, review of all tasks, additional owner gates for CLI, local models or billed model tasks and a maximum timeout from 10 seconds to seven days. New tasks default to 900 seconds, subject to policy. Automation starts disabled. When enabled, capability routing chooses a matching enabled executor with the smallest outstanding workload. Automatic incoming routes still request review. An external agent may remain queued until its next authorized poll. Connector writes and any delegated connector request need an interactive owner decision. Policy and membership changes in the API require an interactive owner as well.

## Headless installation

Run local host commands under the account that owns ADC data. The CLI trusts filesystem access. For the following example, create a fresh project. Substitute the returned IDs directly.

```sh
umask 077
export ADC_HOME="$HOME/.local/share/adc"
uv run adc init --name operator --project Studio
uv run adc projects
uv run adc configure PROJECT_ID examples/local.json --output "$ADC_HOME/created.json"
uv run adc token PROJECT_ID --subject USER_ID --scopes read dispatch --days 7 --output "$ADC_HOME/operator.key"
uv run adc doctor
uv run adc serve
```

When unattended, pass `--password-file /run/secrets/initial-password` to `init`. Use mode 0600. `configure` consumes version 1 JSON. See [local.json](../examples/local.json). Worker names resolve only within this manifest. For an existing node supply `worker_id`. Output includes resource IDs and, for remote workers, short-lived pairing codes. Store it privately. Existing resources with duplicate names cause the transaction to fail. Use a fresh output path. Apply later changes in the dashboard or through the API.

Connection entries use the same fields as `POST /connections` with `secret_env` instead of `secrets`. For instance, a webhook entry may contain `"secret_env": {"signing_secret": "STUDIO_SIGNING_SECRET"}`. Supply this variable only to the configuration command. The operator still tests or authorizes the connection and then binds any dependent agent. OAuth requires the account owner's consent.

## Connect a read-only dashboard

1. Create a separate monitoring user in the intended project, or use a host-authorized member ID. From the host issue a narrowly scoped credential using `adc token PROJECT_ID --subject USER_ID --scopes monitor --days 7 --output /private/monitor.key`. A project owner can also issue a personal token in **Settings → Credentials** with only **monitor** selected.
2. Configure the consuming service with the canonical origin, project ID and the secret-file reference. It needs no database or worker access. To verify, set `ADC_ORIGIN`, `ADC_PROJECT` and `ADC_TOKEN_FILE` in its private environment and run `uv run python examples/monitor.py`. See [the example](../examples/monitor.py).
3. Read `GET /api/v1/projects/{project_id}/monitor`. Check `as_of`, per-state counts, worker availability and resource reports, alerts and reported usage. Report stale data explicitly if polling stops. Confirm the same token receives 403 for `GET /tasks`.
4. On 401 check the secret path and expiration. On 403 check the project, token scope and any edge policy. Revoke the token in Settings before retiring the dashboard or rotating credentials.

## Routine operations

- At registration, the role selects initial permissions. Executors get `read execute inbox`, coordinators get `read dispatch inbox`, and reviewers get `read approve`. Explicit permission lists take precedence. Changing a role later does not change grants. Edit capabilities and models under **View identity → Edit agent profile**. Finish or cancel work before removing its model. Change worker slots and labels under **Workers & sessions**.
- Register workers and agents with the [worker guide](workers.md). Issue agent keys under **Agents → View identity**. Copy a key once, track its expiry and revoke it under **Settings → Credentials**.
- For a connector-enabled external agent, configure [tool access](tools.md) on one verified connection at a time. The separate `tools` scope alone grants no operations.
- Removing execution permission stops current leases. Removing inbox permission revokes outbound subscriptions. Removing tools revokes connector access. Issue a fresh credential after restoring a permission.
- Inspect **Approvals → Blockers** for internal dependencies, failed work and leases. Owners get separate decisions for external writes and ambiguous recovery.
- Configure scheduled snapshots and a preferred release channel under **Settings → Maintenance**. The channel is an operator preference. Executables are never downloaded or replaced by the dashboard.
- Review real execution logs and reported usage. When a provider does not report price or usage, expect **Unknown**. The priced-run count identifies partial totals.
- Check `adc --help`, `adc worker --help` and `adc migrate PROJECT_ID --help` for command syntax. Use [troubleshooting](troubleshooting.md) for failures.
