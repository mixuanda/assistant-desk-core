# Compatibility and evidence

This matrix describes ADC 0.14.0. A provider may document an interface while an individual account has no access to it. Keep a separate record for each client, account, project, agent identity, operating system and transport. Use the [independent acceptance procedure](acceptance.md) before promoting a route.

| Label | Meaning |
| --- | --- |
| Verified locally | Observed on the stated build or transport with synthetic work. Limited to the named path. |
| Official interface | A documented upstream API or protocol is the intended path. This label alone says nothing about the tested account. |
| Experimental | Adapter code is available. A real provider round trip still needs verification. |
| Unknown | No entitlement or working interface has been established for this client. |
| Unavailable | The target account or administrator has explicitly denied or withheld access. Record this per deployment. |
| Unsupported | No implementation for that capability in this release. |

## Organization deployment evidence

0.14.0 adds [organization contact](organization-mcp.md). Verified locally with synthetic OAuth clients, including crossed identities, scope and resource restrictions, targeted receipt, refresh and revoke. Real client registration, identity, mobile usage, tenant access and task delegation require independent evidence. The contact scope excludes task delegation.

0.13.0 added on-connection permission reviews, a specific Drive ID probe and an exclusive-editor text replacement. Local tests use synthetic accounts and responses. The optional Picker has separate browser and project requirements. Verify the real file grant, provider behavior, rejection, original-ID readback, conflict handling and renewal on disposable files before deployment. Google does not promise atomic version preconditions on this upload. It can omit strong ETags.

0.12.0 added a [pilot-only project](enterprise.md), read-only comparisons, explicit per-item custody and independent review checks. Isolated tests exercised disabled role preparation, original requester, single submission under concurrency, two real local text turns with synthetic reviewers, restarts, return receipt matching and recovery holds. An upgrade rehearsal compared all 42 previous tables from schema 20 with schema 21 and verified rollback against the old state. Private source interoperability and live business authorization must be proven for each deployment.

The following matrix also includes earlier platform evidence. A result stays limited to the tested build and setup. Repeat affected paths after each change.

## Distribution and core

