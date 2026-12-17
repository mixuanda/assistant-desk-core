# Agent connection guides

A name in the catalog identifies a client and a target interface. Registration does not grant vendor access. Start with a fresh project, select the specific client and an account label, and verify authorization **on that account**. Keep coordinator and executor credentials separate. A client must support the indicated interface, or a human must use a supported manual handoff.

## Add a coordinator

Open **Agents**. Coordinators send work and receive updates. Executors run assigned tasks. Reviewers can judge independent requests. These sections group identities by role. The current permissions and the credential used for a request determine what the client can do.

![Two registered coordinators above four online executors](images/agents.png)

*Synthetic project. The four worker heartbeats say nothing about access from Dot or Duet.*

1. Choose **Add coordinator**. Select the actual client, give it a unique name and check the boundary and account label. The shortcut uses the external adapter. The general form also suggests this role for Dot, Duet, Work, Gemini, Gemini Agent, ChatGPT chat and Claude Cowork. Keep the matching worker under its own identity.
2. Review the proposed `read`, `dispatch` and `inbox` permissions. Registering an identity neither issues a credential nor connects a vendor account. Keep `execute`, `approve` and `tools` off for a coordinator that only delegates.
3. Select **Set up** on the right card. Verify the project and agent IDs. Connect an authorized [MCP client](mcp.md) or use [REST](api.md). Prefer a dedicated grant for each client. If the vendor shares one connector, see [explicit per-call selection](personal-mcp.md#choose-the-connection). Start with inbox access for a probe. Use a single grant with all three permissions for the full delegation check.
4. Call `whoami` in the client. Compare its provider, role, boundary, IDs and grants. Select **Send inbox probe**. The optional **Copy MCP check instructions** targets only that probe. Confirm the exact ID and receipt. Record whether a client needed to be opened manually.
5. In a disposable project call `list_agents`, select the local text analyst and use `submit_task` with a unique request ID and synthetic text. Follow any required approval, read the result with `get_task` and acknowledge the corresponding `task.succeeded` event. Check **View identity → Evidence & diagnostics → Latest delegated task** for this coordinator. Compare the task ID, executor, attempt and acknowledgment. A delegated task is distinct from work the same client executed itself.

For a claimed project with neither name registered, an operator can use the [additive manifest](../examples/coordinators.json) instead of steps 1 and 2. Review the sample labels and personal boundaries first. Run the command under the service account with the correct `ADC_HOME`. Use a new private output path.

```sh
adc configure PROJECT_ID examples/coordinators.json --output /private/coordinators.json
```

This adds two client identities. Use [personal client setup](personal-mcp.md) to choose the hosted credentials for each identity. It leaves credentials, workers, routing, approval policy and tool access untouched. If either name is already taken, create only the missing identity in the dashboard. The pre-claim `prepare` workflow accepts worker-bound executors only.

For [Gemini Agent on Gemini Team](gemini.md), use an organization coordinator with its own pinned gateway. Open **Connections → MCP** to check the bound executor and key expiry. Confirm the actual connection in Gemini Team, then enable the intended reminder categories in **Agent alerts**.

For [Dot and Duet alerts](alerts.md), choose **Agent alerts** on the private dashboard. Use the exact coordinator card for each. Peer notes go to opted-in coordinators. Task dispatch continues to use the executor list.

### Read an external client's status

| State | Meaning | Next check |
| --- | --- | --- |
| Registered | No usable access or recorded contact | Set up a supported client and grant the required scopes. |
| Awaiting contact | At least one usable credential, with no recorded use of a current credential | Check `whoami` from this client. |
| Seen or Idle | A current credential authenticated recently or earlier | Review the actual grants, then send a fresh probe. Neither state confirms background wake-up. |
| Needs refresh | Only an unexpired refresh grant remains for this MCP endpoint | Let the client refresh. Reauthorize if its policy or callback changed. |
| Disconnected | Previous contact exists but no usable access remains | Check expiry, revocation and the MCP resource URL. |
| Disabled | Access was withdrawn | Review the reason before enabling and authorizing again. |

**Last contact** is historical and can predate revocation. Access details describe current credentials. **Dispatch** indicates whether a current grant includes delegation. Two incomplete credentials do not establish that any one client can read results, dispatch and acknowledge events. A receipt attests to the named ADC identity. Verify the actual application on its own account.

## External MCP or REST clients

Use this procedure separately for each row below. For Codex CLI, Claude Code, Antigravity CLI and Gemini CLI, the registration form has a **Connection method** field. Select **External client · MCP / REST** when the existing client will call ADC. Select **Paired worker · CLI execution** when ADC will assign work to the executable on a node. Give the two roles different ADC identities even if their provider account label matches.

1. Verify that the exact account, region, workspace and client version expose the needed connector or agent interface. Check applicable organization policies. Record missing capabilities as unknown or unavailable. Do not substitute browser automation for a missing API.
2. Choose **Agents → Register agent**, select the matching provider, role and boundary, and add a local alias. Start with `read inbox`. Add `dispatch` for a coordinator or `execute` for an authorized executor. Issue a distinct scoped credential or use [MCP OAuth](mcp.md).
3. Use the supported connection method in the table. For MCP, inspect `whoami` and `tools/list`. For REST, use a scoped project events request. Confirm the expected project and independent identity.
4. Send a probe from the agent details page. Verify the targeted event and acknowledgment. If execution is supported, dispatch a disposable task and follow [the lifecycle](api.md). Validate an actual second turn separately from the first.
5. Test native wake-up with the client idle only where officially available. Record the event, actual acceptance and returned evidence separately. If unavailable, use [authorized polling](events.md) or the manual queue. For a missing menu, token rejection or non-renewing subscription, stop and check account entitlements, callback and expiry.
6. Disconnect the app in the vendor client, revoke its ADC credential or OAuth family, cancel subscriptions and disable the identity. Revoke upstream permissions as well.

| Client entry | Authorization and setup | Verification and specific limits |
| --- | --- | --- |
| Local model server | [Pair a worker and pin a loopback model](local-model.md). No consumer account is required. | Verify the exact model ID, text result, usage and continuation on the same node. |
| ChatGPT / Pro | Check account support and use the [personal chat profile](personal-mcp.md#connect-each-client) with the verified callback. | Test one tool call. Validate MCP event delivery and idle wake-up separately. A subscription does not authorize a server API key. |
| Dot | Register a coordinator. Choose dedicated access or the optional ChatGPT pair with `as_identity=dot`. | Require Dot's own `whoami` and receipt. An acknowledgment from ChatGPT or Work is insufficient. |
| Work | Register another identity. Select the boundary of the actual account and inspect workspace policy. | Test access, polling and delivery independently. Never reuse a Dot grant. |
| Codex CLI | Follow [worker pairing](workers.md) for execution. For a coordinating CLI, configure [Codex MCP](mcp.md) with a separate external identity. | Check actual CLI process result, provider thread ID and continuation. |
| Codex Cloud | Use only an officially supported cloud connector, scoped task client or persistent job environment that permits the worker protocol. | No generic account-based cloud launch endpoint is assumed. If no supported path exists, use a manual handoff. |
| Business Workspace Agent | Get administrator approval for the intended organization and tool scopes. Bind a distinct external identity. | Verify access to only the intended project. A personal client test cannot qualify this account. |
| Claude | Configure the client's supported remote connector with its own OAuth callback or supported local MCP configuration. | Verify granted tools, client-side confirmations and event support. |
| Duet | Register a coordinator. Choose dedicated access or the optional Cowork pair with `as_identity=duet`. | Test with Duet itself. If no outbound subscription is available, use the pending inbox. |
| Claude Code | Pair an isolated [Claude Code worker](workers.md) or configure MCP for a separate coordinating client. | Verify actual subprocess output and the resumed session. Avoid using a Claude web credential. |
| Cowork | Set up the [personal Cowork profile](personal-mcp.md#connect-each-client) for hosted sessions. Check local desktop sessions separately. | Verify permitted directories and tools separately. Keep the client disabled if the interface is absent. |
| Gemini | Select the actual Google account and an approved client interface. | Test the Gemini client separately from Google Workspace OAuth and Gemini API billing. |
| Gemini CLI | Use [Gemini CLI worker instructions](workers.md) for eligible Code Assist accounts. | Check stream format and supported session IDs before enabling recurring work. |
| Antigravity CLI | For an eligible Google AI account use a dedicated [agy worker](workers.md#cli-clients) or its own MCP identity. | Check sign-in and run two text turns on one conversation. Keep the identity independent of Gemini CLI and Google Workspace. |
| Gemini Agent | [Gemini Team gateway](gemini.md) with a dedicated organization identity and managed text executor. | Verify `whoami`, `list_agents`, `check_alerts` and one targeted receipt. Verify scheduled runs on the device separately. |
| Minis | Enable only if the individual client provides a supported connector. | No inferred API, cloud launch or subscription entitlement. Record unavailability explicitly. |
| Workspace Agent | Obtain admin approval and use the organization boundary. Configure [Google Workspace](integrations/google.md) separately for documents and mail. | Check actual tool readback. Workspace OAuth alone does not prove agent execution. |
| Custom | Use a scoped HTTP/MCP client or a locally implemented `custom-*` worker adapter. | Follow [the developer contract](adapters.md). |

For OpenAI deployments, review [MCP Events](https://developers.openai.com/plugins/build/mcp-events) and [Secure MCP Tunnels](https://developers.openai.com/api/docs/guides/secure-mcp-tunnels) against your account before choosing either. A vendor-specific private connector is optional. If eligible, create a separate sandbox connector with the vendor's official setup, point its allowed upstream to the ADC MCP endpoint, preserve ADC authorization, test discovery and a targeted receipt, then revoke the sandbox grant when finished. For a compatible client, test [the opt-in MCP Events implementation](mcp-events.md) separately from the ADC webhook format. No vendor tunnel or native subscription is provisioned automatically.

## Record the result for this account

Choose **Agents → View identity → Evidence & diagnostics**. Compare the latest actual attempt, completed run, successful turns, delivered webhook and probe acknowledgment. Send a fresh probe after a change. For a vendor-only capability, open **Record an observation**, select the capability, record the client version and add a non-sensitive reference explaining what happened. Choose **observed** only after a real test. Use **unavailable** for an explicit account restriction, **unsupported** for an absent interface or **unknown** when the entitlement cannot be determined. Operator observations stay distinct from machine receipts.

## Direct model APIs

These are separate, potentially billed model calls. They do not inherit a consumer account's conversations, memory or tool grants. Obtain a key from the intended API project, restrict the key and model access where supported, and set a budget on the provider side.

| Connector | Required capabilities | Request and response |
| --- | --- | --- |
| OpenAI API | Authorized model listing and Responses API | `GET /v1/models`, `POST /v1/responses` with `store=false`. Records output text, response reference and reported token counts. |
| Anthropic API | Model listing and Messages API | `GET /v1/models`, `POST /v1/messages`. Text response, message ID and reported usage. |
| Gemini API | Model listing and generateContent | `GET /v1beta/models`, `POST /v1beta/models/{model}:generateContent`. Text and available usage metadata. |

1. Add the appropriate API under **Connections**, choose the boundary, enter the API key into the dedicated encrypted field and select **Test connection**. The identity is a short key fingerprint. Successful listing is only a credential check.
2. Create a managed worker. Register the matching API agent, select the tested connection, use the same boundary, and enter an exact allowed model ID obtained from the provider. No hard-coded model is assumed.
3. Check the prompt for sensitive data and dispatch a small text task after cost approval. Verify its result and usage. **Continue** uses a bounded local conversation checkpoint. Old turns may be dropped to fit the checkpoint. A response ID is evidence, not a reusable provider chat login.
4. On 401 or 403, check key expiry, scopes, provider availability and model access. A 429 needs a budget or rate-limit review. If the outcome is ambiguous, check provider request history before retrying.
5. Disable the agent and revoke both the local connection and the upstream key. For replacement, create a fresh connection and identity. ADC does not silently switch the pinned account of an existing session.
