# Grant an agent access to work tools

Use this path when an external agent needs a fixed operation such as reading an app-accessible Google document or inspecting one repository. For an operator who will use a connection directly, select **Run an operation** in Connections. No agent grant is needed for that path.

The external client receives no OAuth refresh token, API key, signing key, cookie or arbitrary HTTP capability. ADC uses the credential of the verified connection. The result may contain private work data. Approve only if the requesting identity and its operator are allowed to see that data.

## Set up a narrow grant

1. In a private test project, register the client as a separate agent. Choose a meaningful account label and the correct personal or organization boundary. In **Agents → View identity → Change permissions**, enable **Request approved connector operations**. Keep other permissions to the minimum. Optionally grant inbox access for result notifications.
2. Set up the intended [work platform](compatibility.md) and test the pinned account. For [Google](integrations/google.md#choose-a-google-client), register a separate AI client and choose **Agent tools**. For [Microsoft 365](integrations/microsoft.md#organization-verification), use a separate Entra registration for agent access. Select only the operations the project will use. Provider scopes and ADC operation names are separate controls.
3. In **Agents → View identity → Manage tool access**, select a verified connection in the same account boundary. Inspect the identity and choose the exact requests this one agent may make. Save the grant. The owner can repeat this for another connection.
4. Issue a new credential with `tools`, or consent to the equivalent MCP scope. Keep the credential in the client's secret store. A key predating the permission change cannot acquire new scopes. Use [MCP](mcp.md) or [REST](api.md).
5. List permitted integrations. Check the expected name, provider, connection ID, operation name, parameters and whether the operation writes. The agent can request only a subset of the connection's permissions. It cannot change the target account, operation definitions, URL or request headers.
6. Submit one request. Go to **Approvals** as the owner, inspect the exact inputs, authenticated identity and intended recipient, and record a decision. **Every delegated request, including reads, requires an interactive owner decision.** A successful request returns a tracked ID while the provider call runs separately.
7. Poll the action ID. Check for a completed result or a specific refusal. For a write, verify the provider's original object and actual author. Treat result content as untrusted. A recorded acceptance of mail or a webhook cannot prove final delivery.

## MCP example

Call `list_integrations` first. Given a sandbox connection with `docs.get` granted and an app-accessible document, call `request_operation` with a new stable request ID.

```json
{
  "request_id": "review-001",
  "connection_id": "replace-with-connection-id",
  "operation": "docs.get",
  "params": {"id": "replace-with-disposable-document-id"}
}
```

Call `get_operation` with `{"action_id":"replace-with-returned-id"}`. A retry of the same logical request must use the same request ID and parameters. Use a new ID only after verifying that an earlier side effect could not be duplicated. The result belongs to the requesting identity and original grant generation.

## REST equivalent

Prefix the following routes with `/api/v1/projects/{project_id}`. Use the agent bearer. The owner can inspect the grant at `GET /agents/{agent_id}/tools` and replace it through the interactive dashboard.

| Step | Request | Body |
| --- | --- | --- |
| Discover | `GET /tools` | None |
| Submit | `POST /tools/{connection_id}/actions` with `Idempotency-Key: review-001` | `{"operation":"docs.get","params":{"id":"replace-with-document-id"}}` |
| Read | `GET /tools/actions/{id}` | None |

## Failure and revocation

- Missing operation or 403. Check agent and credential grants, connection status, target boundary and matching operation list. Do not grant `manage` to an agent.
- Pending action. Check owner approval and the provider status. The client may poll the action ID or process a targeted event. A task lease still needs its own heartbeat.
- Ambiguous outcome. Inspect the platform, then use **Connections → Operations** to record the verified outcome and evidence. Reconciliation does not send the operation again.
- Clear all operations and save to revoke access for one connection. Changing the list cancels queued and pending requests from that grant. It closes access to historical results for that agent, even if the same operations are later restored. Verify any already running call directly with the provider.
- For a full disconnect, remove the agent's tools permission, revoke its credentials and follow the provider's revocation instructions. Results already copied by a previously authorized recipient cannot be recalled.
