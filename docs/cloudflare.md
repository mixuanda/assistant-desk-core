# Optional Cloudflare Tunnel and Access

ADC works without Cloudflare. Local stdio, an outbound-only worker and a private REST client can all operate without a public hostname. This guide covers the case where a trusted network cannot reach the control plane directly. The examples use `desk.example.org`. Replace that name everywhere, including the OAuth callbacks.

## Plan the routes first

Use one canonical public origin. Keep the server bound to loopback on the origin host. Set up a **self-hosted Access application for the entire hostname before publishing it**. Give only the administrator group an Allow policy using your configured identity provider. Keep ADC login enabled. An Access identity does not grant an ADC role.

The table lists **optional** narrower rules. Start with none. More specific Access applications take precedence over less specific ones. Configure only paths required by the client you selected.

| Path | Client | Edge policy | ADC verification |
| --- | --- | --- | --- |
| Entire host, including `/`, `/assets/*` and dashboard management APIs | Administrator browser | Allow the administrator group, require IdP MFA | Local login, project membership and owner decisions |
| `/oauth/authorize` and `/oauth/callback` | Account owner's browser | Same interactive policy | Consent, browser-bound provider state and exact callbacks |
| `/mcp` | Controlled bridge or compatible streaming client | Service Auth with a dedicated service token | Project or MCP bearer credential |
| `/api/v1/enroll`, `/api/v1/projects/<project-id>/heartbeat`, `.../claim` and `.../runs/*` | A remote node | Service Auth for the node, preserve an appropriate Allow policy for browser calls to overlapping paths | One-time enrollment, scoped worker token and lease |
| `/hooks/<connection-id>` | A vendor webhook unable to send Access headers | Only if needed, a narrowly scoped policy exception on this exact path, POST only at the edge | Provider HMAC, account checks, timestamp where supported and duplicate detection |
| `/.well-known/oauth-protected-resource/mcp`, `/.well-known/oauth-protected-resource`, `/.well-known/oauth-authorization-server`, `/oauth/register` and `/oauth/token` | Remote OAuth client | Machine-readable discovery and token endpoints only if using remote OAuth | Exact client redirects, S256, audience, short codes and rotating refresh grants |

A remote AI client that cannot add Cloudflare headers will hit an HTML login challenge on a Service Auth-only route. Prefer a managed bridge or a vendor-supported private tunnel. If policy permits public MCP over HTTPS, isolate only `/mcp` and the machine OAuth endpoints above with specific Access rules, method and rate limits. ADC still rejects missing bearer tokens. Keep the browser consent and control-plane routes protected. Never apply Bypass to the entire host, `/api/*` or `/oauth/*`. Bypass disables Access controls and Access logs for the matched path. If an exception is unacceptable, leave the integration disabled and use a private polling client.

## 1. Prerequisites

