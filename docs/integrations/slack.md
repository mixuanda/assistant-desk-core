# Slack

Use a dedicated Slack app with a bot user for each independent posting identity. Start in a sandbox workspace and a channel where the bot is explicitly invited. Keep separate connections and credentials for separate teams. A Slack bot is distinct from the human who installs it.

## Register and authorize

1. In [Slack app management](https://api.slack.com/apps) create an app for the intended workspace. Add a bot user, configure OAuth & Permissions and copy the signing secret into a private store. For OAuth register exactly `https://desk.example.org/oauth/callback`, using your real ADC origin.
2. Add `app_mentions:read` to receive mentions. Select only the scopes needed below. Install or reinstall the app after changing scopes. If organizational approval is required, obtain it before enabling events.
3. In **Connections → New connection**, select **Slack**. Set the correct boundary. For OAuth enter the client ID, client secret and signing secret. Alternatively, select **Bot** and supply an officially issued bot token and signing secret. A human user token is rejected.
4. Specify the sandbox channel ID to restrict posting and message events. Optionally pin `TEAM_ID:BOT_USER_ID` and choose a route agent with the same account boundary. Enable only the operations the app is permitted to perform.
5. Save, authorize if using OAuth and run **Test connection**. ADC checks `auth.test` for a real bot ID and records the team and bot user. Confirm this is the expected workspace and posting identity.
6. Copy the signed callback from the connection details to Slack **Event Subscriptions**. Enable `app_mention` and, only if required, the appropriate message event. The app verifies the v0 signature and timestamp before responding to a challenge. Reinstall if Slack requests it.

| ADC operation | Bot scope | Inputs |
| --- | --- | --- |
| `channels.list` | `channels:read` | Optional `cursor` |
| `messages.list` | `channels:history` for public channels | `channel`, optional `cursor` |
| `thread.read` | History access for the conversation type | `channel`, root `ts`, optional `cursor`. Slack can restrict replies access for bot tokens. |
| `message.post` | `chat:write` | `channel`, `text` and optional root `thread_ts` |
| `review.notify` | `chat:write` and Interactivity | `channel`, `approval_id` and optional `thread_ts`. ADC renders the authoritative review title and reason. |

## Verify routing, handoff and approvals

1. Mention the bot in an authorized test thread. Inspect **Connections → Inbox**. The event must reference the intended channel, root thread and sending user. Duplicate retries and bot messages must not create new assignments.
2. Route the entry manually to the intended agent. Enable a reply only when authorized. Alternatively select a route at connection creation and enable project automation. Incoming work requires review. Use task handoff for a second agent.
3. On completion, inspect the separate `message.post` request and approve it as the project owner. Confirm the returned channel, message timestamp and actual bot author in the original thread. Check the original message before retrying any uncertain write.
4. For interactive reviews, configure **Interactivity & Shortcuts** with the same callback. Map an exact Slack user ID to an existing ADC owner or reviewer at connection creation. Use `review.notify` on a pending **review** in the same boundary. Approve the outbound notification in ADC. Only the configured user, workspace and matching signed message can decide that review. A founder gate can only be decided in ADC.

For [reply verification](../reply-verification.md), select `thread.read` for a threaded reply or `messages.list` for a top-level message on the original connection. ADC rechecks the bot identity and looks for the exact saved timestamp. A parent returned with the thread cannot stand in for a missing reply. Compare formatting at the source if Slack has transformed the submitted text. ADC withdraws unsent review notifications when the original decision closes or the mapped user loses reviewer access. Already sent or in-flight messages require separate review.

If the event is missing, check app installation, event subscriptions, clock synchronization, channel invitation and the specific edge rule. For `not_allowed_token_type` use the supported event history or a permitted manual read. Do not substitute a human token. For `missing_scope` add only the required app grant and reinstall. To revoke, remove the event and interactive URLs, revoke locally, uninstall the Slack app or revoke the bot token, and retire the signing secret.

[OAuth](https://docs.slack.dev/authentication/installing-with-oauth/) · [Request verification](https://docs.slack.dev/authentication/verifying-requests-from-slack/) · [Thread support](https://docs.slack.dev/reference/methods/conversations.replies/)

## Unmentioned messages

With permission to receive ordinary channel messages, ADC classifies a signed entry locally as context, a question, a handoff or unclear intent. English and Chinese rules provide hints and can miss nuance. Review the original message. The inbox keeps the channel, root thread, message timestamp, author and decision. Select **Correct classification** and record a reason to change a decision. Explicit requests for no action stay in context, including mentions. A text match alone never enables automatic routing. With an enabled route and project automation, a mention must still contain an explicit handoff. Questions and unclear messages stay available for human handling. For complex assignments, [review a plan on the original thread](../workbench.md#plan-an-existing-request).

Open an unmentioned assignment in **Connections → Inbox** and select an executor for review. A question also supports **Prepare a direct reply**. This prepares a single message for the original thread under the original connection. Review the target and posting identity before the separate owner approval. A verified readback closes the pending reply. If the provider outcome is uncertain, reconcile it before preparing another reply.
