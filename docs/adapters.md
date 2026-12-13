# Adapter developer guide

Keep the control plane vendor-neutral. Choose the least powerful interface that can do the job. An external client needs no server-side plugin installation. Worker and connector code runs in a different trust zone from third-party prompts.

## External agent

Register **Custom agent → External MCP / REST**. Use a dedicated credential. Implement the [REST executor sequence](api.md) or the [MCP tools](mcp.md). Treat every prompt, dependency and provider event as untrusted content. Never use a task body to select a process executable, host path, authentication context or unbounded shell command. Persist the accepted run ID and provider session before irreversible work.

For an agent with no native wake-up, poll `/events?pending=true` with an inbox grant and process only its own targeted events. Acknowledge an event after durable local handling. A receipt does not release a gate or start a task. See [examples](events.md).

## Custom worker protocol v1

1. Create a **Custom node** and register a **Custom agent → Custom worker** adapter such as `custom-index`. Bind the worker, account label and capability. Only a trusted worker implementation should advertise that adapter.
2. Enroll once using `POST /api/v1/enroll` with a protocol version and private pairing code. Save the scoped bearer and project ID outside the job directory.
3. Send `POST /heartbeat` under the project every five seconds. A minimal body is shown below. Send actual values and omit unknown resource quantities.

```json
{
  "resources": {"platform":"Linux","architecture":"x86_64","version":"1.0.0"},
  "adapters": ["custom-index"],
  "running": []
}
```

4. Reserve only as many jobs as the server's declared capacity. Check `job.adapter` locally. Use the agent-specific account, allowed model, prior checkpoint and input evidence. Report acceptance, actual start and completion separately. The heartbeat must list active run IDs and stop the corresponding processes on request.
5. For an external process, use fixed argv, a reviewed directory, resource controls and an OS isolation boundary. Restrict child environment variables. Publish safe logs and verifiable evidence. Never log API keys, arbitrary stderr, full tool environments or browser state.
6. If the server rejects a stale lease, stop the local operation and reconcile remote side effects. Never claim that a stopped local process rolled back a remote write. Test duplicate event IDs, permission revocation, timeout, wrong identity, cancellation and restart with synthetic data.

The bundled `adc.workers.node` is the reference polling loop. `adc.workers.runners.analyze` is a minimal real executor with a portable checkpoint. A remote implementation can be written in any language.

## Add an office platform

Implement an `Adapter` subclass under `adc/adapters` and register it in `ADAPTERS`. No untrusted plugin is dynamically imported from the dashboard.

- Declare `name`, `auth`, credential requirements, public configuration fields, selected OAuth scopes and a map of `read` and `write` operations. Define required and optional field names. The form is built from that metadata.
- For an automatically routed reply, declare the fixed `automatic_reply` operation and implement `writeback` using the original source identifiers. Never accept a different destination from the task result. Document owner approval and [delegated tool access](tools.md).
- Use official OAuth or another explicitly authorized app flow. Pin an immutable verified identity in `probe`. Keep token exchange and refresh material inside the vault. If you need a new account, create a new connection.
- Choose a fixed HTTPS base, explicit paths and methods. Validate identifiers. Reject unknown operations or parameters before an API call. Do not accept arbitrary URLs or request headers from user content.
- Implement `perform` with bounded responses and sanitized `AdapterError` messages. Flag ambiguous writes as uncertain. Successful replies should include the provider object ID, canonical URL and actual author when available.
- For callbacks set `inbound`, verify raw bytes in `verify` and check identity before returning an `Incoming` from `normalize`. Use a stable external event ID. Filter bot loops. Include original thread and session details. Implement `writeback` as a mapping to an existing write operation, leaving authorization to the core.
- Document minimum permissions, identity test, failure diagnostics, revocation, upstream limits, idempotency and acceptance status. Add one contract test with synthetic data. Record real platform verification separately.

## Compatibility

Use additive optional fields in v1. Reject unsupported envelope versions and mismatched sessions. A schema change requires a numbered transactional migration, recovery instructions, a snapshot of the old version and a fixture demonstrating that the old state is preserved. Avoid time-dependent claims of vendor support without a dated independent test.
