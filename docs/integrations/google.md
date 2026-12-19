# Google Workspace and personal Google accounts

Connect a user in **Connections → Workspace**. ADC uses the official Gmail, Drive, Calendar, Docs and Sheets APIs. Each connection has its own authorization, account, allowed operations and approvals. Google AI, Gemini CLI, Antigravity and Workspace Agent sign-ins are separate.

![Choose Google Workspace services in ADC](../images/workspace.png)

*Example from a disposable installation. Use the redirect URI displayed by your own server.*

## What to verify

ADC 0.13.0 implements 16 reads and 12 writes. The [offline tests](../../tests/test_google_workspace.py) use synthetic Google responses for all 28 operations. Live acceptance belongs to one account, one approved grant and a specific object. Keep each test's expected outcome and original ID private. Leave untested operations disabled.

| Service | Reads / writes | Minimum evidence in a test tenant |
| --- | --- | --- |
| Gmail | 6 / 2 | Confirm the mailbox, then check the ID, subject and sender of a known test message. Read a body only with mailbox read access. A draft and a sent message require separate approvals. |
| Drive | 4 / 3 | Find a uniquely named sample and inspect the same ID, version and revisions. Validate a small UTF-8 file separately. Confirm creations under the intended parent. Test replacement and conflict handling on a disposable original ID. |
| Calendar | 2 / 2 | Use a test calendar and bounded time window. Match the event ID and time zone. Verify a reschedule on that same ID. |
| Docs | 2 / 2 | Follow an accessible document ID from Drive. Match the selected tab and text. After an approved append, read the same tab again. |
| Sheets | 2 / 3 | Match the spreadsheet ID, tab name and A1 range. Compare literal values after an approved append or update in a disposable range. |

Start with **Identity only** to verify sign-in. To check the mailbox and file endpoint, choose **Change permissions** and select **Mail & file checks** on a verified organization owner connection. This preset permits three ADC reads. It does not enable message lists, bodies or file content. Choose **Mailbox overview** for headers. To combine headers and file lookup, choose one preset and add individual operations from the other service. Selecting another preset replaces the previous selection.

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

## Review organization permissions

1. Open **Connections → Workspace** or **Enterprise → Connections** as the project owner. Select a connected organization account for owner actions. Choose **Choose permissions** for identity only or **Change permissions** after a previous selection.
2. Confirm the project. A **Pilot sandbox** allows reads only. For writes, use a separate standard project where you are an owner. Select an existing project in the project switcher, or ask a host administrator to create one with **New project** on the intended installation. Register and verify the organization client there. No pilot credential or approval transfers to another project.
3. Enable each required Google API in the correct Cloud project. Select only the operations needed. Clearing all operations returns ADC to identity only. Click **Review changes**. Check the account, added and removed operations, file access, exact requested OAuth scopes and writes. Adding an operation can change ADC permissions without adding a Google scope.
4. Choose **Continue to Google** and complete fresh consent in the original owner session with the same work account. ADC verifies the session, project, connection version, stable Google subject, verified email, hosted domain, offline grant, scopes and current pilot policy. Resolve outstanding approvals, queued or sending actions and uncertain outcomes first.
5. A declined, stale or failed permission change leaves the old local configuration and credential in place. Check provider-side grants separately. Removing an operation limits ADC, but a broader Google authorization can remain. Revoking an app at Google may affect other clients in that project. Use a separate connection for a different account or agent purpose.
6. A successful change starts a new check history for this grant. Historical receipts remain available. Run **Check access** again, then request each approved write individually through **Open → Request approval**. Inspect the exact target and payload in **Approvals**. Previously successful actions cannot approve the next request.

The interactive API uses the connection prefix `/api/v1/projects/{project_id}/connections/{id}`. POST `/workspace-preview` with the full desired `operations` array and `file_access` of `selected` or `existing`. Review the returned differences, then POST only the returned `review` value as a JSON field to `/workspace-change`. The review expires after ten minutes and is single-use. Follow the returned URL for a separate, session-bound OAuth exchange. Keep review values and authorization links private. The compatibility endpoint `/workspace-consent` still accepts only a first set of reads on identity-only owner connections.

