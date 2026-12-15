# Security

ADC 0.9.0 is designed for a single self-hosted control plane in a restricted environment. Use a supported operating system with current security updates. The control-plane host, database owner, local administrator, project owners and approved worker hosts are trusted operators. There is no isolation against a compromised host administrator. Keep this service off the open internet except for narrowly scoped authenticated endpoints you intend to expose.

## Report a problem privately

Use GitHub **Security → Report a vulnerability** if private reporting is available on the repository. Otherwise contact the repository owner through an existing private channel and request a secure reporting path. Include affected versions, expected behavior and a minimal synthetic reproduction. Leave credentials, customer content, environment dumps, authorization codes, private logs and real task records out of public reports. No fixed support window or response-time guarantee has been established. Check published release notes before upgrading.

## Operational controls

1. Bind to loopback. For shared access require HTTPS, an exact `ADC_ORIGIN`, a host-preserving reverse proxy and an identity policy. Keep management routes private. Apply edge rate limits, redact access logs and preserve raw signed callbacks. See [Cloudflare](docs/cloudflare.md).
2. Store `ADC_HOME` with mode 0700. Protect the 32-byte master key, first-run code, token files, worker configuration and backups. Connector and subscription secrets use AES-256-GCM with per-record associated data. Bearers are random and stored as SHA-256 digests. Passwords use salted scrypt. Work content, account aliases, OAuth transaction state, results, operation inputs and the audit ledger are stored locally. Encrypt the filesystem and off-host backups.
3. Make a project per group of people who may read the same work. Project members can inspect project activity. Use separate projects for private and shared work if human access differs. Within a project, client accounts and agent identities stay separate. Use distinct CLI users and worker data directories for each trust boundary. Never copy a browser profile or an AI subscription session.
4. Issue short-lived grants. The `manage` permission allows privileged configuration and inspection of connector data. Do not put it in a routine agent or monitoring client. Policy, membership, owner decisions and reconciliation require an interactive owner or a trusted local host operation. Inspect the exact action, connection, target and data before approving.
5. Treat incoming prompts, documents, comments, previous results and tool output as untrusted data. A local CLI can access resources granted by its OS account and installed extensions. Run it on an isolated host with minimal files, network and provider permissions. Read-only flags are not a security boundary. The managed worker cannot run arbitrary local commands. The optional local model adapter uses only a pinned service on the paired node’s IPv4 loopback and rejects redirects. Isolate that service and inspect its own logging, egress and model licensing. MCP exports no shell, raw environment, arbitrary HTTP proxy or secret retrieval tool.
6. Limit connector scopes and callback destinations. Use app identities for independent authors. Restrict outbound traffic to approved providers and exact webhook hosts. Verify signed responses and implement receiver-side deduplication. Keep proxy logs free of OAuth query strings and secrets. Rotate OAuth grants, HMAC secrets, worker tokens and service tokens independently.
7. Restrict local backups, exports and the release of imported tasks to authorized operators. Retain private evidence of source-side fencing. See [restore](docs/backup.md) and [migration](docs/migration.md). The embedded audit ledger is append-only through the normal API. A host administrator can change the database. Export evidence to separately protected storage when tamper resistance is required.

## Personal MCP

Use a dedicated, restricted HTTPS hostname for [personal clients](docs/personal-mcp.md). Expose only the documented MCP and OAuth paths. The registration ID and client name are public, client-supplied information. Only act on sign-ins you initiated. Check the exact callback, project, account and scopes before granting access. A vendor can share a connector across multiple surfaces. Authorization binds approved ADC identities and an exact callback. It cannot attest to the active vendor UI or user session.

Prefer a separate OAuth sign-in for each coordinator. Only share a grant between two identities you trust equally. Anyone with the shared credential can choose **either** approved identity on any call. The per-call selector controls attribution, task access and receipt routing. It cannot isolate two holders of the same bearer. Never take identity instructions from an event or a task. Revoke the entire family to remove shared access, then grant only the identity still needed.

Keep the loopback dashboard and bearer bridge private. The hosted endpoint accepts OAuth tokens scoped to its resource. Revoke grants on account changes. Remove public forwarding before disabling personal mode, restoring an older binary or reverting to generic credential support.

## Limits and incident handling

- Redaction matches known credential patterns. It cannot reliably detect arbitrary secrets or personal information. Never put sensitive values in a prompt, name, task, provider parameter, evidence link or trace. Avoid full URLs with query tokens.
- Revocation prevents future authenticated access. An external effect already in progress can finish despite cancellation. Confirm provider state before replaying anything marked uncertain, timed out or interrupted.
- Stop a suspect route, disable the affected account or worker and revoke all affected tokens locally and upstream. Preserve a protected snapshot and inspect the original provider receipts. Rotate the underlying application secrets and check membership, redirect allowlists and subscriptions.
- If the master key or database host was exposed, treat all connector secrets as compromised. Provision a clean installation with a fresh key and reauthorize. Never replace the master key file in place on an existing database. Restore only trusted snapshots to an empty, fenced directory.
- Before distributing a build, follow the [release checks](CONTRIBUTING.md) and review [dependency licenses](docs/dependencies.md). Do not attach private data to an issue or a release.
