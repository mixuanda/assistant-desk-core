# Verify Dot and Duet on an isolated organization installation

Use this option to check whether two remote clients can find and acknowledge their own connection checks. The two clients can use the same organization URL. Each consent binds one client to one project and one immutable agent ID. Keep personal connections on their original installation.

| Incoming client | Required return URL | Pinned coordinator | Intended future role |
| --- | --- | --- | --- |
| ChatGPT | `https://chatgpt.com/connector_platform_oauth_redirect` | Dot | Review lead |
| Claude or Cowork | `https://claude.ai/api/mcp/auth_callback` | Duet | Requester |

A client name is supplied by the caller. The callback validates a vendor route. It cannot attest to an employee, subscription, conversation, device, workspace or human signer. Verify those independently. Anyone with access to a connected client can attempt its permitted checks. Do not share the connector with an organization during a private trial.

## What the client can do

The single OAuth scope is `org.contact`. Call `whoami` without arguments. Check the project, agent ID, provider, organization boundary, coordinator role, pilot flag and `connection_mode=organization_contact`. The scoped `list_inbox` call takes no arguments and returns at most one pending `organization.probe` for this exact connection. `ack_event` accepts only that event ID. A repeated acknowledgment of the same current probe is idempotent.

This scope conveys no general inbox, resources, alert subscription, task, worker, approval, file, email or integration authority. It does not accept `as_identity`. A pairing receipt cannot qualify an agent for an enterprise review team. The existing [private handoff](enterprise.md#hand-over-one-new-request) still requires separately reviewed, local credentials. Keep static keys on the host.

## Prepare a separate server

1. Use a fresh ADC home, a private loopback port and a separate browser profile. Follow [Choose an installation](enterprise.md#choose-an-installation) with `--pilot-only`. Use a unique dashboard password. Leave other installations and their keys untouched.
2. Verify the pilot project ID and the two organization coordinator IDs on the private host. In **Agents**, inspect the external Dot and Duet profiles. Enable only those two on this empty installation for an authorized trial. Both must have inbox permission and neither may be bound to a worker or an integration. Do not issue task credentials.
3. Set the following host variables in that installation only. Replace the example project, agent IDs and DNS name. The control origin must match the local URL in the consent browser. Pin the IDs from this host, not values suggested by a client.

```sh
ADC_ORIGIN=http://127.0.0.1:8790
ADC_NETWORK_MODE=hybrid
ADC_LOCAL_WORKER=false
ADC_MCP_ORIGIN=https://org-mcp.example.org
ADC_MCP_ORGANIZATION_PROJECT=prj_REPLACE
ADC_MCP_ORGANIZATION_DOT=agt_REPLACE
ADC_MCP_ORGANIZATION_DUET=agt_REPLACE
ADC_MCP_PERSONAL_CLIENTS=
ADC_MCP_REDIRECTS=
ADC_MCP_EVENT_HOSTS=
ADC_EVENTS_ORIGIN=
ADC_WORKER_ORIGIN=
```

4. Serve on loopback only. Confirm **Enterprise → Connections → Organization MCP** shows the expected resource and identities. Make sure a fresh owner session can see both rows. A configured HTTPS URL in the interface does not establish reachability.
5. Run `pytest -q tests/test_organization_mcp.py` from a source checkout for local protocol checks. Use dummy data and a separate trusted TLS endpoint for private transport tests. Never send a synthetic OAuth code to a real vendor.

## Set up external clients only after approval

A cloud client needs a reachable HTTPS endpoint or its own supported relay. A phone VPN cannot provide routing for a vendor's backend. Use a dedicated service and hostname with a fixed upstream Host, TLS, no caching and an exact path allowlist. Use [this ingress pattern](../deploy/cloudflared-organization.example.yml) only after confirming routing and obtaining permission. Do not forward dashboard, worker, webhook, event, health, setup or REST paths. Do not log query strings, authorization headers, cookies, codes or grant bodies. An interactive Access page in front of machine OAuth endpoints will interrupt discovery. Keep owner consent on the private dashboard.

1. Open the private dashboard in the browser that will complete authorization. If remote, maintain a private SSH forward to that exact local host and port while authorizing. A different local port or a phone without a working forward cannot reach the consent page.
2. On [ChatGPT web](https://help.openai.com/en/articles/12584461-connecting-custom-mcp-servers-in-chatgpt), check plan and workspace permissions. Add a custom MCP server for Dot. For [Claude](https://support.claude.com/en/articles/11175166-get-started-with-custom-connectors-using-remote-mcp), add a separate custom connector for Duet. Use OAuth with automatic registration (DCR) and the full HTTPS resource ending in `/mcp`. Do not replace a personal connector. Verify the exact callback before continuing.
3. Review the project, return URL, requested scope and single available coordinator on the private consent screen. Deny an unexpected request. Use a separate consent per client.
4. In **Enterprise**, choose **Send check** on one row. Use **Copy client instructions** for that client only. Verify the result against the issued ID and choose **Refresh status**. Repeat on the other row. An expired check requires a new one. Neither check delivers a push notification or starts a task.
5. Verify a wrong-client receipt fails and the right client still sees its own check. Disconnect one client and confirm the other still works. Verify each original client on the intended platform before recording it as accepted.

## Expiry, revocation and rollback

Checks last at most ten minutes. Access lasts at most fifteen minutes. Refresh rotates credentials within a single eight-hour pairing. Refresh-token reuse revokes that family. Disconnect before connecting the same coordinator again. If the platform cannot renew a token, repeat the private sign-in and consent after disconnecting it. Keep separate evidence for platform renewal, phone use and notifications.

Disconnect both rows, verify old credentials fail, remove the connectors and disable both identities. Remove any dedicated external route before reverting the host configuration. Clear all three organization variables together. Retain the separate installation for its private audit records or dispose of the whole test home according to your retention policy. Never repoint this hostname to a production or personal installation.
