# Roadmap

## Current development build

The alpha targets an independent installation on a single control-plane host. Focused checks cover a local execution, a paired worker, scoped MCP and REST access, lifecycle evidence, account boundaries, retry behavior and a fenced recovery rehearsal. [Compatibility](docs/compatibility.md) records the exact verification boundary.

## Before the first stable release

1. Review MIT and third-party attribution, source provenance, dependency locks, image contents and the sanitized release package.
2. Qualify a native ARM64 host independently from x86_64. Verify the deployment paths, client versions and operating systems advertised as supported.
3. Test each optional work platform against a dedicated sandbox. Record the author, object, permitted operations, independent writeback receipt and revocation. Keep unavailable integrations experimental or off.
4. Check native client subscription APIs, idle wake-up, delivery, renewal and expiry separately for each authorized account. Retain the polling fallback.
5. Rehearse upgrades, instance recovery, read-only reconciliation and single-owner handoff before any production migration. Publish only the generic lessons and synthetic tests.

## Later work

- Expand adapters from reviewed, reproducible user workflows. Keep existing provider accounts optional.
- Evaluate event retention, audit export, control-plane scaling and additional storage backends against measured workloads. Preserve the v1 contract.
- Improve packaging and accessibility across additional supported systems. Review signed release artifacts and update channels before adding any unattended upgrade path.

Each installation controls its own rollout and migration dates. A production cutover is a separate operator decision.
