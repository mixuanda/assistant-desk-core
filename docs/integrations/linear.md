# Linear

Use a dedicated Linear OAuth application with **app actor** authorization. This adapter is for a native agent account, never a personal API key or a shared human author. A Linear workspace is optional. Use a non-production team and disposable issue for initial verification.

## Register

1. In Linear developer settings create an OAuth application and enable the agent capabilities allowed for this workspace. Register the exact ADC provider callback, e.g. `https://desk.example.org/oauth/callback`. Store the application ID, secret and webhook signing secret privately.
2. In ADC choose **Connections → New connection → Linear**. Select the correct boundary. Enter the app credentials. Use **Team** to limit routing to a team UUID. Set a route identity and reply preference only after reviewing its account boundary.
3. Choose operations. ADC requests `read`, `app:mentionable`, `app:assignable` and the scopes associated with chosen operations. Authorization requests use `actor=app`. If the app or account lacks a capability, leave the connection disabled or restrict it to the supported workflow.
4. Save and select **Authorize account**. Let the workspace administrator approve. Run **Test connection**. Verify the resulting `organization-id:app-user-id` matches the intended application. A different author is a stop condition.
5. Copy the signed callback URL from ADC into the app webhook settings. Select Agent Session events and any required Issue and Comment events. Preserve raw POST bodies. The receiver verifies Linear's HMAC-SHA256 header, a 60-second timestamp window, organization and, for sessions, app user and OAuth client.

| Operation | Scope beyond baseline | Required fields |
| --- | --- | --- |
| `project.read` | None | `project` |
| `issue.read` | None | `issue` |
| `issue.search` | None | `term`, with a fixed team on the connection |
| `issue.create` | `issues:create` | Approved `draft_id` and `revision` through the originating agent only |
| `session.read` | None | `session` |
| `issue.comment` | `comments:create` | `issue`, `text`, optional `parent` |
| `issue.delegate` | `write` | `issue`, `delegate` |
| `issue.state` | `write` | `issue`, `state` |
| `session.start` | `write` | `issue` |
| `session.progress`, `session.response`, `session.error` | `write` | `session`, `text` |

Use canonical object IDs for mutations. Each write is reviewed separately. The adapter uses fixed GraphQL operations. It does not accept raw GraphQL from agents.

## Review a proposed issue

Use a dedicated app actor for each originating agent. A human administrator must verify the mapping against the actual upstream app installation. This flow covers an ADC agent writing as its own Linear app. It does not post on behalf of a human or provide an impersonation field.

