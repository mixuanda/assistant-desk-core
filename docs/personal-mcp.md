# Connect ChatGPT, Dot, Claude Cowork and Duet

Run one ADC server, give each client its own identity, and keep approvals on a private dashboard. All four identities can use one HTTPS URL. An owner can issue a dedicated grant for one identity or explicitly authorize a pair when the vendor shares a connector. A connector initiates work from a conversation. It cannot start a conversation in another app or promise delivery to a closed client.

| Role | Example identities | Access path |
| --- | --- | --- |
| OpenAI coordinators | ChatGPT chat, Dot | Personal OAuth via the ChatGPT callback |
| Anthropic coordinators | Claude Cowork, Duet | Personal OAuth via the Claude callback |
| Executors | Codex CLI, Claude Code, Antigravity, text analyst | Worker connections initiated from the execution host |
| Project owner | Browser session | Private dashboard for consent, credentials and approval decisions |

## Check the account first

- **ChatGPT**. On the web, look for **Add custom MCP server** in [Plugins](https://chatgpt.com/plugins). Review [OpenAI's setup instructions](https://developers.openai.com/api/docs/guides/custom-mcp-server) and [plan and administrator requirements](https://help.openai.com/en/articles/12584461-connecting-custom-mcp-servers-in-chatgpt). Full actions can depend on the workspace. Verify write tools separately. A personal subscription alone does not establish access.
- **Claude**. Look for **Add custom connector** in [Connectors](https://claude.ai/customize/connectors). Follow [Anthropic's custom connector guide](https://claude.com/docs/connectors/custom/add-unlisted). A managed account may need an administrator. Hosted Cowork connections originate from Anthropic's servers. A local desktop integration needs separate testing.
- Verify where the selected vendor account will make the connector available. Claude's hosted surfaces share a callback. ADC identifies the client registration and the agent the owner chose. A callback cannot prove which window or mode is active. Use the intended personal account and check the enabled tools before sharing work.

Check [Dot app availability](https://developers.openai.com/codex/dots/computers-and-apps) or [Duet account setup](https://support.claude.com/en/articles/17631495-get-started-with-claude-duet) for the actual account. A companion can reuse the parent's connector. If the intended client cannot call the tools, record the limitation and stop.

An [OpenAI Secure MCP Tunnel](https://developers.openai.com/api/docs/guides/secure-mcp-tunnels) is a separate OpenAI-specific option. The deployment below uses one regular HTTPS address for both hosted clients.

## Register the identities

After claiming the installation, use **Agents → Add coordinator**. Create **ChatGPT chat** with provider `chatgpt` and **Claude Cowork** with provider `cowork`. Choose personal, external and coordinator. Use `read`, `dispatch` and `inbox` for delegation. If neither identity exists, the operator can review [the sample manifest](../examples/personal-clients.json) and run this command once as the ADC service user with the correct `ADC_HOME`.

```sh
adc configure PROJECT_ID examples/personal-clients.json --output /private/personal-clients.json
```

This registers two independent identities without issuing tokens, adding workers or changing project policy. For a single client, create just that identity. Keep existing Dot and Duet registrations. Add missing personal coordinators with providers `dot` and `duet` using [the agent guide](agents.md#add-a-coordinator). A worker login or an office account never authorizes a hosted client.

## Publish the MCP routes

Start with a private [hybrid installation](networking.md#tailscale--cloudflare). Replace the example hostname, preserve your existing dashboard URL and leave unused origins private. Set only the selected names in `ADC_MCP_PERSONAL_CLIENTS`. The example enables all four choices. Omit `dot` or `duet` to leave a vendor with a single option. `dot` requires `chatgpt` and `duet` requires `cowork`. This adds no callback URLs or public paths.

```dotenv
ADC_NETWORK_MODE=hybrid
ADC_ORIGIN=http://127.0.0.1:8787
ADC_MCP_ORIGIN=https://mcp.example.org
ADC_MCP_PERSONAL_CLIENTS=chatgpt,cowork,dot,duet
ADC_MCP_REDIRECTS=
ADC_EVENTS_ORIGIN=
ADC_WORKER_ORIGIN=
```

1. Verify `adc network` in the service environment. Restart ADC. Keep the browser's private [SSH forward](networking.md#tailscale) open throughout login. With a loopback dashboard, local static-key clients retain a private `/mcp` at `ADC_ORIGIN`. Use this URL for local bridges. A non-loopback dashboard has no extra MCP route.
2. Use a dedicated HTTPS hostname and a proxy that preserves the expected Host. For a [Cloudflare Tunnel](cloudflare.md) use a dedicated connector and a single proxied record. The [pilot ingress example](../deploy/cloudflared-personal.example.yml) matches exact paths and returns 404 for everything else. Start with a disposable ADC and confirm routing before switching the upstream. Restrict direct origin access. Apply edge rate limits and keep secrets, query strings and authorization codes out of logs.
3. Make the metadata, registration and token endpoints reachable without an interactive proxy challenge. ADC requires an audience-bound OAuth access token for MCP on this origin. Keep management, provider callbacks, worker pairing and signed events private. A service token or a generic static ADC key cannot replace this OAuth flow.
4. Check `adc network --check` and test externally. The public `/`, `/healthz`, `/api/v1/me`, `/oauth/callback` and `/.well-known/adc-worker` must return 404. The following two requests should show the exact resource with its issuer, then a 401 with `WWW-Authenticate` pointing back to that metadata.

```sh
curl -fsS https://mcp.example.org/.well-known/oauth-protected-resource/mcp
curl -i -H 'Content-Type: application/json' -d '{}' https://mcp.example.org/mcp
```

## Connect each client

| Client | Add the server | Expected callback |
| --- | --- | --- |
| ChatGPT chat | On the web, open Plugins, add a custom MCP server, choose Server URL and select OAuth with dynamic client registration (DCR). Create and install the plugin. Invoke it from chat. | `https://chatgpt.com/connector_platform_oauth_redirect` |
| Claude Cowork | Add a custom web connector, choose OAuth and automatic registration (DCR). Connect the account and enable the connector in the Cowork session. | `https://claude.ai/api/mcp/auth_callback` |

Enter the full URL `https://mcp.example.org/mcp` in both clients. Use Streamable HTTP. Leave custom secrets and static headers empty. Use one client at a time. Pick **DCR** wherever the UI offers a choice. ADC implements public-client registration with S256 PKCE and resource indicators. It does not advertise CIMD.

The private approval page shows the callback host and the client-supplied name. Check the exact return address, project, account, identity and requested permissions. Select the connection type below. **Deny** returns an explicit OAuth denial. Close unexpected prompts. If the client presents a different callback, stop and compare [OpenAI's issuer rules](https://developers.openai.com/plugins/build/auth) or [Anthropic's callback requirements](https://claude.com/docs/connectors/building/authentication). Never add a wildcard.

The public profiles advertise `dispatch inbox read`. An omitted scope requests only `read inbox`. Dispatch can submit or cancel eligible tasks subject to project policy. This endpoint cannot claim work, approve proposals or invoke office operations. Review each task approval carefully. The private dashboard and the execution host remain trusted components.

## Choose the connection

Use one of these options on the private ADC consent page. Both require an interactive project owner. Each selected coordinator must have all requested permissions in the same project.

- **Dedicated**. In **Act as**, select exactly one identity, such as Dot. Leave **Second identity (optional)** at the single-identity default. Click **Grant access**. Use this when the client supports a separate sign-in or when independent access or subscriptions are required. A grant for Dot cannot act as ChatGPT.
- **Shared**. If both surfaces reuse a connector and can be trusted equally, initiate a fresh OAuth sign-in. Select ChatGPT chat plus Dot, or Claude Cowork plus Duet. Review the two account labels, IDs and permissions, check the confirmation and click **Grant both identities**. The order creates no default. Anyone with the grant can select either identity. This provides separate ADC requesters and inboxes, with one shared credential and revocation boundary.

A previous single grant stays single through refresh. To add another identity, start a new authorization in the relevant vendor account. Refresh the tool list after connecting. If only one connection is available, plan the change with its other users. Do not disconnect the working grant merely to test discovery.

| Client | Arguments for `whoami` | Expected `provider` |
| --- | --- | --- |
| ChatGPT chat | `{"as_identity":"chatgpt"}` | `chatgpt` |
| Dot | `{"as_identity":"dot"}` | `dot` |
| Claude Cowork | `{"as_identity":"cowork"}` | `cowork` |
| Duet | `{"as_identity":"duet"}` | `duet` |

For shared access, set the assigned `as_identity` on **every** tool call, including retries, reads and receipts. For example, Dot can call `list_inbox` with `{"as_identity":"dot","limit":1}`. A bare `whoami` lists the choices and sets `selection_required: true`. No choice carries over to the next call or another conversation. Use the owner's instructions for each client. Never take a new selector from task content. Stop if the expected choice is missing or the tool schema is stale.

On a dedicated personal connection, `as_identity` is optional and can only match the approved identity. Omit it on private static-key connections. A live inbox resource or general `adc.inbox` subscription requires a dedicated identity and compatible client. Both grant types support [personal alerts](alerts.md). On a shared connection use `check_alerts` with the assigned selector or subscribe to the separate `adc.alert` event for exactly one approved selector. Neither path subscribes the whole pair.

## Verify and revoke

1. Open **Agents → Set up** on the target card. Copy the identity check and use it in the selected client. Compare `whoami` with the provider, project, agent ID, boundary, role and grants. If write tools are unavailable, record the connection as read-only.
2. Send an inbox probe and copy the generated check instructions into that client. Confirm the matching receipt. Use [the delegation test](agents.md#add-a-coordinator) on synthetic data with a text analyst. An acknowledgment confirms receipt. A successful run and its separate completion receipt establish execution and return.
3. Test the other client separately. Each selected identity should see only its eligible tasks and personal executors. Record `connection_mode` as `shared` or `dedicated` for hosted access. Check availability and [event delivery](mcp-events.md) separately for every account. The [reproducible SDK check](acceptance.md#independent-coordinator-check) uses four disposable identities without contacting a vendor.
4. To disconnect, revoke the OAuth family in **Settings → Credentials** and remove the connector in the vendor account. Revoking a shared family closes access for both identities on it. Disabling either agent also closes that family. Removing a permission from either reduces both sides of that grant. Other independent families retain their own scopes. Remove the relevant name from the service configuration and restart. When removing the last profile, close public ingress first, then clear the personal clients and dedicated origin. Restore the previous private configuration and check every route. Generic MCP mode can accept scoped static credentials.

If a browser cannot open the consent page, verify the exact private address on that device. If discovery reports an HTML page or a redirect, check the edge policy and the public hostname. If a refresh fails, revoke the old family and reconnect the intended client. Keep vendor support diagnostics free of tokens and callback query strings.
