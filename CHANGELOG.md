# Changelog

## 0.1.0a1 · Unreleased

Initial development build of Assistant Desk Core under the [MIT License](LICENSE).

- Added local setup, project membership, independent agent identities, optional managed execution and paired outbound nodes.
- Added manual and capability-based assignment, dependency handoff, ordered workflows, interactive owner gates, execution leases, evidence, continuation, cancellation and recovery.
- Added the project dashboard, MCP client configuration generator, connection tests, worker resources, audit events, cost reporting and setup guide.
- Added REST v1 with a separate monitoring scope, MCP Streamable HTTP and stdio, limited public-client OAuth, live inbox resource notifications, inbox receipts, signed events, retries and dead delivery inspection.
- Added an opt-in, text-only loopback model adapter with worker-side model pinning and bounded conversation checkpoints.
- Added experimental AI, CLI, collaboration and office adapters. See [verification status](docs/compatibility.md).
- Added versioned SQLite storage, verified backups, fenced restore, read-only inventory, explicit transfer and rollback. Schema 2 records the session for each execution attempt. Schema 3 binds each delegated connector request to one revocable tool grant. Schema 4 indexes recipients for scoped notifications.
- Added Docker and native installation, configuration manifests, operator documentation and synthetic acceptance cases.

This is an unreleased development build. No production workload, vendor account, DNS zone or external approval policy is automatically adopted.
