# Operator runbook for an AI-assisted installation

An operator can execute these steps directly or assign them to an authorized assistant. The assistant needs shell access only to the selected installation and worker hosts. Keep secrets out of chat, screenshots, process arguments, shell tracing, repository files and issue trackers. Use a private service environment or a secret manager. An assistant must never obtain a user's AI session cookie.

## Inputs to supply privately

| Input | Example | Required for |
| --- | --- | --- |
| Host and installation method | Dedicated Linux host, Docker Compose | All installations |
| Data directory, owner and backup target | Named volume, dedicated encrypted backup store | All installations |
| Local administrator and project names | Operator, Studio | Bootstrap |
| Origin and access mode | Loopback, private HTTPS, or protected tunnel | Server and clients |
| Client identities and grants | Coordinator can read and dispatch, executor can claim and report | Every agent |
| Callback URIs, exact outbound hostnames and node locations | Client registration screen and operator-controlled DNS | Optional remote access |
| Zone, IdP group and approved paths | Existing Cloudflare tenant, new subdomain | Optional tunnel |
| Provider applications and approved operations | Test bot, one test thread | Optional integrations |

The operator completes account selection, IdP challenges, vendor consent and owner-only decisions. The assistant can prepare forms, configuration files, service units and read-only checks. Do not infer permission for paid inference, public DNS changes, sending messages or transferring live work from permission to install software.

## Execution sequence

1. **Inventory.** Check the working tree and release revision, machine architecture, Python or Docker versions, port use, service accounts, data directory ownership, existing routes and current backup. Preserve an existing installation. For an existing instance skip initialization and follow [upgrade](migration.md).
2. **Install.** Follow [installation](installation.md). Bind loopback first. Verify `/healthz`, `adc doctor` and the dashboard before publishing anything. For a native no-browser setup use `adc init --project Studio --password-file /run/secrets/adc-admin` with a private file. Do not output the file. Record only the returned IDs.
3. **Create an independent baseline.** Use the setup guide or apply [the local manifest](../examples/local.json) once with `adc configure PROJECT_ID examples/local.json --output /private/created.json`. This output can hold one-time enrollment codes. Guard it with mode 0600. Verify slots, adapter names and agent IDs.
4. **Verify locally.** Dispatch the sample in [quick start](quick-start.md), check actual timestamps and the result digest, continue once and inspect the same session. Keep project automation off.
5. **Add a client.** Choose [agent-specific setup](agents.md), a [self-hosted text model](local-model.md), [worker pairing](workers.md) or [MCP](mcp.md). For a local bridge, generate an agent credential into a protected file with `adc token PROJECT_ID --subject AGENT_ID --scopes read inbox --output /private/agent.key`. Back up the local client configuration privately and check whether the intended server name already exists. Use **Connections → MCP** or merge the matching [JSON](../examples/mcp-stdio.json) or [TOML](../examples/codex-mcp.toml) entry. Change only that entry. Use absolute paths and the origin reachable from the client. Validate the resulting syntax locally without logging file contents. Configure the client via its secret store. Confirm `whoami`, a targeted probe and a separate receipt. Expand grants only when a concrete operation needs them.
6. **Optional remote access.** Choose a [network layout](networking.md) with the operator. Run `adc network --check`, verify the private dashboard from the intended device and check the actual client path separately. Compare existing names and policies before changes. Record the precise paths and what will be publicly reachable. Use scoped infrastructure tools only for approved resources. Put tunnel and service tokens directly in their destination stores. Never publish a temporary open dashboard for verification.
7. **Optional office platforms.** Open Connections. Register the exact callbacks, map the intended account and select only test operations. Let the operator authorize. Confirm the identity, then one permitted read. Where authorized, use a single non-production thread and check the independent response ID. Leave unavailable subscriptions marked unknown. If the client needs tool operations, follow [per-agent tool access](tools.md). Obtain the precise operation list and have the owner approve both delegation and each request. Never pass the provider token to the client.
8. **Finish.** Take and verify an encrypted off-host backup. Record the installed revision, platform, non-secret IDs, granted capabilities, observed states, any failed checks and rollback instructions. Enable only explicitly approved routing rules. Remove transient credentials and confirm no setup data entered the repository.

## Instructions suitable for delegation

> Install Assistant Desk Core on the specified host using the checked-out revision and this runbook. Keep management private. Use the named project, synthetic input and the local reference worker first. Read credentials through the supplied secret-store references. Do not print sensitive values. Preserve existing deployments and unrelated files. Configure only the listed providers, scopes and routes. Hand browser consent to the account owner. Report separately whether dispatch, acceptance, execution, result readback, session continuation and event receipt were observed. Do not mark an unsupported wake-up or untested third-party write as successful. Include specific rollback steps for each change.

If an installation step fails, preserve its state and use [troubleshooting](troubleshooting.md). For a tunnel problem, remove the newly published route first. For an execution ambiguity, confirm the prior executor has stopped before requesting a new attempt.
