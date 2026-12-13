# Architecture and invariants

ADC is a modular monolith with an independent pull-worker protocol. One ASGI process owns one control-plane database. The server, schema migrations and offline activation take an exclusive operating system lock on the same state directory. Each worker can run elsewhere. A managed node shares the control plane process but follows the same task transitions. The dashboard has no independent task store.

```mermaid
flowchart LR
  Owner[Operator] --> UI[Dashboard]
  UI --> REST[REST v1]
  Agent[External client] <--> MCP[MCP gateway]
  Agent <--> REST
  MCP --> Core[Registry, routing and reviews]
  REST --> Core
  Core <--> DB[(SQLite, ledger and outboxes)]
  Node[Paired worker] <--> REST
  Core <--> Service[Application integrations]
  Service <--> Vendor[Provider APIs and callbacks]
  DB --> Events[Inbox and signed deliveries]
  Events --> Agent
```

| Module | Responsibility |
| --- | --- |
| `accounts`, `identity`, `registry` | Local sessions, project membership, expiring grants, worker pairing and independent agent identities |
| `orchestrator`, `execution` | Stages, dependencies, availability, gates, lease ownership, cancellation, checkpoints and recovery |
| `db`, `migrations`, `maintenance`, `transfer` | Transaction boundaries, versioned schema, snapshots, controlled restoration and source reconciliation |
| `events`, `protocols/delivery` | Ordered event IDs, recipient inboxes, receipts, deduplication, subscription validity and retry |
| `integrations`, `tool_access`, `adapters` | Provider scopes, identity checks, encrypted authorization, fixed operations and writeback evidence |
| `protocols`, `queries`, `dashboard` | REST, MCP, OAuth, monitoring and the operational web application |

## State and concurrency

- New tasks reference only existing same-project dependencies. Ordered workflow insertion is atomic. A dependency must succeed before its dependent can be offered. Task handoff uses an explicit dependency and preserves the original task.
- A partial unique index prevents simultaneous work in the same session. External session IDs are unique per agent. Each attempt has a distinct immutable run ID and one executor principal.
- A task moves through approval or dependency blocking, queue, dispatch, acceptance, running and a terminal state. A cancellation may wait in `cancelling`. Expired unaccepted offers get a bounded retry. An accepted attempt without a heartbeat becomes interrupted. The system never infers task success from process presence.
- SQLite `BEGIN IMMEDIATE` serializes queue claims, state transitions and associated outbox writes. Network calls take place outside write transactions. Read models derive directly from committed rows.
- The event ledger and outbox are durable. A recipient index serves scoped inbox reads. Connected MCP clients can request change notifications. Transport sessions are ephemeral and cannot substitute for an authenticated event receipt. Delivery is at least once. Consumers deduplicate with the event or delivery ID. An unknown result of an external write requires operator reconciliation. ADC cannot promise exactly-once effects at an unrelated vendor.
- The database retains operational records locally. Credentials use authenticated encryption with a separate master key. Work content and metadata require filesystem protection. See [security](../SECURITY.md).

## Version policy

REST and worker messages use version 1. MCP versions are negotiated. The database uses ordered SQL migrations and `PRAGMA user_version`. A newer database is rejected by an older binary. Within v1 add optional fields and operations. Do not change the meaning of an existing event, permission or terminal state. Introduce a new version for incompatible changes and retain the previous deployment and matching snapshot throughout the rollback window. See [migration](migration.md).