| Environment or path | Status | What was exercised |
| --- | --- | --- |
| Native Linux x86_64 | Verified locally | Python 3.12, uv 0.13.9, Node 24, npm 11. Empty home, local owner, manifest, source and wheel, browser setup, worker and session continuation. |
| Docker Compose, Linux x86_64 | Verified locally | Docker Engine 29, Compose v2, non-root image, loopback networking, setup, separate worker, return receipt, backup and persistence after restart. |
| Linux ARM64 | Verified on a native host | Ubuntu 20.04 ARM64 with systemd 245, separately installed Python 3.12.16, locked wheel install and isolated CLI runners. Repeat the checks after operating system and client upgrades. |
| Two Linux hosts over a private SSH forward | Verified with synthetic work | Native ARM64 server and x86_64 worker. One-use pairing, owner decision, execution, worker restart and continuation in the same session. No open inbound worker port. |
| Encrypted snapshot transfer | Verified with synthetic data | Native age 1.4.0, separate recovery key, ARM64 export, x86_64 decryption, digest check, two matching task receipts, fenced recovery and revoked credentials. |
| macOS and Windows | Unknown | Use a Linux host or supported Linux container environment. Native CLI process control assumes POSIX. |
| Local Chrome/Chromium | Verified locally | Fresh browser setup, manual task, result and second turn. Desktop and mobile-width layouts. |
| VPS, OCI, GCP, other cloud workers | Experimental | Same outbound REST pair and lease protocol. The two-host check used a private SSH forward. Public routing, IAM and the actual cloud host remain installation-specific. |
| Managed text analysis | Verified locally | Real deterministic word analysis and digest, persisted multi-turn state and handoff. No hosted model needed. |
| Local model server on a paired worker | Verified locally | Two real CPU generations with a temporary Chat Completions endpoint and a small 15M-parameter language model. Matched model ID, owner approval, actual prior context, result digest and token counts. Specific Ollama and llama.cpp releases are unverified. |
| REST v1, poll, events and explicit receipts | Verified locally | Scoped reads, task transitions, limits, cancellation, identity and replay checks. |
| [Coordinator registration and delegation](agents.md#add-a-coordinator) | Verified locally | Separate HTTP and stdio SDK clients with synthetic identities. Scoped dispatch, owner review, local execution, receipt attribution and denial of cross-client reads and acknowledgments. Vendor clients still require the individual checks below. |
| MCP Streamable HTTP and stdio | Verified locally | Official MCP Python SDK 1.30.0 using protocol `2025-11-25`. Initialization, tools, identity and targeted inbox. Generated JSON and TOML configurations exercised with the stdio bridge. Other advertised protocol versions require separate client checks. |
| Connected MCP resource subscription | Verified locally | Python SDK 1.30.0 over HTTP. Subscribed an idle connected client, received the change, read and acknowledged a targeted probe, confirmed the update and unsubscribed. No closed-client wake-up inferred. |
| MCP public-client OAuth | Protocol checks | Exact redirect, issuer identification, owner consent, S256, code exchange, refresh rotation and reuse rejection. |
| [Personal MCP over HTTPS](personal-mcp.md) | Verified with synthetic clients | A dedicated Cloudflare Tunnel to an isolated ARM64 instance. SDK registration, private browser approval and denial, role and provider isolation, two local task results and receipts. Callback interception kept this separate from real vendor sessions. |
| [Personal alerts](alerts.md) | Verified locally | Two SDK connections with synthetic hosted profiles, directed notes and separate approval and completion receipts. Offline signed callback fixtures, rotation, opt-out, restart, stale event suppression and fenced restore. Browser notification calls used a simulated notification API. |
| [Shared identity choice](personal-mcp.md#choose-the-connection) | Verified locally | SDK 1.30.0, private browser consent and synthetic vendor callbacks. Dedicated and paired sign-ins, per-call selection, permission reductions, rotation, revocation and continuation diagnostics. Test actual signed-in surfaces separately. |
| [MCP Events](mcp-events.md) | Local contract checks | Discovery, signed challenge, TLS hostname verification, filtering, restart, renewal, delivery, key rotation and revocation with isolated receivers. Test actual Work and Dot accounts separately. |
| Signed HTTPS deliveries | Local contract checks | Durable outbox, backoff, expiry, renewal, dead queue. A controlled public receiver and client wake-up still need live proof. |
| Five network layouts | Local checks | [Routing](networking.md), private consent, signed webhook, paired node and synthetic RS256 Access assertions. Verify [Access](cloudflare.md) and all edge policies against the chosen tenant. |
| Multi-writer control planes, arbitrary shell over MCP, password or cookie delegation | Unsupported | One control-plane process owns the store. Use the scoped worker protocol. |

Use a supported, patched operating system. Ubuntu 20.04 is past standard security maintenance. Check [Ubuntu's release lifecycle](https://ubuntu.com/about/release-cycle) and extended security coverage or upgrade the host before operating a long-lived deployment. The ARM64 result records an actual test platform. The host's default Python is too old for ADC.

## AI clients

Use [agent-specific instructions](agents.md) and [MCP setup](mcp.md). A client that exposes no supported automation path can still be tracked as an independent identity with manual coordination. An identity label cannot execute a client on its own.

| Client | Forward path | Live result / continuation | Reverse path to verify |
| --- | --- | --- | --- |
| ChatGPT personal / Pro | [Personal OAuth](personal-mcp.md) where the account supports custom MCP servers | Personal web chat confirmed on 0.8.1 for a targeted probe, owner-approved text job, original-session continuation, readback and receipts | Native MCP Events, delivery, idle wake-up and renewal separately |
| Dot | Dedicated grant or explicit ChatGPT pair | 0.8.1 returned ChatGPT. In 0.9.0 a native shared grant selected Dot, acknowledged its probe and completed one approved three-word task and receipt. | Test the new alert tools, event registration, idle and closed-app notifications and renewal |
| Work | Independent external credential | Unknown | Work-only receipt, wake-up and renewal |
| Codex CLI | Experimental read-only CLI adapter or a separate MCP coordinator | Signed-in CLI 0.177.4 on Linux ARM64. Two turns with the same thread ID and correct recall of a random sample. | Paired worker, approvals, readback and thread resume verified |
| Codex Cloud | Official connector or authorized task host if available | Unknown | Check cloud-specific events and execution ownership |
| Business Workspace Agent | Organization-authorized MCP where available | Unknown | Verify workspace policy and per-agent inbox |
| Claude | Approved MCP connector where available | Unknown | Client-specific receipt and wake-up |
| Duet | Dedicated grant or explicit Cowork pair | 0.8.1 returned Cowork. In 0.9.0 a native shared grant selected Duet, acknowledged its probe and completed one approved four-word task and receipt. | Test recurring checks, notification permissions, idle and closed-app behavior and renewal |
| Claude Code | Experimental local CLI adapter or separate MCP coordinator | Signed-in CLI 2.1.346 on Linux ARM64. Two turns with matching session ID, correct recall and reported usage. | Paired worker, approvals, readback and session resume verified |
| Cowork | [Personal OAuth](personal-mcp.md) on an eligible hosted account | Personal mobile session confirmed on 0.8.1 for a targeted probe, owner-approved text job, original-session continuation, readback and receipts | Client-native wake-up and renewal still require a separate check |
| Gemini | Account-approved connector | Unknown | Client-specific subscription or poll |
| Gemini CLI | Experimental local CLI adapter | Requires a compatible Code Assist account. See [Google's migration announcement](https://developers.googleblog.com/an-important-update-transitioning-gemini-cli-to-antigravity-cli/) for individual plans. | Structured output, session ID and resume |
| Antigravity CLI | Experimental `agy` worker or separate external identity | Signed-in CLI 1.5.30 on Linux ARM64. Structured stdin, two approved turns, matching conversation ID, correct recall and reported token counts. | Worker poll verified. Client-native wake-up untested. |
| Gemini Agent | [Dedicated Gemini Team gateway](gemini.md) with organization OAuth | An earlier standalone gateway completed a real approved text task and receipt. Packaged OAuth, discovery, offline notes, key renewal, approval and separate receipts verified with an isolated client. | Confirm custom connector access during a [scheduled run](gemini.md#receive-reminders) and test phone delivery separately. |
| Minis | Authorized external interface when offered | Unknown | Verify availability first |
| Workspace Agent | Organization-approved connector | Unknown | Agent permissions and events separate from office access |
| OpenAI, Anthropic and Gemini APIs | Experimental adapters using official Responses, Messages and generateContent APIs respectively | Separate billing, model-specific test required | Local checkpoint, provider result and reported usage |
| Custom client | REST v1 or MCP | Verified locally for sample client | Explicit targeted receipt verified locally |

The [Workbench](workbench.md) has local tests for plan decisions, revisions, replacement, watches, receipts and calendar boundaries. Tests also link a signed incoming request, checked Linear creation, reviewed breakdown and final readback using synthetic responses. Thread replies and optional channel summaries use simulated provider responses. Agent capacity estimates and manually recorded quotas require separate live confirmation.

Two independent personal clients passed a scoped user acceptance check on 0.5.1. Both used the same project, different coordinator identities and the read, inbox and dispatch permissions. Each observed the owner gate before any execution and one run after approval. The original client acknowledged its own completion. These operator-reported observations apply only to the tested version and path. They do not qualify a later release, other clients, delegated continuation, idle or closed-client wake-up, renewal or revocation. Repeat the [independent checks](acceptance.md) after changes.

The 0.9.0 native test recorded the four intended identities under two vendor pairs. A cross-requester continuation returned a transport error without an ADC diagnostic receipt. That native refusal remains unverified. The older successful cases and offline test denials are separate evidence.

ADC supports opt-in MCP event delivery. Idle wake-up depends on the connected client. ADC does not provide automatic consumer login, a hosted IDE or a generic launch API for cloud agents. Check official client documentation and your account before using a private vendor tunnel or event subscription. A signed webhook is proof of transport only. Keep unavailable subscriptions off and use [authorized polling](events.md).

## Work platforms

Each row uses an official interface and is experimental until a live account completes its own check. Local fixtures validate application logic only. Preserve the original provider object, author and receipt when checking a write.

| Adapter | Implemented surface | Verification still required |
| --- | --- | --- |
| [Linear](integrations/linear.md) | App-actor OAuth, projects, issues, delegation and state, native session callbacks, progress, response, comment and stop signal | All 12 operations, app OAuth, signed routing, comments, continuation, stop, issue drafts, creation readback and reply checks passed offline. Live Agent Session timing, identity, original issue, independent author, response and continuation |
| [Slack](integrations/slack.md) | Bot token or OAuth, channel and thread operations, mentions, review buttons, replies and deduplication | All five operations, original timestamp, button identity and reply checks passed offline. Verify workspace installation, actual bot author, thread permissions and interactive callback. |
| [Google](integrations/google.md) | Gmail, Drive, Calendar, Docs and Sheets with separate personal and hosted identities and distinct OAuth clients for owners and agents | Browser setup and 28 synthetic operation contracts verified locally. Verify tenant OAuth, each approved scope and readback with test data before enabling a workflow |
| [GitHub](integrations/github.md) | Pinned GitHub App installation, one repository, issue, pull, checks, workflow runs, comments and events | All six operations, App JWT, signed event, original issue, bot and readback checked offline. Verify installation scope, webhook, delivery evidence, bot author and repository policy. |
| [Microsoft](integrations/microsoft.md) | Delegated Outlook mail, calendar listing, OneDrive metadata and folder creation | Seven operation contracts, separate apps, identity, scope and list probes checked offline. Verify the real tenant, selected reads and each permitted write. |
| [Custom webhook](events.md) | Configured HMAC, replay controls and optional reviewed route | Local signed probe, duplicate detection and invalid signature refusal passed. Verify a remote producer and an authenticated consumer separately. |

Check the running operation catalog under **Connections** or `GET /api/v1/catalog`. Operations beyond those listed in each guide are unsupported until implemented and reviewed. API scope approval can be broader than the operations permitted inside ADC. Grant both layers narrowly.
