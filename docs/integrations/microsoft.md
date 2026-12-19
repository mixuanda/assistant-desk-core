# Optional Microsoft Graph adapter

ADC uses delegated Microsoft Graph access. Keep personal Outlook and organization Microsoft 365 grants in separate connections and, for different human readers, separate projects.

1. Register a web application in Microsoft Entra ID. Select the intended account audience and enter the exact ADC callback such as `https://desk.example.org/oauth/callback`. Create a time-limited client secret and note its expiry.
2. Choose **Microsoft Outlook / OneDrive** in ADC. For organization accounts supply a specific tenant UUID or verified domain. Personal connections use the consumers authority. Enter the client ID and secret. Pin the expected mailbox or user principal name.
3. Begin with `User.Read` and `offline_access`. Select only the necessary delegated operations below. Authorize in the intended account. Obtain tenant admin approval if required. Check the verified identity before reading any content.

| Operation | Scope | Fields |
| --- | --- | --- |
| `mail.list` and `mail.get` | `Mail.Read` | Recent messages or a single `id` |
| `mail.send` | `Mail.Send` | `to`, `subject` and plain `text` |
| `calendar.list` | `Calendars.Read` | None |
| `drive.list` and `drive.get` | `Files.Read` | Root files or one `id` |
| `drive.folder` | `Files.ReadWrite` | Folder `name` |

4. Run one authorized read against test data. For a write check, approve creation of a uniquely named test folder and list it afterward. Mail send acceptance does not prove delivery. Activity subscriptions are not included in this adapter.
5. For authorization failures, check tenant, redirect URL, audience, delegated permissions and secret expiry. For missing resources check mailbox or OneDrive provisioning. Revoke the local connection, remove the app grant from the user's account or Entra enterprise applications, and retire unused client secrets.

## Organization verification

Use a tenant-specific authority and a separate web application for each purpose. Choose **Owner actions** for manual access or **Agent tools** for a dedicated agent registration. ADC records the purpose of each application ID across projects and local revocation. Existing apps default to owner actions. Verify the ID, tenant and expected mailbox with the administrator. A tenant policy may deny a requested delegated permission.

A verified, identity-only organization owner can select **Enterprise → Connections → Choose read access**. Complete fresh consent with the same account. ADC checks the session, original connection, Graph user ID, verified address, refresh token, expiry and selected scopes. Reverify older connections first to establish the object ID. A failed exchange preserves the original local settings. Review upstream grants separately. Use a new connection for a different account, purpose, subsequent permission changes or writes.

Use `adc check-workspace PROJECT_ID CONNECTION_ID` or the **Check access** dialog for enabled `mail.list`, `calendar.list` and `drive.list` operations. Each requests at most one ID. No message body, subject, event details or filename are requested by a list check. The response is discarded after validation and only the operation, time and outcome are recorded. An empty list can still verify access. Check an authorized object separately to confirm visibility. Operations such as `drive.get` need their own functional test.

Agent access requires the separate agent registration, a matching [tool grant](../tools.md) and an interactive owner decision even for a read. The seven operations above are experimental until verified in your tenant. Mail sending, folder creation and delegated effects require additional evidence. Organization pilots disable business writes.

[Microsoft identity platform](https://learn.microsoft.com/en-us/entra/identity-platform/v2-oauth2-auth-code-flow) · [Graph permissions](https://learn.microsoft.com/en-us/graph/permissions-reference)
