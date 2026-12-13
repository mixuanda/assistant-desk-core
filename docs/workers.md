# Worker installation and execution

A worker polls ADC over HTTP(S). It needs no inbound SSH service, provider cookie or database access. A worker is a trusted execution principal for all work explicitly bound to that worker. Choose a separate node account and work directory for each trust boundary. ADC rejects a second personal or organization boundary on the same paired worker, even for a different executable. Each CLI adapter on a node also pins one account label.

## Managed node

1. Leave `ADC_LOCAL_WORKER=true`. In **Workers & sessions** select **Add worker → Managed by this server**.
2. Give it a name, capacity and optional labels. Inspect the first actual heartbeat. The managed node supports `text` and `model-api`. It never runs local shell commands.
3. Register a local text analyst or bind an authorized API connection. Verify with a small task. A managed worker heartbeat proves the process is available. It does not authorize model calls.
4. Drain work before disabling the worker. Disable individual agents and revoke any linked connection or token separately.

## Separate local machine, VPS, OCI, GCP or supported cloud executor

Use a persistent Linux execution host for the bundled CLI runners. The control plane can be on a different machine. On the node, install Python 3.12, uv and the same ADC revision. Run `uv sync --locked --no-dev`. No Node build is required for a worker. For a custom cloud environment, provision a persistent worker or implement the [pull protocol](adapters.md). A vendor-hosted agent that cannot run a daemon must use an officially supported client interface.

1. On the control plane select **Workers & sessions → Add worker**, choose the matching environment, set a capacity and labels. Generate a single-use pairing code, valid for 15 minutes. Transfer it privately.
2. On the node, as its unprivileged service user, prepare a credential directory outside the working tree. For Access-protected hosts inject the two [service-token variables](cloudflare.md) into both pairing and execution processes.
3. From the checkout on the worker, pair and start the node. Use `ADC_WORKER_ORIGIN` when configured, otherwise the dashboard origin. See [network layouts](networking.md). Only use loopback HTTP if both processes are on the same host.

```sh
umask 077
mkdir -p "$HOME/.config/adc" "$HOME/adc-work"
uv run adc pair --origin https://desk.example.org --file "$HOME/.config/adc/node.json"
uv run adc worker --file "$HOME/.config/adc/node.json" --directory "$HOME/adc-work" --adapters text
```

For a noninteractive installation, place the one-use code in a mode 0600 file and supply `--code-file /run/secrets/adc-pair`. The worker saves its separate token to a new mode 0600 file. A successful re-pair revokes old node credentials. Worker credentials expire after 90 days. Renew before expiry by draining the node, obtaining a fresh code, pairing into a new file, switching the service to it and retiring the old file. Never copy a worker credential to a second node.

4. Inspect environment, CPU, disk, memory where reported, version, heartbeat, slots and available adapters. Register a dedicated agent bound to this worker. Dispatch a sample and compare actual worker and agent IDs with the result.
5. For durable hosting, supervise the foreground command with the host's service manager. Use an absolute executable path, a fixed directory and a dedicated user. Preserve the credential file on persistent, private storage. On graceful shutdown a node tries to stop its local subprocess. An interrupted or unconfirmed remote operation requires reconciliation.
6. To remove a node, stop new assignments, cancel or finish active work and inspect side effects. Stop the service, disable the worker, revoke its credential and remove the private file under your retention policy.

