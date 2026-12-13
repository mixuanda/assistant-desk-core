# Verify an original reply

A successful write records what the provider returned at send time. A later check can detect a changed destination, author or message. This is a separate, owner-initiated read on the original connection. ADC never sends a second reply as part of this check.

## Check a message

1. When creating a test connection, choose the specific write and matching read in the table below. Confirm the account, bot or app and the intended test object. Use only a connection whose access you are authorized to grant.
2. Review and approve the write. Wait for a successful provider receipt. From **Connections → Operations**, open the operation. For a task reply, open the task and choose **Source & writeback → View operation**.
3. Check the original parameters and receipt, including the provider's object ID. Choose **Verify reply**. Only an interactive project owner can run the check. It uses the existing read grant and the IDs stored at dispatch and acknowledgment.
4. Inspect each comparison and the time. Keep the original object available for any manual review. A later **Check again** performs a new read. It leaves the original write status and receipt intact.

![Operation receipt and four successful checks using a synthetic Slack response](images/reply-check.png)

| Platform and saved operation | Required read on the same connection | What ADC requests |
| --- | --- | --- |
| [GitHub](integrations/github.md) `issue.comment` | `issue.read` | The saved comment ID in the pinned repository. The response must identify the original issue or PR number and expected app bot. |
| [Slack](integrations/slack.md) top-level `message.post` | `messages.list` | A channel history window bounded by the saved timestamp. ADC checks the bot's workspace and user first. |
| [Slack](integrations/slack.md) threaded `message.post` | `thread.read` | The saved channel, thread root and exact reply timestamp. The presence of the parent alone cannot confirm a response. |
| [Linear](integrations/linear.md) `issue.create` | `issue.read` | **Verify created issue** checks the app and original grant, issue ID and key, team, parent, creator, title and full description including the criteria. |
| [Linear](integrations/linear.md) `issue.comment` | `issue.read` | The saved comment including the issue, parent comment and author. Any configured team filter applies. |
| [Linear](integrations/linear.md) `session.progress`, `session.response`, `session.error` | `session.read` | The exact activity, session ID, activity type and app author. Any configured team filter applies. |

## Interpret the result

- **Matched** means the message ID, destination, author and exact text all matched at the recorded time. A creation check instead compares the four issue fields grouped above. No human acknowledgment or client wake-up can be inferred.
- **Different** means at least one comparison failed. Providers can normalize links, mentions and line breaks. Inspect the source directly before deciding what changed.
- **Unavailable** means the read could not establish a comparison. Check provider access, rate limits, deletion and account identity. Slack bot tokens may be unable to read certain threads. Do not replace the bot with a human token.
- **Unchecked** means no check was recorded for this receipt. An absent read permission or a disconnected account disables the control. A new connection cannot inspect receipts owned by the old connection through this feature.

The audit event `reply.checked` records the owner, time, action and connection IDs, comparison results and a safe diagnostic when needed. It omits the fetched body. Inspect the latest report on the action or under **Direction checks & evidence** on the connection. A previous match can become stale.

For an **uncertain** or **failed** write, inspect the original object manually and record reconciliation evidence. There may be no trustworthy provider ID. Do not repeat a write on the strength of an unsuccessful read. Interactive review buttons, issue field changes, session creation and operations outside this table use their own evidence.

The [offline tests](../tests/test_reply_checks.py) use synthetic HTTP responses. Complete the [platform acceptance procedure](acceptance.md#optional-platform-checks) with authorized accounts before relying on any live workflow.
