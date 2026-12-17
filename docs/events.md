# Bidirectional communication

The control plane exposes [MCP tools](mcp.md) and [REST](api.md) for forward requests. The reverse path starts at the execution record, writes an ordered event and fans out addressed delivery records in the same transaction. A worker, external client, provider and project owner can all be different actors.

## Choose a reverse path

| Method | Setup | Proof and fallback |
| --- | --- | --- |
| [Personal agent alerts](alerts.md) | Choose the individual owner notes, peer messages and task signals for Dot or Duet. Use `check_alerts` or the filtered `adc.alert` callback. | Match the per-recipient event to its first fetch and explicit receipt. Confirm app notifications separately. |
| Durable inbox | Give an agent `inbox`. Use `list_inbox` or `GET /events?pending=true`. | Acknowledge the intended event ID. A task remains queued until the executor claims it. |
| Live MCP inbox | Enable the agent's `inbox` grant. Use Streamable HTTP and [subscribe to the inbox resource](mcp.md#4-subscribe-to-a-connected-inbox). | Check the connected client receives a resource update. Reread the durable inbox on reconnect. Only an authenticated receipt closes an event. |
| [MCP Events](mcp-events.md) | Grant inbox access and approve the exact callback hostname with `ADC_MCP_EVENT_HOSTS`. | The client discovers `adc.inbox`, supplies its callback and manages the lease. Verify a targeted delivery and an independent receipt. |
| Signed outbound webhook | Approve one exact host on the server, create a subscription in Connections, provision its secret on the destination. | ADC records delivery attempts. The recipient must still authenticate and send an event receipt. |
| Native work platform | Configure [Slack](integrations/slack.md), [Linear](integrations/linear.md) or [GitHub](integrations/github.md). | Inspect a signed incoming event or a returned independent author and original thread reference. |
| Vendor-native wake-up | Confirm the specific client's official app capabilities and account entitlement first. | Require an actual idle-client wake, new execution and receipt. If unavailable, poll with authorization or prompt a human. |

## Subscribe and verify an ADC webhook

1. Use an operator-controlled receiver that accepts HTTPS POST on port 443. Avoid redirects, query credentials and shared hosts. Add its lowercase hostname to `ADC_WEBHOOK_HOSTS`, restart and ensure authorized public DNS and egress. Restrict outbound traffic at the network boundary as well.
2. In **Connections → Subscriptions**, choose an agent with inbox permission, an exact receiver URL and expiry in days. An empty filter selects all events addressed to that agent. For initial validation include `connection.probe`. Capture the secret once into a private secret manager.
3. Verify the HMAC **before parsing JSON**. Require bounded timestamp skew and compare in constant time. Deduplicate by delivery ID and event ID in durable storage. Respond with a 2xx only after durable acceptance. See [the verification example](../examples/verify_event.py).
4. Send a targeted probe from **Agents**. Inspect the delivery ID, latest error or success and receipt in the ledger. A verified 2xx only means the endpoint accepted a request. The recipient acknowledges with `POST /events/{id}/ack`. A separate executor reports acceptance, start and completion.
5. Review expiry in **Subscriptions**. Renew before expiration or POST `{"days":30}` to the renewal endpoint. Expired subscriptions are visible. Previously queued undelivered work is eligible again after renewal. New events during the lapse remain available through the targeted inbox and are not added to that expired delivery route. Rotate signing secrets by creating a replacement, verifying it, deduplicating during overlap and revoking the old subscription.
6. For unsupported wake-up, run [the read-only poll example](../examples/poll_inbox.py) manually or from an authorized existing scheduler. Use a separate, least-privilege key for each recipient and a reasonable interval such as 60 seconds. This example only reports pending IDs. Explicitly acknowledge after processing. Never grant dispatch solely for polling.

## Route and inspect incoming work

After testing an inbound connection, use **Connections → Inspect & test → Configure automatic route**. Choose an enabled execution agent in the same account boundary. To request a reply on the original object, grant the appropriate operation first. Slack uses `message.post`, Linear Agent Sessions use `session.response` and GitHub uses `issue.comment`. Each resulting reply still needs its own owner decision. Enable project automation only after confirming the route and permissions.

Use **Inbox** to inspect the original reference, route a single pending request or mark an informational event reviewed. Returning a reviewed event to the inbox does not schedule it. Setting the route back to the inbox and clearing automatic replies affects only future events. Check previously routed tasks and pending actions separately before disabling a connector.

Use **Direction checks & evidence** to distinguish the last signed incoming event, successful operation and writeback state. On the agent, **Evidence & diagnostics** separates delivery, the targeted receipt, actual run and multi-turn evidence. Authorized owners can add account-specific observations, including unsupported or unavailable features. These audit records never cause automatic execution or change the observed lifecycle.

## Envelope and retries

Each POST includes `X-ADC-Delivery`, `X-ADC-Timestamp` and `X-ADC-Signature`. The signature is `v1=` plus lowercase hex HMAC-SHA256 of ASCII timestamp, one literal dot and the exact raw body. The envelope contains `version: 1`, `subscription_id` and an `event` with `id`, monotonic `seq`, `project_id`, `type`, `source`, `recipients`, Unix `at`, task and session IDs when applicable, and redacted `data`. Evidence references accompany terminal events. Non-task audit events can have null task or session IDs.

Network errors and non-2xx replies retry with exponential delays, except HTTP 410 and 413. After six attempts delivery enters the dead queue. The operator can retry after correcting the destination. Receivers must expect duplicates after crashes and late responses. A write to a work platform is different from an event delivery. An uncertain upstream write is quarantined for inspection rather than automatically reposted.

## Send a custom inbound webhook

Use the [callback hostname](networking.md) shown in Connections when `ADC_EVENTS_ORIGIN` is set. Create a **Signed inbound webhook** connection with a unique secret of at least 32 characters. Test its configuration and copy its callback. Sign a version 1 envelope with the same timestamp convention. Include `event.id`, `event.type`, `event.source` and a short `event.summary`. Only `task.requested` opts into a configured automatic route, and only with project automation enabled. The task still requires review. Incoming events are deduplicated by connection and external event ID. To disable the path, revoke the connection and remove the sender's secret. Do not point an outgoing subscription at an automatic inbound route on the same installation.

To test this route with [the sample sender](../examples/send_probe.py), use the connection ID from its callback URL. Put the same signing secret in a private file with mode 0600. The example expects one line without leading or trailing spaces. From a source checkout with uv installed, run the following twice with the same ID.

```sh
export ADC_ORIGIN=http://127.0.0.1:8787
export ADC_CONNECTION=con_REPLACE
export ADC_SIGNING_SECRET_FILE=/private/adc-webhook.key
uv run --locked python examples/send_probe.py demo-001
```

The first request returns `duplicate: false` and the retry returns `duplicate: true` with the same entry ID. Inspect **Connections → Inbox**, confirm one `connection.probe` event and mark it reviewed. This probe never dispatches a task. For a protected remote hostname, set the machine credentials described in [Cloudflare Access](cloudflare.md) on the sender if required. Use a fresh event ID for the next check.

For routine work, use these APIs and the UI. Keep SSH or a desktop command tool for installation, emergency maintenance and control-plane repair. Measure the share of routine requests needing those tools against your own baseline before setting a reduction target.
