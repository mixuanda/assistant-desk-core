# Initial receipts and acknowledgement

An intake receipt confirms that a request arrived. It does not accept work, approve a run or certify delivery. New installations do not automatically send receipts.

## Linear

Use an organization app for the intended team on a standard project. Verify its identity, intended route and writeback rules. A pilot sandbox continues to reject external writes. Questions can prepare editable local drafts. A question never authorizes a reply.

To use just one class of receipts, keep result writeback **off**. Pin the organization app identity, team and route. Enable automation only on the dedicated standard project. Select exactly one pair of ADC operations.

| Source | ADC operations |
| --- | --- |
| New issue | `issue.read` and `issue.comment` |
| Native session | `session.read` and `session.progress` |

This mode still requires a separate explicit one-time permission. It prepares no automatic reply drafts or manual fallback for an unmatched event. Routing and start approval are independent of the receipt. Enabling result writeback still requires `session.response`. These are ADC operations, not OAuth scope strings. Review provider tokens, upstream grants and inbound subscriptions separately. Do not connect two receivers to the same event stream.

An interactive project owner can allow one fixed receipt for the next matching event. Check the team, app and originating user before consent. A native session also requires its issue ID. The permitted interval is 30 to 900 seconds starting on the next whole second. Event and creation times must both fall within the interval. Initial receipt templates use Simplified Chinese and do not copy the instruction into the message. Other replies need their own review.

The native activity needs a session less than ten seconds old. A new issue receipt needs an issue less than sixty seconds old. ADC checks this again before submitting the write. A separate background check can process an eligible receipt when an unrelated integration is slow. A second action on the same connection has to wait. A session may age out before ADC can write. Measure actual platform visibility separately.

Logout, withdrawal, policy changes and credential changes may invalidate an unspent permission. A consumed permission does not refill. Check any uncertain outcome against the exact thread, author, content and activity ID. Do not retry on missing evidence. A local cancellation cannot retract an upstream request.

## Slack

An optional `receipt.reaction` operation can acknowledge an ordinary context message. It requires a verified organization bot, its designated recipient, the channel and originating message, a dedicated tool grant and `reactions:read` and `reactions:write` in addition to message access. The designated recipient must acknowledge their own incoming event first. The action uses a fixed reaction, separate approval and source verification. A reaction is not proof of file download, acceptance of work or review. File messages do not qualify.

## Recovery

Earlier releases may not recognize pending receipts, draft states or reservations even when the database version is unchanged. Keep writers stopped and reconcile external outcomes before any rollback. Restore to an isolated location, keep both sides fenced and verify ownership before resuming. Do not replace the running database with a backup.
