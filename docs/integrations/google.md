# Google personal accounts and Google Workspace

Use a separate OAuth authorization per account and trust boundary. Never share a refresh token between personal Google and Workspace. Use different ADC projects if their human readers differ.

## Create and test the connection

1. In a dedicated Google Cloud project enable only the Gmail, Drive, Calendar, Docs and Sheets APIs you use. Configure the OAuth consent audience, application details and authorized test users. For an internal Workspace app verify the organization and admin app access policy. Sensitive or restricted scopes may require verification.
2. Create an OAuth **Web application** client. Add the exact redirect URI shown by ADC, e.g. `https://desk.example.org/oauth/callback`. Register loopback HTTP only for a local development client when Google permits it.
3. Select **Google Workspace / personal Google** in Connections. Choose **personal** with no domain for an individual account or **organization** with the exact verified hosted domain. Enter the client ID and secret in the encrypted fields. Pin the expected email address when known.
4. Select the minimum operations. The form displays the resulting scopes. Save and authorize in the intended browser account. ADC uses authorization code flow with S256, signs the local session and requests offline access. The operator must choose the account and consent. Verify **Test connection** returns the expected verified email. Organization accounts must return the expected `hd`. Hosted identities are rejected on personal connections.
5. Run a narrow read or create a synthetic file with explicit approval. Inspect the operation receipt before enabling any other workflow. A successful identity check alone does not demonstrate document access.

## Permissions and examples

Scopes below use the prefix `https://www.googleapis.com/auth/`. Every grant also requests `openid email`. Optional page tokens are supplied as `page`. Results over the response limits must be narrowed.

| Tool | Operations and inputs | Additional scope |
| --- | --- | --- |
| Gmail | `gmail.list` with optional `query` and `page`. `gmail.get` with a message `id`. | `gmail.readonly` |
| Gmail | `gmail.send` takes a single `to` address, `subject` and plain `text`. The From address comes from the authenticated account. | `gmail.send` |
| Drive | `drive.list` accepts an optional Drive query and page. `drive.get` reads metadata for `id`. `drive.create` takes `name`, optional `parent` and `mime` such as `application/vnd.google-apps.folder`. | `drive.file` |
| Calendar | `calendar.list` accepts optional `calendar`, `after` and `page`. `calendar.get` takes an event `id`. The default calendar is `primary`. | `calendar.events.readonly` |
| Calendar | `calendar.create` takes `title`, `start`, `end` and optional `description`. `calendar.update` takes `id`, `start`, `end`. Use ordered ISO-8601 timestamps with offsets. | `calendar.events` |
| Docs | `docs.create` with `title`. `docs.get` with `id`. `docs.append` with `id` and `text`. | `drive.file` |
| Sheets | `sheets.create` with `title`. `sheets.read` with `id` and A1 `range`. `sheets.append` and `sheets.update` also take a two-dimensional `values` array such as `[["Item","Qty"],["Sample",2]]`. Values are written as RAW. | `drive.file` |

Drive file access is limited to files created with or explicitly granted to the app. The adapter cannot browse arbitrary existing private Drive contents. Gmail and calendar metadata remain sensitive. A mailbox read result is visible to project owners through the operation record. Do not move it to a task automatically.

For a safe functional check, create a sandbox Doc or Sheet, approve one append, read it back and inspect the same ID. For Gmail, begin with a query limited to a test label. For Calendar, use a dedicated test calendar. Do not send mail or schedule events to real recipients without a separate decision.

## Troubleshooting and revocation

- An email or domain mismatch requires a new authorization in the correct account. Do not weaken the domain test.
- For `redirect_uri_mismatch` compare exact scheme, hostname, port and callback path. For `access_denied` check app audience, test user status and administrator policy.
- For a missing file check `drive.file` eligibility and the selected identity. For expired refresh credentials authorize again. A test-mode authorization can expire according to provider policy.
- Revoke locally, remove the application's access in the Google Account or Workspace admin console, revoke refresh grants, and retire unused OAuth clients. Use a new connection to change account identity or scopes.

[Google web OAuth](https://developers.google.com/identity/protocols/oauth2/web-server) · [Drive authorization](https://developers.google.com/workspace/drive/api/guides/api-specific-auth) · [Gmail scopes](https://developers.google.com/workspace/gmail/api/auth/scopes) · [Calendar authorization](https://developers.google.com/workspace/calendar/api/auth)