The worker list shows the pairing expiry and warns 14 days in advance. An expired or revoked pairing counts as disconnected even with a recent heartbeat. Automatic assignment also excludes an adapter reporting a failed sign-in. An absent login report provides no provider evidence. Administrators can review counts of expired, expiring, offline, mismatched and signed-out workers with [`adc status`](backup.md#read-the-maintenance-report).

## Run a paired text worker with systemd

The [example service](../deploy/adc-worker.service) runs only the text adapter as a dedicated `adc-worker` system user. Use a recent systemd with `LoadCredential` and the `%d` credentials directory specifier.

1. Install the Python package under `/opt/adc/.venv`, create the unprivileged `adc-worker` system user and group, then create `/etc/adc-worker` privately. Check the executable path before installing.
2. Pair once into a protected file. Install that file as `/etc/adc-worker/node.json` owned by root, mode 0600. The system service supplies a private read-only copy at runtime. For Cloudflare Access only, supply both service-token variables in a root-owned mode 0600 `/etc/adc-worker/access.env`.
3. Install the unit under `/etc/systemd/system/adc-worker.service`. Run `systemctl daemon-reload` and `systemctl enable --now adc-worker`. Verify `systemctl status adc-worker`, the dashboard heartbeat and one local text job. A 401 requires checking the worker credential. An HTML login page usually means a machine Access rule is missing.
4. Drain active work, stop the service and disable the worker before removing credentials. Use `systemctl disable --now adc-worker` to remove automatic startup. A production CLI worker needs its own isolation, directories and provider login. The supplied unit deliberately has no home-directory access.

On systemd versions without `LoadCredential`, the worker can read a credential once from standard input. In a system unit, remove `LoadCredential`, set `StandardInput=file:/etc/adc-worker/node.json` and replace `--file %d/node.json` with `--file -` in the command. Preserve root ownership and mode 0600 for the file and restrict its parent directory. Keep the token out of command arguments, shell history and logs. Verify the first heartbeat and a restart before assigning work.

## Self-hosted inference

Use the [local model guide](local-model.md) for an independently hosted text service. A paired worker pins the loopback port and exact model. The reference text analyst and CLI adapters do not require a model server.

## CLI clients

Enable only installed executables explicitly. Install and sign in using the provider's official procedures on the worker as the same service user. Confirm that the plan allows unattended use. Do not import a desktop browser profile. Use a disposable, reviewed workspace without secrets, repository hooks or untrusted MCP servers. Isolate untrusted code at the OS or container layer and restrict production egress. CLI controls alone are not an OS sandbox.

| Agent | Worker option | Execution contract | Continuation |
| --- | --- | --- | --- |
| Codex CLI | `--adapters codex` | `codex exec`, JSON events, read-only sandbox, prompt on stdin | Persist `thread_id`, resume by explicit ID |
| Claude Code | `--adapters claude-code` | `claude -p` with stream JSON, verbose, built-in tools disabled | Persist `session_id`, pass `--resume` |
| Antigravity CLI | `--adapters agy` | `agy` stream JSON in both directions, plan mode, sandbox flag, slash commands disabled | Persist `conversation_id`, pass `--conversation` |
| Gemini CLI | `--adapters gemini-cli` | Headless stream JSON, plan mode, input via stdin | Persist `session_id`, pass `--resume` |

- **Codex.** Confirm `codex exec --help` and `codex exec resume --help` list these flags. Check user sign-in with the installed client's supported status command. Choose Codex CLI in Agents, bind the node and optionally specify allowed model IDs. Approve one text-only task. Inspect the returned thread and a second turn. Revoke access by stopping the node, disabling the identity and using the CLI's official sign-out.
- **Claude Code.** Verify `claude --help` supports streaming output, tools selection and resume. Confirm the CLI can run a benign text prompt in this user's home. Select Claude Code, attach the matching worker and run the same two-turn check. If the CLI asks for an interactive trust decision, stop and have the operator review the workspace. Revoke through the CLI and ADC.
- **Antigravity CLI.** Install [the official CLI](https://antigravity.google/docs/cli/using/) as a dedicated user. Run `agy login --no-browser` over SSH for manual browser consent, then `agy login --status`. Keep it separate from Gemini CLI. Use a version with [headless stream input](https://antigravity.google/docs/cli/headless/). Each turn is a single JSON user message. ADC accepts only a successful final response with the same conversation ID. Inspect the sandbox and permission settings on the actual host. Use `agy logout` when retiring this profile.
- **Gemini CLI.** Google [moved individual access, including Google AI Pro and Ultra](https://developers.googleblog.com/an-important-update-transitioning-gemini-cli-to-antigravity-cli/), to Antigravity CLI. For eligible Code Assist organizations, verify `gemini --help` includes plan mode, stream JSON and resume. Complete official login with the intended organization identity. Pair a dedicated node, select Gemini CLI and check an actual text-only result and session ID. If the version or account lacks a required flag, disable this adapter and use a compatible external client. Revoke CLI access and disable the ADC identity.

### Check a signed-in CLI

After confirming the provider permits this use, run one check as the worker account in its isolated work directory. Substitute `codex`, `claude-code`, `agy` or `gemini-cli`. The check uses two live prompts against the configured provider, consumes quota and creates a conversation in that profile. The second prompt omits the sample. The check requires a matching provider session and exact recall, then prints booleans without the account, sample or conversation ID.

```sh
adc check-cli agy --directory "$HOME/adc-work" --live
adc worker --file "$HOME/.config/adc/node.json" --directory "$HOME/adc-work" --adapters agy --check-login
```

Use `--check-login` with Codex CLI, Claude Code or Antigravity CLI. The worker checks the CLI's own sign-in status on startup and when idle after five minutes. It withholds the adapter if the check fails. The node may still be online. Inspect **Workers & sessions → Resources & pairing**. A successful sign-in check alone does not verify that a model call will work. For Gemini CLI omit this option and test account eligibility with a real turn.

On systemd hosts supporting `StandardInput=file:`, a root-only file can be delivered as service stdin. Use `StandardInput=file:/etc/adc-worker/node.json` and `--file -`. ADC closes the input stream before launching any CLI. Use a dedicated service account and a private work directory. Keep the ADC node file outside that account's workspace. On a controlled stop, ADC terminates a running CLI group and releases local resources. Reconcile interrupted work before retrying.

The runner passes only a small set of system and home-directory variables. It does not inherit arbitrary environment secrets. Task prompts are never evaluated by a shell. Models and session arguments are validated. Only the final response and selected lifecycle metadata are processed. The runner avoids persisting raw CLI stderr. A turn without a usable final result and a stable session ID fails. The runner rejects mismatched, multiple and oversized results. See [compatibility](compatibility.md) for actual verification status.
