# Initial receipts and acknowledgement

An intake receipt confirms that a request arrived. It does not accept work, approve a run or certify delivery. New installations do not automatically send receipts.

## Linear

Use an organization app for the intended team on a standard project. Verify its identity, intended route and writeback rules. A pilot sandbox continues to reject external writes. Questions can prepare editable local drafts. A question never authorizes a reply.

To use just one class of receipts, keep result writeback **off**. Pin the organization app identity, team and route. Enable automation only on the dedicated standard project. Select exactly one pair of ADC operations.

| Source | ADC operations |
| --- | --- |
| New issue | `issue.read` and `issue.comment` |
| Native session | `session.read` and `session.progress` |

This mode still requires a separate explicit permission. Single use is the default. It prepares no automatic reply drafts or manual fallback for an unmatched event. Routing and start approval are independent of the receipt. Enabling result writeback still requires `session.response`. These are ADC operations, not OAuth scope strings. Review provider tokens, upstream grants and inbound subscriptions separately. Do not connect two receivers to the same event stream.

An interactive project owner can allow one fixed receipt for the next matching event. Check the team, app and originating user before consent. A native session also requires its issue ID. The permitted interval is 30 to 900 seconds starting on the next whole second. Event and creation times must both fall within the interval. Initial receipt templates use Simplified Chinese and do not copy the instruction into the message. Other replies need their own review.

The native activity needs a session less than ten seconds old. A new issue receipt needs an issue less than sixty seconds old. ADC checks this again before submitting the write. A separate background check can process an eligible receipt when an unrelated integration is slow. A second action on the same connection has to wait. A session may age out before ADC can write. Measure actual platform visibility separately.

Logout, withdrawal, policy changes and credential changes may invalidate an unspent permission. A consumed permission does not refill. Check any uncertain outcome against the exact thread, author, content and activity ID. Do not retry on missing evidence. A local cancellation cannot retract an upstream request.

### Bounded receipt windows

Only use a window after the older receiver has relinquished the same source. Verify the platform app and signing secret, project, actual task route and author. Repeated creation or prompt deliveries with the same session and event ID in the same project, boundary and verified app do not create another task. Keep the original receiver for further prompts and stops. This check does not transfer ownership between apps or installations. A second deployment can publish independently. Never rely on local deduplication to coordinate two active receivers.

Under the connection's receipt controls choose the source. Leave the checkbox off for one receipt. An interactive owner can instead check the window option on a **dedicated receipt-only** connection, specify a cap of 2 to 20 and a duration of 30 to 28,800 seconds, then confirm the displayed text. The PUT route ending in `/receipt-permission` accepts `max_receipts` only with `confirmation` set to `仅在本时段限量发送固定收件回执`. The app, team and creator remain mandatory. For native sessions every session must be new and refer to the same pinned issue. New issue receipts must not be pinned to an existing issue. A window cannot enable result writeback or change the approval for starting work.

Each distinct eligible source consumes a slot when reserved under the write lock. The limit is never refilled. Delivery still expires at the original 10 or 60 second deadline. A delayed action, changed route, changed login or failed write can stop the remaining batch. Check the permission for the number reserved, pending, in progress, successful or uncertain. Success here means the provider returned a valid result. Verify the remote thread and intended recipient separately. Signed payloads arriving outside the window are not replayed when another window opens.

Use DELETE on the same endpoint to close the window. Pending slots are cancelled together. A request already on the wire cannot be revoked. Uncertain or manually confirmed effects stay attached for review. Do not establish another window while a previous one or an ambiguous write remains. A window ends no later than the initiating session and never renews automatically. A restored instance must remain isolated. Verify the original task, provider results and ledger, close old permissions and keep external processing stopped until ownership is proven.

## Slack

An optional `receipt.reaction` operation can acknowledge an ordinary context message. It requires a verified organization bot, its designated recipient, the channel and originating message, a dedicated tool grant and `reactions:read` and `reactions:write` in addition to message access. The designated recipient must acknowledge their own incoming event first. The action uses a fixed reaction, separate approval and source verification. A reaction is not proof of file download, acceptance of work or review. File messages do not qualify.

## Recovery

Earlier releases may not recognize pending receipts, draft states or reservations even when the database version is unchanged. Keep writers stopped and reconcile external outcomes before any rollback. Restore to an isolated location, keep both sides fenced and verify ownership before resuming. Do not replace the running database with a backup.
