# Changelog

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