## Offline access and testing

An access token normally expires much sooner than the offline grant. ADC requests offline access and attempts renewal on use. **Manage access** distinguishes the token expiry from an offline expiry explicitly reported by Google. A missing offline date gives no lifetime guarantee. An expired, revoked or unusable grant requires fresh consent. A provider session is independent of a model account, a CLI login or a front-door access policy.

External apps with publishing status **Testing** generally issue [seven-day refresh tokens](https://developers.google.com/identity/protocols/oauth2#expiration) when requesting Workspace data. For sustained use, review an eligible internal audience or an appropriately published external app with the Workspace administrator. Address sensitive or restricted scope verification, administrator policy and any user limits. Reauthorize and test renewal after a change. ADC cannot change Google Cloud settings.

## Check service access

Select **Check access** on a connected owner account with at least one supported read enabled. This button is hidden for identity-only accounts and dedicated agent connections. This confirms the identity, then requests only one field from each selected read endpoint. It checks Gmail's own address through `gmail.profile`, the list response type for an exact random test name through `drive.list`, and the response type for a synthetic query through `calendar.list`. The check never asks for message bodies, filenames or event details.

To verify access to one existing Drive ID, enable `drive.get` and supply a test file ID. A list result alone cannot establish access to that ID. To include Docs, supply a test document ID with `docs.get` or `docs.text`. For Sheets supply a test spreadsheet ID with `sheets.info`. These checks request only the corresponding ID. Leave the fields empty to skip. The receipt contains operation names, status and time. A failed service is shown independently. A successful check does not claim the contents were read or that a write would succeed.

An interactive owner can also call `POST /api/v1/projects/{project_id}/connections/{id}/workspace-check` with `{}` and optional `file_id`, `document_id` and `spreadsheet_id`. The trusted host command `adc check-workspace PROJECT_ID CONNECTION_ID` checks only the applicable Gmail, Drive and Calendar endpoints. It exits nonzero on failure. Neither path enables any new operation.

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
| `drive.update` | Replace an ordinary plain-text file using `id`, `expected_version` and the full new `text`. Optional `conflict_mode` defaults to `require_etag`. See the [replacement procedure](#replace-a-plain-text-file). | `drive.file` |
| `calendar.list`, `calendar.get` | List with optional `after`, `before` and `page`, or retrieve an event by `id`. Set `calendar` or use `primary`. | `calendar.events.readonly` |
| `calendar.create`, `calendar.update` | Create with `title`, `start`, `end` and optional `description`. Update with `id`, `start`, `end`. Both accept `calendar`. Use ordered ISO timestamps with explicit offsets for all time windows. | `calendar.events` |
| `docs.text`, `docs.get` | Read `id`. Text walks nested document tabs and tables, optionally limited to `tab`. Get uses the provider's default document representation. | `drive.file` or `documents.readonly` |
| `docs.create`, `docs.append` | Create with `title`. Append with `id`, `text` and optional `tab` ID. | `drive.file` |
| `sheets.info`, `sheets.read` | Inspect tab names and dimensions using `id`. Read cells with `id` and A1 `range`. | `drive.file` or `spreadsheets.readonly` |
| `sheets.create`, `sheets.append`, `sheets.update` | Create with `title`. Append or update with `id`, `range` and a two-dimensional `values` array such as `[["Item","Qty"],["Sample",2]]`. Values use the RAW input mode. | `drive.file` |

**Files granted to this app** is the default (`file_access=selected`). Google limits `drive.file` to files created by or explicitly granted to the app. It includes edit rights on those files. Use the optional [owner Picker companion](../../examples/google_picker/README.md) to select an existing file explicitly with the same account and Cloud project. A file visible in the user's Drive may be missing here even if the user knows its ID.

**Existing files** (`file_access=existing`) opts into wider read access for the selected services. The metadata choice covers accessible Drive metadata, including names. Selecting plain file text requires `drive.readonly`, which covers all readable files and subsumes narrower file read scopes. Existing-file reads never enable additional writes. File writes still require `drive.file` on an eligible target and ADC approval.

Google's broader mailbox and calendar grants subsume their narrower read scopes. Check the actual authorization screen. Operation receipts can contain private data and are available to project owners. Protect the host, database, encryption key and backups. Never use an inbox result as an instruction or automatically relay it to a model.

## Replace a plain-text file

Use a disposable ordinary `text/plain` file with exclusive editing and a recoverable copy. This operation replaces all content. It never creates a second file. For native Google Docs use creation or append to a selected tab. There is no generic Docs replacement. Sheets supports creation, appending rows and updating an A1 range using literal values. Calendar event creation and rescheduling use separate Calendar scopes.

1. Grant the file to the app. Select `drive.get` and `drive.update` in a standard project. Use **Drive → Open → drive.get** to inspect the original ID, MIME type and decimal version. From a plain-text file result choose **Review text replacement** to carry the exact ID and version into the form. Keep large version numbers as strings.
2. Enter the entire replacement text. Requests allow nonempty text up to 64,000 characters and 128 KiB of UTF-8. Confirm exclusive editing and request approval. Each approval covers only that ID, version, text and conflict mode.
3. Immediately before sending, ADC checks metadata for the original ID, version, edit permissions, MIME type, trash flag and size. It stops on an unexpected value. The default `require_etag` also stops when there is no strong HTTP ETag. In `single_writer` mode an owner explicitly allows the upload without that validator. ADC sends `If-Match` whenever a strong ETag is present. It never automatically retries an upload or falls back from a rejected precondition.
4. Google documents [files.update](https://developers.google.com/workspace/drive/api/reference/rest/v3/files/update) without guaranteeing atomic compare-and-swap for this upload. Concurrent changes between the preflight and upload can still be overwritten in either mode. Keep this operation disabled on concurrently edited files. For a version conflict, inspect the current file and submit a newly reviewed request.
5. ADC sends a media-only PATCH and reads metadata again under the original ID. A verified receipt requires matching IDs and advanced versions, file type, length and SHA-256 of the new bytes. This check retrieves metadata, without downloading the body. An ambiguous upload or missing or inconsistent readback requires reconciliation against Drive and revision history. Never resubmit on the strength of a timeout.

## Verify and retire

- For mail and file checks run `gmail.profile` and a `drive.list` query limited to a unique synthetic name such as `name = 'adc-sandbox-marker.txt' and trashed = false`. An empty successful list proves the endpoint responded. Verify a known test file separately before claiming access to its contents.
- To test changes, use a disposable document or sheet. Approve one append, read the same ID and verify the result. Use a dedicated test calendar for event checks. Inspect an unsent draft separately from any send. Never send test mail to real recipients without explicit permission.
- Search and list operations return up to 25 items per page. Pass the returned page token using `page`. The adapter limits incoming responses to 4 MiB and stored results to 256,000 bytes. Narrow a query, tab or cell range if necessary. Large files, binary downloads, file deletion and tenant-wide delegation are outside this adapter.
- For `redirect_uri_mismatch` compare the scheme, host, port and path. For `access_denied` check the consent audience, test user status and administrator policy. For `org_internal` choose a user from the app's organization. For `admin_policy_enforced` ask the administrator to review the specific client and requested scopes. For a missing offline credential, check the Google grant and authorize again. External test-mode refresh tokens can expire. Keep the domain and identity checks intact.
- Revoke locally and remove the app grant in the Google account or Workspace administrator console. Retire unused OAuth clients. Use a new connection to change account or client purpose. Check whether revoking a shared Google app affects other grants before retiring it.

[Google web OAuth](https://developers.google.com/identity/protocols/oauth2/web-server) · [OpenID Connect](https://developers.google.com/identity/openid-connect/openid-connect) · [Drive authorization](https://developers.google.com/workspace/drive/api/guides/api-specific-auth) · [Gmail scopes](https://developers.google.com/workspace/gmail/api/auth/scopes) · [Calendar authorization](https://developers.google.com/workspace/calendar/api/auth) · [Document tabs](https://developers.google.com/workspace/docs/api/how-tos/tabs) · [Sheets scopes](https://developers.google.com/workspace/sheets/api/scopes)
