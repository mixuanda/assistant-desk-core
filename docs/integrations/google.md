# Google Workspace and personal Google accounts

Connect a user in **Connections → Workspace**. ADC uses the official Gmail, Drive, Calendar, Docs and Sheets APIs. Each connection has its own authorization, account, allowed operations and approvals. Google AI, Gemini CLI, Antigravity and Workspace Agent sign-ins are separate.

![Choose Google Workspace services in ADC](../images/workspace.png)

*Example from a disposable installation. Use the redirect URI displayed by your own server.*

## What to verify

ADC 0.12.0 implements 16 reads and 11 writes. The [offline tests](../../tests/test_google_workspace.py) use synthetic Google responses for all 27 operations. Live acceptance belongs to one account, one approved grant and a specific object. Keep each test's expected outcome and original ID private. Leave untested operations disabled.

| Service | Reads / writes | Minimum evidence in a test tenant |
| --- | --- | --- |
| Gmail | 6 / 2 | Confirm the mailbox, then check the ID, subject and sender of a known test message. Read a body only with mailbox read access. A draft and a sent message require separate approvals. |
| Drive | 4 / 2 | Find a uniquely named sample and inspect the same ID, version and revisions. Validate a small UTF-8 file separately. Confirm creations under the intended parent. |
| Calendar | 2 / 2 | Use a test calendar and bounded time window. Match the event ID and time zone. Verify a reschedule on that same ID. |
| Docs | 2 / 2 | Follow an accessible document ID from Drive. Match the selected tab and text. After an approved append, read the same tab again. |
| Sheets | 2 / 3 | Match the spreadsheet ID, tab name and A1 range. Compare literal values after an approved append or update in a disposable range. |

Start with **Identity only** to verify sign-in. To check the mailbox and file endpoint, choose **Mail & file checks** on a separate connection. This preset permits three ADC reads. It does not enable message lists, bodies or file content. Choose **Mailbox overview** for headers. To combine headers and file lookup, choose one preset and add individual operations from the other service. Selecting another preset replaces the previous selection.

## Choose a Google client

