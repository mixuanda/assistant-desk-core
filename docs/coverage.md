# Independent capability and migration matrix

ADC can be deployed and evaluated without another installation. This matrix maps the public requirements to independent checks. The final columns describe optional migration from any source, including AD2. The first release contains no source-system credentials, runtime data, copied test cases or assumption about which tools a team must use.

The source evidence codes are portable requirements and **not production attestations**. For an actual handoff, maintain a private copy of the matrix. Replace each source reference with a reviewed revision, configuration digest, observed execution or failure record. Record the date, whether that workflow is active, original account, permission delta and observed rollback. Keep the original environment authoritative until every applicable row is reconciled. Leave undocumented source behavior open. Do not publish customer data to close a row.

| ID | Source evidence | Source active | ADC module | Migration method | Permission change | ADC case | Result | Rollback |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| C01 | Independent identity requirement | Unknown | Registry, projects | Recreate one identity per client and account | Fresh project role and scoped grant | A1, A4 | Local checks passed | Revoke ADC identities |
| C02 | Manual dispatch and priority requirement | Unknown | Task queue | Shadow task IDs and map executor | Dispatch only in target project | A2 | Local dispatch passed | Return task ownership |
| C03 | Routing and staged handoff requirement | Unknown | Orchestrator | Import dependencies first, review capability labels | Same account boundary, explicit policy opt-in | A2 | Local checks passed | Pause routes, release children first |
| C04 | Lifecycle and result requirement | Unknown | Runs and events | Preserve source results as history | One lease holder may submit receipts | A2, A3 | Local checks passed | Stop and reconcile executor |
| C05 | Session continuity requirement | Unknown | Sessions and recovery | Import a compatible reference and sanitized checkpoint | Original agent, worker and boundary | A2, A3 | Local text and CPU inference sessions passed | Export attempts, sessions and follow-up turns |
| C06 | Callback deduplication and failure requirement | Unknown | Inbox and delivery | Recreate exact receiver, filters and expiry | Fresh signing secret and allowlisted host | A4 | Local failure path passed, live endpoint open | Revoke destination and retain unacknowledged events |
| C07 | MCP tools and targeted return requirement | Unknown | MCP, OAuth, event receipts | Register client, verify identity, test probe | Least-privilege bearer or S256 consent | A4 | HTTP, stdio, [personal OAuth](personal-mcp.md), connected notifications and local event contracts passed with synthetic clients, vendor wake-up open | Revoke key, refresh family and client entry |
| C08 | Existing issue, delegation and independent reply requirement | Unknown | Linear adapter | Reconnect app and map original issue and session | App actor and selected operations | P1 | Local app OAuth, operations, continuation, stop and reply checks passed, live check open | Disable route, reconcile activity IDs |
| C09 | Team thread, review and notification requirement | Unknown | Slack adapter | Install separate bot, preserve channel and thread | Narrow bot scopes and reviewer mapping | P2 | Local thread, bot, scoped buttons and reply checks passed, live check open | Disable callback and reconcile message timestamps |
| C10 | Mail, files and agenda requirement | Unknown | Gmail, Drive, Calendar | Reauthorize each account and review original object links | Separate consent and hosted-domain check | P3 | Local OAuth, boundary and [per-service checks](integrations/google.md#what-to-verify) passed, live checks open | Revoke new grants, compare upstream IDs |
| C11 | Document and spreadsheet requirement | Unknown | Docs, Sheets | Map app-accessible files, test reads and approved edits | Selected or expanded file reads, explicit write gate | P3 | Local operation contracts passed, live checks open | Stop writes, reconcile file versions |
| C12 | Repository and delivery evidence requirement | Unknown | GitHub adapter | Connect installation and selected repository | Installation token and repository-limited grants | P4 | Local installation, repository, CI and reply checks passed, live check open | Remove installation and event route |
| C13 | Node and monitoring requirement | Unknown | Workers, monitoring API | Register fresh nodes and point a separate monitor to the API | One-use pairing and read-only monitor | A1, A2 | Two Linux hosts via SSH passed, cloud-specific checks open | Drain node and restore previous monitor |
| C14 | Human blocking and audit requirement | Unknown | Approvals, logs, usage | Recreate policy and verify owners | Interactive owner for sensitive effects | A2, A4 | Local checks passed | Pause queue and withdraw requests |
| C15 | Failure and single-owner requirement | Unknown | Snapshots and transfer | Diff, shadow, fingerprint, release, adopt and roll back | Host owner and explicit source release | A5 | Synthetic transfer and encrypted cross-host recovery passed | Export delta and fence ADC before switching back |
| C16 | Private workflows and data | Private inventory only | Outside the public distribution | Keep local or implement a separately governed extension | No grants by default | P5 | Source-specific review required | Leave source in control |

Use the [case definitions](acceptance.md), [client evidence](compatibility.md) and [transfer procedure](migration.md) together. A local result does not close an unverified source row. Add a new feature ID for every active workflow discovered during read-only inventory.

## Optional AD2 to ADC handoff

1. Leave the current production line and its approval process independent. Do not make its deployment depend on ADC.
2. Freeze a rollback-capable source revision only when stable. Collect authorized, sanitized evidence outside the public repository. Compare every live workflow and permission with this matrix.
3. Complete ADC's independent acceptance on the intended infrastructure. Close all source-specific gaps required by that deployment. Keep external dashboards as separate consumers using a read-only API.
4. Run a read-only comparison, fenced restore and rollback rehearsal without enabling external notifications. Verify task IDs, accounts, dependencies, history, references and notification rules.
5. Transfer a single approved unit at a time after the old owner has released it. Reconcile after each transfer. Never give both schedulers write access to the same unit. Keep a rollback window and independent release cycles.
## Additional organization checks

For C01, C02, C03, C06, C10, C11, C14 and C15, use the [organization procedure](enterprise.md) and [acceptance cases](acceptance.md#organization-review-and-transfer). Compare current issue state, independent runtime state and observations separately. Distinguish a source acceptance record from a new dispatch acknowledgment. Pilot assignments require a private coordinator, an explicit hold and a new request. No role, review policy, notification or ownership is inferred from a historical comparison. Keep C16 implementation and deployment evidence in the private environment.
