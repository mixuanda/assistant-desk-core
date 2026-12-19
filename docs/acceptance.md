# Independent acceptance

Use a clean installation and a disposable project. The base checks require no account with an AI, cloud or collaboration provider. Every example uses synthetic text. The optional checks apply only to a provider you intend to enable. Never run a live write against someone else's inbox, issue, repository or calendar to qualify a build.

## Minimum local checks

From the repository root, run the locked [installation](installation.md) and these focused checks.

```sh
uv run --locked ruff check adc tests examples scripts
npm --prefix dashboard run build
uv run --locked pytest -q
```

| Case | Exercise | Required observation |
| --- | --- | --- |
| A1 · Clean install | Follow [first run](quick-start.md). For the headless variant, use [the manifest](configuration.md). Pair a second node using [the worker guide](workers.md). | The first administrator and project are created once. A worker shows an actual heartbeat, resources and adapter. Reusing its pairing code fails. |
| A2 · Execution | Use a local analyst, a reviewed text job and a second dependent stage. Continue the first session. Enable capability routing in the disposable project. | No execution before the gate. Dispatch, acceptance, start, completion, result actor and evidence are distinct. The next stage receives the result. The second session turn advances the cumulative count. Unsupported cost remains unknown. |
| A3 · Failure | Use a disposable external agent. Start work, issue cancellation and acknowledge the stop. Exercise a lost lease, deadline, restart and controlled recovery with [lifecycle checks](../tests/test_lifecycle.py). | A requested cancellation waits for confirmation. A stale run cannot complete. Uncertain work does not automatically restart. The owner must confirm recovery. Withdrawing execution access stops active leases. |
| A4 · Access and delivery | Use separate personal, organization and project identities. Run [the MCP probe](mcp.md), the connected [inbox subscription](mcp.md#4-subscribe-to-a-connected-inbox) and review [protocol checks](../tests/test_protocols.py). | Cross-project access, wrong executor, expired tokens, untrusted redirects and unauthorized grants fail. Replayed requests are idempotent. A delegated operation needs the right connection, boundary, active grant and separate owner decision. A new grant cannot reopen earlier results. Receipt differs from acceptance. A failed delivery retries, reaches a visible dead queue and can be reviewed. |
| A5 · Recovery | Run [the synthetic transfer and restore checks](../tests/test_recovery.py). Follow [backup](backup.md) against an isolated copy. | Shadow staging cannot schedule. A conflicting owner or wrong fingerprint blocks adoption. Historical work creates no fake attempts. Export preserves the source, history, dependencies, continuation and evidence. A restored copy is fenced, tokens are invalid and earlier queued work needs owner review. |

The tests instantiate local stores and use the actual state machine. They move deadlines in the temporary database to exercise expiration without waiting for a long job. Fixtures for Google identity, Linear, Slack and failed outbound delivery substitute transport responses. The Linear stop case also checks multiple waiting prompts, the active executor and a different session. Those fixtures do not demonstrate vendor behavior.

The [installed-wheel check](../scripts/smoke.py) exercises project preparation, initial claim, single-use setup, a founder decision, local analysis, the same session's second turn, a snapshot hash and fenced recovery using a temporary home. See [release commands](../CONTRIBUTING.md#build-and-test-a-release). Use the wheel's own virtual environment. The test creates no account on a remote service.

With `age` and `age-keygen` on PATH, run the same wheel check with `--age` to encrypt, decrypt and verify a disposable snapshot. For a two-host check, use an isolated server, a private connection and an outbound-only worker. Restart the worker between approved turns. Compare the session, result digests and receipts before and after a [fenced restore](backup.md) on the other host using the separate recovery key. Verify the old machine credential is invalid on the copy and the original remains authoritative. Avoid production data.

## Workbench checks

Use a disposable project. Keep a private record of the version, role, boundary, time zone, run and receipt for each case. See the [operator guide](workbench.md).

| Case | Exercise | Required observation |
| --- | --- | --- |
| W1 | Compare equal goals, a reused title and a new match created while a plan awaits approval. | Candidates stay within the visible boundary. A stale comparison cannot dispatch a partial graph. |
| W2 | Propose storage, display and independent documentation tasks. Inspect the complete plan, approve and launch twice. | No claims before launch. One set of tasks after replay. The display waits for accepted storage and the integration waits for all inputs. |
| W3 | Return the integration, replace storage and verify the rebuilt outcome. | The display and integration are replaced. Documentation stays accepted. Inspect a new revision, every owner decision, current totals and the original history. Record any merge, publish and send decisions separately. |
| W4 | Set three overdue and two highest-priority tasks with one overlap. Watch separate tasks as two users. | Four attention items. Changing a forecast leaves its deadline and execution timeout intact. A private read cursor never acknowledges a task result. |
| W5 | Compare issue state, start, lease, session, usage and allowance. | Missing or stale evidence remains visible. The issue alone never proves execution. Unused credentials supply no external capacity. |
| W6 | Hold a request, verify clearance, request one authorized recovery and confirm the result on the originating client. Withdraw a personal reminder. | No automatic retry. An outdated observation cannot close the case. The daily view reflects the original receipt and closure. Personal reminders stay private. |
| W7 | In an approved sandbox, check each phase of a coordinated reply and separately preview a daily report. | Verify the exact author, destination and text after each approved write. Measure first activity at the provider, including approval delay. No work starts before the first two checks. A local preview sends nothing. |
| W8 | Convert a confirmed, unstarted request to a reviewed plan. Return the integration, then check a replacement and a separate stop case. | Preserve the original session on initial launch. Claims wait for approvals and verified replies. Keep one understanding, a plan reply for each approved version and a confirmed final response. No open parts may be claimed after a stop. |
| W9 | Use a separate author app, coordinator and owner in an approved Linear sandbox. Verify a new issue, then change the test draft content upstream with permission and repeat the read. | Check the ID, key, team, parent, creator, title and full description. A changed issue cannot support a new verified creation link. One write only. Recheck the original grant and compare source status separately. |
| W10 | With a bundled analyst, select the final text as the integrated product. Examine the accepted inputs, download the result and sign the current revision. | Without the choice, decline a bundled integration before launch. With it, the UTF-8 file matches the text digest. Changing the text, policy or evidence invalidates approval. A file or build still requires its actual reference. |

The [text delivery](../tests/test_text_artifacts.py), [linked request](../tests/test_thread_plans.py), [issue](../tests/test_issue_drafts.py), [plan](../tests/test_plans.py), [desk](../tests/test_workbench.py), [follow-up](../tests/test_followup.py), [report](../tests/test_daily.py) and [thread](../tests/test_coordinated_replies.py) tests exercise local behavior. Record live platform results separately.

## Independent coordinator check

Use the [SDK exercise](../scripts/check_coordinators.py) with a reviewed ADC executable. From a built checkout run the following.

```sh
uv run --no-project --python 3.12 --with mcp==1.30.0 python scripts/check_coordinators.py --adc .venv/bin/adc
```

The script starts a temporary loopback server with its own state, four synthetic coordinators and a local worker. It uses the official MCP Python SDK over private HTTP and stdio, then exercises both [personal profiles](personal-mcp.md) through a simulated hostname routed to the same loopback server. The OAuth client checks discovery, registration, S256, private owner consent, issuer, rotation and revocation. The script intercepts the return URLs locally. Each identity receives its own probe, submits the same task request twice, gets one approved run and acknowledges the completion. The other identity must fail to acknowledge the probe or read the task. The simulated owner approves only the temporary worker's synthetic jobs. No provider or cloud account is used. Repeat the [client procedure](agents.md#add-a-coordinator) separately for live accounts.

The SDK exercises single grants for all four personal identities and shared grants for each vendor pair. It verifies per-call selection, a missing selector, cross-requester refusal, malformed input, an accepted same-requester continuation and an idempotent retry. Each test uses isolated data.

For live checks, record the actual client surface and `connection_mode` separately. Run `whoami` with the intended `as_identity` in each original client before sending any probes. Stop on a mismatch. A shared bearer allows both approved identities, so record dedicated-credential acceptance separately. Verify a fresh probe and a synthetic, owner-approved handoff with each selected identity. Compare the requester, run count and completion receipt. Retest both parent clients after reconnecting a shared connector.

For a separately approved cross-requester check, use a new disposable session. Compare one [continuation receipt](mcp.md#continuation-receipts) with the owner's record and verify there is no new work, approval or result disclosure. Only `coordinator_mismatch` proves that check. Do not replay a historical refusal to fill a missing record.

## Personal alert checks

The SDK check above also opens two simultaneous synthetic hosted connections. It sends one note each way, verifies identity isolation and sends a single owner-created task through the approval and result path. Expect six separate alert receipts, one execution and no approval from either agent. Run `uv run pytest -q tests/test_alerts.py` for the offline callback, restart, withdrawal and authority cases.

Use [Agent alerts](alerts.md) in an authorized test project. Do not reuse earlier probe or task events. Keep each app's result separate.

| Case | Live evidence |
| --- | --- |
| A1 | Verify `whoami`, project, scopes and selected identity on each app. Send one unique note per target. Check the other inbox has no copy. Match fetch and receipt to the correct ID. |
| A2 | With explicit permission send a harmless note from Dot to Duet and another from Duet to Dot. Check both sender receipts. Retrying the same request must reuse the event. Confirm no automatic replies. |
| A3 | Submit a disposable local text task with founder approval. Observe both decision reminders, sign one and confirm zero runs. Have the owner approve once. Expect one run and distinct completion alerts. Preserve the original coordinator's task receipt. |
| A4 | Test the subscription or recurring check with the app idle, then closed. Send a new note for each test after leaving the app. Do not poll manually. Record creation, delivery if used, fetch, device notification and acknowledgment times separately. A manual check invalidates a background wake-up claim. |
| A5 | In a disposable grant test renewal, missed checks, catch-up and revocation. Disable the route and confirm no new hints, no replay after re-enable and no access to unrelated projects. |

## Gemini Team checks

On Linux, run `dist/check/bin/python scripts/check_gemini.py` with the [installed wheel](../CONTRIBUTING.md#build-and-test-a-release). The disposable core and gateway use loopback and an intercepted redirect. The check covers consent, discovery, offline queueing, restart, access and core key renewal, founder approval, a single text result, three alert receipts, a distinct completion receipt and revocation. Run `tests/test_gemini.py` for isolation, replay, withdrawal, interruption and migration cases.

| Check | Required evidence on the actual client |
| --- | --- |
| GT1 | Refresh the connector. Compare `whoami` without a selector to the [bound identity](gemini.md). Confirm one organization executor and the `check_alerts` tool. |
| GT2 | Confirm a read-only check with matching project and recipient and no receipt. With permission, send a fresh owner note to this identity alone. Verify an exact fetch and independent receipt. |
| GT3 | Check the plan, allowed connector, timezone and next run in Gemini Team. Send a unique harmless note while the app is idle. Record the scheduled run, event ID, notification and receipt. Repeat separately after closing the app. Do not ask the client to check during either trial. |
| GT4 | With approval for a sample, hold a local text task for founder review. Verify zero starts, decide as owner, then check a single result. Match each reminder and the original task completion separately. Verify no personal delivery. |
| GT5 | On disposable grants test renewal, denial, replay protection and revocation. Compare client run history with the dashboard. A transport success, a fetch, a receipt and a phone notification are distinct observations. |

## Check narrow screens

Open a personal coordinator's MCP setup on a wide screen. Resize to 430, 390 and 320 CSS pixels, then return to desktop width without changing the active tab. The selected MCP tab must remain fully visible in the tab bar, with no horizontal page overflow. Repeat on Settings → Network. Verify that the account label remains readable after selecting an eligible identity in the private consent dialog. Check that choosing another agent resets setup fields and that the selected callback accepts only the matching identity.

## Optional platform checks

Run `uv run --locked pytest -q tests/test_reply_checks.py` for the offline collaboration contracts. For P1, P2 and P4, [verify the original reply](reply-verification.md) in a sandbox after the provider acknowledges it. Record the four comparison results separately from the provider's initial receipt. Inspect the source if a message has changed or the API cannot read it.

For self-hosted inference, use the [two-turn model procedure](local-model.md#3-register-and-verify). Set a small prompt budget. Require the configured model, original worker and returned evidence. Leave unsupported usage unknown.

Use a new restricted identity and one controlled object. Start with the narrowest read, record the actual account returned by the provider and compare it to the expected identity. Obtain a separate owner decision before a write. Read back the same upstream object. Revoke the grant and verify denial.

| Case | Scope | Required evidence |
| --- | --- | --- |
| P1 | [Linear](integrations/linear.md) | Original issue and project, native mention or delegation, real agent session, start/progress, independent app author and one response ID. Test a second prompt and stop signal. |
| P2 | [Slack](integrations/slack.md) | One original thread, one real bot author, callback signature, duplicate delivery producing one logical task, approved reply, mapped reviewer and rejected wrong reviewer. |
| P3 | [Google](integrations/google.md) | Separate personal and hosted-domain authorizations. Test the approved Gmail, Drive, Calendar, Docs and Sheets operations individually. Require wrong-account refusal and readback on the same object. |
| P4 | [GitHub](integrations/github.md) | Repository and installation match, issue, pull, commit, check and workflow references. Confirm the assigned bot author and original conversation for an approved comment. |
| P5 | [Agent](agents.md), [worker](workers.md), [Microsoft](integrations/microsoft.md) or [custom adapter](adapters.md) | Exact client, account, environment, scopes and supported commands. For execution require the actual result, original identity, actual session continuation where available, revocation and a failed unauthorized request. |
| P6 | [Reverse delivery](events.md) | Record subscription creation, idle-client behavior, signed event, renewal or expiry, recipient receipt and separately observed acceptance. An inbox poll, webhook 2xx or open CLI cannot qualify native wake-up. |
| P7 | [External deployment](cloudflare.md) | Verify the entire dashboard is protected, scoped machine paths work, missing credentials fail, untrusted requests cannot reach control actions, origin is private and a rollback route has been tested. |

## Organization review and transfer

1. Begin with a fresh [pilot-only project](enterprise.md). Verify six disabled templates, zero issued agent keys, no automatic assignment and no connection. Repeat creation, try an existing identity name and check that the original remains unchanged. Reject machine access to the dashboard report and a second project's inventory.
2. Check the private requester, executor, lead and independent reviewers. Reject a missing key, uncontacted client, split permissions, revoked key, wrong account boundary, gateway-only key or repeated service family. Revoke a required key after reservation and again before start. Verify the next execution stays blocked.
3. Compare a complete synthetic inventory twice. Check relationships, removals, same-key changes, historical versions, source timestamps, ambiguous case references, replay, stale data and an invalid later stream. Count tasks, attempts, approvals, actions, events, receipts and deliveries before and after. Expect no work or provider calls.
4. Hold a fresh item at the source and exercise reserve, duplicate start, explicit owner approval, execution, independent review of the exact revision, lead signoff, completion and a targeted receipt. Continue once as the original coordinator. Reject a second identity. Repeat with a disconnected executor, a dropped response and a restart. Reconcile old side effects before any retry.
5. Refuse release with active execution, unresolved effects or an in-flight delivery. Inspect the returned turns, all runs, approvals, revisions, evidence, receipts and source generation. Import the delta into a private source test journal. Verify the recorded hash, reject a changed return or receipt and repeat a valid receipt without a duplicate run. Verify paused pilots after restore and require separate source reconciliation after activation.
6. Use separate tenant test accounts for owner and agent access. On [Google](integrations/google.md) and [Microsoft](integrations/microsoft.md), confirm identity-only access first. Exercise declined consent, wrong identity and stale state before approving a narrow read, testing a specific object and revoking the grant. Confirm the agent has no access through the owner application. Record any missing live evidence separately.

## Evidence and release decision

Keep dated records privately. Capture version, architecture, transport, agent and grant references, task/session/run IDs, upstream object IDs, expected outcome, observed result and rollback. Redact account IDs and customer content before sharing. Mark optional unavailable capabilities explicitly. Compare release coverage with the [compatibility matrix](compatibility.md) and [source inventory](coverage.md). A provider qualifies only for the exact account, version, permissions and operations observed.

For an operational baseline, count routine dispatch, status, logs, continuation and polling requests that needed remote desktop or SSH before and after deployment. Use equal windows and exclude installation, emergency repairs and maintenance consistently. A 90% reduction is a possible local target. No percentage is assumed or claimed without measurements.

Before a public release, require reviewed licensing, a clean secret scan, reviewed dependency reports, a reproducible installation, a fenced recovery drill and evidence for every advertised verified integration. A production handoff also requires source reconciliation and explicit approval for the specific cutover.