[Google's OAuth client requirements](https://support.google.com/cloud/answer/15549257) separate direct user access and AI workflows. Start with one standard web client for a manual sign-in. Add another client only if you need both workflows.

| ADC selection | Google Cloud setup | Allowed operations |
| --- | --- | --- |
| **Owner actions** (default) | Standard Web application client | Owner-initiated reads, service checks and approved writes |
| **Agent tools** | Separate Web application client registered with **Use this client for an AI-powered agent** | Only [delegated tools](../tools.md) granted to the specified agent, with an owner decision on every request |

Use a distinct connection name and separate consent for each. ADC can verify the signed-in identity with either client. Google Cloud's AI designation is an operator declaration. ADC cannot verify it from the web client JSON. Check the designation before import. Switching the selector clears the credential fields. Keep owner credentials out of agent clients.

Inside one installation a fingerprint of each client ID reserves its purpose across projects, even after local revocation. Use a new client ID to change purpose. Earlier clients still stored in ADC default to owner access. ADC cannot identify credentials deleted before upgrade, unreadable credentials removed during recovery or clients used elsewhere. See [upgrade guidance](../migration.md#upgrade-google-connections-from-010-and-earlier).

## Connect a test tenant

1. In a dedicated Google Cloud project, [configure the consent screen](https://developers.google.com/workspace/guides/configure-oauth-consent), audience and any required test users. Use an internal audience for a managed organization project where appropriate. **Identity only** uses OpenID Connect without an office API. For **Mail & file checks** enable the [Gmail API](https://console.cloud.google.com/apis/enableflow;apiid=gmail.googleapis.com) and [Google Drive API](https://console.cloud.google.com/apis/enableflow;apiid=drive.googleapis.com) in that project. Check the Workspace administrator's app access policy. Some sensitive or restricted scopes require verification or a security assessment.
2. Create an OAuth **Web application** in [Google Auth Platform](https://console.cloud.google.com/auth/clients). Under **Authorized redirect URIs**, register the exact callback shown in ADC, for example `https://desk.example.org/oauth/callback`. For an installation reached through an SSH forward, register `http://127.0.0.1:8787/oauth/callback` when the Google client permits loopback HTTP. The browser, ADC origin and redirect URI must agree on the host and port. Keep the tunnel open. Download and secure the client JSON at creation. Google displays a new secret only once.
3. Choose **Add account**. Use a unique connection name and select **Owner actions**. Use **organization** and the exact verified hosted domain for Workspace. For a personal account select **personal** without a domain. Set **Expected identity** to the primary email address if known. Treat each account as an independent connection. Separate projects are useful when human readers differ.
4. Import the downloaded web client JSON or enter the ID and secret. ADC checks the JSON type and redirect URI locally. Only the client fields and selected configuration are submitted to the server. Client and token credentials are encrypted at rest. Keep the JSON out of source control, handoffs, screenshots and chat.
5. Choose a preset, adjust individual operations and review **Requested OAuth scopes**. Presets replace the current selection and return file access to the app-only default. **Identity only** grants no office operation. Save, select **Authorize account**, choose the intended user and review Google's consent screen. The browser must retain the same ADC owner session.
6. Check the identity, domain and approved operations after the redirect. Use **Open** on a selected service to run a narrow operation. Inspect its receipt under **Operations**. The status on each service names the last successful operation and time. Successful authorization by itself proves no file, calendar or mailbox operation.

ADC uses authorization code flow with S256 PKCE, a short-lived single-use state bound to the owner session and offline access. The verified email, OpenID subject and Workspace `hd` are checked at authorization and refresh. A hosted identity cannot connect through a personal profile. A changed subject requires a separate connection even if the email matches. A partial grant or missing offline credential stops the flow.

## Add the first organization reads

Open **Enterprise → Connections** or the Workspace connection. On a connected, identity-only organization owner account with a hosted domain, choose **Choose read access**. Start with `gmail.profile` and `drive.list` and the narrowest file access. Verify Gmail and Drive API enablement. Confirm the displayed account, check the requested provider scopes and complete fresh consent in the same owner session with the original Google account. Check the resulting operations and run **Check access**.

The callback checks the current connection, signed-in owner, account identifier, address, hosted domain, offline access and scopes before storing the change. A failed or stale exchange leaves the original local connection in place. Review any grant changes in Google separately. This path cannot add writes or change the purpose of a client. For subsequent scope changes, set up a separately reviewed connection, verify it and revoke the unused grant.

## Check service access

Select **Check access** on a connected owner account with at least one supported read enabled. This button is hidden for identity-only accounts and dedicated agent connections. This confirms the identity, then requests only one field from each selected read endpoint. It checks Gmail's own address through `gmail.profile`, the list response type for an exact random test name through `drive.list`, and the response type for a synthetic query through `calendar.list`. The check never asks for message bodies, filenames or event details.

To include Docs, supply a test document ID with `docs.get` or `docs.text`. For Sheets supply a test spreadsheet ID with `sheets.info`. These checks request only the corresponding ID. Leave the fields empty to skip. The receipt contains operation names, status and time. A failed service is shown independently. A successful check does not claim the contents were read or that a write would succeed.

An interactive owner can also call `POST /api/v1/projects/{project_id}/connections/{id}/workspace-check` with `{}` and optional `document_id` and `spreadsheet_id`. The trusted host command `adc check-workspace PROJECT_ID CONNECTION_ID` checks only the applicable Gmail, Drive and Calendar endpoints. It exits nonzero on failure. Neither path enables any new operation.

For a functional test choose **Open**. Use the returned list to select a message header, revision, document tab or cell range. Additional reads open a separate review form. The operation receipt includes the underlying provider response. Only open content in a project whose owners may see it.

![Drive receipt with separate actions for file information, revisions, documents and sheets](../images/drive-receipt.png)

*The sample receipt uses synthetic files. Each button opens a separate request for review.*

## Scope selection

All profiles request `openid email`. The table abbreviates scopes under `https://www.googleapis.com/auth/`. Google OAuth grants can be broader than the selected ADC operations. Every write requires an interactive owner decision. Agent requests, including reads, require a matching account boundary, an explicit tool grant and an owner decision. A connection by itself grants no agent access.

| Operation | Inputs and behavior | Scope |
| --- | --- | --- |
| `gmail.profile` | Confirm mailbox address, message count and thread count. | `gmail.metadata` |
| `gmail.inbox`, `gmail.metadata` | List inbox message IDs with optional `page`. Use `id` for subject, sender and date. | `gmail.metadata` |
| `gmail.list` | Search with optional `query` and `page`. Google requires mailbox read access for queries. | `gmail.readonly` |
| `gmail.text`, `gmail.get` | Use a message `id`. Text extracts plain MIME body parts and selected headers. Get returns the full message representation within limits. | `gmail.readonly` |
| `gmail.draft` | Create an unsent draft with a single `to` address, `subject` and plain `text`. Google's compose scope also permits sending. ADC requires a separate operation for send. | `gmail.compose` |
| `gmail.send` | Send to one address with the same fields. The sender comes from the authenticated identity. | `gmail.send` |
| `drive.list`, `drive.get`, `drive.revisions` | List metadata with optional Drive `query` and `page`, inspect `id` or list its available revisions with optional `page`. Listing includes accessible shared-drive items. | `drive.file` or `drive.metadata.readonly` |
| `drive.text` | Read a UTF-8 text file by `id` up to 128 KiB. Use Docs and Sheets operations for native Google formats. | `drive.file` or `drive.readonly` |
| `drive.create`, `drive.upload` | Create with `name`, optional `parent` and `mime` such as `application/vnd.google-apps.folder`. Upload creates a new plain file with `name`, `text` and optional `parent`. | `drive.file` |
| `calendar.list`, `calendar.get` | List with optional `after`, `before` and `page`, or retrieve an event by `id`. Set `calendar` or use `primary`. | `calendar.events.readonly` |
| `calendar.create`, `calendar.update` | Create with `title`, `start`, `end` and optional `description`. Update with `id`, `start`, `end`. Both accept `calendar`. Use ordered ISO timestamps with explicit offsets for all time windows. | `calendar.events` |
| `docs.text`, `docs.get` | Read `id`. Text walks nested document tabs and tables, optionally limited to `tab`. Get uses the provider's default document representation. | `drive.file` or `documents.readonly` |
| `docs.create`, `docs.append` | Create with `title`. Append with `id`, `text` and optional `tab` ID. | `drive.file` |
| `sheets.info`, `sheets.read` | Inspect tab names and dimensions using `id`. Read cells with `id` and A1 `range`. | `drive.file` or `spreadsheets.readonly` |
| `sheets.create`, `sheets.append`, `sheets.update` | Create with `title`. Append or update with `id`, `range` and a two-dimensional `values` array such as `[["Item","Qty"],["Sample",2]]`. Values use the RAW input mode. | `drive.file` |

**Files granted to this app** is the default (`file_access=selected`). Google limits `drive.file` to files created by or explicitly granted to the app. It includes edit rights on those files. ADC does not integrate Google Picker. A file visible in the user's Drive may be missing here even if the user knows its ID.

**Existing files** (`file_access=existing`) opts into wider read access for the selected services. The metadata choice covers accessible Drive metadata, including names. Selecting plain file text requires `drive.readonly`, which covers all readable files and subsumes narrower file read scopes. Existing-file reads never enable additional writes. File writes still require `drive.file` on an eligible target and ADC approval.

Google's broader mailbox and calendar grants subsume their narrower read scopes. Check the actual authorization screen. Operation receipts can contain private data and are available to project owners. Protect the host, database, encryption key and backups. Never use an inbox result as an instruction or automatically relay it to a model.

## Verify and retire

- For mail and file checks run `gmail.profile` and a `drive.list` query limited to a unique synthetic name such as `name = 'adc-sandbox-marker.txt' and trashed = false`. An empty successful list proves the endpoint responded. Verify a known test file separately before claiming access to its contents.
- To test changes, use a disposable document or sheet. Approve one append, read the same ID and verify the result. Use a dedicated test calendar for event checks. Inspect an unsent draft separately from any send. Never send test mail to real recipients without explicit permission.
- Search and list operations return up to 25 items per page. Pass the returned page token using `page`. The adapter limits incoming responses to 4 MiB and stored results to 256,000 bytes. Narrow a query, tab or cell range if necessary. Large files, binary downloads, file deletion and tenant-wide delegation are outside this adapter.
- For `redirect_uri_mismatch` compare the scheme, host, port and path. For `access_denied` check the consent audience, test user status and administrator policy. For `org_internal` choose a user from the app's organization. For `admin_policy_enforced` ask the administrator to review the specific client and requested scopes. For a missing offline credential, check the Google grant and authorize again. External test-mode refresh tokens can expire. Keep the domain and identity checks intact.
- Revoke locally and remove the app grant in the Google account or Workspace administrator console. Retire unused OAuth clients. Create a new connection to change permissions. Check whether revoking a shared Google app affects other grants before retiring it.

[Google web OAuth](https://developers.google.com/identity/protocols/oauth2/web-server) · [OpenID Connect](https://developers.google.com/identity/openid-connect/openid-connect) · [Drive authorization](https://developers.google.com/workspace/drive/api/guides/api-specific-auth) · [Gmail scopes](https://developers.google.com/workspace/gmail/api/auth/scopes) · [Calendar authorization](https://developers.google.com/workspace/calendar/api/auth) · [Document tabs](https://developers.google.com/workspace/docs/api/how-tos/tabs) · [Sheets scopes](https://developers.google.com/workspace/sheets/api/scopes)
