# Cloudflare Tunnel and Access

ADC can run entirely on loopback or a private network. Use this guide when a remote client needs approved HTTPS access. For personal infrastructure, the [hybrid layout](networking.md#tailscale--cloudflare) keeps the dashboard, owner consent, REST and worker traffic private. A tunnel connects out from the ADC machine. No public inbound ADC port is needed.

For [personal ChatGPT, Dot, Cowork and Duet connections](personal-mcp.md), use the [single-host rules](../deploy/cloudflared-personal.example.yml) with a dedicated HTTPS MCP origin. Keep webhook and worker routes private. The public profile accepts OAuth grants and the loopback MCP route keeps scoped static keys local.

## Plan one hostname per policy

All names below are examples. Verify ownership, existing records, the intended audience, billing and the administrator's approved change scope before creating anything. Keep a tested SSH recovery path. Configure the access policy before publishing a route.

| Host | Edge controls | ADC controls |
| --- | --- | --- |
| `desk.example.org` if using a public dashboard | Self-hosted Access application covering the host, approved group and MFA | Signed Access assertion for the dashboard audience, ADC login, membership and owner decisions |
| `mcp.example.org` | For a controlled bridge, Service Auth with its own service token. For a hosted client that cannot set Access headers, use a dedicated, rate-limited MCP endpoint with ADC OAuth if policy permits. | MCP bearer on every request. Optional Access audience for the controlled bridge. Discovery and authorization follow the MCP hostname. |
| `events.example.org` | Preserve POST bodies and provider signature headers. Allow only the required webhook routes and optional protocol marker. Avoid interactive challenges. | Signature, account binding, replay controls and deduplication. No dashboard or management routes. |
| `node.example.org` if exposing remote worker access | Service Auth with a dedicated machine policy | Separate worker audience, one-use enrollment code, scoped worker credential and lease |

The dashboard **never needs a public route for a hybrid installation**. Leave the dashboard and workers on loopback or tailnet HTTPS. Publish only approved machine hosts. A single shared hostname inherits the dashboard Access audience for MCP and worker routes. A webhook sender generally cannot satisfy an interactive sign-in. Avoid blanket Bypass rules or a publicly exposed catch-all upstream.

## Configure the application

1. Initialize the private server. Confirm the account, zone, free hostnames, existing DNS records and applications, identity provider, outbound connectivity including port 7844, and a [supported cloudflared version](https://developers.cloudflare.com/tunnel/downloads/). For token files use 2025.4.0 or later.
2. For a public dashboard, create a self-hosted application in Zero Trust Access covering the entire dashboard hostname. Add an Allow policy for the operator group with MFA. Record the application audience (AUD) and the **team slug** from `https://TEAM.cloudflareaccess.com`. For a machine client that can provide service-token headers, create a separate Service Auth application and token with a defined expiry.
3. For a hybrid deployment use [the private dashboard environment](networking.md#tailscale--cloudflare). For an Access-protected dashboard and a same-machine worker, use the following values after replacing both placeholders.

```dotenv
ADC_NETWORK_MODE=cloudflare
ADC_ORIGIN=https://desk.example.org
ADC_MCP_ORIGIN=https://mcp.example.org
ADC_EVENTS_ORIGIN=https://events.example.org
ADC_WORKER_ORIGIN=http://127.0.0.1:8787
ADC_CF_ACCESS_TEAM=replace-with-team-slug
ADC_CF_ACCESS_AUD=replace-with-dashboard-audience
```

4. If a separate MCP or worker hostname is protected by Access, set `ADC_CF_MCP_AUD` or `ADC_CF_WORKER_AUD` to its own application audience. Set `ADC_CF_ACCESS_TEAM` whenever any audience is enabled. ADC verifies the `Cf-Access-Jwt-Assertion` signature against the configured team's public keys, issuer, audience and lifetime. This check does not grant an ADC identity. Signed webhooks have their own validation. `GET /healthz` is available to a local health checker with the right Host. Protect it with the same edge policy as the dashboard.
5. Restart ADC and check the origin locally. For the public dashboard example, `curl -fsS -H 'Host: desk.example.org' http://127.0.0.1:8787/healthz` should return status `ok`. Without an Access assertion the same Host at `/api/v1/setup` should return 403. Keep ADC bound to loopback.

## Publish the tunnel

1. In Cloudflare create a named tunnel with a cloudflared connector. Deliver the tunnel token directly to a private file such as `/etc/adc/tunnel.token` with mode 0600. Keep this token out of command arguments and shell history.
2. Run `cloudflared tunnel run --token-file /etc/adc/tunnel.token` or use [the systemd unit](../deploy/cloudflared-adc.service) on a system with `LoadCredential` support. Verify the executable path. For a locally managed tunnel use [the hybrid example](../deploy/cloudflared.example.yml) with its own credentials file and validate ingress rules with `cloudflared tunnel ingress validate`.
3. When the connector is healthy, create a published application route for each approved hostname to `http://127.0.0.1:8787`. Use a private service address if the connector runs in a separate container. Preserve the incoming Host exactly. Never map multiple public routes to the dashboard Host. Check the DNS record and certificate for each route.
4. Disable caching and response buffering. Preserve the raw signed body and the MCP headers `Authorization`, `Accept`, `Mcp-Session-Id` and `MCP-Protocol-Version`. Keep secrets, cookies, callback queries, request bodies and token exchanges out of logs. Rate-limit by path. Keep GET, POST and DELETE available on `/mcp` for [streaming clients](mcp.md).

## Choose a client identity

- **Controlled worker or bridge.** Inject `CF_ACCESS_CLIENT_ID` and `CF_ACCESS_CLIENT_SECRET` into the worker, pairing command or `adc mcp` process only. ADC sends both Access headers separately from its own bearer. Preserve `Authorization` for ADC. Each machine should have its own credentials and rotation plan.
- **Generic remote OAuth client.** Use [ADC's public-client OAuth](mcp.md#2c-remote-oauth-with-pkce) and set `ADC_MCP_REDIRECTS` to the exact client callback. The machine needs the discovery documents, registration, token and MCP endpoints without an HTML challenge. The authorization entry redirects the browser to the private dashboard for owner consent. Do not enable Cloudflare Managed OAuth on top of ADC OAuth. It can replace the resource server's HTTP 401 challenge. This release does not exchange a Cloudflare OAuth credential for an ADC agent grant.
- **Office integration.** The provider browser callback is `ADC_ORIGIN/oauth/callback`. Signed server-to-server callbacks use `ADC_EVENTS_ORIGIN/hooks/{connection_id}`. Configure these independently. Keep outbound event destinations in `ADC_WEBHOOK_HOSTS`.

## Verify, rotate and roll back

Check **Settings → Network** from an operator session. From another device, verify a dashboard challenge, an authorized login and an owner-only action. For a machine client, require an actual `initialize` and `whoami`, or a paired node heartbeat. Check unsigned webhook refusal, then deliver a signed [probe](events.md). Confirm an unrelated host cannot serve the dashboard. A 502 usually points to a connector or upstream problem. An unexpected HTML login page on a machine endpoint usually means an Access policy intercepted the client. Check time synchronization, exact audience, DNS, policy precedence and the intended Host. Keep TLS verification enabled.

For rotation, provision the replacement in the target secret store, restart the affected client and verify it before retiring the old grant. For rollback, disable only the routes and DNS records introduced for this deployment, revoke their machine credentials, stop the dedicated connector and restore the prior ADC origins and callbacks. Confirm private sign-in and worker heartbeats. Retain existing unrelated tunnels and policies.

[Create a remote tunnel](https://developers.cloudflare.com/cloudflare-one/networks/connectors/cloudflare-tunnel/get-started/create-remote-tunnel/) · [Access JWT validation](https://developers.cloudflare.com/cloudflare-one/access-controls/applications/http-apps/authorization-cookie/validating-json/) · [Service tokens](https://developers.cloudflare.com/cloudflare-one/access-controls/service-credentials/service-tokens/) · [Managed OAuth](https://developers.cloudflare.com/cloudflare-one/access-controls/applications/http-apps/managed-oauth/)