1. Register the originating ADC identity with `tools` and an independent coordinator with `read` and `approve`. Use the same account boundary. Only private, appropriately scoped clients can participate. Hosted personal profiles have no approval or connector scope.
2. On a **new** Linear connection select a team, the author, the reviewing coordinator, `issue.search` and `issue.create`. Include `issue.read` for parent checks and independent creation readback. Verify the connected app identity. In **Agents**, grant those operations to the original author. Existing connections do not acquire new rights on upgrade.
3. As that author, call `request_operation` for `issue.search` with the proposed title as `term`. Check the owner-approved result with `get_operation`. If there is a parent, use an approved `issue.read` on the same grant. Verify the parent and team. Narrow an ambiguous proposal before proceeding. A truncated search cannot support a draft.
4. Call `propose_linear_issue` with `request_id`, `connection_id`, `search_id` (the action ID), `title`, `description`, `criteria` and optional `parent_read_id` and `source_task`. An optional source task must be current local work from this requester in the same boundary. One search supports one immutable proposal. Submitting the same request ID returns the original receipt.
5. As the designated coordinator inspect `pending_approvals` for the `issue_draft`, including the author, goal, candidate issues, parent and criteria. For the exact revision, use `decide_approval` with a request ID and a reason in `note`. If a candidate is the existing issue, reject creation with its ID in `existing_issue`. If uncertain, reject and explain. To approve a genuinely different issue, acknowledge all candidate IDs in `distinct_from`. A matching title cannot decide this step.
6. As the original author check `get_linear_draft` and submit `request_operation` with operation `issue.create` and only the approved `draft_id` and `revision` in `params`. The owner checks the exact write separately. Raw creation from the general operations form is unavailable.
7. ADC rechecks the app identity, current search and parent at execution. If the upstream state changes, review a new proposal. A confirmed write must return the proposed issue ID, title, team, parent, URL, issue identifier and original app creator. Inspect the original issue independently. On uncertainty, reconcile by ID before any new submission.
8. As an interactive owner inspect **Connections → Operations → Verify created issue**. ADC uses the same original grant and app with `issue.read`. It reads the saved issue ID and compares ID and key, team and parent, creator, title and description including the acceptance criteria. The author may retrieve the latest comparison with `get_operation`. A mismatch or unavailable comparison needs investigation. Do not submit another creation.
9. In [Workbench](../workbench.md#plan-an-existing-request) link the matched creation action to the current task. The link records the original creation, separate from ongoing issue status. A changed creation check or revoked author grant prevents launching a linked proposal based on it.

## Verify in the original issue

- Read the issue and its project with **Run an operation**. Check the identifiers and project access in **Operations**.
- Mention or delegate to the registered app. Confirm an `AgentSessionEvent` in **Inbox** with the original issue and session. Regular issue change events are informational and do not independently trigger a second automatic task. A verified stop signal cancels waiting requests and unsent session replies on the same connection and session, including manually routed tasks. A running task stays in `cancelling` until the executor confirms or the lease expires. Check any provider writes already in flight separately.
- With replies enabled and both `session.response` and `session.progress` granted, routing a new native session prepares a neutral receipt during intake. The proposed progress activity and the decision to start are independent. Approve the receipt first if desired. Resolving the input gate withdraws any unsent initial receipt. A stop also withdraws unsent work. Check in-flight writes at Linear.
- When the first progress response matches, inspect the recorded `createdAt` from the provider, signed webhook time and original session creation time when supplied. ADC reports provider intervals, whole-second approval wait and the later readback separately. A missing timestamp, missing offset or reversed interval stays unknown. Provider creation and the time a client displays the activity may differ.
- For a timing test record the original event and the first activity actually visible in the same Linear session. Compare them against the 10-second target. A local preparation time or a successful mutation alone cannot prove visibility. With `session.read`, the [reply check](../reply-verification.md) records elapsed time from the webhook timestamp to the verified read. Review clock skew and human approval delays. If review cannot meet the response window, keep native automatic use disabled.
- A signed ordinary comment can appear in the inbox without a mention. ADC keeps the issue, comment, parent, sender and handling decision. A team-restricted connection ignores comments without matching team evidence. Review coverage against actual deliveries. Comments and their edits never auto-dispatch. Replies use the original comment thread, with separate owner consent.
- When the task completes, review the proposed `session.response`. Check the returned activity ID and the author on the original Linear issue. A normal issue event can instead use `issue.comment`. A follow-up prompt in the same session can reuse a successfully bound ADC session.
- If no event appears, verify app installation, team access, webhook subscription, clock and exact callback. For a rejected mutation check ownership of the session, app grant and target IDs. Do not post an independent replacement issue as a workaround.

Select `session.read` to [verify saved activities](../reply-verification.md) or `issue.read` for comments. The check uses the activity or comment ID returned by the write. It examines the app user, destination and body, including the expected activity type or parent comment. A session belonging to a different app user cannot receive progress, responses or errors. The [schema check](../../CONTRIBUTING.md#check-the-linear-schema) validates the fixed GraphQL documents offline. Each deployment still needs authorization and a live test.

Disconnect by disabling the app webhook, revoking the connection in ADC, uninstalling the Linear integration and rotating the application secret if needed. Pending actions are withdrawn locally. Verify any in-flight write directly in Linear.

[Linear agents](https://linear.app/developers/agents) · [OAuth](https://linear.app/developers/oauth-2-0-authentication) · [Webhooks](https://linear.app/developers/webhooks)