- An active Cloudflare zone, a free hostname, a Zero Trust account and a configured IdP. Verify the account, zone, existing DNS records and Access applications. Keep a separate local recovery path. Do not overwrite an existing application or DNS record.
- A user allowed to manage the selected tunnel and route, DNS for this zone and the corresponding Access applications and policies. Split the work between operators if roles are separate. No account-wide API key belongs in ADC.
- A running, initialized ADC host, outbound connectivity for `cloudflared` including port 7844, and [cloudflared](https://developers.cloudflare.com/tunnel/downloads/) version 2025.4.0 or later for token files.
- Choose a single owner for each deployment change. Save the previous ADC origin and the identifiers of new resources in a private change record. Keep secrets in a local secret manager.

## 2. Configure Access and the origin

1. In Cloudflare, open **Zero Trust → Access controls → Applications → Create new application → Self-hosted and private**. Choose **Add public hostname**, select the active domain and the `desk` subdomain. Protect the whole hostname.
2. Add the operator Allow policy. For a machine route use a dedicated service token under **Zero Trust → Access controls → Service credentials → Service Tokens**. Select **Service Auth** and include only that token. Set an expiration and rotation owner. Use a separate app per specific route when the policy differs.
3. Set `ADC_ORIGIN=https://desk.example.org` in Compose `.env` or the server's service environment and restart. Do not add a trailing path or port unless present in the public URL. ADC requires a matching Host and browser Origin. The proxy connects to local HTTP.
4. From the same host, check the upstream before publishing.

```sh
curl -fsS -H 'Host: desk.example.org' http://127.0.0.1:8787/healthz
```

## 3. Create and run the tunnel

1. Open **Networking → Tunnels → Create a tunnel**, choose the cloudflared connector if prompted, name it for this environment and select **Create Tunnel**.
2. Install the official connector on the host running ADC. Save only this tunnel's connector token to `/etc/adc/tunnel.token` using a secret manager. Keep it readable only by the service account or root, mode 0600. Avoid command-line token arguments and shell history.
3. For a foreground check, use `cloudflared tunnel run --token-file /etc/adc/tunnel.token` with the appropriate account. For systemd, use [the dedicated unit](../deploy/cloudflared-adc.service) instead. Confirm `command -v cloudflared` matches the unit. It uses systemd `LoadCredential`, which requires a compatible systemd version. Install the unit, run `systemctl daemon-reload` and `systemctl enable --now cloudflared-adc`. Run only one of these methods for the initial check.
4. Wait for a connected tunnel. Under **Routes → Add route → Published application**, enter `desk.example.org` and set the service URL to `http://127.0.0.1:8787`. Keep the incoming host header. If a Host override is required, set it to `desk.example.org`. Check the new DNS route and certificate. A connector in a separate container needs a shared private network and `http://adc:8787` as its service URL.
5. Disable edge caching for the application. Never log Authorization, cookies, OAuth codes, callback bodies, tunnel tokens or Access secrets. Keep signed request bodies unchanged.

## 4. Configure clients and verify

- For a controlled worker or `adc mcp` bridge, inject `CF_ACCESS_CLIENT_ID` and `CF_ACCESS_CLIENT_SECRET` into that process using your service manager. ADC adds `CF-Access-Client-Id` and `CF-Access-Client-Secret` to its HTTP requests. The ADC bearer remains separate in `Authorization`. Do not configure Access single-header mode on that header.
- For [MCP resource subscriptions](mcp.md#4-subscribe-to-a-connected-inbox), allow authenticated POST, GET and DELETE on `/mcp`. Preserve `Mcp-Session-Id` in both directions, `MCP-Protocol-Version` and `Accept`. Disable response buffering and caching for the event stream. A bridge that polls over stdio needs only POST. Check that edge policies allow the client to reconnect.
- For [MCP OAuth](mcp.md), set `ADC_MCP_REDIRECTS` to the exact callback supplied by the client. Restart ADC. For an office provider, register `https://desk.example.org/oauth/callback` instead. These callbacks serve different clients.
- From an unauthenticated browser verify the dashboard is challenged. From an approved browser verify the dashboard and Auth callback return to the correct project. Confirm that an unauthenticated machine request to MCP gets a challenge or ADC HTTP 401, never an authorized tool listing.
- From an approved machine verify an actual `initialize` and `whoami`. For a worker, pair once and wait for a real heartbeat. For a vendor callback, send a provider test and require a valid signature. Verify an invalid signature fails. Use a disposable task to test the return path.
- If the tunnel is healthy but requests fail, inspect the service URL, Host, exact path precedence, IdP policy, token expiration and clock skew. An HTML redirect on a machine endpoint usually means Access challenged the client. A 502 commonly indicates an unreachable origin. Do not disable TLS verification to diagnose it.

## Rollback and rotation

Remove the new published route and its dedicated DNS record, stop the connector and revoke or rotate its tunnel token. Remove only the service tokens, application exceptions and app policies introduced for this deployment. Revoke corresponding ADC credentials and upstream OAuth grants. Restore the previous `ADC_ORIGIN` and callbacks, restart, sign in again and verify the private health check. For rotation, update the secret manager and restart the appropriate client before retiring the old grant.

## Upstream references

[Create a remote tunnel](https://developers.cloudflare.com/cloudflare-one/networks/connectors/cloudflare-tunnel/get-started/create-remote-tunnel/) · [Tunnel flags](https://developers.cloudflare.com/tunnel/reference/run-parameters/) · [Application paths](https://developers.cloudflare.com/cloudflare-one/access-controls/policies/app-paths/) · [Access policies](https://developers.cloudflare.com/cloudflare-one/access-controls/policies/) · [Service tokens](https://developers.cloudflare.com/cloudflare-one/access-controls/service-credentials/service-tokens/)

The path design is an installation recipe. No public route, live tenant or identity provider is bundled or assumed.
