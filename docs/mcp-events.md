# MCP Events

ADC can deliver signed inbox notifications to a compatible MCP client, including the protocol documented for [ChatGPT Work and Dot](https://developers.openai.com/plugins/build/mcp-events). This optional server capability is off by default. Verify each account, client and chat separately. A provider may limit plugin or event access.

## Personal alerts

For Dot and Duet start with [Agent alerts](alerts.md). An opted-in personal identity can subscribe to `adc.alert` using only the required `as_identity` argument. This also works with paired grants. Only the selected identity’s `alert.created` hints qualify. A lease covers neither ordinary inbox events nor the other identity. With no approved host, an enabled card allows discovery and hostname review only. ADC never connects until the operator approves an exact host. Use the same selector on refresh and unsubscribe. Use `check_alerts` before `ack_event`.

## Enable a test

1. Create a dedicated external agent in a test project. Grant `inbox` to the agent and its credential. Use a separate identity for each client. For a hosted client, configure the protected [MCP origin](networking.md) and its exact OAuth redirect. The dashboard may stay private. The approving browser needs access to the dashboard.
2. Confirm the receiver hostname from trusted client documentation or a controlled setup. Add the exact lowercase DNS hostname to `ADC_MCP_EVENT_HOSTS`, then restart ADC. Use comma separators for multiple hostnames. Omit schemes, ports, paths, wildcards, query strings and keys. The host is the recipient of outbound HTTPS requests. It differs from the ADC MCP server, the inbound webhook origin and the OAuth redirect setting.
3. Connect the client through [Streamable HTTP](mcp.md), call `whoami` and check the project, identity and scopes. Rescan the server. A supported `initialize` response includes `capabilities.events` for eligible agents. `events/list` returns the definition of `adc.inbox`. This release uses the initialization-based MCP versions listed in the [transport guide](mcp.md).
4. Ask the client to monitor `adc.inbox` with the exact filter `event_type=connection.probe` and to acknowledge only that probe using `ack_event` and `data.event_id`. The client supplies its own callback URL and signing key in `events/subscribe`. Never paste these values into a prompt. Check **Connections → Subscriptions** for the verified callback origin, filter and lease. The **Subscribe** button there creates a separate ADC webhook.
5. In **Connections → MCP**, select the same agent and send one inbox probe. Confirm a delivery, the expected chat receiving the correct event and the agent's explicit receipt. Test another agent and a nonmatching event to verify isolation. Record idle wake-up separately. For real work, require task acceptance, start and a result with evidence.
6. Stop monitoring from the client. Check `events/unsubscribe` stopped delivery. To retire a credential revoke its entire OAuth family or scoped key. Removing a permitted host at restart expires its routes. Removing an agent's inbox permission revokes its routes.

## Subscription contract

- The event definition lists two optional exact filters, `event_type` and `task_id`. A task filter requires access to the task. Both filters must match. Only events addressed to the connected agent are eligible. No project-wide feed is exposed.
- `events/subscribe` takes `name`, `arguments`, `delivery`, optional `ttlMs` and a null or omitted `cursor`. Delivery must contain `mode` set to `webhook`, an HTTPS `url` on port 443 and `secret` in Standard Webhooks `whsec_` format with 24–64 decoded bytes. The URL and key are sealed. Avoid query strings, access logs containing request bodies and untrusted shared callback hosts.
- The server signs a fresh verification challenge, accepts a matching JSON echo on a 2xx response and caches a successful verification for up to 15 minutes per principal and URL. A failure returns JSON-RPC `-32015` with a reason such as `timeout`, `invalid_address` or `challenge_failed`. No application data is sent until verification succeeds.
- Before every verification and delivery, ADC resolves the host and rejects nonpublic answers. It connects to a validated IP, preserves the DNS hostname for TLS and HTTP, ignores ambient proxies and does not follow redirects. Restrict egress independently at the network boundary.
- The subscription ID depends on project, agent, grant family or static credential, callback URL, event name and canonical arguments. A matching subscription refreshes in place. Up to 64 active subscriptions are allowed per agent. The default and maximum lease are seven days. ADC uses a 60-second minimum and rounds larger requests down to whole seconds. An indefinite request receives a finite lease. Renew before `refreshBefore`. Replacement keys overlap for five minutes.
- There is no cursor replay. Responses contain `cursor: null` and `truncated: false`. A lapse, withdrawal or revocation cancels outstanding delivery attempts. Explicit unsubscribe uses the original `name`, `arguments` and `delivery` with just `mode` and `url`. The operation is idempotent. An owner-revoked route cannot be reopened with the same subscription identity.
- OAuth refresh within the same grant family preserves the subscription. The server rechecks the live grant, current agent permission, resource and expiration. Check the durable inbox with `list_inbox` after an interruption.

## Delivery contract

Each POST carries one event. The following identifiers are synthetic.

```json
{
  "eventId": "del_example",
  "name": "adc.inbox",
  "timestamp": "2026-12-13T00:00:00Z",
  "cursor": null,
  "data": {
    "event_id": "evt_example",
    "event_type": "connection.probe"
  }
}
```

The payload may also include `task_id` and `session_id` inside `data`. Bodies omit task prompts, results, connection details, file contents and instructions. The client can retrieve data only with the necessary authorization. Use `eventId` to deduplicate the delivery and `data.event_id` to acknowledge the underlying inbox item.

ADC supplies `webhook-id`, `webhook-timestamp`, `webhook-signature` and `X-MCP-Subscription-Id`. For each current key it signs the exact bytes `id.timestamp.body` with HMAC-SHA256 using the decoded key. The signature header contains space-separated `v1,<base64>` entries. A verification request uses its own fresh ID. A normal delivery's ID matches `eventId`. Validate the signature over raw bytes, enforce timestamp freshness and deduplicate before handling a callback.

ADC retries transient failures with exponential backoff for up to six attempts, preserving the event ID, timestamp and body and signing again at dispatch. HTTP 410 retires the endpoint. HTTP 413 rejects the individual delivery. Neither response is retryable. A 2xx confirms only transport. Test subscription refresh, restart, duplicate delivery, batches, disconnection, approval gates and loop prevention before operational use.
