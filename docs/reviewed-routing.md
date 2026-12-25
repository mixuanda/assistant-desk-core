# Reviewed native routing for Linear

Use the optional route on a verified organization Linear app in a standard project. The project owner must first confirm that the previous receiver has handed over the same source, including outstanding sessions and pending writes. Use new sessions only. Keep the old receiver for work it already owns. Do not use this feature to recover or redeliver old requests.

## Before enabling

- Pin the verified app identity and team. Select `session.read` and `session.progress` alone for a receipt-only connection. To request a separate, approved final reply also select `session.response` and choose writeback. A fixed first receipt and a result reply are different permissions.
- Verify the original organization clients, host and team independently. The task requester remains the connection. The selected coordinator is the lead for this review, not proof of acceptance by a human or an original client. Organization contact probes do not grant work authority.
- Enable one external organization executor and a different organization coordinator with read and approval rights. Verify at least two reviewer services independent of each other and the executor. Require an unexpired, used credential per role. Service eligibility does not measure client availability. Do not put secrets or case details in project-visible criteria.
- Under Connections, inspect the app and choose **为原生会话设置交付复核**. Choose the executor, review lead and common criteria. A reviewed route replaces ordinary automatic routing on this connection. Saving the route does not enable project automation or issue permissions. Recheck the owner login, delivery plan and pending effects separately.
- With project automation off, routing requires an explicit matching owner action. With automation on, only new signed native events matching the app and team can enter this route. Requests missing a qualified review team stay pending. A follow-up requires the same previously routed native session, issue, sender and reviewed route. Old or mismatched requests need reconciliation. Never transfer acceptance from a similarly named task.
- A project requiring individual approvals for all actions still denies automatic receipts. Use its normal approval screen. For a project independently authorized for bounded [initial receipts](initial-receipts.md), the original consent, author, timing and operation limits still apply. A route change invalidates unspent receipt permissions. A task always requires a separate interactive owner decision to start.

## Delivery and withdrawal

The executor must supply evidence and an artifact. Two services review the same revision, then the designated lead signs that revision. Check any requested result action separately, including its recipient, approval, delivery and readback. A passed review does not prove transmission. Verify the original client and recipient independently.

The routing PUT accepts `reviewed_route` with `agent_id`, `lead_id` and `criteria` plus `writeback`. It does not accept a second executor. To close, send only `{"close_reviewed_route":true}` or use **关闭复核派单，改为仅收件**. This leaves the connection in inbox mode. It does not cancel existing work or retract external effects. Ordinary forms cannot silently remove the reviewed policy.

## Compatibility

The stored reviewed configuration deliberately omits the old `route_agent` key. Earlier builds will not auto-route a new event using this configuration. They do not enforce the new manual routing checks. Keep all previous versions isolated. Before any downgrade stop ingress, manual decisions, workers and effects, reconcile the outstanding ledger and verify the last owner. Do not resume or reconfigure this connection with an older build.
