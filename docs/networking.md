# Choosing a network layout

Start with a private installation. Select a route for each client that needs to reach ADC. A local worker can run Codex, Claude Code, Antigravity or Gemini CLI over its own outbound connection without a public ADC address. A cloud client usually cannot reach an address on your laptop or private network.

| Layout | Dashboard, REST and browser consent | Paired workers | MCP and signed callbacks | Useful for |
| --- | --- | --- | --- | --- |
| Local | Loopback | Same machine | Local only | One workstation, offline tests |
| Tailscale | SSH forward or tailnet HTTPS | Local or on the tailnet | Private clients | A VPS with private administration |
| Tailscale + Cloudflare | Private | Private | Dedicated HTTPS routes | A private control plane with remote MCP clients or webhook senders |
| Cloudflare Tunnel | Access-protected HTTPS | Local or a separate service-authenticated route | Dedicated HTTPS routes | Operators without a shared VPN |
| Custom reverse proxy | Operator-managed HTTPS | Local or authenticated HTTPS | Shared or separate HTTPS | An existing reverse proxy |

The installation administrator can open **Settings → Network**, inspect active endpoints, choose a layout and generate environment variables. Planning only validates the proposed strings. It never connects to a draft address, modifies DNS, installs a tunnel or rewrites a service file.

![Network routes, live checks and a proposed hybrid deployment](images/network.png)

For [Gemini Team](gemini.md) publish a separate HTTPS hostname to the dedicated gateway on `127.0.0.1:8794`. Its private backend uses `127.0.0.1:8787`. Keep both listeners bound to loopback and keep the dashboard origin out of public ingress rules.

## Apply and verify

1. Record your current configuration and keep a working SSH session. Initialize ADC privately. Decide which devices and clients may connect. Protect every configured hostname at the network edge.
2. Choose a recipe below. Use origins with a scheme, hostname and optional port. Leave out paths, query strings, fragments, credentials and trailing slashes. Use HTTPS except on loopback. Blank route variables inherit `ADC_ORIGIN`. Clear old overrides when switching layouts.
3. Set the values in the native service environment or Compose `.env`. Run `adc network` with the proposed environment to validate it without opening the database. Restart one server. With Compose, run `docker compose up -d --no-build` to pick up environment changes.
4. Inspect **Run checks** or execute `adc network --check` in the server environment. For Compose use `docker compose exec adc adc network --check`. These checks contact configured origins from the server, without credentials or redirect following. A nonzero exit means a route failed or was challenged. An Access challenge may be expected. A green check does not establish provider consent, agent activity or event receipt.
5. Check from each intended device. Sign in, call MCP `whoami`, pair a worker and wait for a heartbeat, or send a signed [test event](events.md) as appropriate. Check that the dashboard and management APIs are unavailable on dedicated machine hostnames. Revisit OAuth redirects, MCP client configuration, paired node origins and provider callback registrations after any change.

ADC routes by the actual HTTP Host, with an exact browser Origin check. Forward the original authority, including any non-default port. Restrict the upstream listener to loopback or a private network shared only with the ingress proxy. Set an explicit hostname allowlist on that proxy. Forwarding headers and network mode labels do not establish identity. ADC does not provision VPNs, certificates or edge policies.

## Local

```dotenv
ADC_NETWORK_MODE=local
ADC_ORIGIN=http://127.0.0.1:8787
```

Open [the dashboard](http://127.0.0.1:8787) using the exact address. A browser on another computer has its own loopback interface. Use a tunnel to reach a remote installation. Avoid mixing `localhost` and `127.0.0.1` in the same setup.

## Tailscale

For one administrator, keep the server on loopback. Allow only the intended operator to reach SSH over the tailnet. Use the same local port on the client and host.

```dotenv
ADC_NETWORK_MODE=tailscale
ADC_ORIGIN=http://127.0.0.1:8787
```

```sh
ssh -o ExitOnForwardFailure=yes -N -L 127.0.0.1:8787:127.0.0.1:8787 operator@your-tailnet-host
```

Check the SSH host key. Keep this connection open and visit [the dashboard](http://127.0.0.1:8787) on that device. Closing the connection stops the forward. A worker on the server can continue to run.

For multiple devices, a tailnet with MagicDNS and HTTPS certificates can use [Tailscale Serve](https://tailscale.com/kb/1312/serve). Check `tailscale serve status` before allocating a route. With an available HTTPS listener and explicit approval to publish inside that tailnet, run `tailscale serve --bg http://127.0.0.1:8787`. Set `ADC_ORIGIN` to the exact HTTPS origin Serve reports and restart ADC. Restrict clients using tailnet grants. Verify Host preservation and sign-in from another authorized device. Keep Funnel disabled. To roll back, remove only the Serve handler added for ADC and restore the previous origin.

## Tailscale + Cloudflare

```dotenv
ADC_NETWORK_MODE=hybrid
ADC_ORIGIN=http://127.0.0.1:8787
ADC_WORKER_ORIGIN=
ADC_MCP_ORIGIN=https://mcp.example.org
ADC_EVENTS_ORIGIN=https://events.example.org
```

For [personal MCP](personal-mcp.md) set `ADC_EVENTS_ORIGIN=` to keep incoming events on the private dashboard. Publish just the dedicated MCP hostname. The example above includes an optional separate events host.

Use the SSH forward above or replace the dashboard origin with its tailnet HTTPS name. Only the two public hostnames are candidates for the [tunnel](cloudflare.md). Leave unused DNS routes unpublished. The person approving MCP access must be able to reach the dashboard from their browser. A vendor's browser callback for an office connection uses the dashboard origin. Its provider may impose additional restrictions on private or loopback callbacks.

| Host | Allowed surface in this example |
| --- | --- |
| Private dashboard | UI, management API, external REST agents, worker protocol, office OAuth callback and owner consent |
| `mcp.example.org` | MCP, protected resource metadata, optional OAuth discovery, registration, authorization entry point and token exchange |
| `events.example.org` | Signed `POST /hooks/{connection_id}` and the public protocol marker `GET /.well-known/adc-events` |

A separated worker origin accepts only enrollment, heartbeats, claims, run events and `GET /.well-known/adc-worker`. Worker credentials stay on that origin. External REST agents still use the dashboard origin. Avoid granting dashboard access to a machine that only needs MCP.

## Cloudflare Tunnel

Use [the Access guide](cloudflare.md). The dashboard requires HTTPS and a configured Cloudflare Access team and application audience in this mode. Use a loopback worker origin for workers on the server, or a dedicated HTTPS hostname with Service Auth and `ADC_CF_WORKER_AUD` for remote machines. Supply ADC credentials independently.

## Custom reverse proxy

```dotenv
ADC_NETWORK_MODE=reverse-proxy
ADC_ORIGIN=https://desk.example.org
```

Start from the [Caddy example](../deploy/Caddyfile). Keep TLS verification enabled. Preserve raw webhook bytes, bearer headers and streaming responses. Disable caching and access logging of secret-bearing bodies, callback query strings and headers. For a split setup, assign additional origins as above, serve each configured hostname with its own matching proxy rule and restrict access by role.

## Rollback

Disable the new ingress routes, restore the previous environment and callbacks, and restart the single server. Recheck the exact Host, dashboard sign-in, worker leases and each active client. Revoke abandoned credentials and provider grants. MCP OAuth grants are bound to the exact resource URL. Changing that URL requires new consent. A route change alone does not revoke a static bearer credential.
